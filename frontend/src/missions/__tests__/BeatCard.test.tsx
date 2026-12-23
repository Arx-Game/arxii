/** BeatCard renders the "because" reasons a character-gated option carries. */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { vi } from 'vitest';

import type { BeatView } from '../types';

function beatWith(reasons: string[], feeds: BeatView['options'][number]['feeds'] = []): BeatView {
  return {
    instance_id: 7,
    template_name: 'PLACEHOLDER mission',
    node_key: 'entry',
    flavor_text: 'PLACEHOLDER the gate.',
    options: [
      {
        option_id: 31,
        approach_id: null,
        label: 'PLACEHOLDER speak the old words',
        kind: 'branch',
        check_type_name: null,
        base_risk: 0,
        reasons,
        rolls_check: false,
        feeds,
        check_card: null,
      },
    ],
    is_paused: false,
    track: null,
  };
}

const useBeatMock = vi.fn();
const resolveMutate = vi.fn();

// A mission is played by the character this tab browses as.
vi.mock('@/roster/useBrowsingIdentity', () => ({
  useBrowsingIdentity: () => ({ entryId: 3, name: 'Mara', entry: { id: 3, character_id: 42 } }),
}));

// The Context is tested on its own; here a press stands for a player filling it in.
vi.mock('@/quirks/components/CheckContext', () => ({
  CheckContext: ({
    characterId,
    onChange,
  }: {
    characterId: number | null;
    onChange: (value: { goalId: number; quirkId: number; spendReverie: boolean }) => void;
  }) => (
    <button
      type="button"
      data-testid="check-context"
      data-character-id={characterId ?? ''}
      onClick={() => onChange({ goalId: 11, quirkId: 22, spendReverie: true })}
    >
      Context
    </button>
  ),
}));

vi.mock('../queries', async () => {
  const actual = await vi.importActual<typeof import('../queries')>('../queries');
  return {
    ...actual,
    useBeat: (...args: unknown[]) => useBeatMock(...args),
    useResolveBeat: () => ({ mutate: resolveMutate, isPending: false, error: null }),
  };
});

import { BeatCard } from '../components/BeatCard';

function withProviders(children: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

describe('BeatCard because reasons', () => {
  it('shows each reason under the option label', () => {
    useBeatMock.mockReturnValue({
      data: beatWith(['you are PLACEHOLDER Folk', 'you have PLACEHOLDER Mark']),
      isLoading: false,
    });
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));

    const reasons = screen.getAllByTestId('option-reason');
    expect(reasons.map((r) => r.textContent)).toEqual([
      'because you are PLACEHOLDER Folk',
      'because you have PLACEHOLDER Mark',
    ]);
  });

  it('shows no reason line for an ungated option', () => {
    useBeatMock.mockReturnValue({ data: beatWith([]), isLoading: false });
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));

    expect(screen.queryByTestId('option-reason')).not.toBeInTheDocument();
  });

  it('says what an option pays at once, by resonance name and reason', () => {
    useBeatMock.mockReturnValue({
      data: beatWith(
        [],
        [
          {
            resonance_name: 'Mercy',
            strength_name: 'Strong',
            reason: 'this option is about sparing them.',
          },
        ]
      ),
      isLoading: false,
    });
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));

    expect(screen.getByTestId('option-feeds').textContent).toBe(
      'Pays you Mercy at once: this option is about sparing them.'
    );
  });

  it('lists every resonance an option pays, and ends the line without a reason', () => {
    useBeatMock.mockReturnValue({
      data: beatWith(
        [],
        [
          { resonance_name: 'Mercy', strength_name: 'Strong', reason: '' },
          { resonance_name: 'Valor', strength_name: 'Strong', reason: 'you stood alone.' },
        ]
      ),
      isLoading: false,
    });
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));

    expect(screen.getAllByTestId('option-feeds').map((line) => line.textContent)).toEqual([
      'Pays you Mercy at once.',
      'Pays you Valor at once: you stood alone.',
    ]);
  });
});

describe('BeatCard Context (#5381)', () => {
  function beatWithRoll(rollsCheck: boolean): BeatView {
    const beat = beatWith([]);
    return { ...beat, options: [{ ...beat.options[0], rolls_check: rollsCheck }] };
  }

  beforeEach(() => {
    resolveMutate.mockClear();
  });

  it('sends what the roll is about and the reverie with a rolled option', () => {
    useBeatMock.mockReturnValue({ data: beatWithRoll(true), isLoading: false });
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));

    const context = screen.getByTestId('check-context');
    expect(context).toHaveAttribute('data-character-id', '42');
    fireEvent.click(context);
    fireEvent.click(screen.getByRole('button', { name: /speak the old words/ }));

    expect(resolveMutate).toHaveBeenCalledTimes(1);
    expect(resolveMutate.mock.calls[0][0]).toEqual({
      instanceId: 7,
      option_id: 31,
      approach_id: null,
      tag_goal_id: 11,
      tag_quirk_id: 22,
      spend_reverie: true,
    });
  });

  it('shows no Context on a beat where nothing rolls', () => {
    useBeatMock.mockReturnValue({ data: beatWithRoll(false), isLoading: false });
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));

    expect(screen.queryByTestId('check-context')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /speak the old words/ }));
    expect(resolveMutate.mock.calls[0][0]).toEqual({
      instanceId: 7,
      option_id: 31,
      approach_id: null,
    });
  });
});
