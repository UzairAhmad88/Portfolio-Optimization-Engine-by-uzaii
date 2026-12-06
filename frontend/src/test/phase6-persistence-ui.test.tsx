import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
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

  it('executes optimization once via createOptimizationRun without duplicate optimizePortfolio call', async () => {
    vi.spyOn(apiClient, 'listOptimizationRuns').mockResolvedValue([]);
    const optSpy = vi.spyOn(apiClient, 'optimizePortfolio');
    const createSpy = vi.spyOn(apiClient, 'createOptimizationRun').mockResolvedValue({
      id: 'opt-single',
      user_id: 'u-1',
      optimization_method: 'sample',
      optimization_objective: 'min_variance',
      risk_free_rate: 0.02,
      weights: { 'AAPL:US': 0.6, 'MSFT:US': 0.4 },
      expected_return: 0.14,
      expected_volatility: 0.11,
      sharpe_ratio: 1.09,
      solver_status: 'optimal',
      solver_warnings: [],
      status: 'completed',
      engine_version: '1.0.0',
      reproducibility: {},
      optimization_result: {
        is_success: true,
        portfolio_name: 'Standard Mean-Variance Universe',
        dataset_id: 'ds-1',
        currency: 'USD',
        objective: 'min_variance',
        assets: ['AAPL:US', 'MSFT:US'],
        weights: { 'AAPL:US': 0.6, 'MSFT:US': 0.4 },
        metrics: {
          expected_return: 0.14,
          variance: 0.0121,
          volatility: 0.11,
          sharpe_ratio: 1.09,
          total_weight: 1.0,
          gross_exposure: 1.0,
          is_fully_invested: true,
          is_long_only: true,
          has_short_positions: false,
        },
        is_feasible: true,
        constraint_violations: [],
        solver_diagnostics: {
          solver_name: 'SciPy SLSQP',
          status: 'optimal',
          message: 'Converged',
          converged: true,
        },
        annualization: { annualized: true, periods_per_year: 252, risk_free_rate: 0.02 },
        date_coverage: { common_observations: 5 },
        warnings: [],
        errors: [],
      },
      executed_at: '2026-12-06T00:00:00Z',
      created_at: '2026-12-06T00:00:00Z',
    });

    render(<OptimizationPage />);
    const submitBtn = screen.getByRole('button', { name: /Solve Optimal Allocation/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledTimes(1);
    });
    expect(optSpy).not.toHaveBeenCalled();
  });
});
