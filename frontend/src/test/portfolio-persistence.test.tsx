import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { PortfolioSetupPage } from '../components/pages/PortfolioSetupPage';
import { OverviewPage } from '../components/pages/OverviewPage';
import { apiClient } from '../api/client';
import type { PortfolioRecordResponse } from '../types/api';

vi.mock('../context/DatasetContext', () => ({
  useDataset: () => ({
    currentDataset: { dataset_id: 'ds-1', filename: 'market.csv', valid_rows: 252 },
    availableAssets: [
      { asset_id: 'AAPL:US', ticker: 'AAPL', market: 'US', currency: 'USD', start_date: '2025-01-01', end_date: '2025-12-31', observation_count: 252 },
      { asset_id: 'MSFT:US', ticker: 'MSFT', market: 'US', currency: 'USD', start_date: '2025-01-01', end_date: '2025-12-31', observation_count: 252 },
    ],
    apiHealth: { status: 'ok', stage: 'copula_tail_risk' },
  }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    listPortfolios: vi.fn(),
    createPortfolio: vi.fn(),
    updatePortfolio: vi.fn(),
    deletePortfolio: vi.fn(),
    validatePortfolio: vi.fn(),
  },
}));

describe('Phase 2 Persistent Portfolio Management & Overview Integration', () => {
  const samplePortfolio: PortfolioRecordResponse = {
    id: 'pf-101',
    user_id: 'user-1',
    dataset_id: 'ds-1',
    name: 'Core Tech 60/40',
    description: 'Flagship portfolio',
    constraints: { default_min_weight: 0, default_max_weight: 1, target_total_weight: 1, allow_short: false },
    allocations: [
      { id: 'al-1', symbol: 'AAPL', weight: 0.6, weight_decimal: '0.60000000', created_at: '2026-12-06T00:00:00Z', updated_at: '2026-12-06T00:00:00Z' },
      { id: 'al-2', symbol: 'MSFT', weight: 0.4, weight_decimal: '0.40000000', created_at: '2026-12-06T00:00:00Z', updated_at: '2026-12-06T00:00:00Z' },
    ],
    asset_count: 2,
    total_weight: 1.0,
    created_at: '2026-12-06T00:00:00Z',
    updated_at: '2026-12-06T00:00:00Z',
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders loading state then saved portfolios list', async () => {
    vi.mocked(apiClient.listPortfolios).mockResolvedValue([samplePortfolio]);
    render(<PortfolioSetupPage />);

    expect(screen.getByText(/Loading saved portfolios/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText('Core Tech 60/40')).toBeInTheDocument();
    });
    expect(screen.getByText('100.00%')).toBeInTheDocument();
  });

  it('renders empty state and API failure state cleanly', async () => {
    vi.mocked(apiClient.listPortfolios).mockResolvedValueOnce([]);
    const { unmount } = render(<PortfolioSetupPage />);
    await waitFor(() => {
      expect(screen.getByText(/No saved portfolios yet/i)).toBeInTheDocument();
    });
    unmount();

    vi.mocked(apiClient.listPortfolios).mockRejectedValueOnce(new Error('Database unreachable'));
    render(<PortfolioSetupPage />);
    await waitFor(() => {
      expect(screen.getByText('Database unreachable')).toBeInTheDocument();
    });
  });

  it('validates allocation sum client-side and creates a persistent portfolio', async () => {
    vi.mocked(apiClient.listPortfolios).mockResolvedValue([]);
    vi.mocked(apiClient.createPortfolio).mockResolvedValue(samplePortfolio);

    render(<PortfolioSetupPage />);
    await waitFor(() => {
      expect(screen.getByText(/No saved portfolios yet/i)).toBeInTheDocument();
    });

    // Modify first weight to break 100% sum
    const weightInput1 = screen.getByLabelText('Asset weight 1');
    fireEvent.change(weightInput1, { target: { value: '0.10' } });
    fireEvent.click(screen.getByRole('button', { name: /Save Portfolio/i }));

    expect(screen.getByText(/must equal target 100.00%/i)).toBeInTheDocument();
    expect(apiClient.createPortfolio).not.toHaveBeenCalled();

    // Fix weight back to 0.50 and save
    fireEvent.change(weightInput1, { target: { value: '0.50' } });
    fireEvent.click(screen.getByRole('button', { name: /Save Portfolio/i }));

    await waitFor(() => {
      expect(apiClient.createPortfolio).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByText(/Saved new portfolio/i)).toBeInTheDocument();
  });

  it('supports editing, mutation failure preservation, and delete confirmation', async () => {
    vi.mocked(apiClient.listPortfolios).mockResolvedValue([samplePortfolio]);
    vi.mocked(apiClient.updatePortfolio).mockRejectedValueOnce(new Error('Validation conflict'));
    vi.mocked(apiClient.deletePortfolio).mockResolvedValue({ status: 'deleted', id: 'pf-101' });

    render(<PortfolioSetupPage />);
    await waitFor(() => {
      expect(screen.getByText('Core Tech 60/40')).toBeInTheDocument();
    });

    // Click Edit / Activate
    fireEvent.click(screen.getByRole('button', { name: /Edit \/ Activate/i }));
    const nameInput = screen.getByLabelText(/Portfolio Name/i) as HTMLInputElement;
    expect(nameInput.value).toBe('Core Tech 60/40');

    // Edit name and trigger failed update -> preserves input
    fireEvent.change(nameInput, { target: { value: 'Updated Mandate' } });
    fireEvent.click(screen.getByRole('button', { name: /Update Portfolio/i }));

    await waitFor(() => {
      expect(screen.getByText('Validation conflict')).toBeInTheDocument();
    });
    expect((screen.getByLabelText(/Portfolio Name/i) as HTMLInputElement).value).toBe('Updated Mandate');

    // Delete with confirmation
    fireEvent.click(screen.getByLabelText('Delete Core Tech 60/40'));
    fireEvent.click(screen.getByRole('button', { name: /Confirm Delete/i }));

    await waitFor(() => {
      expect(apiClient.deletePortfolio).toHaveBeenCalledWith('pf-101');
    });
  });

  it('updates OverviewPage with real saved portfolios and empty state', async () => {
    vi.mocked(apiClient.listPortfolios).mockResolvedValueOnce([samplePortfolio]);
    const onNav = vi.fn();
    const { unmount } = render(<OverviewPage onNavigate={onNav} />);

    await waitFor(() => {
      expect(screen.getByText('Core Tech 60/40')).toBeInTheDocument();
    });
    expect(screen.getByText(/2 persisted asset allocations/i)).toBeInTheDocument();
    unmount();

    vi.mocked(apiClient.listPortfolios).mockResolvedValueOnce([]);
    render(<OverviewPage onNavigate={onNav} />);
    await waitFor(() => {
      expect(screen.getByText(/No saved portfolios found for your account/i)).toBeInTheDocument();
    });
  });
});
