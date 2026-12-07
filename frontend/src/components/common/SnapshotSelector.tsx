import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { AlertCircle, Camera, CheckCircle2, Lock, Plus, RefreshCw } from 'lucide-react';
import { apiClient } from '../../api/client';
import type { DatasetSnapshotResponse } from '../../types/api';

export interface SnapshotSelectorProps {
  datasetId: string | null;
  selectedSnapshotId: string | null;
  onSelectSnapshot: (snapshotId: string | null, snapshot?: DatasetSnapshotResponse | null) => void;
  allowCreate?: boolean;
  disabled?: boolean;
  required?: boolean;
  label?: string;
}

export const SnapshotSelector: React.FC<SnapshotSelectorProps> = ({
  datasetId,
  selectedSnapshotId,
  onSelectSnapshot,
  allowCreate = true,
  disabled = false,
  required = false,
  label = 'Immutable Dataset Snapshot',
}) => {
  const selectId = useId();
  const [snapshots, setSnapshots] = useState<DatasetSnapshotResponse[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [isCreating, setIsCreating] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const reqSeqRef = useRef<number>(0);
  const selectedSnapshotIdRef = useRef<string | null>(selectedSnapshotId);
  const onSelectSnapshotRef = useRef(onSelectSnapshot);

  useEffect(() => {
    selectedSnapshotIdRef.current = selectedSnapshotId;
  }, [selectedSnapshotId]);

  useEffect(() => {
    onSelectSnapshotRef.current = onSelectSnapshot;
  }, [onSelectSnapshot]);

  const loadSnapshots = useCallback(async () => {
    const reqSeq = ++reqSeqRef.current;

    if (!datasetId) {
      setSnapshots([]);
      setError(null);
      setIsLoading(false);
      return;
    }

    setIsLoading(true);
    setError(null);
    setSnapshots([]);

    try {
      const list = await apiClient.listDatasetSnapshots(datasetId, 50, 0);
      if (reqSeq !== reqSeqRef.current) {
        return;
      }
      setSnapshots(list);
      const currentSelected = selectedSnapshotIdRef.current;
      if (currentSelected) {
        const match = list.find((s) => (s.id || s.snapshot_id) === currentSelected);
        if (!match) {
          onSelectSnapshotRef.current(null, null);
        }
      }
    } catch (err: unknown) {
      if (reqSeq !== reqSeqRef.current) {
        return;
      }
      const msg = err instanceof Error ? err.message : 'Unable to load dataset snapshots.';
      setError(msg);
      setSnapshots([]);
    } finally {
      if (reqSeq === reqSeqRef.current) {
        setIsLoading(false);
      }
    }
  }, [datasetId]);

  useEffect(() => {
    void loadSnapshots();
  }, [loadSnapshots]);

  useEffect(() => {
    return () => {
      reqSeqRef.current += 1;
    };
  }, []);

  const handleCreateSnapshot = async () => {
    if (!datasetId || isCreating || disabled) return;
    const reqSeqAtStart = reqSeqRef.current;
    setIsCreating(true);
    setError(null);
    try {
      const created = await apiClient.createDatasetSnapshot(datasetId, {
        description: 'Created from research workspace snapshot selector',
      });
      if (reqSeqAtStart !== reqSeqRef.current) {
        return;
      }
      const createdId = created.id || created.snapshot_id || null;
      setSnapshots((prev) => [created, ...prev]);
      onSelectSnapshotRef.current(createdId, created);
    } catch (err: unknown) {
      if (reqSeqAtStart !== reqSeqRef.current) {
        return;
      }
      const msg = err instanceof Error ? err.message : 'Failed to create immutable snapshot.';
      setError(msg);
    } finally {
      if (reqSeqAtStart === reqSeqRef.current) {
        setIsCreating(false);
      }
    }
  };

  const selectedSnapshot = useMemo(
    () => snapshots.find((s) => (s.id || s.snapshot_id) === selectedSnapshotId) ?? null,
    [snapshots, selectedSnapshotId]
  );

  if (!datasetId) {
    return (
      <div className="alert alert-info" style={{ fontSize: '12px' }}>
        <AlertCircle size={15} style={{ flexShrink: 0 }} />
        <span>Select a dataset first to inspect or bind an immutable snapshot.</span>
      </div>
    );
  }

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: '10px',
        padding: '12px',
        borderRadius: '8px',
        border: '1px solid var(--border)',
        background: 'rgba(15, 23, 42, 0.35)',
        minWidth: 0,
      }}
    >
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: '8px',
        }}
      >
        <label
          htmlFor={selectId}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '6px',
            fontSize: '12px',
            fontWeight: 600,
            color: 'var(--text)',
          }}
        >
          <Camera size={14} style={{ color: 'var(--accent)', flexShrink: 0 }} />
          <span>{label}</span>
          {required && <span style={{ color: 'var(--danger)' }}>*</span>}
        </label>

        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
          <button
            type="button"
            onClick={() => void loadSnapshots()}
            disabled={isLoading || disabled}
            className="btn btn-outline"
            style={{ fontSize: '11px', padding: '4px 8px' }}
          >
            <RefreshCw size={12} className={isLoading ? 'spin' : ''} />
            <span>Refresh</span>
          </button>
          {allowCreate && (
            <button
              type="button"
              onClick={() => void handleCreateSnapshot()}
              disabled={isCreating || isLoading || disabled}
              className="btn btn-secondary"
              style={{ fontSize: '11px', padding: '4px 8px' }}
            >
              <Plus size={12} />
              <span>{isCreating ? 'Creating...' : 'New Snapshot'}</span>
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="alert alert-danger" role="alert" style={{ fontSize: '12px', margin: 0 }}>
          <AlertCircle size={14} style={{ flexShrink: 0 }} />
          <span style={{ overflowWrap: 'anywhere' }}>{error}</span>
        </div>
      )}

      {isLoading ? (
        <div style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
          Loading immutable snapshots...
        </div>
      ) : snapshots.length === 0 ? (
        <div
          style={{
            fontSize: '12px',
            color: required ? 'var(--warning)' : 'var(--text-muted)',
            padding: '8px 10px',
            borderRadius: '6px',
            border: '1px dashed var(--border)',
          }}
        >
          No immutable snapshots exist for this dataset yet.
          {allowCreate ? ' Use "New Snapshot" to freeze a reproducible point-in-time state.' : ''}
        </div>
      ) : (
        <>
          <select
            id={selectId}
            className="input"
            value={selectedSnapshotId || ''}
            disabled={disabled}
            onChange={(e) => {
              const nextId = e.target.value || null;
              const found = snapshots.find((s) => (s.id || s.snapshot_id) === nextId) ?? null;
              onSelectSnapshotRef.current(nextId, found);
            }}
            style={{ width: '100%', minWidth: 0, fontSize: '12px' }}
          >
            <option value="">-- Select immutable snapshot --</option>
            {snapshots.map((snap) => {
              const sid = snap.id || snap.snapshot_id || '';
              const labelTag = snap.tag ? `${snap.tag} • ` : '';
              const hashPrefix = snap.manifest_sha256 ? snap.manifest_sha256.slice(0, 10) : 'unhashed';
              const createdLabel = snap.created_at
                ? new Date(snap.created_at).toLocaleDateString()
                : '';
              return (
                <option key={sid} value={sid}>
                  {`${labelTag}${hashPrefix}... (${snap.total_bars_count} bars${createdLabel ? `, ${createdLabel}` : ''})`}
                </option>
              );
            })}
          </select>

          {required && !selectedSnapshotId && (
            <div style={{ fontSize: '11px', color: 'var(--warning)' }}>
              Please select a frozen dataset snapshot for reproducible execution.
            </div>
          )}

          {selectedSnapshot && (
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))',
                gap: '8px',
                padding: '8px 10px',
                borderRadius: '6px',
                background: 'rgba(2, 132, 199, 0.08)',
                border: '1px solid rgba(56, 189, 248, 0.25)',
                fontSize: '11px',
              }}
            >
              <div style={{ minWidth: 0 }}>
                <div style={{ color: 'var(--text-muted)' }}>Manifest SHA-256</div>
                <div
                  className="font-mono"
                  style={{
                    color: 'var(--text)',
                    overflowWrap: 'anywhere',
                    wordBreak: 'break-all',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '4px',
                  }}
                >
                  <Lock size={11} style={{ color: 'var(--success)', flexShrink: 0 }} />
                  <span>{selectedSnapshot.manifest_sha256.slice(0, 16)}...</span>
                </div>
              </div>
              <div>
                <div style={{ color: 'var(--text-muted)' }}>PIT / As-Of</div>
                <div style={{ color: 'var(--text)', display: 'flex', alignItems: 'center', gap: '4px' }}>
                  <CheckCircle2 size={11} style={{ color: 'var(--success)', flexShrink: 0 }} />
                  <span>
                    {selectedSnapshot.point_in_time_status}
                    {selectedSnapshot.as_of_date ? ` (${selectedSnapshot.as_of_date})` : ''}
                  </span>
                </div>
              </div>
              <div>
                <div style={{ color: 'var(--text-muted)' }}>Frozen Contents</div>
                <div className="font-mono" style={{ color: 'var(--text)' }}>
                  {selectedSnapshot.total_bars_count} bars / {selectedSnapshot.total_actions_count} CAs
                </div>
              </div>
              <div>
                <div style={{ color: 'var(--text-muted)' }}>Created</div>
                <div className="font-mono" style={{ color: 'var(--text)' }}>
                  {new Date(selectedSnapshot.created_at).toLocaleString()}
                </div>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
