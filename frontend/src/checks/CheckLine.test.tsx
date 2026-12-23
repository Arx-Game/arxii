import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { CheckLine } from './CheckLine';
import type { CheckLineData } from './types';
import { makeCheckLine } from '@/test/utils/checkFixtures';

vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: vi.fn(),
}));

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
    renderLine(makeCheckLine());

    const pill = screen.getByTestId('difficulty-word');
    expect(pill).toHaveTextContent('<Word>');
    expect(pill).toHaveTextContent('(−2)');
  });

  it('marks a critical line with the stand-out styling', () => {
    renderLine(makeCheckLine({ is_critical: true, success_level: 2 }));

    const line = screen.getByTestId('check-line');
    expect(line).toHaveAttribute('data-standout', 'gold');
  });

  it('offers no open control to anyone but the roller', () => {
    renderLine(makeCheckLine(), false);

    expect(screen.queryByRole('button', { name: 'Modifiers' })).toBeNull();
  });

  it('shows no outcome chip when the label is empty', () => {
    renderLine(makeCheckLine({ outcome_label: '' }));

    expect(screen.queryByTestId('check-line-outcome')).toBeNull();
  });
});
