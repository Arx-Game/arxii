/**
 * Tests for CombatantsList rail section.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { configureStore } from '@reduxjs/toolkit';
import { Provider } from 'react-redux';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import type { ReactNode } from 'react';

import { deepLinkModalSlice } from '@/store/deepLinkModalSlice';
import type { components } from '@/generated/api';
import { combatKeys } from '../queries';
import { checkCardFixture } from './checkCardFixture';

type ConditionInstance = components['schemas']['ConditionInstance'];

// ---------------------------------------------------------------------------
// Module mocks — PersonaAvatar is used; stub it to simplify tests
// ---------------------------------------------------------------------------

vi.mock('@/components/PersonaAvatar', () => ({
  PersonaAvatar: ({
    source,
  }: {
    source: { name: string; thumbnailUrl?: string | null; thumbnailMediaUrl?: string | null };
  }) => {
    const url = source.thumbnailMediaUrl ?? source.thumbnailUrl ?? null;
    return url ? (
      <span data-testid="persona-avatar">
        <img src={url} alt={source.name} />
      </span>
    ) : (
      <span data-testid="persona-avatar">{source.name[0].toUpperCase()}</span>
    );
  },
}));

// #3381 — opponent click-menu dispatch + toast mocks.
const mockUseRegistryDispatch = vi.fn();
const mockManeuverMutateAsync = vi.fn();
vi.mock('../queries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../queries')>();
  return {
    ...actual,
    useRegistryDispatch: (...args: unknown[]) => mockUseRegistryDispatch(...args),
    useDispatchPlayerAction: () => ({ mutateAsync: mockHarvestMutateAsync, isPending: false }),
  };
});

// #5125 — Harvest on a slain foe.
const mockHarvestMutateAsync = vi.fn();

const toastErrorMock = vi.fn();
vi.mock('sonner', () => ({
  toast: { error: (...args: unknown[]) => toastErrorMock(...args), success: vi.fn() },
}));

import { CombatantsList } from '../sections/CombatantsList';
import type { CombatMark, EncounterDetail, Participant, Opponent } from '../types';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function makeStore() {
  return configureStore({ reducer: { deepLinkModal: deepLinkModalSlice.reducer } });
}

function createWrapper(store: ReturnType<typeof makeStore> = makeStore()) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <Provider store={store}>
        <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
      </Provider>
    );
  };
}

function makeCondition(overrides: Partial<ConditionInstance> = {}): ConditionInstance {
  return {
    id: 7,
    name: 'Bleeding Out',
    icon: '🩸',
    color_hex: '#cc0000',
    display_priority: 10,
    ...overrides,
  } as unknown as ConditionInstance;
}

function makeParticipant(overrides: Partial<Participant> = {}): Participant {
  return {
    id: 1,
    character_sheet_id: 1001,
    persona_id: null,
    character_name: 'Aerande',
    status: 'active',
    health: 8,
    max_health: 10,
    character_status: 'healthy',
    fatigue: null,
    active_conditions: [],
    audere_state: null,
    thumbnail_url: '',
    thumbnail_media_url: null,
    escalation_level: null,
    intensity_modifier: null,
    control_modifier: null,
    fury_control_surrendered: null,
    current_square: null,
    current_position: null,
    aftermath: null,
    reactions_used: null,
    dodge_plan: null,
    compulsion: null,
    dig_deep: null,
    conjure: null,
    strike_weapons: null,
    rally_eases: null,
    ...overrides,
  };
}

function makeOpponent(overrides: Partial<Opponent> = {}): Opponent {
  return {
    id: 1,
    objectdb_id: null,
    persona_id: null,
    name: 'Bog Knight',
    tier: 'elite',
    health: 5,
    max_health: 10,
    level: null,
    soak_value: null,
    probing_threshold: null,
    current_phase: 1,
    phase_count: null,
    damage_multiplier: null,
    break_bar_current: null,
    break_bar_threshold: null,
    vulnerability_rounds_remaining: null,
    morale: null,
    max_morale: null,
    morale_state: 'steady',
    is_enraged: false,
    is_wall_broken: false,
    active_conditions: [],
    thumbnail_url: '',
    thumbnail_media_url: null,
    current_square: null,
    current_position: null,
    harvest_offers: [],
    mirrors_participant_id: null,
    ...overrides,
  };
}

function makeEncounter(
  participants: Participant[] = [],
  opponents: Opponent[] = []
): EncounterDetail {
  return {
    id: 1,
    scene: 1,
    round_number: 1,
    is_participant: true,
    may_join_after_attack: false,
    is_gm: false,
    objective: null,
    standoff: null,
    gm_standoff: null,
    standoff_summary: null,
    participants,
    opponents,
    current_round_actions: [],
    clashes: [],
    engagement_locks: [],
    marks: [],
    pending_attacks: [],
    created_at: '2026-01-01T00:00:00Z',
    outcome: '',
    completed_at: null,
    escalation_curve_name: null,
    escalation_start_round: null,
    escalation_tick_narration: null,
    forced_escape: false,
    resolution_order: [],
    position_adjacency: [],
    position_nodes: [],
    position_edges: [],
    held_positions: [],
    volatile_objects: [],
    is_lethal: false,
    duel_winner: null,
    surge_beats: [],
  };
}

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------

beforeEach(() => {
  vi.clearAllMocks();
  mockManeuverMutateAsync.mockResolvedValue({ success: true });
  mockUseRegistryDispatch.mockReturnValue({
    mutateAsync: mockManeuverMutateAsync,
    isPending: false,
  });
});

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('CombatantsList', () => {
  it('renders PC rows from participants', () => {
    const encounter = makeEncounter(
      [
        makeParticipant({ id: 1, character_name: 'Aerande' }),
        makeParticipant({ id: 2, character_name: 'Lyris' }),
      ],
      []
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('participant-row-1')).toBeInTheDocument();
    expect(screen.getByTestId('participant-row-2')).toBeInTheDocument();
    expect(screen.getByText('Aerande')).toBeInTheDocument();
    expect(screen.getByText('Lyris')).toBeInTheDocument();
  });

  it('shows companion guard badges on defended participants', () => {
    const encounter = {
      ...makeEncounter([makeParticipant({ id: 1, character_name: 'Aerande' })]),
      companion_orders: [
        {
          companion_id: 7,
          companion_name: 'Ash',
          order_kind: 'defend_ally',
          target_opponent_id: null,
          defending_participant_id: 1,
        },
      ],
    };

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('companion-guard-badge')).toHaveTextContent('Guarded by Ash');
  });

  it('renders NPC rows from opponents', () => {
    const encounter = makeEncounter(
      [],
      [
        makeOpponent({ id: 10, name: 'Bog Knight' }),
        makeOpponent({ id: 11, name: 'Shadow Archer' }),
      ]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('opponent-row-10')).toBeInTheDocument();
    expect(screen.getByTestId('opponent-row-11')).toBeInTheDocument();
    expect(screen.getByText('Bog Knight')).toBeInTheDocument();
    expect(screen.getByText('Shadow Archer')).toBeInTheDocument();
  });

  it('renders an opponent portrait when a thumbnail media URL is present', () => {
    const encounter = makeEncounter(
      [],
      [
        makeOpponent({
          id: 21,
          name: 'Ogre',
          thumbnail_media_url: 'https://media.example/ogre.png',
        }),
      ]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('opponent-row-21');
    const img = within(row).getByRole('img');
    expect(img).toHaveAttribute('src', 'https://media.example/ogre.png');
  });

  it('renders a PC portrait when the primary persona has a thumbnail media URL', () => {
    const encounter = makeEncounter(
      [
        makeParticipant({
          id: 31,
          character_name: 'Aerande',
          thumbnail_media_url: 'https://media.example/aerande.png',
        }),
      ],
      []
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('participant-row-31');
    const img = within(row).getByRole('img');
    expect(img).toHaveAttribute('src', 'https://media.example/aerande.png');
  });

  it('renders an initial-letter avatar for a PC without a thumbnail', () => {
    const encounter = makeEncounter(
      [makeParticipant({ id: 32, character_name: 'Lyris', thumbnail_media_url: null })],
      []
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('participant-row-32');
    expect(within(row).queryByRole('img')).not.toBeInTheDocument();
    expect(within(row).getByText('L')).toBeInTheDocument();
  });

  it('renders an initial-letter avatar for an opponent without a thumbnail', () => {
    const encounter = makeEncounter(
      [],
      [
        makeOpponent({
          id: 22,
          name: 'Wraith',
          thumbnail_media_url: null,
        }),
      ]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('opponent-row-22');
    expect(within(row).queryByRole('img')).not.toBeInTheDocument();
    expect(within(row).getByText('W')).toBeInTheDocument();
  });

  it('NPC rows have destructive styling to distinguish from PCs', () => {
    const encounter = makeEncounter([makeParticipant({ id: 1 })], [makeOpponent({ id: 10 })]);

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const pcRow = screen.getByTestId('participant-row-1');
    const npcRow = screen.getByTestId('opponent-row-10');

    // NPC rows have border-destructive/30 class; PC rows do not
    expect(npcRow.className).toContain('border-destructive');
    expect(pcRow.className).not.toContain('border-destructive');
  });

  it('HP bar shows correct percentage for PC', () => {
    const encounter = makeEncounter([makeParticipant({ id: 1, health: 5, max_health: 10 })], []);

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('participant-row-1');
    // Inside the row there should be a fill bar with width=50%
    const fill = row.querySelector('[style*="width: 50%"]');
    expect(fill).not.toBeNull();
  });

  it('renders empty message when no combatants', () => {
    const encounter = makeEncounter([], []);

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('combatants-empty')).toBeInTheDocument();
  });

  it('collapses content when collapsed=true', () => {
    const encounter = makeEncounter([makeParticipant({ id: 1 })], []);

    render(<CombatantsList encounter={encounter} collapsed={true} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('participant-row-1')).not.toBeInTheDocument();
  });

  it('renders condition badges for a participant with active_conditions', () => {
    const encounter = makeEncounter(
      [
        makeParticipant({
          id: 1,
          active_conditions: [makeCondition({ id: 7, name: 'Bleeding Out' })],
        }) as Participant,
      ],
      []
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('participant-row-1');
    expect(within(row).getByRole('button', { name: /Bleeding Out/i })).toBeInTheDocument();
  });

  it('renders condition badges for an opponent with active_conditions', () => {
    const encounter = makeEncounter(
      [],
      [
        makeOpponent({
          id: 10,
          active_conditions: [makeCondition({ id: 9, name: 'Stunned' })],
        }) as Opponent,
      ]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('opponent-row-10');
    expect(within(row).getByRole('button', { name: /Stunned/i })).toBeInTheDocument();
  });

  it('renders no condition badges when active_conditions is empty', () => {
    const encounter = makeEncounter(
      [makeParticipant({ id: 1, active_conditions: [] }) as Participant],
      []
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('participant-row-1');
    expect(within(row).queryByTestId('condition-row')).not.toBeInTheDocument();
  });

  it('clicking a condition badge dispatches openDeepLink with the condition id', async () => {
    const store = makeStore();
    const user = userEvent.setup();
    const encounter = makeEncounter(
      [
        makeParticipant({
          id: 1,
          active_conditions: [makeCondition({ id: 7, name: 'Bleeding Out' })],
        }) as Participant,
      ],
      []
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper(store) });

    await user.click(screen.getByRole('button', { name: /Bleeding Out/i }));

    expect(store.getState().deepLinkModal.current).toEqual({ modal: 'condition', id: 7 });
  });

  it('renders PersonaAvatar for each combatant', () => {
    const encounter = makeEncounter(
      [makeParticipant({ id: 1, character_name: 'Aerande' })],
      [makeOpponent({ id: 10, name: 'Knight' })]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const avatars = screen.getAllByTestId('persona-avatar');
    expect(avatars.length).toBeGreaterThanOrEqual(2);
  });

  // ---------------------------------------------------------------------------
  // current_position display
  // ---------------------------------------------------------------------------

  it('renders the position name badge for a participant with current_position', () => {
    const encounter = makeEncounter(
      [
        makeParticipant({
          id: 1,
          character_name: 'Aerande',
          current_square: null,
          current_position: { id: 3, name: 'Flank' },
        }),
      ],
      []
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('participant-row-1');
    expect(within(row).getByTestId('position-badge')).toBeInTheDocument();
    expect(within(row).getByText('Flank')).toBeInTheDocument();
  });

  it('renders no position badge for a participant with current_position null', () => {
    const encounter = makeEncounter(
      [makeParticipant({ id: 1, character_name: 'Aerande', current_position: null })],
      []
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('participant-row-1');
    expect(within(row).queryByTestId('position-badge')).not.toBeInTheDocument();
  });

  it('renders the position name badge for an opponent with current_position', () => {
    const encounter = makeEncounter(
      [],
      [
        makeOpponent({
          id: 10,
          name: 'Bog Knight',
          current_square: null,
          current_position: { id: 5, name: 'Center' },
        }),
      ]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('opponent-row-10');
    expect(within(row).getByTestId('position-badge')).toBeInTheDocument();
    expect(within(row).getByText('Center')).toBeInTheDocument();
  });

  it('renders no position badge for an opponent with current_position null', () => {
    const encounter = makeEncounter(
      [],
      [makeOpponent({ id: 10, name: 'Bog Knight', current_position: null })]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('opponent-row-10');
    expect(within(row).queryByTestId('position-badge')).not.toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // Opponent click-menu — Taunt/Demoralize/Parley (#3381)
  // ---------------------------------------------------------------------------

  describe('opponent click-menu', () => {
    it('renders a menu trigger when canDeclareManeuvers and characterId are provided', () => {
      const encounter = makeEncounter([], [makeOpponent({ id: 10, name: 'Bog Knight' })]);

      render(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={true} />, {
        wrapper: createWrapper(),
      });

      expect(screen.getByTestId('opponent-menu-trigger-10')).toBeInTheDocument();
    });

    it('does not render a menu trigger when canDeclareManeuvers is false (GM/observer)', () => {
      const encounter = makeEncounter([], [makeOpponent({ id: 10, name: 'Bog Knight' })]);

      render(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={false} />, {
        wrapper: createWrapper(),
      });

      expect(screen.queryByTestId('opponent-menu-trigger-10')).not.toBeInTheDocument();
    });

    it('does not render a menu trigger without a characterId', () => {
      const encounter = makeEncounter([], [makeOpponent({ id: 10, name: 'Bog Knight' })]);

      render(<CombatantsList encounter={encounter} canDeclareManeuvers={true} />, {
        wrapper: createWrapper(),
      });

      expect(screen.queryByTestId('opponent-menu-trigger-10')).not.toBeInTheDocument();
    });

    it.each([
      ['taunt', 'Taunt'],
      ['combat_demoralize', 'Demoralize'],
      ['combat_parley', 'Parley'],
      ['combat_mark', 'Mark'],
    ] as const)('%s dispatches with the opponent_id kwarg', async (registryKey, label) => {
      const user = userEvent.setup();
      const encounter = makeEncounter([], [makeOpponent({ id: 10, name: 'Bog Knight' })]);

      render(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={true} />, {
        wrapper: createWrapper(),
      });

      await user.click(screen.getByTestId('opponent-menu-trigger-10'));
      await user.click(await screen.findByTestId(`opponent-${registryKey}-10`));

      expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
        registryKey,
        kwargs: { opponent_id: 10, labels: { opponent_id: 'Bog Knight' } },
      });
      void label;
    });

    it('tags the maneuvers a compulsion judges with their difficulty word, and not Mark', async () => {
      const user = userEvent.setup();
      const encounter = makeEncounter([], [makeOpponent({ id: 10, name: 'Bog Knight' })]);
      const compulsion = {
        condition_name: 'Berserk',
        wants_label: 'Attack an opponent',
        attack_target_name: 'Bandit Captain',
        check_name: 'Resist compulsion',
        wants: 'attack_opponent',
        forced_burn_bands: [],
        resonance_name: null,
        break_free_mode: 'none',
        break_free_check_name: null,
        break_free_card: null,
        against: [
          {
            action_key: 'parley',
            label: 'parley',
            forbidden: true,
            check_card: checkCardFixture({ difficulty_word: 'Daunting', rank_gap: -3 }),
          },
          {
            action_key: 'taunt',
            label: 'taunt',
            forbidden: false,
            check_card: checkCardFixture(),
          },
        ],
      };

      render(
        <CombatantsList
          encounter={encounter}
          characterId={7}
          canDeclareManeuvers={true}
          compulsion={compulsion}
        />,
        { wrapper: createWrapper() }
      );

      await user.click(screen.getByTestId('opponent-menu-trigger-10'));
      expect(await screen.findByTestId('opponent-combat_parley-10')).toHaveTextContent(
        'ParleyForbiddenDaunting(−3)'
      );
      expect(screen.getByTestId('opponent-taunt-10')).toHaveTextContent('TauntHard(−1)');
      expect(screen.getByTestId('opponent-combat_mark-10')).toHaveTextContent(/^Mark$/);
      expect(screen.getByTestId('opponent-combat_demoralize-10')).toHaveTextContent(/^Demoralize$/);
    });

    it('pins the component-to-dispatch contract: taunting an opponent sends opponent_id only', async () => {
      const user = userEvent.setup();
      const encounter = makeEncounter(
        [makeParticipant({ id: 1, character_sheet_id: 7 })],
        [makeOpponent({ id: 10, name: 'Bog Knight' })]
      );

      render(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={true} />, {
        wrapper: createWrapper(),
      });

      await user.click(screen.getByTestId('opponent-menu-trigger-10'));
      await user.click(await screen.findByTestId('opponent-taunt-10'));

      expect(mockManeuverMutateAsync).toHaveBeenCalledTimes(1);
      expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
        registryKey: 'taunt',
        kwargs: { opponent_id: 10, labels: { opponent_id: 'Bog Knight' } },
      });
    });

    it('shows a toast (not a crash) when a maneuver dispatch fails', async () => {
      const user = userEvent.setup();
      mockManeuverMutateAsync.mockResolvedValueOnce({
        success: false,
        message: 'Too far away to taunt.',
      });
      const encounter = makeEncounter([], [makeOpponent({ id: 10, name: 'Bog Knight' })]);

      render(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={true} />, {
        wrapper: createWrapper(),
      });

      await user.click(screen.getByTestId('opponent-menu-trigger-10'));
      await user.click(await screen.findByTestId('opponent-taunt-10'));

      await waitFor(() => {
        expect(toastErrorMock).toHaveBeenCalledWith('Too far away to taunt.');
      });
      // No crash — the row is still rendered.
      expect(screen.getByTestId('opponent-row-10')).toBeInTheDocument();
    });

    // Engagement lock menu items (#2020/#3447) — the web half #3396 deferred.

    it('Engage dispatches combat_engage with the opponent_id kwarg', async () => {
      const user = userEvent.setup();
      const encounter = makeEncounter([], [makeOpponent({ id: 10, name: 'Bog Knight' })]);

      render(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={true} />, {
        wrapper: createWrapper(),
      });

      await user.click(screen.getByTestId('opponent-menu-trigger-10'));
      await user.click(await screen.findByTestId('opponent-combat_engage-10'));

      expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
        registryKey: 'combat_engage',
        kwargs: { opponent_id: 10, labels: { opponent_id: 'Bog Knight' } },
      });
    });

    it('hides Engage on an opponent already locked to someone', async () => {
      const user = userEvent.setup();
      const encounter: EncounterDetail = {
        ...makeEncounter(
          [makeParticipant({ id: 1, character_name: 'Aerande' })],
          [makeOpponent({ id: 10, name: 'Bog Knight' })]
        ),
        engagement_locks: [
          {
            id: 1,
            opponent_id: 10,
            participant_id: 1,
            status: 'active',
            initiated_by: 'pc_challenge',
            started_round: 1,
          },
        ],
      };

      render(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={true} />, {
        wrapper: createWrapper(),
      });

      await user.click(screen.getByTestId('opponent-menu-trigger-10'));
      await screen.findByTestId('opponent-taunt-10');
      expect(screen.queryByTestId('opponent-combat_engage-10')).not.toBeInTheDocument();
      expect(screen.queryByTestId('opponent-combat_disengage-10')).not.toBeInTheDocument();
    });

    it('shows Disengage only when the viewer holds the lock, and dispatches it', async () => {
      const user = userEvent.setup();
      const encounter: EncounterDetail = {
        ...makeEncounter(
          [makeParticipant({ id: 1, character_name: 'Aerande', character_sheet_id: 7 })],
          [makeOpponent({ id: 10, name: 'Bog Knight' })]
        ),
        engagement_locks: [
          {
            id: 1,
            opponent_id: 10,
            participant_id: 1,
            status: 'active',
            initiated_by: 'pc_challenge',
            started_round: 1,
          },
        ],
      };

      render(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={true} />, {
        wrapper: createWrapper(),
      });

      await user.click(screen.getByTestId('opponent-menu-trigger-10'));
      await user.click(await screen.findByTestId('opponent-combat_disengage-10'));

      expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
        registryKey: 'combat_disengage',
        kwargs: { opponent_id: 10, labels: { opponent_id: 'Bog Knight' } },
      });
      expect(screen.queryByTestId('opponent-combat_engage-10')).not.toBeInTheDocument();
    });
  });

  // ---------------------------------------------------------------------------
  // engagement_locks display (#3386) — read-only visibility badge
  // ---------------------------------------------------------------------------

  it('renders a "Locked: <PC name>" badge on an opponent named by an active engagement lock', () => {
    const encounter: EncounterDetail = {
      ...makeEncounter(
        [makeParticipant({ id: 1, character_name: 'Aerande' })],
        [makeOpponent({ id: 10, name: 'Bog Knight' })]
      ),
      engagement_locks: [
        {
          id: 1,
          opponent_id: 10,
          participant_id: 1,
          status: 'active',
          initiated_by: 'pc_challenge',
          started_round: 1,
        },
      ],
    };

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('opponent-row-10');
    expect(within(row).getByTestId('engagement-lock-badge')).toHaveTextContent('Aerande');
  });

  it('renders a "Locked: <opponent name>" badge on the PC row of an active engagement lock', () => {
    const encounter: EncounterDetail = {
      ...makeEncounter(
        [makeParticipant({ id: 1, character_name: 'Aerande' })],
        [makeOpponent({ id: 10, name: 'Bog Knight' })]
      ),
      engagement_locks: [
        {
          id: 1,
          opponent_id: 10,
          participant_id: 1,
          status: 'active',
          initiated_by: 'pc_challenge',
          started_round: 1,
        },
      ],
    };

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('participant-row-1');
    expect(within(row).getByTestId('engagement-lock-badge')).toHaveTextContent('Bog Knight');
  });

  it('renders no engagement-lock badge when engagement_locks is empty', () => {
    const encounter = makeEncounter(
      [makeParticipant({ id: 1, character_name: 'Aerande' })],
      [makeOpponent({ id: 10, name: 'Bog Knight' })]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const row = screen.getByTestId('opponent-row-10');
    expect(within(row).queryByTestId('engagement-lock-badge')).not.toBeInTheDocument();
    const pcRow = screen.getByTestId('participant-row-1');
    expect(within(pcRow).queryByTestId('engagement-lock-badge')).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Mark badge (#4603)
// ---------------------------------------------------------------------------

describe('mark badge (#4603)', () => {
  const mira = makeParticipant({ id: 1, character_name: 'Mira' });
  const tomas = makeParticipant({ id: 2, character_name: 'Tomas' });
  const captain = makeOpponent({ id: 10, name: 'Captain' });
  const sergeant = makeOpponent({ id: 11, name: 'Sergeant' });

  function withMarks(
    participants: Participant[],
    opponents: Opponent[],
    marks: CombatMark[]
  ): EncounterDetail {
    return { ...makeEncounter(participants, opponents), marks };
  }

  it('shows "Marked by <name>" on the marked opponent row', () => {
    const encounter = withMarks(
      [mira],
      [captain, sergeant],
      [{ id: 5, participant_id: 1, opponent_id: 10, round_number: 1 }]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    expect(
      within(screen.getByTestId('opponent-row-10')).getByTestId('mark-badge')
    ).toHaveTextContent('Marked by Mira');
    expect(
      within(screen.getByTestId('opponent-row-11')).queryByTestId('mark-badge')
    ).not.toBeInTheDocument();
  });

  it('shows one badge per marker', () => {
    const encounter = withMarks(
      [mira, tomas],
      [captain],
      [
        { id: 5, participant_id: 1, opponent_id: 10, round_number: 1 },
        { id: 6, participant_id: 2, opponent_id: 10, round_number: 1 },
      ]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const badges = within(screen.getByTestId('opponent-row-10')).getAllByTestId('mark-badge');
    expect(badges.map((b) => b.textContent)).toEqual(['Marked by Mira', 'Marked by Tomas']);
    // The badges sit in their own wrapping row, not beside the name.
    const container = within(screen.getByTestId('opponent-row-10')).getByTestId('mark-badges');
    expect(container).toContainElement(badges[0]);
  });

  it('shows the badge to a GM who has no menu', () => {
    const encounter = withMarks(
      [mira],
      [captain],
      [{ id: 5, participant_id: 1, opponent_id: 10, round_number: 1 }]
    );

    render(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={false} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('mark-badge')).toHaveTextContent('Marked by Mira');
    expect(screen.queryByTestId('opponent-menu-trigger-10')).not.toBeInTheDocument();
  });

  it('moves the badge when the mark moves', () => {
    const first = withMarks(
      [mira],
      [captain, sergeant],
      [{ id: 5, participant_id: 1, opponent_id: 10, round_number: 1 }]
    );
    const moved = withMarks(
      [mira],
      [captain, sergeant],
      [{ id: 5, participant_id: 1, opponent_id: 11, round_number: 1 }]
    );

    const { rerender } = render(<CombatantsList encounter={first} />, {
      wrapper: createWrapper(),
    });
    rerender(<CombatantsList encounter={moved} />);

    expect(
      within(screen.getByTestId('opponent-row-10')).queryByTestId('mark-badge')
    ).not.toBeInTheDocument();
    expect(within(screen.getByTestId('opponent-row-11')).getAllByTestId('mark-badge')).toHaveLength(
      1
    );
  });

  it('renders no badge for a marker it cannot name', () => {
    const encounter = withMarks(
      [mira],
      [captain],
      [{ id: 5, participant_id: 99, opponent_id: 10, round_number: 1 }]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('mark-badge')).toBeNull();
  });

  it('renders no badge when the payload has no marks field', () => {
    const { marks: _marks, ...withoutMarks } = makeEncounter([mira], [captain]);

    render(<CombatantsList encounter={withoutMarks} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('mark-badge')).toBeNull();
  });
});

// ---------------------------------------------------------------------------
// opponent state badges (#3552) - phase/enrage/wall-broken + GM boss chips
// ---------------------------------------------------------------------------

describe('opponent state badges (#3552)', () => {
  it('renders nothing for a calm phase-one opponent', () => {
    const encounter = makeEncounter([], [makeOpponent()]);

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('phase-badge')).toBeNull();
    expect(screen.queryByTestId('enraged-badge')).toBeNull();
    expect(screen.queryByTestId('wall-broken-badge')).toBeNull();
    expect(screen.queryByTestId('gm-boss-state')).toBeNull();
  });

  it('shows phase, enraged and wall-broken badges from public state', () => {
    const encounter = makeEncounter(
      [],
      [makeOpponent({ current_phase: 2, is_enraged: true, is_wall_broken: true })]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('phase-badge')).toHaveTextContent('Phase 2');
    expect(screen.getByTestId('enraged-badge')).toHaveTextContent('Enraged');
    expect(screen.getByTestId('wall-broken-badge')).toHaveTextContent('Wall broken');
  });

  it('shows the GM chip row only when GM fields are present', () => {
    const encounter = makeEncounter(
      [],
      [
        makeOpponent({
          tier: 'boss',
          current_phase: 2,
          phase_count: 3,
          break_bar_current: 4,
          break_bar_threshold: 12,
          morale: 40,
          max_morale: 100,
          morale_state: 'falter',
          damage_multiplier: '1.50',
        }),
      ]
    );

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    const chips = screen.getByTestId('gm-boss-state');
    expect(chips).toHaveTextContent('Phase 2/3');
    expect(chips).toHaveTextContent('Wall 4/12');
    expect(chips).toHaveTextContent('Morale 40/100');
    expect(chips).toHaveTextContent('Falter');
    expect(chips).toHaveTextContent('x1.50');
  });
});

describe('opponent morale state chips (#4147)', () => {
  it('shows Faltering to a player with no morale number', () => {
    const encounter = makeEncounter([], [makeOpponent({ morale_state: 'falter' })]);

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('morale-state-chip')).toHaveTextContent('Faltering');
    expect(screen.queryByTestId('gm-boss-state')).toBeNull();
    expect(document.body.textContent).not.toMatch(/morale/i);
  });

  it('shows Broken for a broken opponent', () => {
    const encounter = makeEncounter([], [makeOpponent({ morale_state: 'break' })]);

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('morale-state-chip')).toHaveTextContent('Broken');
  });

  it('shows no chip for a steady opponent', () => {
    const encounter = makeEncounter([], [makeOpponent({ morale_state: 'steady' })]);

    render(<CombatantsList encounter={encounter} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('morale-state-chip')).toBeNull();
  });
});

describe('ally taunt menu', () => {
  const aerande = makeParticipant({ id: 1, character_sheet_id: 7, character_name: 'Aerande' });
  const kira = makeParticipant({ id: 2, character_sheet_id: 8, character_name: 'Kira' });

  it('pins the component-to-dispatch contract: taunting an ally sends the ally participant id only', async () => {
    const user = userEvent.setup();
    const encounter = makeEncounter([aerande, kira], [makeOpponent({ id: 10 })]);

    render(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={true} />, {
      wrapper: createWrapper(),
    });

    await user.click(screen.getByTestId('participant-menu-trigger-2'));
    await user.click(await screen.findByTestId('participant-taunt-2'));

    expect(mockManeuverMutateAsync).toHaveBeenCalledTimes(1);
    expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
      registryKey: 'taunt',
      kwargs: { ally_participant_id: 2, labels: { ally_participant_id: 'Kira' } },
    });
  });

  it('offers no menu on the viewer, on an inactive ally, or without maneuver rights', () => {
    const fled = makeParticipant({ id: 3, character_sheet_id: 9, status: 'fled' });
    const encounter = makeEncounter([aerande, kira, fled], []);

    const { rerender } = render(
      <CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={true} />,
      { wrapper: createWrapper() }
    );
    expect(screen.queryByTestId('participant-menu-trigger-1')).not.toBeInTheDocument();
    expect(screen.queryByTestId('participant-menu-trigger-3')).not.toBeInTheDocument();
    expect(screen.getByTestId('participant-menu-trigger-2')).toBeInTheDocument();

    rerender(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={false} />);
    expect(screen.queryByTestId('participant-menu-trigger-2')).not.toBeInTheDocument();
  });

  it('shows a toast when the ally taunt is refused', async () => {
    const user = userEvent.setup();
    mockManeuverMutateAsync.mockResolvedValueOnce({
      success: false,
      message: 'Cannot taunt yourself.',
    });
    const encounter = makeEncounter([aerande, kira], []);

    render(<CombatantsList encounter={encounter} characterId={7} canDeclareManeuvers={true} />, {
      wrapper: createWrapper(),
    });

    await user.click(screen.getByTestId('participant-menu-trigger-2'));
    await user.click(await screen.findByTestId('participant-taunt-2'));

    await waitFor(() => {
      expect(toastErrorMock).toHaveBeenCalledWith('Cannot taunt yourself.');
    });
  });

  it('offers Harvest on a slain foe the viewer perceives Primum on', async () => {
    const user = userEvent.setup();
    mockHarvestMutateAsync.mockResolvedValue({
      success: true,
      message: 'Success. You draw out 1 Fire Primum (Common).',
      data: { remaining_line: 'Nothing more can be drawn from Mire Knight.' },
    });
    const offer = {
      substance_id: 3,
      substance_name: 'fire',
      source: 'creature',
      opponent_id: 10,
      opponent_name: 'Mire Knight',
      step_name: 'Rich',
      check_name: 'Harvesting',
      ap_cost: 2,
      thread_bonus: 0,
      thread_gift_name: '',
      character_id: 7,
    };
    const encounter = makeEncounter(
      [],
      [makeOpponent({ id: 10, harvest_offers: [offer] }), makeOpponent({ id: 11 })]
    );

    render(<CombatantsList encounter={encounter} characterId={7} />, { wrapper: createWrapper() });

    const row = within(screen.getByTestId('opponent-row-10'));
    expect(row.getByText('You sense fire Primum in its remains.')).toBeInTheDocument();
    expect(row.getByText('Check: Harvesting')).toBeInTheDocument();
    expect(row.getByText('Costs 2 AP')).toBeInTheDocument();
    expect(within(screen.getByTestId('opponent-row-11')).queryByText('Harvest')).toBeNull();
    const invalidate = vi.spyOn(QueryClient.prototype, 'invalidateQueries');
    await user.click(row.getByText('Harvest'));

    expect(
      await row.findByText('Success. You draw out 1 Fire Primum (Common).')
    ).toBeInTheDocument();
    expect(row.getByText('Nothing more can be drawn from Mire Knight.')).toBeInTheDocument();
    expect(invalidate).toHaveBeenCalledWith({ queryKey: combatKeys.encounter(1) });
    invalidate.mockRestore();
  });
});
