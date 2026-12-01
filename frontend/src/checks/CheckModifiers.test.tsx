import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as evenniaApi from '@/evennia_replacements/api';
import { CheckModifiers } from './CheckModifiers';
import type { CheckOutcomeDetail } from './types';

vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: vi.fn(),
}));

const mockedApiFetch = evenniaApi.apiFetch as ReturnType<typeof vi.fn>;

function mockOutcome(modifiers: CheckOutcomeDetail['modifiers']) {
  const body: CheckOutcomeDetail = { id: 7, modifiers, roll_breakdown: null };
  mockedApiFetch.mockResolvedValueOnce({ ok: true, json: () => Promise.resolve(body) });
}

function renderModifiers() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <CheckModifiers outcomeId={7} />
    </QueryClientProvider>
  );
}

describe('CheckModifiers', () => {
  beforeEach(() => {
    mockedApiFetch.mockReset();
  });

  it('lists each modifier with its size word and direction', async () => {
    mockOutcome([
      { label: '<Training>', size: 'Large', direction: 'bonus' },
      { label: '<Fatigue>', size: 'Minor', direction: 'penalty' },
    ]);
    renderModifiers();

    expect(await screen.findByText('Large bonus')).toBeInTheDocument();
    expect(screen.getByText('Minor penalty')).toBeInTheDocument();
    expect(mockedApiFetch).toHaveBeenCalledWith('/api/checks/consequence-outcomes/7/');
  });

  it('shows a note row as its label alone', async () => {
    mockOutcome([{ label: '<Watched>', size: '', direction: 'note' }]);
    renderModifiers();

    const row = (await screen.findByText('<Watched>')).closest('[data-testid="check-modifier"]');
    expect(row).toHaveTextContent(/^<Watched>$/);
  });

  it('draws no number in the list', async () => {
    mockOutcome([
      { label: '<Training>', size: 'Large', direction: 'bonus' },
      { label: '<Fatigue>', size: 'Minor', direction: 'penalty' },
    ]);
    renderModifiers();

    const list = await screen.findByTestId('check-modifiers');
    expect(list.textContent).not.toMatch(/\d/);
  });
});
