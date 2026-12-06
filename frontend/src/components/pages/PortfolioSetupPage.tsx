import React, { useState, useEffect, useCallback } from 'react';
import {
  SlidersHorizontal,
  CheckCircle,
  XCircle,
  AlertTriangle,
  RefreshCw,
  Info,
  Calendar,
  Layers,
  Plus,
  Trash2,
  Edit3,
  Save,
  FolderOpen,
  X,
} from 'lucide-react';
import { apiClient } from '../../api/client';
import { useDataset } from '../../context/DatasetContext';
import type {
  PortfolioDefinition,
  PortfolioRecordResponse,
  PortfolioValidationReport,
} from '../../types/api';

interface PortfolioSetupPageProps {
  onValidatedPortfolio?: (portfolio: PortfolioDefinition) => void;
}

interface AllocationRow {
  symbol: string;
  weight: string;
}

export const PortfolioSetupPage: React.FC<PortfolioSetupPageProps> = ({ onValidatedPortfolio }) => {
  const { currentDataset, availableAssets } = useDataset();

  // Persistent portfolios state
  const [savedPortfolios, setSavedPortfolios] = useState<PortfolioRecordResponse[]>([]);
  const [isLoadingList, setIsLoadingList] = useState<boolean>(true);
  const [listError, setListError] = useState<string | null>(null);
  const [editingPortfolioId, setEditingPortfolioId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [isDeletingId, setIsDeletingId] = useState<string | null>(null);

  // Form state
  const [portfolioName, setPortfolioName] = useState<string>('Institutional Core Portfolio');
  const [description, setDescription] = useState<string>('');
  const [allocationRows, setAllocationRows] = useState<AllocationRow[]>([]);
  const [defaultMinWeight, setDefaultMinWeight] = useState<number>(0.0);
  const [defaultMaxWeight, setDefaultMaxWeight] = useState<number>(1.0);
  const [targetTotalWeight, setTargetTotalWeight] = useState<number>(1.0);
  const [allowShort, setAllowShort] = useState<boolean>(false);
  const [maxGrossExposure, setMaxGrossExposure] = useState<string>('');
  const [startDate, setStartDate] = useState<string>('');
  const [endDate, setEndDate] = useState<string>('');

  // Mutation & validation state
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [isValidating, setIsValidating] = useState<boolean>(false);
  const [validationReport, setValidationReport] = useState<PortfolioValidationReport | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);

  const fetchPortfolios = useCallback(async () => {
    setIsLoadingList(true);
    setListError(null);
    try {
      const list = await apiClient.listPortfolios(50, 0);
      setSavedPortfolios(list);
    } catch (err: any) {
      setListError(err?.message || 'Failed to load saved portfolios.');
    } finally {
      setIsLoadingList(false);
    }
  }, []);

  useEffect(() => {
    fetchPortfolios();
  }, [fetchPortfolios]);

  // Populate initial allocation rows from dataset assets if creating new and rows empty
  useEffect(() => {
    if (!editingPortfolioId && availableAssets.length > 0 && allocationRows.length === 0) {
      const n = availableAssets.length;
      const w = (1.0 / n).toFixed(4);
      const rows = availableAssets.map((a, idx) => {
        if (idx === n - 1) {
          const prevSum = Number(w) * (n - 1);
          return { symbol: a.ticker, weight: (1.0 - prevSum).toFixed(4) };
        }
        return { symbol: a.ticker, weight: w };
      });
      setAllocationRows(rows);
    }
  }, [availableAssets, editingPortfolioId, allocationRows.length]);

  const totalAllocationWeight = allocationRows.reduce((acc, row) => {
    const parsed = Number(row.weight);
    return acc + (Number.isFinite(parsed) ? parsed : 0);
  }, 0);

  const isTotalBalanced =
    allocationRows.length === 0 || Math.abs(totalAllocationWeight - targetTotalWeight) <= 0.0001;

  const handleAddRow = () => {
    setAllocationRows((prev) => [...prev, { symbol: '', weight: '0.0000' }]);
  };

  const handleRemoveRow = (index: number) => {
    setAllocationRows((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handleRowChange = (index: number, field: keyof AllocationRow, value: string) => {
    setAllocationRows((prev) =>
      prev.map((row, idx) =>
        idx === index
          ? { ...row, [field]: field === 'symbol' ? value.toUpperCase() : value }
          : row
      )
    );
  };

  const handleToggleDatasetAsset = (ticker: string) => {
    const norm = ticker.trim().toUpperCase();
    const exists = allocationRows.some((r) => r.symbol.trim().toUpperCase() === norm);
    if (exists) {
      setAllocationRows((prev) => prev.filter((r) => r.symbol.trim().toUpperCase() !== norm));
    } else {
      setAllocationRows((prev) => [...prev, { symbol: norm, weight: '0.0000' }]);
    }
  };

  const handleDistributeEqualWeights = () => {
    if (allocationRows.length === 0) return;
    const n = allocationRows.length;
    const base = Number((targetTotalWeight / n).toFixed(6));
    setAllocationRows((prev) =>
      prev.map((row, idx) => {
        if (idx === n - 1) {
          const remainder = Number((targetTotalWeight - base * (n - 1)).toFixed(6));
          return { ...row, weight: remainder.toString() };
        }
        return { ...row, weight: base.toString() };
      })
    );
  };

  const handleResetForm = () => {
    setEditingPortfolioId(null);
    setPortfolioName('Institutional Core Portfolio');
    setDescription('');
    setAllocationRows([]);
    setDefaultMinWeight(0.0);
    setDefaultMaxWeight(1.0);
    setTargetTotalWeight(1.0);
    setAllowShort(false);
    setMaxGrossExposure('');
    setSaveError(null);
    setSaveSuccess(null);
  };

  const handleLoadIntoForm = (portfolio: PortfolioRecordResponse, activateForQuant: boolean) => {
    setEditingPortfolioId(portfolio.id);
    setPortfolioName(portfolio.name);
    setDescription(portfolio.description || '');
    setAllocationRows(
      portfolio.allocations.map((a) => ({
        symbol: a.symbol,
        weight: a.weight_decimal ? Number(a.weight_decimal).toString() : String(a.weight),
      }))
    );
    if (portfolio.constraints) {
      setDefaultMinWeight(portfolio.constraints.default_min_weight ?? 0.0);
      setDefaultMaxWeight(portfolio.constraints.default_max_weight ?? 1.0);
      setTargetTotalWeight(portfolio.constraints.target_total_weight ?? 1.0);
      setAllowShort(Boolean(portfolio.constraints.allow_short));
      setMaxGrossExposure(
        portfolio.constraints.max_gross_exposure != null
          ? String(portfolio.constraints.max_gross_exposure)
          : ''
      );
    }
    setSaveError(null);
    setSaveSuccess(
      activateForQuant
        ? `Activated portfolio "${portfolio.name}" for Optimization & Backtesting.`
        : `Loaded "${portfolio.name}" into editor.`
    );

    if (activateForQuant && onValidatedPortfolio) {
      const dsId = portfolio.dataset_id || currentDataset?.dataset_id || '';
      if (dsId && portfolio.allocations.length > 0) {
        const weightsMap: Record<string, number> = {};
        portfolio.allocations.forEach((a) => {
          weightsMap[a.symbol] = a.weight;
        });
        onValidatedPortfolio({
          portfolio_id: portfolio.id,
          name: portfolio.name,
          dataset_id: dsId,
          assets: portfolio.allocations.map((a) => a.symbol),
          weights: weightsMap,
          constraints: portfolio.constraints || {
            default_min_weight: defaultMinWeight,
            default_max_weight: defaultMaxWeight,
            target_total_weight: targetTotalWeight,
            allow_short: allowShort,
          },
        });
      }
    }
  };

  const handleSavePortfolio = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaveError(null);
    setSaveSuccess(null);

    const trimmedName = portfolioName.trim();
    if (!trimmedName) {
      setSaveError('Portfolio name is required.');
      return;
    }

    // Validate allocation rows client-side before sending
    const seen = new Set<string>();
    const cleanedAllocations: { symbol: string; weight: string }[] = [];
    for (const row of allocationRows) {
      const sym = row.symbol.trim().toUpperCase();
      if (!sym) {
        setSaveError('Every allocation row must have an asset symbol.');
        return;
      }
      if (seen.has(sym)) {
        setSaveError(`Duplicate asset symbol "${sym}" detected.`);
        return;
      }
      seen.add(sym);

      const numW = Number(row.weight);
      if (!Number.isFinite(numW)) {
        setSaveError(`Allocation weight for "${sym}" must be a valid finite number.`);
        return;
      }
      if (!allowShort && numW < 0) {
        setSaveError(`Negative weight for "${sym}" is not allowed when short selling is disabled.`);
        return;
      }
      cleanedAllocations.push({ symbol: sym, weight: row.weight.trim() || '0' });
    }

    if (cleanedAllocations.length > 0 && !isTotalBalanced) {
      setSaveError(
        `Total allocation (${(totalAllocationWeight * 100).toFixed(2)}%) must equal target ${(targetTotalWeight * 100).toFixed(2)}%.`
      );
      return;
    }

    setIsSaving(true);
    try {
      const payload = {
        name: trimmedName,
        description: description.trim() || null,
        dataset_id: currentDataset?.dataset_id || null,
        constraints: {
          default_min_weight: Number(defaultMinWeight),
          default_max_weight: Number(defaultMaxWeight),
          target_total_weight: Number(targetTotalWeight),
          allow_short: allowShort,
          max_gross_exposure: maxGrossExposure ? Number(maxGrossExposure) : null,
        },
        allocations: cleanedAllocations,
      };

      let saved: PortfolioRecordResponse;
      if (editingPortfolioId) {
        saved = await apiClient.updatePortfolio(editingPortfolioId, payload);
        setSaveSuccess(`Updated portfolio "${saved.name}" (${saved.asset_count} assets).`);
      } else {
        saved = await apiClient.createPortfolio(payload);
        setEditingPortfolioId(saved.id);
        setSaveSuccess(`Saved new portfolio "${saved.name}" (${saved.asset_count} assets).`);
      }

      await fetchPortfolios();

      if (onValidatedPortfolio && saved.dataset_id && saved.allocations.length > 0) {
        const weightsMap: Record<string, number> = {};
        saved.allocations.forEach((a) => {
          weightsMap[a.symbol] = a.weight;
        });
        onValidatedPortfolio({
          portfolio_id: saved.id,
          name: saved.name,
          dataset_id: saved.dataset_id,
          assets: saved.allocations.map((a) => a.symbol),
          weights: weightsMap,
          constraints: payload.constraints,
        });
      }
    } catch (err: any) {
      setSaveError(err?.message || 'Failed to save portfolio.');
    } finally {
      setIsSaving(false);
    }
  };

  const handleDeletePortfolio = async (portfolioId: string) => {
    setIsDeletingId(portfolioId);
    setListError(null);
    try {
      await apiClient.deletePortfolio(portfolioId);
      if (editingPortfolioId === portfolioId) {
        handleResetForm();
      }
      setConfirmDeleteId(null);
      await fetchPortfolios();
    } catch (err: any) {
      setListError(err?.message || 'Failed to delete portfolio.');
    } finally {
      setIsDeletingId(null);
    }
  };

  const handleValidate = async () => {
    if (!currentDataset) {
      setValidationError('No active dataset selected. Please upload or register a dataset first.');
      return;
    }
    const symbols = allocationRows.map((r) => r.symbol.trim().toUpperCase()).filter(Boolean);
    if (symbols.length === 0) {
      setValidationError('Please add at least one asset to validate against the dataset.');
      return;
    }

    setIsValidating(true);
    setValidationError(null);

    const definition: PortfolioDefinition = {
      portfolio_id: editingPortfolioId || undefined,
      name: portfolioName.trim() || 'Custom Portfolio',
      dataset_id: currentDataset.dataset_id,
      assets: symbols,
      constraints: {
        default_min_weight: Number(defaultMinWeight),
        default_max_weight: Number(defaultMaxWeight),
        target_total_weight: Number(targetTotalWeight),
        allow_short: allowShort,
        max_gross_exposure: maxGrossExposure ? Number(maxGrossExposure) : null,
      },
      start_date: startDate.trim() || null,
      end_date: endDate.trim() || null,
    };

    try {
      const report = await apiClient.validatePortfolio(definition);
      setValidationReport(report);
      if (report.is_valid && onValidatedPortfolio) {
        onValidatedPortfolio(definition);
      }
    } catch (err: any) {
      setValidationError(err.message || 'Validation request failed.');
      setValidationReport(null);
    } finally {
      setIsValidating(false);
    }
  };

  return (
    <div className="workspace-container">
      {/* Saved Portfolios Library */}
      <div className="card" style={{ marginBottom: '24px' }}>
        <div className="card-header">
          <div className="card-title">
            <FolderOpen size={18} style={{ color: 'var(--accent)' }} />
            <span>Saved Portfolios ({savedPortfolios.length})</span>
          </div>
          <div style={{ display: 'flex', gap: '8px' }}>
            <button
              type="button"
              onClick={handleResetForm}
              className="btn btn-outline"
              style={{ padding: '4px 10px', fontSize: '12px' }}
            >
              <Plus size={14} />
              <span>New Portfolio</span>
            </button>
            <button
              type="button"
              onClick={fetchPortfolios}
              disabled={isLoadingList}
              className="btn btn-outline"
              style={{ padding: '4px 10px', fontSize: '12px' }}
            >
              <RefreshCw size={14} className={isLoadingList ? 'spin' : ''} />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        {listError && (
          <div className="alert alert-danger" style={{ marginBottom: '14px' }}>
            <XCircle size={16} style={{ flexShrink: 0 }} />
            <span>{listError}</span>
          </div>
        )}

        {isLoadingList ? (
          <div style={{ padding: '20px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '13px' }}>
            Loading saved portfolios...
          </div>
        ) : savedPortfolios.length === 0 ? (
          <div
            style={{
              padding: '24px',
              textAlign: 'center',
              color: 'var(--text-secondary)',
              backgroundColor: 'var(--bg-input)',
              borderRadius: 'var(--radius-md)',
              border: '1px dashed var(--border-medium)',
              fontSize: '13px',
            }}
          >
            No saved portfolios yet. Configure your asset universe and allocations below, then click{' '}
            <strong>Save Portfolio</strong>.
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="data-table" style={{ width: '100%' }}>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Assets</th>
                  <th>Total Weight</th>
                  <th>Last Updated</th>
                  <th style={{ textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {savedPortfolios.map((p) => {
                  const isEditingThis = editingPortfolioId === p.id;
                  const isConfirmingDel = confirmDeleteId === p.id;
                  return (
                    <tr
                      key={p.id}
                      style={{
                        backgroundColor: isEditingThis ? 'var(--bg-elevated)' : undefined,
                      }}
                    >
                      <td>
                        <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{p.name}</div>
                        {p.description && (
                          <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>{p.description}</div>
                        )}
                      </td>
                      <td className="font-mono">{p.asset_count}</td>
                      <td className="font-mono">{(p.total_weight * 100).toFixed(2)}%</td>
                      <td style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>
                        {new Date(p.updated_at).toLocaleString()}
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        <div style={{ display: 'inline-flex', gap: '6px', alignItems: 'center' }}>
                          <button
                            type="button"
                            onClick={() => handleLoadIntoForm(p, true)}
                            className="btn btn-secondary"
                            style={{ padding: '4px 8px', fontSize: '11px' }}
                            title="Load & activate for Optimization / Backtesting"
                          >
                            <Edit3 size={12} />
                            <span>Edit / Activate</span>
                          </button>

                          {isConfirmingDel ? (
                            <>
                              <button
                                type="button"
                                onClick={() => handleDeletePortfolio(p.id)}
                                disabled={isDeletingId === p.id}
                                className="btn btn-danger"
                                style={{ padding: '4px 8px', fontSize: '11px' }}
                              >
                                {isDeletingId === p.id ? 'Deleting...' : 'Confirm Delete'}
                              </button>
                              <button
                                type="button"
                                onClick={() => setConfirmDeleteId(null)}
                                className="btn btn-outline"
                                style={{ padding: '4px 8px', fontSize: '11px' }}
                              >
                                Cancel
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(p.id)}
                              className="btn btn-outline"
                              style={{ padding: '4px 8px', fontSize: '11px', color: 'var(--danger)' }}
                              aria-label={`Delete ${p.name}`}
                            >
                              <Trash2 size={12} />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Create / Edit Portfolio Form */}
      <form onSubmit={handleSavePortfolio}>
        <div className="card" style={{ marginBottom: '24px' }}>
          <div className="card-header">
            <div className="card-title">
              <SlidersHorizontal size={18} style={{ color: 'var(--accent)' }} />
              <span>
                {editingPortfolioId ? 'Edit Saved Portfolio' : 'Create & Persist Portfolio'}
              </span>
            </div>
            <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
              {currentDataset ? (
                <span className="badge badge-neutral">Dataset: {currentDataset.filename}</span>
              ) : (
                <span className="badge badge-warning">No Dataset Selected</span>
              )}
              {editingPortfolioId && (
                <button
                  type="button"
                  onClick={handleResetForm}
                  className="btn btn-outline"
                  style={{ padding: '2px 8px', fontSize: '11px' }}
                >
                  <X size={12} />
                  <span>Cancel Edit</span>
                </button>
              )}
            </div>
          </div>

          {saveError && (
            <div className="alert alert-danger" style={{ marginBottom: '16px' }}>
              <XCircle size={18} style={{ flexShrink: 0 }} />
              <div>{saveError}</div>
            </div>
          )}

          {saveSuccess && (
            <div className="alert alert-success" style={{ marginBottom: '16px' }}>
              <CheckCircle size={18} style={{ flexShrink: 0 }} />
              <div>{saveSuccess}</div>
            </div>
          )}

          {validationError && (
            <div className="alert alert-danger" style={{ marginBottom: '16px' }}>
              <XCircle size={18} style={{ flexShrink: 0 }} />
              <div>{validationError}</div>
            </div>
          )}

          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))',
              gap: '16px',
              marginBottom: '20px',
            }}
          >
            <div className="form-group">
              <label className="form-label" htmlFor="portfolio-name-input">
                Portfolio Name
              </label>
              <input
                id="portfolio-name-input"
                type="text"
                className="input"
                value={portfolioName}
                onChange={(e) => setPortfolioName(e.target.value)}
                required
                maxLength={120}
              />
            </div>

            <div className="form-group">
              <label className="form-label" htmlFor="portfolio-desc-input">
                Description (Optional)
              </label>
              <input
                id="portfolio-desc-input"
                type="text"
                className="input"
                placeholder="Strategy mandate or benchmark notes..."
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                maxLength={500}
              />
            </div>

            <div className="form-group">
              <label className="form-label">
                <span>Start Date Slice (Optional)</span>
                <Calendar size={13} style={{ color: 'var(--text-muted)' }} />
              </label>
              <input
                type="date"
                className="input"
                value={startDate}
                onChange={(e) => setStartDate(e.target.value)}
              />
            </div>

            <div className="form-group">
              <label className="form-label">
                <span>End Date Slice (Optional)</span>
                <Calendar size={13} style={{ color: 'var(--text-muted)' }} />
              </label>
              <input
                type="date"
                className="input"
                value={endDate}
                onChange={(e) => setEndDate(e.target.value)}
              />
            </div>
          </div>

          {/* Dataset Quick Picker */}
          {availableAssets.length > 0 && (
            <div style={{ marginBottom: '20px' }}>
              <label className="form-label">Quick-Add from Active Dataset ({availableAssets.length} assets)</label>
              <div
                style={{
                  display: 'flex',
                  flexWrap: 'wrap',
                  gap: '6px',
                  padding: '10px',
                  backgroundColor: 'var(--bg-input)',
                  borderRadius: 'var(--radius-md)',
                  border: '1px solid var(--border-medium)',
                }}
              >
                {availableAssets.map((asset) => {
                  const active = allocationRows.some(
                    (r) => r.symbol.trim().toUpperCase() === asset.ticker.toUpperCase()
                  );
                  return (
                    <button
                      key={asset.asset_id}
                      type="button"
                      onClick={() => handleToggleDatasetAsset(asset.ticker)}
                      className={`btn ${active ? 'btn-primary' : 'btn-outline'}`}
                      style={{ padding: '3px 10px', fontSize: '11px' }}
                    >
                      {asset.ticker}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* Asset Allocations Table */}
          <div style={{ marginBottom: '24px' }}>
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                marginBottom: '10px',
                flexWrap: 'wrap',
                gap: '8px',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <label className="form-label" style={{ marginBottom: 0 }}>
                  Asset Allocations ({allocationRows.length})
                </label>
                <span
                  className={`badge ${isTotalBalanced ? 'badge-success' : 'badge-warning'}`}
                  data-testid="allocation-total-badge"
                >
                  Total: {(totalAllocationWeight * 100).toFixed(2)}%
                </span>
              </div>
              <div style={{ display: 'flex', gap: '8px' }}>
                <button
                  type="button"
                  onClick={handleDistributeEqualWeights}
                  disabled={allocationRows.length === 0}
                  className="btn btn-outline"
                  style={{ padding: '4px 10px', fontSize: '11px' }}
                >
                  Equal Weight (1/N)
                </button>
                <button
                  type="button"
                  onClick={handleAddRow}
                  className="btn btn-secondary"
                  style={{ padding: '4px 10px', fontSize: '11px' }}
                >
                  <Plus size={12} />
                  <span>Add Asset</span>
                </button>
              </div>
            </div>

            {allocationRows.length === 0 ? (
              <div
                style={{
                  padding: '16px',
                  fontSize: '12px',
                  color: 'var(--text-muted)',
                  backgroundColor: 'var(--bg-input)',
                  borderRadius: 'var(--radius-md)',
                  border: '1px solid var(--border-subtle)',
                }}
              >
                No assets added yet. Click <strong>Add Asset</strong> to enter symbols and target weights, or save an empty portfolio shell.
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                {allocationRows.map((row, idx) => (
                  <div
                    key={idx}
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '2fr 1fr auto',
                      gap: '10px',
                      alignItems: 'center',
                    }}
                  >
                    <input
                      type="text"
                      className="input font-mono"
                      placeholder="Ticker (e.g. AAPL)"
                      aria-label={`Asset symbol ${idx + 1}`}
                      value={row.symbol}
                      onChange={(e) => handleRowChange(idx, 'symbol', e.target.value)}
                    />
                    <input
                      type="number"
                      step="0.0001"
                      className="input font-mono"
                      placeholder="Weight (e.g. 0.50)"
                      aria-label={`Asset weight ${idx + 1}`}
                      value={row.weight}
                      onChange={(e) => handleRowChange(idx, 'weight', e.target.value)}
                    />
                    <button
                      type="button"
                      onClick={() => handleRemoveRow(idx)}
                      className="btn btn-outline"
                      style={{ padding: '6px 10px', color: 'var(--danger)' }}
                      aria-label={`Remove asset ${idx + 1}`}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Investment Constraints Box */}
          <div style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: '20px', marginBottom: '20px' }}>
            <h4
              style={{
                fontSize: '13px',
                fontWeight: 600,
                color: 'var(--text-secondary)',
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                marginBottom: '14px',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
              }}
            >
              <Layers size={14} /> Investment Constraints & Exposure Limits
            </h4>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '16px' }}>
              <div className="form-group">
                <label className="form-label">
                  <span>Min Weight Cap (l_i)</span>
                  <span className="font-mono">{(defaultMinWeight * 100).toFixed(0)}%</span>
                </label>
                <input
                  type="number"
                  step="0.01"
                  className="input font-mono"
                  value={defaultMinWeight}
                  onChange={(e) => setDefaultMinWeight(parseFloat(e.target.value) || 0)}
                  required
                />
              </div>

              <div className="form-group">
                <label className="form-label">
                  <span>Max Weight Cap (u_i)</span>
                  <span className="font-mono">{(defaultMaxWeight * 100).toFixed(0)}%</span>
                </label>
                <input
                  type="number"
                  step="0.01"
                  className="input font-mono"
                  value={defaultMaxWeight}
                  onChange={(e) => setDefaultMaxWeight(parseFloat(e.target.value) || 0)}
                  required
                />
              </div>

              <div className="form-group">
                <label className="form-label">
                  <span>Target Net Exposure sum(w_i)</span>
                  <span className="font-mono">{(targetTotalWeight * 100).toFixed(0)}%</span>
                </label>
                <input
                  type="number"
                  step="0.01"
                  className="input font-mono"
                  value={targetTotalWeight}
                  onChange={(e) => setTargetTotalWeight(parseFloat(e.target.value) || 0)}
                  required
                />
              </div>

              <div className="form-group">
                <label className="form-label">Gross Exposure Limit sum(|w_i|)</label>
                <input
                  type="number"
                  step="0.1"
                  className="input font-mono"
                  placeholder="e.g. 1.0 (Optional)"
                  value={maxGrossExposure}
                  onChange={(e) => setMaxGrossExposure(e.target.value)}
                />
              </div>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginTop: '10px' }}>
              <input
                id="allow-short-checkbox"
                type="checkbox"
                checked={allowShort}
                onChange={(e) => setAllowShort(e.target.checked)}
                style={{ cursor: 'pointer' }}
              />
              <label
                htmlFor="allow-short-checkbox"
                style={{ fontSize: '13px', cursor: 'pointer', color: 'var(--text-secondary)' }}
              >
                Allow Short Positions (<code className="font-mono">allow_short = true</code>)
              </label>
            </div>
          </div>

          {/* Actions */}
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', flexWrap: 'wrap' }}>
            {currentDataset && (
              <button
                type="button"
                onClick={handleValidate}
                disabled={isValidating || allocationRows.length === 0}
                className="btn btn-secondary"
              >
                {isValidating ? <RefreshCw size={15} className="spin" /> : <CheckCircle size={15} />}
                <span>{isValidating ? 'Validating Constraints...' : 'Validate Against Dataset'}</span>
              </button>
            )}
            <button type="submit" disabled={isSaving} className="btn btn-primary">
              {isSaving ? <RefreshCw size={15} className="spin" /> : <Save size={15} />}
              <span>
                {isSaving
                  ? 'Saving...'
                  : editingPortfolioId
                  ? 'Update Portfolio'
                  : 'Save Portfolio'}
              </span>
            </button>
          </div>
        </div>
      </form>

      {/* Dataset Guidance when absent */}
      {!currentDataset && (
        <div className="alert alert-info" style={{ marginBottom: '24px' }}>
          <Info size={18} style={{ flexShrink: 0 }} />
          <div>
            <strong>Standalone Portfolio Mode</strong>
            <p style={{ marginTop: '4px', fontSize: '13px' }}>
              You can create, edit, and save portfolios now. To run historical optimization or backtesting, upload or select a dataset in <strong>Market Data</strong>.
            </p>
          </div>
        </div>
      )}

      {/* Validation Report Output */}
      {validationReport && (
        <div className="card" style={{ marginBottom: '24px' }}>
          <div className="card-header">
            <div className="card-title">
              {validationReport.is_valid ? (
                <CheckCircle size={18} style={{ color: 'var(--success)' }} />
              ) : (
                <XCircle size={18} style={{ color: 'var(--danger)' }} />
              )}
              <span>
                Portfolio Validation Audit: {validationReport.is_valid ? 'Mathematically Feasible' : 'Validation Infeasible'}
              </span>
            </div>
            <span className={`badge ${validationReport.is_valid ? 'badge-success' : 'badge-danger'}`}>
              {validationReport.is_valid ? 'PASSED' : 'REJECTED'}
            </span>
          </div>

          {validationReport.errors && validationReport.errors.length > 0 && (
            <div className="alert alert-danger" style={{ marginBottom: '16px' }}>
              <XCircle size={18} style={{ flexShrink: 0 }} />
              <div>
                <strong>Blocking Errors ({validationReport.errors.length}):</strong>
                <ul style={{ paddingLeft: '20px', marginTop: '4px' }}>
                  {validationReport.errors.map((err, idx) => (
                    <li key={idx}>{err}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          {validationReport.warnings && validationReport.warnings.length > 0 && (
            <div className="alert alert-warning" style={{ marginBottom: '16px' }}>
              <AlertTriangle size={18} style={{ flexShrink: 0 }} />
              <div>
                <strong>Non-Blocking Warnings ({validationReport.warnings.length}):</strong>
                <ul style={{ paddingLeft: '20px', marginTop: '4px' }}>
                  {validationReport.warnings.map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
