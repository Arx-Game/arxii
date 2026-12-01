/**
 * CallOnFavor worn pieces (#4520): the picker lists the pieces the character wears that
 * carry a facet the selected being favors and what each means. A bought piece with no
 * history is listed as such.
 */
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import type { InvocationOptions } from '../types';

const OPTIONS: InvocationOptions = {
  beings: [
    {
      being_id: 5,
      being_name: 'the Highwind',
      favor: 44,
      can_invoke: true,
      refusal: '',
      uses_left: 3,
      uses_per_week: 3,
      check_card: {
        check_name: 'Invocation',
        difficulty_word: 'Hard',
        rank_gap: -1,
        can_kill: false,
        results: [
          {
            success_level: 1,
            name: 'Success',
            chance_percent: 60,
            can_kill: false,
            outcomes: [],
          },
        ],
        modifiers: [],
      },
      eased_by: ['riding coat'],
      worn: {
        pieces: [
          {
            source: 'worn',
            item_name: 'riding coat',
            facet_name: 'Kestrel',
            signals: [
              { kind: 'carried', kind_name: 'Carried', points: 3, detail: 'held 150 days' },
              { kind: 'made_by_tie', kind_name: 'Made by a tie', points: 2, detail: 'Corwen' },
            ],
            points: 5,
            ease_per_point: 2,
            ease: 10,
            earning_percent: 5,
            counted: true,
          },
          {
            source: 'worn',
            item_name: 'kestrel brooch',
            facet_name: 'Kestrel',
            signals: [],
            points: 0,
            ease_per_point: 2,
            ease: 0,
            earning_percent: 0,
            counted: false,
          },
        ],
        ease: 10,
        raw_ease: 10,
        ease_cap: 40,
        items_counted_max: 3,
        earning_percent: 5,
      },
    },
  ],
  bonuses: [{ outcome_name: 'Success', success_level: 1, bonus: 10 }],
};

vi.mock('../queries', () => ({
  useInvocationOptions: () => ({ data: OPTIONS, isLoading: false, error: null }),
}));

import { CallOnFavor } from '../components/CallOnFavor';

function open() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={qc}>
      <CallOnFavor value={null} onChange={() => {}} inline />
    </QueryClientProvider>
  );
  return userEvent.click(screen.getByTestId('call-on-favor'));
}

describe('CallOnFavor worn pieces', () => {
  it('shows each worn piece with what it means', async () => {
    await open();
    const pieces = screen.getAllByTestId('invocation-worn-piece');
    expect(pieces).toHaveLength(2);
    expect(within(pieces[0]).getByText('riding coat')).toBeInTheDocument();
    expect(within(pieces[0]).getByText('carried, held 150 days')).toBeInTheDocument();
    expect(within(pieces[0]).getByText('made by a tie, Corwen')).toBeInTheDocument();
    expect(within(pieces[0]).getByText('Kestrel, favored')).toBeInTheDocument();
  });

  it('marks a piece that counts and no other', async () => {
    await open();
    const [coat, brooch] = screen.getAllByTestId('invocation-worn-piece');
    expect(within(coat).getByRole('img', { name: 'Counts' })).toBeInTheDocument();
    expect(within(brooch).queryByRole('img', { name: 'Counts' })).not.toBeInTheDocument();
  });

  it('lists a bought piece with no history', async () => {
    await open();
    const brooch = screen.getAllByTestId('invocation-worn-piece')[1];
    expect(within(brooch).getByText('bought; no history beyond holding it')).toBeInTheDocument();
  });

  it('states the limit and the earning-rate rise', async () => {
    await open();
    const note = screen.getByTestId('invocation-worn-note');
    expect(note).toHaveTextContent('Up to 3 worn pieces count');
    expect(note).toHaveTextContent(
      'Earning rate with the Highwind while you wear these: 100% + 5%'
    );
  });
});
