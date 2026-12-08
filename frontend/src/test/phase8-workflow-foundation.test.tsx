import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { DatasetProvider, useDataset } from '../context/DatasetContext';
import { OptimizationPage } from '../components/pages/OptimizationPage';
import { ReportsPage } from '../components/pages/ReportsPage';
import { PerformancePage } from '../components/pages/PerformancePage';
import { SnapshotSelector } from '../components/common/SnapshotSelector';
import { ConfirmDialog } from '../components/common/ConfirmDialog';
import { apiClient, ApiError } from '../api/client';
import type { DatasetMetadataResponse, DatasetSnapshotResponse, OptimizationRunResponse } from '../types/api';

const makeDataset = (id: string, name: string): DatasetMetadataResponse => ({
  dataset_id: id,
  filename: name,
  created_at: '2026-01-01T00:00:00Z',
  content_sha256: 'a'.repeat(64),
  rows_examined: 100,
  valid_rows: 100,
  rejected_rows: 0,
  errors: [],
  warnings: [],
});

const DatasetAuthHarness: React.FC = () => {
  const { user, isAuthenticated, login, logout } = useAuth();
  const { savedDatasets, currentDataset, datasetError, refreshSavedDatasets } = useDataset();
  return (
    <div>
      <div data-testid="auth-user">{user ? user.email : 'logged-out'}</div>
      <div data-testid="auth-flag">{String(isAuthenticated)}</div>
      <div data-testid="ds-count">{savedDatasets.length}</div>
      <div data-testid="ds-current">{currentDataset?.filename || 'none'}</div>
      <div data-testid="ds-error">{datasetError || ''}</div>
      <button onClick={() => void login({ email: 'u1@qpe.io', password: 'Password123!' })}>
        Login U1
      </button>
      <button onClick={() => void login({ email: 'u2@qpe.io', password: 'Password123!' })}>
        Login U2
      </button>
      <button onClick={() => void logout()}>Logout</button>
      <button onClick={() => void refreshSavedDatasets()}>Retry Datasets</button>
    </div>
  );
};

describe('Phase 8.2.1 Frontend Research Workflow Foundation', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('DatasetContext does not fetch when unauthenticated, loads on login, switches users, clears on logout, and retries errors', async () => {
    vi.spyOn(apiClient, 'getHealth').mockResolvedValue({ status: 'ok', stage: 'test', database: 'connected' });
    vi.spyOn(apiClient, 'getMe').mockRejectedValue(new ApiError(401, 'Not authenticated'));
    vi.spyOn(apiClient, 'listDatasetAssets').mockResolvedValue({ dataset_id: 'ds-1', asset_count: 0, assets: [] });

    const listDatasetsSpy = vi
      .spyOn(apiClient, 'listDatasets')
      .mockResolvedValueOnce([makeDataset('ds-1', 'user1.csv')])
      .mockRejectedValueOnce(new Error('Server temporarily unavailable'))
      .mockResolvedValueOnce([makeDataset('ds-1', 'user1.csv')])
      .mockResolvedValueOnce([makeDataset('ds-2', 'user2.csv')]);

    vi.spyOn(apiClient, 'login')
      .mockResolvedValueOnce({
        access_token: 't1',
        token_type: 'bearer',
        user: { id: 'u1', email: 'u1@qpe.io', full_name: 'User One', role: 'researcher', is_active: true, created_at: '' },
      })
      .mockResolvedValueOnce({
        access_token: 't2',
        token_type: 'bearer',
        user: { id: 'u2', email: 'u2@qpe.io', full_name: 'User Two', role: 'researcher', is_active: true, created_at: '' },
      });
    vi.spyOn(apiClient, 'logout').mockResolvedValue({ status: 'ok', message: 'ok' } as any);

    render(
      <AuthProvider>
        <DatasetProvider>
          <DatasetAuthHarness />
        </DatasetProvider>
      </AuthProvider>
    );

    await waitFor(() => expect(screen.getByTestId('auth-flag').textContent).toBe('false'));
    expect(listDatasetsSpy).not.toHaveBeenCalled();

    // Login as User 1 -> loads User 1 dataset
    await act(async () => {
      fireEvent.click(screen.getByText('Login U1'));
    });
    await waitFor(() => expect(screen.getByTestId('ds-current').textContent).toBe('user1.csv'));
    expect(listDatasetsSpy).toHaveBeenCalledTimes(1);

    // Retry failure -> shows datasetError, then retry succeeds
    await act(async () => {
      fireEvent.click(screen.getByText('Retry Datasets'));
    });
    await waitFor(() =>
      expect(screen.getByTestId('ds-error').textContent).toContain('Server temporarily unavailable')
    );

    await act(async () => {
      fireEvent.click(screen.getByText('Retry Datasets'));
    });
    await waitFor(() => expect(screen.getByTestId('ds-error').textContent).toBe(''));

    // Switch to User 2 -> clears U1 and loads U2 dataset
    await act(async () => {
      fireEvent.click(screen.getByText('Login U2'));
    });
    await waitFor(() => expect(screen.getByTestId('ds-current').textContent).toBe('user2.csv'));

    // Logout -> clears all dataset state
    await act(async () => {
      fireEvent.click(screen.getByText('Logout'));
    });
    await waitFor(() => expect(screen.getByTestId('auth-flag').textContent).toBe('false'));
    expect(screen.getByTestId('ds-count').textContent).toBe('0');
    expect(screen.getByTestId('ds-current').textContent).toBe('none');
  });

  it('OptimizationPage passes portfolio_id to createOptimizationRun, reloads saved runs, and handles delete errors', async () => {
    vi.spyOn(apiClient, 'getHealth').mockResolvedValue({ status: 'ok', stage: 'test', database: 'connected' });
    vi.spyOn(apiClient, 'listDatasets').mockResolvedValue([makeDataset('ds-opt', 'opt.csv')]);
    vi.spyOn(apiClient, 'listDatasetAssets').mockResolvedValue({
      dataset_id: 'ds-opt',
      asset_count: 2,
      assets: [
        { asset_id: 'AAPL:US', ticker: 'AAPL', market: 'US', currency: 'USD', start_date: '2025-01-01', end_date: '2025-06-01', observation_count: 100 },
        { asset_id: 'MSFT:US', ticker: 'MSFT', market: 'US', currency: 'USD', start_date: '2025-01-01', end_date: '2025-06-01', observation_count: 100 },
      ],
    });

    const savedRun1: OptimizationRunResponse = {
      id: 'run-saved-1',
      user_id: 'u1',
      portfolio_id: 'pf-123',
      dataset_id: 'ds-opt',
      dataset_hash: 'h'.repeat(64),
      optimization_method: 'mean_variance',
      optimization_objective: 'min_variance',
      risk_free_rate: 0.02,
      weights: { AAPL: 0.6, MSFT: 0.4 },
      expected_return: 0.14,
      expected_volatility: 0.16,
      sharpe_ratio: 0.75,
      solver_status: 'converged',
      solver_warnings: [],
      status: 'completed',
      error_message: null,
      engine_version: '1.0.0',
      reproducibility: {},
      optimization_result: {
        is_success: true,
        is_feasible: true,
        portfolio_name: 'Core Equity',
        dataset_id: 'ds-opt',
        currency: 'USD',
        objective: 'min_variance',
        assets: ['AAPL', 'MSFT'],
        weights: { AAPL: 0.6, MSFT: 0.4 },
        metrics: {
          expected_return: 0.14,
          volatility: 0.16,
          variance: 0.0256,
          sharpe_ratio: 0.75,
          total_weight: 1.0,
          gross_exposure: 1.0,
          net_exposure: 1.0,
          concentration_hhi: 0.52,
          effective_assets: 1.92,
          risk_contributions: [
            { asset: 'AAPL', weight: 0.6, marginal_risk_contribution: 0.17, component_risk_contribution: 0.10, risk_contribution_pct: 0.625 },
            { asset: 'MSFT', weight: 0.4, marginal_risk_contribution: 0.15, component_risk_contribution: 0.06, risk_contribution_pct: 0.375 },
          ],
        },
        constraint_violations: [],
        solver_diagnostics: {
          solver_name: 'SLSQP',
          status: 'converged',
          converged: true,
          message: 'Optimization terminated successfully',
          iterations: 8,
          objective_value: 0.0256,
        },
        annualization: { annualized: true, periods_per_year: 252, risk_free_rate: 0.02 },
        date_coverage: { start_date: '2025-01-01', end_date: '2025-06-01', common_bar_count: 100 },
        warnings: [],
        errors: [],
      } as any,
      executed_at: '2026-01-02T00:00:00Z',
      created_at: '2026-01-02T00:00:00Z',
    };

    const snapOpt: DatasetSnapshotResponse = {
      id: 'snap-opt-1',
      dataset_id: 'ds-opt',
      tag: 'opt-frozen-v1',
      snapshot_type: 'manual',
      manifest_sha256: 'abcd'.repeat(16),
      manifest: {},
      point_in_time_status: 'verified_pass',
      is_frozen: true,
      total_bars_count: 100,
      total_actions_count: 0,
      created_at: '2026-01-01T00:00:00Z',
    };
    vi.spyOn(apiClient, 'listDatasetSnapshots').mockResolvedValue([snapOpt]);
    vi.spyOn(apiClient, 'listOptimizationRuns').mockResolvedValue([savedRun1]);
    const createRunSpy = vi.spyOn(apiClient, 'createOptimizationRun').mockResolvedValue(savedRun1);
    vi.spyOn(apiClient, 'deleteOptimizationRun').mockRejectedValue(new Error('Delete denied by server'));

    const portfolioProp = {
      portfolio_id: 'pf-123',
      name: 'Core Equity',
      dataset_id: 'ds-opt',
      assets: ['AAPL', 'MSFT'],
      constraints: {
        default_min_weight: 0,
        default_max_weight: 1,
        target_total_weight: 1,
        allow_short: false,
      },
    };

    render(
      <DatasetProvider>
        <OptimizationPage initialPortfolio={portfolioProp} />
      </DatasetProvider>
    );

    await waitFor(() => expect(screen.getByText(/Persisted Optimization Run History \(1\)/)).toBeTruthy());

    // Load persisted run directly into results view without executing solver
    fireEvent.click(screen.getByRole('button', { name: 'Load' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Loaded' })).toBeTruthy());
    expect(screen.getAllByText('14.00%').length).toBeGreaterThanOrEqual(2);
    expect(createRunSpy).not.toHaveBeenCalled();

    // Select snapshot and execute optimization -> passes portfolio_id = 'pf-123' and snapshot_id = 'snap-opt-1'
    const snapSelect = await screen.findByLabelText(/Immutable Dataset Snapshot/i);
    fireEvent.change(snapSelect, { target: { value: 'snap-opt-1' } });
    fireEvent.click(screen.getByRole('button', { name: /Solve Optimal Allocation/i }));
    await waitFor(() => expect(createRunSpy).toHaveBeenCalledTimes(1));
    expect(createRunSpy.mock.calls[0][1]).toBe('pf-123');
    expect(createRunSpy.mock.calls[0][2]).toBe('snap-opt-1');

    // Failed delete shows inline runsError instead of unhandled rejection
    fireEvent.click(screen.getByTitle('Delete optimization run'));
    await waitFor(() => expect(screen.getByText('Delete denied by server')).toBeTruthy());
  });

  it('ReportsPage surfaces archive and download errors cleanly without swallowing them', async () => {
    vi.spyOn(apiClient, 'listBacktests').mockResolvedValue([
      {
        id: 'bt-1',
        name: 'Momentum Test',
        strategy_type: 'equal_weight',
        rebalance_frequency: 'monthly',
        status: 'completed',
        created_at: '2026-01-01T00:00:00Z',
        total_return: 0.12,
        sharpe_ratio: 1.1,
      } as any,
    ]);
    vi.spyOn(apiClient, 'listReportRecords').mockResolvedValue([
      {
        id: 'rec-1',
        user_id: 'u1',
        backtest_id: 'bt-1',
        report_type: 'unified',
        report_title: 'Archived Report',
        status: 'completed',
        report_version: '1.0.0',
        artifact_sha256: 'b'.repeat(64),
        artifact_size_bytes: 2048,
        metadata: {},
        generated_at: '2026-01-01T00:00:00Z',
        created_at: '2026-01-01T00:00:00Z',
      },
    ]);
    vi.spyOn(apiClient, 'createReportRecord').mockRejectedValue(new Error('Storage offline'));
    vi.spyOn(apiClient, 'downloadReportRecord').mockRejectedValue(new Error('Artifact checksum mismatch'));
    vi.spyOn(apiClient, 'getUnifiedInstitutionalReport').mockResolvedValue({} as any);

    render(<ReportsPage />);
    await waitFor(() => expect(screen.getByText('Archived Report')).toBeTruthy());

    // Download failure shows inline recordsError
    fireEvent.click(screen.getByRole('button', { name: /Download/i }));
    await waitFor(() => expect(screen.getByText(/Artifact checksum mismatch/i)).toBeTruthy());

    // Archive failure during Generate Report surfaces recordsError
    fireEvent.click(screen.getByRole('button', { name: /Generate Report/i }));
    const generateButtons = screen.getAllByRole('button', { name: /Generate Report/i });
    fireEvent.click(generateButtons[generateButtons.length - 1]);
    await waitFor(() => expect(screen.getByRole('button', { name: /Back to Reports Library/i })).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /Back to Reports Library/i }));
    await waitFor(() =>
      expect(screen.getByText(/archiving the persistent report record failed/i)).toBeTruthy()
    );
  });

  it('PerformancePage uses accessible ConfirmDialog instead of native confirm/alert on delete', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm');
    const alertSpy = vi.spyOn(window, 'alert');
    vi.spyOn(apiClient, 'getHealth').mockResolvedValue({ status: 'ok', stage: 'test', database: 'connected' });
    vi.spyOn(apiClient, 'listDatasets').mockResolvedValue([makeDataset('ds-perf', 'perf.csv')]);
    vi.spyOn(apiClient, 'listDatasetAssets').mockResolvedValue({ dataset_id: 'ds-perf', asset_count: 0, assets: [] });
    vi.spyOn(apiClient, 'listBacktests').mockResolvedValue([]);
    vi.spyOn(apiClient, 'listPerformanceReports').mockResolvedValue([
      {
        id: 'perf-rep-1',
        name: 'Saved Perf',
        benchmark_asset: 'AAPL',
        total_return: 0.1,
        sharpe_ratio: 1.0,
        created_at: '2026-01-01T00:00:00Z',
      } as any,
    ]);
    const deleteSpy = vi.spyOn(apiClient, 'deletePerformanceReport').mockRejectedValue(new Error('Delete blocked'));

    render(
      <DatasetProvider>
        <PerformancePage />
      </DatasetProvider>
    );

    await waitFor(() => expect(screen.getByText(/Saved Reports \(1\)/)).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /Saved Reports \(1\)/ }));
    await waitFor(() => expect(screen.getByText('Saved Perf')).toBeTruthy());
    fireEvent.click(screen.getByTitle('Delete report'));

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toBeTruthy();
    expect(confirmSpy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Delete Report' }));
    await waitFor(() => expect(deleteSpy).toHaveBeenCalledWith('perf-rep-1'));
    await waitFor(() => expect(screen.getByText('Delete blocked')).toBeTruthy());
    expect(alertSpy).not.toHaveBeenCalled();
  });

  it('SnapshotSelector handles loading, empty, error/retry, selection, and snapshot creation states', async () => {
    const snap: DatasetSnapshotResponse = {
      id: 'snap-1',
      dataset_id: 'ds-1',
      tag: 'v1-frozen',
      snapshot_type: 'manual',
      manifest_sha256: 'deadbeef'.repeat(8),
      manifest: {},
      as_of_date: '2025-06-01',
      point_in_time_status: 'verified_pass',
      is_frozen: true,
      total_bars_count: 500,
      total_actions_count: 3,
      created_at: '2026-01-02T00:00:00Z',
    };

    const listSpy = vi
      .spyOn(apiClient, 'listDatasetSnapshots')
      .mockRejectedValueOnce(new Error('Snapshot service timeout'))
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([snap]);
    vi.spyOn(apiClient, 'createDatasetSnapshot').mockResolvedValue(snap);
    const onSelect = vi.fn();

    const { rerender } = render(
      <SnapshotSelector
        datasetId="ds-1"
        selectedSnapshotId={null}
        onSelectSnapshot={onSelect}
        required
      />
    );

    // 1. Error state + retry to empty state
    await waitFor(() => expect(screen.getByText('Snapshot service timeout')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    await waitFor(() =>
      expect(screen.getByText(/No immutable snapshots exist for this dataset yet/i)).toBeTruthy()
    );

    // 2. Create snapshot selects it
    fireEvent.click(screen.getByRole('button', { name: 'New Snapshot' }));
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith('snap-1', snap));

    // 3. Re-render with selectedSnapshotId displays hash & metadata
    rerender(
      <SnapshotSelector
        datasetId="ds-1"
        selectedSnapshotId="snap-1"
        onSelectSnapshot={onSelect}
      />
    );
    await waitFor(() => expect(screen.getByText(/deadbeefdeadbeef/)).toBeTruthy());
    expect(screen.getByText(/500 bars \/ 3 CAs/)).toBeTruthy();
    expect(listSpy).toHaveBeenCalled();
  });

  it('SnapshotSelector avoids refetches on selection/callback changes and ignores stale responses on rapid dataset switch', async () => {
    const snapSlow: DatasetSnapshotResponse = {
      id: 'snap-slow',
      dataset_id: 'ds-slow',
      tag: 'slow-stale',
      snapshot_type: 'manual',
      manifest_sha256: '1111'.repeat(16),
      manifest: {},
      point_in_time_status: 'verified_pass',
      is_frozen: true,
      total_bars_count: 10,
      total_actions_count: 0,
      created_at: '2026-01-01T00:00:00Z',
    };
    const snapFast: DatasetSnapshotResponse = {
      id: 'snap-fast',
      dataset_id: 'ds-fast',
      tag: 'fast-fresh',
      snapshot_type: 'manual',
      manifest_sha256: '2222'.repeat(16),
      manifest: {},
      point_in_time_status: 'verified_pass',
      is_frozen: true,
      total_bars_count: 99,
      total_actions_count: 1,
      created_at: '2026-01-02T00:00:00Z',
    };

    let resolveSlow!: (v: DatasetSnapshotResponse[]) => void;
    const slowPromise = new Promise<DatasetSnapshotResponse[]>((res) => {
      resolveSlow = res;
    });

    const listSpy = vi
      .spyOn(apiClient, 'listDatasetSnapshots')
      .mockImplementation((dsId: string) => {
        if (dsId === 'ds-slow') return slowPromise;
        return Promise.resolve([snapFast]);
      });

    const { rerender } = render(
      <SnapshotSelector
        datasetId="ds-slow"
        selectedSnapshotId={null}
        onSelectSnapshot={() => {}}
      />
    );
    expect(listSpy).toHaveBeenCalledTimes(1);

    // Rapidly switch to ds-fast before ds-slow settles
    rerender(
      <SnapshotSelector
        datasetId="ds-fast"
        selectedSnapshotId={null}
        onSelectSnapshot={() => {}}
      />
    );
    await waitFor(() => expect(screen.getByRole('option', { name: /fast-fresh/ })).toBeTruthy());
    expect(listSpy).toHaveBeenCalledTimes(2);

    // Now resolve the stale ds-slow request -> must NOT overwrite ds-fast snapshots
    await act(async () => {
      resolveSlow([snapSlow]);
      await slowPromise;
    });
    expect(screen.queryByRole('option', { name: /slow-stale/ })).toBeNull();
    expect(screen.getByRole('option', { name: /fast-fresh/ })).toBeTruthy();

    // Selecting snapshot + passing new inline callback must NOT trigger extra list fetches
    rerender(
      <SnapshotSelector
        datasetId="ds-fast"
        selectedSnapshotId="snap-fast"
        onSelectSnapshot={() => {}}
      />
    );
    expect(listSpy).toHaveBeenCalledTimes(2);
  });

  it('SnapshotSelector invalidates pending list and create requests on unmount and works under React StrictMode', async () => {
    // 1. Pending listDatasetSnapshots resolves after unmount -> must not invoke onSelectSnapshot(null, null)
    let resolveList!: (v: DatasetSnapshotResponse[]) => void;
    const pendingList = new Promise<DatasetSnapshotResponse[]>((res) => {
      resolveList = res;
    });
    vi.spyOn(apiClient, 'listDatasetSnapshots').mockReturnValueOnce(pendingList);
    const onSelectOnListUnmount = vi.fn();

    const listView = render(
      <SnapshotSelector
        datasetId="ds-unmount-list"
        selectedSnapshotId="stale-snap-id"
        onSelectSnapshot={onSelectOnListUnmount}
      />
    );
    listView.unmount();

    await act(async () => {
      resolveList([]);
      await pendingList;
    });
    expect(onSelectOnListUnmount).not.toHaveBeenCalled();

    // 2. Pending createDatasetSnapshot resolves after unmount -> must not invoke onSelectSnapshot(createdId, created)
    const createdSnap: DatasetSnapshotResponse = {
      id: 'snap-created-after-unmount',
      dataset_id: 'ds-unmount-create',
      tag: 'post-unmount',
      snapshot_type: 'manual',
      manifest_sha256: '3333'.repeat(16),
      manifest: {},
      point_in_time_status: 'verified_pass',
      is_frozen: true,
      total_bars_count: 50,
      total_actions_count: 0,
      created_at: '2026-01-03T00:00:00Z',
    };
    let resolveCreate!: (v: DatasetSnapshotResponse) => void;
    const pendingCreate = new Promise<DatasetSnapshotResponse>((res) => {
      resolveCreate = res;
    });
    vi.spyOn(apiClient, 'listDatasetSnapshots').mockResolvedValueOnce([]);
    vi.spyOn(apiClient, 'createDatasetSnapshot').mockReturnValueOnce(pendingCreate);
    const onSelectOnCreateUnmount = vi.fn();

    const createView = render(
      <SnapshotSelector
        datasetId="ds-unmount-create"
        selectedSnapshotId={null}
        onSelectSnapshot={onSelectOnCreateUnmount}
      />
    );
    await waitFor(() =>
      expect(screen.getByText(/No immutable snapshots exist for this dataset yet/i)).toBeTruthy()
    );

    fireEvent.click(screen.getByRole('button', { name: 'New Snapshot' }));
    createView.unmount();

    await act(async () => {
      resolveCreate(createdSnap);
      await pendingCreate;
    });
    expect(onSelectOnCreateUnmount).not.toHaveBeenCalled();

    // 3. React.StrictMode double-invocation must still load snapshots normally
    vi.spyOn(apiClient, 'listDatasetSnapshots').mockResolvedValue([createdSnap]);
    const strictView = render(
      <React.StrictMode>
        <SnapshotSelector
          datasetId="ds-strict"
          selectedSnapshotId={null}
          onSelectSnapshot={vi.fn()}
        />
      </React.StrictMode>
    );
    await waitFor(() => expect(screen.getByRole('option', { name: /post-unmount/ })).toBeTruthy());
    strictView.unmount();
  });

  it('ConfirmDialog traps Tab/Shift+Tab, closes on Escape, and restores focus to trigger element', async () => {
    const onConfirm = vi.fn();

    const DialogHarness: React.FC = () => {
      const [open, setOpen] = React.useState(false);
      return (
        <div>
          <button type="button" onClick={() => setOpen(true)}>
            Open Confirm
          </button>
          <ConfirmDialog
            isOpen={open}
            title="Confirm Action"
            message="Proceed with action?"
            confirmLabel="Proceed"
            cancelLabel="Abort"
            onConfirm={onConfirm}
            onCancel={() => setOpen(false)}
          />
        </div>
      );
    };

    render(<DialogHarness />);
    const triggerBtn = screen.getByRole('button', { name: 'Open Confirm' });
    triggerBtn.focus();
    expect(document.activeElement).toBe(triggerBtn);

    fireEvent.click(triggerBtn);
    const abortBtn = await screen.findByRole('button', { name: 'Abort' });
    const closeBtn = screen.getByRole('button', { name: 'Close dialog' });
    const proceedBtn = screen.getByRole('button', { name: 'Proceed' });
    expect(document.activeElement).toBe(abortBtn);

    // Tab from last focusable (Proceed) wraps to first (Close dialog)
    proceedBtn.focus();
    fireEvent.keyDown(window, { key: 'Tab' });
    expect(document.activeElement).toBe(closeBtn);

    // Shift+Tab from first focusable (Close dialog) wraps to last (Proceed)
    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(proceedBtn);

    // Escape closes dialog and restores focus to triggerBtn
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(document.activeElement).toBe(triggerBtn);
    expect(onConfirm).not.toHaveBeenCalled();
  });
});
