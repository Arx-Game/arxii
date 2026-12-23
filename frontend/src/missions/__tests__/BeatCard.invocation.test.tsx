/**
 * BeatCard Call on favor (#4333): a rolled option offers the picker; the chosen being and
 * line ride the resolve request; the result shows the invocation lines and a check line.
 */
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Provider } from 'react-redux';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { BeatView, ResolvedBeat } from '../types';
import type { InvocationOptions } from '@/worship/types';
import type { MyRosterEntry } from '@/roster/types';
import { startSession } from '@/store/gameSlice';
import { store } from '@/store/store';
import { dismissRoulette, enqueueRoulette, setRouletteLanded } from '@/store/rouletteSlice';
import type { CheckWheelPayload } from '@/checks/types';

const CARD = {
  check_name: 'Investigation',
  difficulty_word: 'Hard',
  rank_gap: -1,
  can_kill: true,
  results: [
    { success_level: 1, name: 'Success', chance_percent: 60, can_kill: false, outcomes: [] },
    {
      success_level: -1,
      name: 'Failure',
      chance_percent: 40,
      can_kill: true,
      outcomes: [{ label: 'The fall', hidden: false, can_kill: true, weight_percent: 100 }],
    },
  ],
  modifiers: [],
};

const BEAT: BeatView = {
  instance_id: 7,
  template_name: 'PLACEHOLDER mission',
  node_key: 'entry',
  flavor_text: '[staff-authored mission node text]',
  options: [
    {
      option_id: 31,
      approach_id: null,
      label: '[option label]',
      kind: 'check',
      check_type_name: 'Investigation',
      base_risk: 3,
      reasons: [],
      rolls_check: true,
      feeds: [],
      check_card: CARD,
    },
    {
      option_id: 32,
      approach_id: null,
      label: '[branch label]',
      kind: 'branch',
      check_type_name: null,
      base_risk: 0,
      reasons: [],
      rolls_check: false,
      feeds: [],
      check_card: null,
    },
  ],
  is_paused: false,
  track: null,
};

const OPTIONS: InvocationOptions = {
  beings: [
    {
      being_id: 5,
      being_name: 'Ombrin',
      favor: 44,
      can_invoke: true,
      refusal: '',
      uses_left: 3,
      uses_per_week: 3,
      check_card: {
        ...CARD,
        check_name: 'Invocation',
        difficulty_word: 'Easy',
        rank_gap: 1,
      },
      eased_by: [
        { label: "You are Ombrin's Chosen", size: 'Large', direction: 'bonus' },
        { label: 'Favor 44', size: '', direction: 'bonus' },
      ],
      worn: null,
    },
    {
      being_id: 6,
      being_name: 'River Spirit',
      favor: 0,
      can_invoke: false,
      refusal: 'You have no favor with River Spirit to call on.',
      uses_left: 3,
      uses_per_week: 3,
      check_card: null,
      eased_by: [],
      worn: null,
    },
  ],
  bonuses: [
    { outcome_name: 'Critical Success', success_level: 2, has_bonus: true, size: 'Large' },
    { outcome_name: 'Success', success_level: 1, has_bonus: true, size: 'Moderate' },
    { outcome_name: 'Partial Success', success_level: 0, has_bonus: true, size: '' },
    { outcome_name: 'Failure', success_level: -1, has_bonus: false, size: '' },
    { outcome_name: 'Critical Failure', success_level: -2, has_bonus: false, size: '' },
  ],
};

const RESOLVED: ResolvedBeat = {
  instance_id: 7,
  outcome_name: 'Success',
  story_text: '[staff-authored outcome text]',
  is_terminal: false,
  next_beat: null,
  epilogue: '',
  invocation: {
    call_line: 'Ysmay Dunhollow calls on Ombrin: [player line]',
    outcome_line: "Ysmay Dunhollow's invocation: Success.",
    bonus_size: 'Moderate',
    bonus_label: "Ombrin's favor (invocation: Success)",
    check_line: {
      outcome_id: 0,
      roller_persona_id: 3,
      roller_name: 'Ysmay',
      check_name: 'Investigation',
      difficulty_word: 'Hard',
      rank_gap: -1,
      success_level: 2,
      success_level_name: 'Critical Success',
      outcome_label: '',
      can_kill: false,
      is_critical: true,
    },
  },
  check_line: {
    outcome_id: 0,
    roller_persona_id: 3,
    roller_name: 'Ysmay',
    check_name: 'Climb',
    difficulty_word: 'Normal',
    rank_gap: 1,
    success_level: -2,
    success_level_name: 'Critical Failure',
    outcome_label: '',
    can_kill: false,
    is_critical: true,
  },
};

const resolveMutate = vi.fn();

vi.mock('../queries', async () => {
  const actual = await vi.importActual<typeof import('../queries')>('../queries');
  return {
    ...actual,
    useBeat: () => ({ data: BEAT, isLoading: false }),
    useResolveBeat: () => ({ mutate: resolveMutate, isPending: false, error: null }),
  };
});

vi.mock('@/worship/queries', () => ({
  useInvocationOptions: () => ({ data: OPTIONS, isLoading: false, error: null }),
}));

import { BeatCard } from '../components/BeatCard';

function withProviders(children: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  qc.setQueryData(
    ['my-roster-entries'],
    [{ id: 1, name: 'Ysmay', character_id: 70 } as MyRosterEntry]
  );
  store.dispatch(startSession('Ysmay'));
  return (
    <Provider store={store}>
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    </Provider>
  );
}

describe('BeatCard Call on favor', () => {
  beforeEach(() => resolveMutate.mockReset());

  it('offers Call on favor on a rolled option only', () => {
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));
    const options = screen.getAllByTestId('beat-option');
    expect(within(options[0]).getByTestId('call-on-favor')).toBeInTheDocument();
    expect(within(options[1]).queryByTestId('call-on-favor')).not.toBeInTheDocument();
  });

  it('shows an option with its check and risk, and its check card under it', () => {
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));
    const option = screen.getAllByTestId('beat-option')[0];
    expect(within(option).getByText('Investigation · risk 3')).toBeInTheDocument();
    expect(within(option).getByTestId('difficulty-word')).toHaveTextContent('Hard');
  });

  it('lists what each result leads to and marks the one that can kill', () => {
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));
    const option = screen.getAllByTestId('beat-option')[0];
    expect(within(option).getByText('The fall')).toBeInTheDocument();
    expect(within(option).getByText('Can kill')).toBeInTheDocument();
  });

  it('shows the difficulty word, what eased it, the bonuses and refusals, then sends the choice', async () => {
    const user = userEvent.setup();
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));

    await user.click(screen.getByTestId('call-on-favor'));
    const dialog = await screen.findByTestId('call-on-favor-dialog');
    expect(within(dialog).getAllByTestId('difficulty-word')[0]).toHaveTextContent('Easy');
    expect(within(dialog).getByTestId('invocation-eased-by')).toHaveTextContent(
      'What eases this roll'
    );
    const eases = within(dialog).getAllByTestId('invocation-ease');
    expect(eases[0]).toHaveTextContent("You are Ombrin's ChosenLarge bonus");
    expect(eases[1]).toHaveTextContent(/^Favor 44$/);
    expect(within(dialog).getByText('3 of 3 left this week')).toBeInTheDocument();
    expect(within(dialog).getByTestId('invocation-bonuses')).toHaveTextContent(
      'Critical Success: Large bonus · Success: Moderate bonus · Partial Success: a bonus · Failure and Critical Failure: none'
    );
    expect(within(dialog).getByTestId('invocation-being-refused')).toHaveTextContent(
      'River Spirit: You have no favor with River Spirit to call on.'
    );

    await user.type(within(dialog).getByTestId('invocation-line'), 'A hush falls');
    await user.click(within(dialog).getByTestId('invocation-confirm'));

    await waitFor(() =>
      expect(screen.getByTestId('invocation-chosen')).toHaveTextContent(
        'Invoke Ombrin before you roll.'
      )
    );
    expect(
      within(screen.getByTestId('invocation-chosen')).getByTestId('difficulty-word')
    ).toHaveTextContent('Easy');

    await user.click(screen.getByText('[option label]'));
    expect(resolveMutate).toHaveBeenCalledWith(
      expect.objectContaining({
        instanceId: 7,
        option_id: 31,
        invoke_being_id: 5,
        invoke_line: 'A hush falls',
      }),
      expect.anything()
    );
  });

  it('shows the invocation lines and the favor roll as a check line', async () => {
    resolveMutate.mockImplementation(
      (_vars: unknown, opts?: { onSuccess?: (r: ResolvedBeat) => void }) =>
        opts?.onSuccess?.(RESOLVED)
    );
    const user = userEvent.setup();
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));

    await user.click(screen.getByText('[option label]'));

    expect(screen.getByTestId('invocation-call-line')).toHaveTextContent(
      'Ysmay Dunhollow calls on Ombrin: [player line]'
    );
    expect(screen.getByTestId('invocation-outcome-line')).toHaveTextContent(
      "Ysmay Dunhollow's invocation: Success."
    );
    const line = within(screen.getByTestId('invocation-result-block')).getByTestId('check-line');
    expect(line).toHaveTextContent('Ysmay');
    expect(line).toHaveTextContent('Investigation');
    expect(within(line).getByTestId('difficulty-word')).toHaveTextContent('Hard(\u22121)');
    expect(line).toHaveTextContent('Critical Success');
    // The recorded line says it was a critical, so it stands out as the feed's lines do.
    expect(line).toHaveAttribute('data-standout', 'gold');
    const block = screen.getByTestId('invocation-result-block');
    expect(block).not.toHaveTextContent(/points|total|rank difference|\b58\b|\b48\b/i);
    expect(screen.queryByTestId('invocation-breakdown')).not.toBeInTheDocument();
  });

  it("shows the option's own roll as a check line, a critical standing out", async () => {
    resolveMutate.mockImplementation(
      (_vars: unknown, opts?: { onSuccess?: (r: ResolvedBeat) => void }) =>
        opts?.onSuccess?.(RESOLVED)
    );
    const user = userEvent.setup();
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));

    await user.click(screen.getByText('[option label]'));

    const own = within(screen.getByTestId('beat-result'))
      .getAllByTestId('check-line')
      .find((el) => el.textContent?.includes('Climb'));
    expect(own).toBeDefined();
    expect(own).toHaveTextContent('Critical Failure');
    expect(own).toHaveAttribute('data-standout', 'red');
  });
});

describe('BeatCard result while a wheel spins', () => {
  const WHEEL: CheckWheelPayload = {
    title: '<Wheel>',
    roller_name: 'Ysmay',
    roller_persona_id: 3,
    check_name: 'Climb',
    difficulty_word: null,
    rank_gap: null,
    levels: [
      {
        success_level: -2,
        name: 'Critical Failure',
        weight: 1000,
        percent: 100,
        can_kill: false,
        outcomes: [],
      },
    ],
    landed_level: -2,
    landed_outcome_index: null,
    revealed_label: null,
    discovery: null,
  };

  afterEach(() => {
    act(() => {
      while (store.getState().roulette.current) store.dispatch(dismissRoulette());
    });
  });

  // Regression for #5373.
  it('shows the outcome and story text only after the wheel lands', async () => {
    resolveMutate.mockImplementation(
      (_vars: unknown, opts?: { onSuccess?: (r: ResolvedBeat) => void }) =>
        opts?.onSuccess?.(RESOLVED)
    );
    const user = userEvent.setup();
    act(() => {
      store.dispatch(enqueueRoulette(WHEEL));
    });
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));

    await user.click(screen.getByText('[option label]'));

    const result = screen.getByTestId('beat-result');
    expect(within(result).queryByText('[staff-authored outcome text]')).toBeNull();
    expect(within(result).queryByText('Continue')).toBeNull();
    expect(screen.queryByTestId('invocation-outcome-line')).toBeNull();

    act(() => {
      store.dispatch(setRouletteLanded(true));
    });
    expect(within(result).getByText('[staff-authored outcome text]')).toBeInTheDocument();
    expect(screen.getByTestId('invocation-outcome-line')).toBeInTheDocument();
  });

  // Regression for #5373. The wheel here is shaped differently from the result's own line, as
  // a mission's wheel can be; the card still names no result while any wheel is to land.
  it("shows the option's own check line without its result until the wheel lands", async () => {
    resolveMutate.mockImplementation(
      (_vars: unknown, opts?: { onSuccess?: (r: ResolvedBeat) => void }) =>
        opts?.onSuccess?.(RESOLVED)
    );
    const user = userEvent.setup();
    act(() => {
      store.dispatch(
        enqueueRoulette({ ...WHEEL, check_name: '<Other check>', roller_persona_id: 99 })
      );
    });
    render(withProviders(<BeatCard instanceId={7} roomKey="Gate" onClose={vi.fn()} />));

    await user.click(screen.getByText('[option label]'));

    const own = () =>
      within(screen.getByTestId('beat-result'))
        .getAllByTestId('check-line')
        .find((el) => el.textContent?.includes('Climb'));
    expect(own()).toBeDefined();
    expect(own()).not.toHaveTextContent('Critical Failure');

    act(() => {
      store.dispatch(setRouletteLanded(true));
    });
    expect(own()).toHaveTextContent('Critical Failure');
  });
});
