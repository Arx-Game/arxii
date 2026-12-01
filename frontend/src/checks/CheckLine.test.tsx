import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { CheckLine } from './CheckLine';
import type { CheckLineData } from './types';

vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: vi.fn(),
}));

function makeLine(overrides: Partial<CheckLineData> = {}): CheckLineData {
  return {
    outcome_id: 7,
    roller_sheet_id: 3,
    check_name: '<Check>',
    difficulty_word: '<Word>',
    rank_gap: -2,
    success_level: 1,
    success_level_name: '<Good>',
    outcome_label: '<Fine>',
    can_kill: false,
    is_critical: false,
    ...overrides,
  };
}

function renderLine(line: CheckLineData, isMine = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <CheckLine line={line} who="<Mara>" isMine={isMine} />
    </QueryClientProvider>
  );
}

describe('CheckLine', () => {
  it('shows the difficulty word with its signed gap', () => {
    renderLine(makeLine());

    const pill = screen.getByTestId('difficulty-word');
    expect(pill).toHaveTextContent('<Word>');
    expect(pill).toHaveTextContent('(−2)');
  });

  it('marks a critical line with the stand-out styling', () => {
    renderLine(makeLine({ is_critical: true, success_level: 2 }));

    const line = screen.getByTestId('check-line');
    expect(line).toHaveAttribute('data-standout', 'gold');
    expect(line.className).toContain('border-yellow-400');
  });

  it('offers no open control to anyone but the roller', () => {
    renderLine(makeLine(), false);

    expect(screen.queryByRole('button', { name: 'Modifiers' })).toBeNull();
  });

  it('shows no outcome chip when the label is empty', () => {
    renderLine(makeLine({ outcome_label: '' }));

    expect(screen.queryByTestId('check-line-outcome')).toBeNull();
  });
});
