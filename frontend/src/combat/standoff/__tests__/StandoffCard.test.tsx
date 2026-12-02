/**
 * StandoffCard: reading, pressing, naming terms, fighting and sharing angles (#4145).
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { CheckCardData } from '@/checks/types';
import type { components } from '@/generated/api';

type StandoffView = components['schemas']['StandoffView'];

/** A check card with its difficulty word, rank gap and two results. */
function checkCard(word: string, gap: number): CheckCardData {
  return {
    check_name: 'Test check',
    difficulty_word: word,
    rank_gap: gap,
    can_kill: false,
    results: [
      {
        success_level: 1,
        name: 'Test success',
        chance_percent: 60,
        can_kill: false,
        outcomes: [],
      },
      {
        success_level: -1,
        name: 'Test failure',
        chance_percent: 40,
        can_kill: false,
        outcomes: [],
      },
    ],
    modifiers: [],
  };
}

const mutateAsync = vi.fn();
vi.mock('@/combat/queries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/combat/queries')>();
  return { ...actual, useDispatchPlayerAction: () => ({ mutateAsync, isPending: false }) };
});

const toastSuccess = vi.fn();
const toastError = vi.fn();
vi.mock('sonner', () => ({
  toast: {
    success: (...a: unknown[]) => toastSuccess(...a),
    error: (...a: unknown[]) => toastError(...a),
  },
}));

import { combatKeys } from '@/combat/queries';
import { StandoffCard } from '../StandoffCard';

const STANDOFF: StandoffView = {
  place: 'Test Place',
  groups: [
    {
      group_id: 11,
      name: 'Test Group',
      member_count: 4,
      state: 'open',
      terms_ease: 2,
      cause: 'Test cause',
      cause_gloss: 'Test gloss.',
      hidden_count: 3,
      drives: [{ label: 'Test drive', strength: 'minor' }],
      revealed_faction_rules: [],
      read_check: 'Test read check',
      read_card: checkCard('Moderate', 0),
      morale_state: 'steady',
      terms_morale_ease: 0,
      emboldened: false,
    },
  ],
  approaches: [
    {
      approach_id: 21,
      group_id: 11,
      name: 'Test approach',
      card: checkCard('Easy', 2),
      check_caption: 'Test check + Test sway',
      levers: [
        { text: 'hits Test drive (Minor)', is_angle: false },
        { text: 'your angle: Test detail', is_angle: true },
      ],
      hits_revealed_drive: true,
      casts_technique: false,
      refusal: '',
      technique_grades: [],
    },
    {
      approach_id: 22,
      group_id: 11,
      name: 'Plain approach',
      card: checkCard('Very Hard', -5),
      check_caption: 'Plain check',
      levers: [],
      hits_revealed_drive: false,
      casts_technique: false,
      refusal: '',
      technique_grades: [],
    },
  ],
  terms: [
    {
      terms_id: 31,
      name: 'Test terms',
      group_id: 11,
      description: 'Test terms outcome.',
      card: checkCard('Hard', -3),
      critical_label: 'Turn',
      levers: [],
      refusal: '',
    },
  ],
  angles: [{ group_id: 11, faction_rule_id: 41, text: 'Test angle', shared: false }],
  shared_angles: [],
  display_techniques: [],
};

function withGroup(patch: Partial<StandoffView['groups'][number]>): StandoffView {
  return { ...STANDOFF, groups: [{ ...STANDOFF.groups[0], ...patch }] };
}

function withDisplay(techniques: StandoffView['display_techniques']): StandoffView {
  return {
    ...STANDOFF,
    approaches: [{ ...STANDOFF.approaches[1], casts_technique: true }],
    display_techniques: techniques,
  };
}

let client: QueryClient;
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function renderCard(standoff: StandoffView = STANDOFF) {
  return render(<StandoffCard standoff={standoff} encounterId={5} characterId={7} />, { wrapper });
}

beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  mutateAsync.mockResolvedValue({
    backend: 'registry',
    deferred: false,
    message: 'Done.',
    success: true,
  });
});

describe('StandoffCard', () => {
  it('renders one face-down tile per hidden_count and the revealed cause and drive', () => {
    renderCard();
    expect(screen.getAllByTestId('standoff-facedown-tile')).toHaveLength(3);
    expect(screen.getByText('Test cause')).toBeInTheDocument();
    expect(screen.getByText('Test drive')).toBeInTheDocument();
    expect(screen.getByText(/Test Group/)).toBeInTheDocument();
    expect(screen.getByText(/4/)).toBeInTheDocument();
  });

  it('says something about the party matters until a read reveals the rule', () => {
    const { unmount } = renderCard();
    expect(screen.getByTestId('standoff-matters-hint')).toHaveTextContent(
      'Something about one of you matters to them.'
    );
    unmount();
    renderCard({ ...STANDOFF, angles: [] });
    expect(screen.queryByTestId('standoff-matters-hint')).toBeNull();
  });

  it('renders the own angle and shares it', async () => {
    const user = userEvent.setup();
    renderCard();
    expect(screen.getByText('Test angle')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Share with the party' }));
    expect(mutateAsync).toHaveBeenCalledWith({
      ref: { backend: 'registry', registry_key: 'standoff_share_angle' },
      kwargs: { group_id: 11, faction_rule_id: 41 },
    });
  });

  it('presses an approach and invalidates the encounter', async () => {
    const user = userEvent.setup();
    const spy = vi.spyOn(client, 'invalidateQueries');
    renderCard();
    expect(screen.getByText('hits Test drive (Minor)')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Test approach/ }));
    await user.click(screen.getByRole('button', { name: 'Roll' }));
    expect(mutateAsync).toHaveBeenCalledWith({
      ref: { backend: 'registry', registry_key: 'standoff_press' },
      kwargs: { group_id: 11, approach_id: 21 },
    });
    await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: combatKeys.encounter(5) }));
    expect(toastSuccess).toHaveBeenCalledWith('Done.', { className: 'whitespace-pre-line' });
  });

  it('shows the approach result card and presses only on the Roll click after it', async () => {
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByRole('button', { name: /Test approach/ }));
    expect(mutateAsync).not.toHaveBeenCalled();
    const card = screen.getByTestId('standoff-approach-card');
    expect(within(card).getByText('Test success')).toBeInTheDocument();
    await user.click(within(card).getByRole('button', { name: 'Roll' }));
    expect(mutateAsync).toHaveBeenCalledWith({
      ref: { backend: 'registry', registry_key: 'standoff_press' },
      kwargs: { group_id: 11, approach_id: 21 },
    });
  });

  it('holds the result toast while a wheel spins and shows it when the wheel lands', async () => {
    const { store } = await import('@/store/store');
    const { enqueueRoulette, setRouletteLanded, dismissRoulette } =
      await import('@/store/rouletteSlice');
    store.dispatch(
      enqueueRoulette({
        title: '<Wheel>',
        roller_name: '<Roller>',
        roller_persona_id: 1,
        check_name: '<Check>',
        difficulty_word: null,
        rank_gap: null,
        levels: [
          {
            success_level: 1,
            name: 'Success',
            weight: 1000,
            percent: 100,
            can_kill: false,
            outcomes: [],
          },
        ],
        landed_level: 1,
        landed_outcome_index: null,
        revealed_label: null,
        discovery: null,
      })
    );
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByRole('button', { name: /Test approach/ }));
    await user.click(screen.getByRole('button', { name: 'Roll' }));
    await waitFor(() => expect(mutateAsync).toHaveBeenCalled());

    expect(toastSuccess).not.toHaveBeenCalled();
    store.dispatch(setRouletteLanded(true));
    expect(toastSuccess).toHaveBeenCalledWith('Done.', { className: 'whitespace-pre-line' });
    store.dispatch(dismissRoulette());
  });

  it('holds the toast of a roll that went badly until the wheel lands', async () => {
    const { store } = await import('@/store/store');
    const { enqueueRoulette, setRouletteLanded, dismissRoulette } =
      await import('@/store/rouletteSlice');
    store.dispatch(
      enqueueRoulette({
        title: '<Wheel>',
        roller_name: '<Roller>',
        roller_persona_id: 1,
        check_name: '<Check>',
        difficulty_word: null,
        rank_gap: null,
        levels: [
          {
            success_level: -1,
            name: 'Failure',
            weight: 1000,
            percent: 100,
            can_kill: false,
            outcomes: [],
          },
        ],
        landed_level: -1,
        landed_outcome_index: null,
        revealed_label: null,
        discovery: null,
      })
    );
    mutateAsync.mockResolvedValue({
      backend: 'registry',
      deferred: false,
      message: 'Failure.',
      success: false,
    });
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByRole('button', { name: /Test approach/ }));
    await user.click(screen.getByRole('button', { name: 'Roll' }));
    await waitFor(() => expect(mutateAsync).toHaveBeenCalled());

    expect(toastError).not.toHaveBeenCalled();
    store.dispatch(setRouletteLanded(true));
    expect(toastError).toHaveBeenCalledWith('Failure.', { className: 'whitespace-pre-line' });
    store.dispatch(dismissRoulette());
  });

  it('shows the terms result card in the confirm step', async () => {
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByRole('button', { name: /Test terms/ }));
    const confirm = screen.getByTestId('standoff-terms-confirm');
    expect(within(confirm).getByText('Test failure')).toBeInTheDocument();
  });

  it('opens a confirm step for terms and spins only on the spin button', async () => {
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByRole('button', { name: /Test terms/ }));
    expect(mutateAsync).not.toHaveBeenCalled();
    const confirm = screen.getByTestId('standoff-terms-confirm');
    expect(within(confirm).getByText('Test terms outcome.')).toBeInTheDocument();
    await user.click(within(confirm).getByRole('button', { name: 'Spin for "Test terms"' }));
    expect(mutateAsync).toHaveBeenCalledWith({
      ref: { backend: 'registry', registry_key: 'standoff_terms' },
      kwargs: { group_id: 11, terms_id: 31 },
    });
    expect(screen.queryByTestId('standoff-terms-confirm')).toBeNull();
  });

  it('shows what a critical roll on the terms would do instead', () => {
    renderCard();
    expect(screen.getByText('On a critical: Turn')).toBeInTheDocument();
  });

  it('keeps pressing without naming terms', async () => {
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByRole('button', { name: /Test terms/ }));
    await user.click(screen.getByRole('button', { name: 'Keep pressing' }));
    expect(screen.queryByTestId('standoff-terms-confirm')).toBeNull();
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it('shows each difficulty word with its signed gap, coloured by the gap for a word the table does not know', () => {
    renderCard();
    const pills = screen.getAllByTestId('difficulty-word');
    expect(pills.map((p) => p.textContent)).toEqual([
      'Moderate(0)',
      'Easy(+2)',
      'Very Hard(−5)',
      'Hard(−3)',
    ]);
    expect(pills[1].className).toMatch(/teal/);
    expect(pills[0].className).toMatch(/amber/);
    expect(pills[2].className).toMatch(/red/);
  });

  it('shows each approach check caption and the read check', () => {
    renderCard();
    expect(screen.getByText('Test check + Test sway')).toBeInTheDocument();
    expect(screen.getByText('Plain check')).toBeInTheDocument();
    expect(screen.getByText(/Test read check/)).toBeInTheDocument();
  });

  it('highlights an approach that hits a revealed drive and says no known lever otherwise', () => {
    renderCard();
    const hit = screen.getByTestId('standoff-approach-hit');
    expect(hit).toHaveTextContent('Test approach');
    expect(hit.className).toMatch(/border-accent/);
    expect(within(hit).getByText('your angle: Test detail').className).toMatch(/text-primary/);
    expect(within(hit).getByText('hits Test drive (Minor)').className).toMatch(/text-foreground/);
    const plain = screen.getByRole('button', { name: /Plain approach/ });
    expect(plain.className).not.toMatch(/border-accent/);
    expect(within(plain).getByText('no known lever')).toBeInTheDocument();
  });

  it('hints at the angle until a read reveals it', () => {
    const { unmount } = renderCard();
    expect(screen.getByText(/How, you don.t know yet/)).toBeInTheDocument();
    unmount();
    renderCard({
      ...STANDOFF,
      groups: [{ ...STANDOFF.groups[0], revealed_faction_rules: ['Test detail.'] }],
    });
    expect(screen.queryByText(/How, you don.t know yet/)).toBeNull();
  });

  it('labels the read row "Read them again" only once something was read', () => {
    const { unmount } = renderCard();
    expect(screen.getByRole('button', { name: /^Read them again/ })).toBeInTheDocument();
    unmount();
    renderCard({
      ...STANDOFF,
      groups: [{ ...STANDOFF.groups[0], cause: null, drives: [], revealed_faction_rules: [] }],
    });
    expect(screen.queryByRole('button', { name: /^Read them again/ })).toBeNull();
  });

  it('keeps option rows readable on hover (muted fill, text colours kept)', () => {
    renderCard();
    for (const name of [/Test approach/, /Test terms/, /^Read them/, /^Fight/]) {
      const cls = screen.getByRole('button', { name }).className;
      expect(cls).toMatch(/hover:bg-muted/);
      expect(cls).not.toMatch(/hover:bg-accent/);
    }
  });

  it('glosses the revealed cause and shows the place', () => {
    renderCard();
    expect(screen.getByText('Test gloss.')).toBeInTheDocument();
    expect(screen.getByText(/at Test Place/)).toBeInTheDocument();
  });

  it('draws the fight row as an outline with its caption and no morale', () => {
    renderCard(withGroup({ morale_state: 'falter' }));
    expect(screen.getByTestId('morale-state-chip')).toHaveTextContent('Faltering');
    const fight = screen.getByTestId('standoff-fight');
    expect(fight).toHaveTextContent('starts round one');
    expect(fight.className).toMatch(/border-destructive/);
    expect(fight.className).not.toMatch(/bg-destructive/);
    expect(document.body.textContent).not.toMatch(/morale/i);
  });

  it('fights', async () => {
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByRole('button', { name: /^Fight/ }));
    expect(mutateAsync).toHaveBeenCalledWith({
      ref: { backend: 'registry', registry_key: 'standoff_fight' },
      kwargs: {},
    });
  });

  it('reads with no focus by default', async () => {
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByRole('button', { name: /^Read them/ }));
    expect(mutateAsync).toHaveBeenCalledWith({
      ref: { backend: 'registry', registry_key: 'standoff_read' },
      kwargs: { group_id: 11 },
    });
  });

  it('reads with a chosen focus', async () => {
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByLabelText('Look for'));
    await user.click(screen.getByRole('option', { name: 'What moves them?' }));
    await user.click(screen.getByRole('button', { name: /^Read them/ }));
    expect(mutateAsync).toHaveBeenLastCalledWith({
      ref: { backend: 'registry', registry_key: 'standoff_read' },
      kwargs: { group_id: 11, focus_kind: 'drive' },
    });
  });

  it('offers an own angle as a read focus', async () => {
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByLabelText('Look for'));
    await user.click(screen.getByRole('option', { name: 'Test angle' }));
    await user.click(screen.getByRole('button', { name: /^Read them/ }));
    expect(mutateAsync).toHaveBeenLastCalledWith({
      ref: { backend: 'registry', registry_key: 'standoff_read' },
      kwargs: { group_id: 11, focus_kind: 'faction_rule', focus_faction_rule_id: 41 },
    });
  });

  it('toasts the message of a failed action', async () => {
    const user = userEvent.setup();
    mutateAsync.mockResolvedValue({
      backend: 'registry',
      deferred: false,
      message: 'Too late.',
      success: false,
    });
    renderCard();
    await user.click(screen.getByRole('button', { name: /^Fight/ }));
    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith('Too late.', {
        className: 'whitespace-pre-line',
      })
    );
    expect(within(document.body).queryByText('Done.')).toBeNull();
  });

  it('keeps each learned line of a multi-line result on its own line', async () => {
    const user = userEvent.setup();
    mutateAsync.mockResolvedValue({
      backend: 'registry',
      deferred: false,
      message: 'First line.\nSecond line.',
      success: true,
    });
    renderCard();
    await user.click(screen.getByRole('button', { name: /^Fight/ }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
    const [message, options] = toastSuccess.mock.calls[0];
    expect(message).toContain('\n');
    expect(options).toEqual({ className: 'whitespace-pre-line' });
  });

  it('disables read, approaches and terms once the group is not open', () => {
    renderCard({ ...STANDOFF, groups: [{ ...STANDOFF.groups[0], state: 'settled' }] });
    expect(screen.getByRole('button', { name: /^Read them/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Test approach/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Test terms/ })).toBeDisabled();
  });

  it('disables read when nothing is left hidden', () => {
    renderCard({ ...STANDOFF, groups: [{ ...STANDOFF.groups[0], hidden_count: 0 }] });
    expect(screen.getByRole('button', { name: /^Read them/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Test approach/ })).toBeEnabled();
  });

  it('labels the tiles for assistive tech', () => {
    renderCard();
    expect(screen.getAllByRole('img', { name: /Hidden/ })).toHaveLength(3);
    expect(screen.getByRole('group', { name: 'What is known' })).toBeInTheDocument();
  });

  it('shows no chip for a steady group and Broken for a broken one', () => {
    const { unmount } = renderCard();
    expect(screen.queryByTestId('morale-state-chip')).toBeNull();
    unmount();
    renderCard(withGroup({ morale_state: 'break' }));
    expect(screen.getByTestId('morale-state-chip')).toHaveTextContent('Broken');
  });

  it('notes the extra terms ease a shaken group gives, and nothing when steady', () => {
    const { unmount } = renderCard();
    expect(screen.queryByTestId('standoff-terms-morale-ease')).toBeNull();
    unmount();
    const { unmount: unmountFalter } = renderCard(
      withGroup({ morale_state: 'falter', terms_morale_ease: 1 })
    );
    expect(screen.getByTestId('standoff-terms-morale-ease')).toHaveTextContent(
      'Faltering: 1 more step easier'
    );
    unmountFalter();
    renderCard(withGroup({ morale_state: 'break', terms_morale_ease: 2 }));
    expect(screen.getByTestId('standoff-terms-morale-ease')).toHaveTextContent(
      'Broken: 2 more steps easier'
    );
  });

  it('disables a display approach with a caption when there is no technique', () => {
    renderCard(withDisplay([]));
    expect(screen.getByRole('button', { name: /Plain approach/ })).toBeDisabled();
    expect(screen.getByText('No technique to display')).toBeInTheDocument();
  });

  it('presses a display approach with the chosen technique', async () => {
    const user = userEvent.setup();
    renderCard(withDisplay([{ technique_id: 77, name: 'Test technique' }]));
    await user.click(screen.getByRole('button', { name: /Plain approach/ }));
    await user.click(screen.getByRole('combobox', { name: 'Technique to display' }));
    await user.click(await screen.findByRole('option', { name: 'Test technique' }));
    await user.click(screen.getByRole('button', { name: 'Display' }));
    expect(mutateAsync).toHaveBeenCalledWith({
      ref: { backend: 'registry', registry_key: 'standoff_press' },
      kwargs: { group_id: 11, approach_id: 22, technique_id: 77 },
    });
  });

  it('swaps the approach grade for the picked technique grade', async () => {
    const user = userEvent.setup();
    const standoff = withDisplay([
      { technique_id: 77, name: 'Test technique' },
      { technique_id: 78, name: 'Other technique' },
    ]);
    standoff.approaches[0] = {
      ...standoff.approaches[0],
      technique_grades: [
        { technique_id: 77, card: checkCard('Easy', 2) },
        { technique_id: 78, card: checkCard('Hard', -3) },
      ],
    };
    renderCard(standoff);
    const button = screen.getByRole('button', { name: /Plain approach/ });
    expect(within(button).getByTestId('difficulty-word')).toHaveTextContent('Very Hard(−5)');
    await user.click(button);
    await user.click(screen.getByRole('combobox', { name: 'Technique to display' }));
    await user.click(await screen.findByRole('option', { name: 'Test technique' }));
    expect(within(button).getByTestId('difficulty-word')).toHaveTextContent('Easy(+2)');
    await user.click(screen.getByRole('combobox', { name: 'Technique to display' }));
    await user.click(await screen.findByRole('option', { name: 'Other technique' }));
    expect(within(button).getByTestId('difficulty-word')).toHaveTextContent('Hard(−3)');
  });

  it('shows a Soulfray refusal in the picker and re-presses accepting the risk', async () => {
    const user = userEvent.setup();
    mutateAsync.mockResolvedValueOnce({
      backend: 'registry',
      deferred: false,
      message: 'Your soul is fraying. Accept the Soulfray risk to display anyway.',
      success: false,
      data: {
        soulfray_warning: {
          stage_name: 'Fraying',
          stage_description: 'Your soul is fraying.',
          has_death_risk: false,
        },
      },
    });
    renderCard(withDisplay([{ technique_id: 77, name: 'Test technique' }]));
    await user.click(screen.getByRole('button', { name: /Plain approach/ }));
    await user.click(screen.getByRole('combobox', { name: 'Technique to display' }));
    await user.click(await screen.findByRole('option', { name: 'Test technique' }));
    await user.click(screen.getByRole('button', { name: 'Display' }));
    const gate = await screen.findByTestId('standoff-soulfray-gate');
    expect(gate).toHaveTextContent('Soulfray Warning: Fraying');
    expect(gate).toHaveTextContent('Your soul is fraying.');
    expect(toastError).not.toHaveBeenCalled();
    await user.click(within(gate).getByRole('button', { name: 'Accept the risk' }));
    expect(mutateAsync).toHaveBeenLastCalledWith({
      ref: { backend: 'registry', registry_key: 'standoff_press' },
      kwargs: { group_id: 11, approach_id: 22, technique_id: 77, confirm_soulfray_risk: true },
    });
    await waitFor(() => expect(screen.queryByTestId('standoff-soulfray-gate')).toBeNull());
  });

  it('shows a deciding chip for a proposed group without naming the proposal', () => {
    renderCard(withGroup({ state: 'proposed', emboldened: true }));
    expect(screen.getByTestId('standoff-group-chip')).toHaveTextContent('emboldened, deciding');
  });

  it('shows emboldened alone when the group is not proposed', () => {
    renderCard(withGroup({ emboldened: true }));
    expect(screen.getByTestId('standoff-group-chip')).toHaveTextContent(/^emboldened$/);
  });

  it('lists a refused verbal approach with the reason and will not press it (#4373)', async () => {
    const user = userEvent.setup();
    const refused = 'You share no language with them.';
    renderCard({
      ...STANDOFF,
      approaches: [{ ...STANDOFF.approaches[1], refusal: refused }],
      terms: [{ ...STANDOFF.terms[0], refusal: refused }],
    });
    const press = screen.getByRole('button', { name: /Plain approach/ });
    expect(press).toBeDisabled();
    expect(screen.getByRole('button', { name: /Test terms/ })).toBeDisabled();
    expect(screen.getAllByTestId('standoff-refusal').map((n) => n.textContent)).toEqual([
      refused,
      refused,
    ]);
    await user.click(press);
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it('names a named NPC regard on approaches and terms (#4373)', () => {
    const lever = { text: "Maud Test's regard for you: harder", is_angle: false };
    renderCard({
      ...STANDOFF,
      approaches: [{ ...STANDOFF.approaches[1], levers: [lever] }],
      terms: [{ ...STANDOFF.terms[0], levers: [lever] }],
    });
    expect(screen.getAllByText("Maud Test's regard for you: harder")).toHaveLength(2);
  });
});
