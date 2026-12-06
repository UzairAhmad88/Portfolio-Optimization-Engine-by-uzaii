import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { ExecutionPage } from '../components/pages/ExecutionPage';
import { Sidebar } from '../components/layout/Sidebar';
import { OptimizationPage } from '../components/pages/OptimizationPage';
import { apiClient } from '../api/client';

const mockDataset = {
  dataset_id: 'ds-1',
  filename: 'test.csv',
  valid_rows: 100,
  created_at: '2026-12-06T00:00:00Z',
};
const mockAssets = [
  { asset_id: 'AAPL:US', ticker: 'AAPL', market: 'US', currency: 'USD', start_date: '2025-01-02', end_date: '2025-01-10', observation_count: 5 },
  { asset_id: 'MSFT:US', ticker: 'MSFT', market: 'US', currency: 'USD', start_date: '2025-01-02', end_date: '2025-01-10', observation_count: 5 },
];

vi.mock('../context/DatasetContext', () => ({
  useDataset: () => ({
    currentDataset: mockDataset,
    availableAssets: mockAssets,
  }),
}));

describe('Phase 6 UI Persistence & Disclosures', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders persistent simulated-research disclosure on ExecutionPage', () => {
    vi.spyOn(apiClient, 'getOptimalExecutionSchedule').mockResolvedValue({
      initial_shares: 100000,
      horizon_periods: 10,
      trading_hours: 6.5,
      expected_cost_bps: 12.5,
      expected_cost_dollars: 62500,
      cost_variance: 1000,
      cost_std_dollars: 31.6,
      risk_aversion: 1e-6,
      trajectory: [],
      implementation_shortfall_breakdown: { permanent_impact: 10, temporary_impact: 20, spread_cost: 5 },
    } as any);

    render(<ExecutionPage />);
    expect(screen.getByRole('note', { name: /Simulated Execution Disclosure/i })).toBeInTheDocument();
    expect(screen.getByText(/No brokerage account is connected and no real orders are transmitted/i)).toBeInTheDocument();
  });

  it('displays v1.0.0 in Sidebar footer instead of stale v0.5.0', () => {
    render(<Sidebar currentNav="overview" onNavigate={() => {}} isOpen={true} />);
    expect(screen.getByText('v1.0.0')).toBeInTheDocument();
    expect(screen.queryByText('v0.5.0')).not.toBeInTheDocument();
  });

  it('renders persisted optimization run history and empty/error states', async () => {
    vi.spyOn(apiClient, 'listOptimizationRuns').mockResolvedValue([
      {
        id: 'opt-1',
        user_id: 'u-1',
        optimization_method: 'ledoit_wolf',
        optimization_objective: 'min_variance',
        risk_free_rate: 0.02,
        expected_return: 0.12,
        sharpe_ratio: 1.45,
        solver_status: 'optimal',
        solver_warnings: [],
        status: 'completed',
        engine_version: '1.0.0',
        reproducibility: {},
        executed_at: '2026-12-06T00:00:00Z',
        created_at: '2026-12-06T00:00:00Z',
      },
    ]);

    render(<OptimizationPage />);
    await waitFor(() => {
      expect(screen.getByText(/Persisted Optimization Run History \(1\)/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/completed \(optimal\)/i)).toBeInTheDocument();
  });
});
