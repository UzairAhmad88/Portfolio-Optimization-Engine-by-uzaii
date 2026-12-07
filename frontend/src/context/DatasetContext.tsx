import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { apiClient, ApiError } from '../api/client';
import { useOptionalAuth } from './AuthContext';
import type { AssetMetadata, DatasetMetadataResponse, HealthResponse } from '../types/api';

interface DatasetContextType {
  currentDataset: DatasetMetadataResponse | null;
  setCurrentDataset: (dataset: DatasetMetadataResponse | null) => void;
  savedDatasets: DatasetMetadataResponse[];
  refreshSavedDatasets: () => Promise<void>;
  isLoadingDatasets: boolean;
  datasetError: string | null;
  clearDatasetError: () => void;
  availableAssets: AssetMetadata[];
  setAvailableAssets: (assets: AssetMetadata[]) => void;
  isLoadingAssets: boolean;
  refreshAssets: (datasetId: string) => Promise<void>;
  apiHealth: HealthResponse | null;
  checkHealth: () => Promise<void>;
}

const DatasetContext = createContext<DatasetContextType | undefined>(undefined);

export const DatasetProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const auth = useOptionalAuth();
  const isAuthManaged = auth !== null;
  const isAuthenticated = auth ? !auth.isLoading && auth.isAuthenticated : true;
  const activeUserKey = auth
    ? auth.isAuthenticated && !auth.isLoading
      ? auth.user?.id || '__authenticated__'
      : null
    : '__standalone__';

  const [currentDataset, setCurrentDataset] = useState<DatasetMetadataResponse | null>(null);
  const [savedDatasets, setSavedDatasets] = useState<DatasetMetadataResponse[]>([]);
  const [isLoadingDatasets, setIsLoadingDatasets] = useState<boolean>(false);
  const [datasetError, setDatasetError] = useState<string | null>(null);
  const [availableAssets, setAvailableAssets] = useState<AssetMetadata[]>([]);
  const [isLoadingAssets, setIsLoadingAssets] = useState<boolean>(false);
  const [apiHealth, setApiHealth] = useState<HealthResponse | null>(null);

  const datasetReqSeqRef = useRef<number>(0);
  const assetReqSeqRef = useRef<number>(0);
  const inFlightDatasetUserRef = useRef<string | null>(null);
  const prevUserKeyRef = useRef<string | null>(null);
  const isAuthenticatedRef = useRef<boolean>(isAuthenticated);
  isAuthenticatedRef.current = isAuthenticated;

  const checkHealth = useCallback(async () => {
    try {
      const health = await apiClient.getHealth();
      setApiHealth(health);
    } catch {
      setApiHealth(null);
    }
  }, []);

  const clearDatasetError = useCallback(() => {
    setDatasetError(null);
  }, []);

  const refreshSavedDatasets = useCallback(async () => {
    if (isAuthManaged && !isAuthenticatedRef.current) {
      return;
    }
    if (inFlightDatasetUserRef.current !== null && inFlightDatasetUserRef.current === activeUserKey) {
      return;
    }

    const reqSeq = ++datasetReqSeqRef.current;
    inFlightDatasetUserRef.current = activeUserKey;
    setIsLoadingDatasets(true);
    setDatasetError(null);

    try {
      const list = await apiClient.listDatasets();
      if (reqSeq !== datasetReqSeqRef.current || (isAuthManaged && !isAuthenticatedRef.current)) {
        return;
      }
      setSavedDatasets(list);
      setCurrentDataset((prev) => {
        if (prev) {
          const stillExists = list.find((d) => d.dataset_id === prev.dataset_id);
          return stillExists || (list.length > 0 ? list[0] : null);
        }
        return list.length > 0 ? list[0] : null;
      });
    } catch (err: unknown) {
      if (reqSeq !== datasetReqSeqRef.current || (isAuthManaged && !isAuthenticatedRef.current)) {
        return;
      }
      if (err instanceof ApiError && err.status === 401) {
        setSavedDatasets([]);
        setCurrentDataset(null);
        setAvailableAssets([]);
        setDatasetError('Session expired or unauthorized. Please sign in again.');
      } else {
        const msg = err instanceof Error ? err.message : 'Unable to load saved datasets.';
        setDatasetError(msg);
      }
    } finally {
      if (inFlightDatasetUserRef.current === activeUserKey) {
        inFlightDatasetUserRef.current = null;
      }
      if (reqSeq === datasetReqSeqRef.current) {
        setIsLoadingDatasets(false);
      }
    }
  }, [activeUserKey, isAuthManaged]);

  const refreshAssets = useCallback(
    async (datasetId: string) => {
      if (!datasetId || (isAuthManaged && !isAuthenticatedRef.current)) {
        setAvailableAssets([]);
        return;
      }
      const reqSeq = ++assetReqSeqRef.current;
      setIsLoadingAssets(true);
      try {
        const res = await apiClient.listDatasetAssets(datasetId);
        if (reqSeq !== assetReqSeqRef.current || (isAuthManaged && !isAuthenticatedRef.current)) {
          return;
        }
        setAvailableAssets(res.assets || []);
      } catch (err) {
        if (reqSeq !== assetReqSeqRef.current) {
          return;
        }
        console.error('Failed to load dataset assets:', err);
        setAvailableAssets([]);
      } finally {
        if (reqSeq === assetReqSeqRef.current) {
          setIsLoadingAssets(false);
        }
      }
    },
    [isAuthManaged]
  );

  useEffect(() => {
    void checkHealth();
    const interval = setInterval(() => {
      void checkHealth();
    }, 30000);
    return () => clearInterval(interval);
  }, [checkHealth]);

  useEffect(() => {
    if (!isAuthenticated || activeUserKey === null) {
      // Invalidate any in-flight requests and clear user-specific dataset state
      datasetReqSeqRef.current += 1;
      assetReqSeqRef.current += 1;
      inFlightDatasetUserRef.current = null;
      prevUserKeyRef.current = null;
      setSavedDatasets([]);
      setCurrentDataset(null);
      setAvailableAssets([]);
      setDatasetError(null);
      setIsLoadingDatasets(false);
      setIsLoadingAssets(false);
      return;
    }

    if (prevUserKeyRef.current !== null && prevUserKeyRef.current !== activeUserKey) {
      // User switched: clear stale previous user's state before fetching
      datasetReqSeqRef.current += 1;
      assetReqSeqRef.current += 1;
      inFlightDatasetUserRef.current = null;
      setSavedDatasets([]);
      setCurrentDataset(null);
      setAvailableAssets([]);
      setDatasetError(null);
    }

    prevUserKeyRef.current = activeUserKey;
    void refreshSavedDatasets();
  }, [activeUserKey, isAuthenticated, refreshSavedDatasets]);

  useEffect(() => {
    if (!isAuthenticated) {
      setAvailableAssets([]);
      return;
    }
    if (currentDataset?.dataset_id) {
      void refreshAssets(currentDataset.dataset_id);
    } else {
      setAvailableAssets([]);
    }
  }, [currentDataset?.dataset_id, isAuthenticated, refreshAssets]);

  return (
    <DatasetContext.Provider
      value={{
        currentDataset,
        setCurrentDataset,
        savedDatasets,
        refreshSavedDatasets,
        isLoadingDatasets,
        datasetError,
        clearDatasetError,
        availableAssets,
        setAvailableAssets,
        isLoadingAssets,
        refreshAssets,
        apiHealth,
        checkHealth,
      }}
    >
      {children}
    </DatasetContext.Provider>
  );
};

export const useDataset = (): DatasetContextType => {
  const context = useContext(DatasetContext);
  if (!context) {
    throw new Error('useDataset must be used within a DatasetProvider');
  }
  return context;
};
