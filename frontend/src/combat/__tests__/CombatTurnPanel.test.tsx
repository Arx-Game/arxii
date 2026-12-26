/**
 * Tests for CombatTurnPanel — Phase 7 scaffold + Phase 8 section composition.
 *
 * Mocks:
 * - @/combat/queries (useCombatEncounter, useAvailableCombos, useUpgradeCombo,
 *   useDispatchPlayerAction)
 * - @/scenes/actionQueries (fetchAvailableActions)
 * - @tanstack/react-query (useQuery — for the inline available-actions query)
 * - Section stubs: YourTurn, ResonanceBudget, VitalPools, CombatantsList,
 *   ActiveState, RoundFlow — to isolate panel smoke tests
 * - @/actions/ActionDeclarationCard (stub to keep tests fast)
 * - @/magic/queries (useCharacterResonances, useCharacterAnima)
 * - @/components/PersonaAvatar (stub)
 */

import { act, render, screen, within, fireEvent } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi, beforeEach } from 'vitest';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { Provider } from 'react-redux';

// ---------------------------------------------------------------------------
// Module mocks — hoisted before imports
// ---------------------------------------------------------------------------

vi.mock('@/combat/queries', () => ({
  useCombatEncounter: vi.fn(),
  useAvailableCombos: vi.fn(),
  useRallyResonances: vi.fn(() => ({ data: undefined })),
  useUpgradeCombo: vi.fn(),
  useDispatchPlayerAction: vi.fn(),
  useRegistryDispatch: vi.fn(() => ({ mutateAsync: vi.fn(), isPending: false })),
  useAvailableActions: vi.fn().mockReturnValue({
    data: [],
    isLoading: false,
    isError: false,
  }),
  useConsequenceOutcomes: vi.fn().mockReturnValue({
    data: [],
    isLoading: false,
    isError: false,
  }),
  useEndEncounter: vi.fn(),
  useJoinMutation: vi.fn().mockReturnValue({ mutate: vi.fn(), isPending: false }),
  useLeaveMutation: vi.fn().mockReturnValue({ mutate: vi.fn(), isPending: false }),
  combatKeys: {
    all: ['combat'],
    encounter: (id: number) => ['combat', 'encounter', id],
    combos: (id: number) => ['combat', 'combos', id],
    consequenceOutcomes: (params: Record<string, unknown>) => [
      'combat',
      'consequence-outcomes',
      params,
    ],
  },
}));

vi.mock('@/scenes/actionQueries', () => ({
  fetchAvailableActions: vi.fn(),
  fetchPeopleHere: vi.fn(() => Promise.resolve([])),
  peopleHereKeys: { forCharacter: (characterId: number) => ['people-here', characterId] },
}));

// Stub magic hooks used by rail sections
vi.mock('@/magic/queries', () => ({
  useCharacterResonances: vi.fn().mockReturnValue({
    data: [],
    isLoading: false,
    isError: false,
  }),
  useCharacterAnima: vi.fn().mockReturnValue({
    data: null,
    isLoading: false,
  }),
  useApplicablePulls: vi.fn().mockReturnValue({ data: [], isLoading: false }),
  // KindledResonancesPanel: nothing to show unless a test says so.
  useKindledResonances: vi.fn().mockReturnValue({ data: undefined, refetch: vi.fn() }),
  // WonOverRows' bind form (closed in these tests).
  useCharacterGifts: vi.fn().mockReturnValue({ data: [], isLoading: false }),
  useTechnique: vi.fn().mockReturnValue({ data: undefined, isLoading: false }),
  useThreads: vi.fn().mockReturnValue({ data: [], isLoading: false }),
  // AudereOfferGate hooks — no pending offers in panel smoke tests.
  usePendingAudereOffers: vi.fn().mockReturnValue({ data: undefined, isLoading: false }),
  useRespondToAudere: vi.fn().mockReturnValue({ mutate: vi.fn(), isPending: false }),
  // AudereMajoraOfferGate hooks — no pending crossing offers in panel smoke tests.
  usePendingAudereMajoraOffers: vi.fn().mockReturnValue({ data: undefined, isLoading: false }),
  useRespondToAudereMajora: vi.fn().mockReturnValue({ mutate: vi.fn(), isPending: false }),
  // UltimateRevealGate hooks — no reveal/readied/deferred-death in panel smoke tests (#4098).
  useAudereUltimates: vi.fn().mockReturnValue({ data: undefined, isLoading: false }),
  useChooseUltimate: vi.fn().mockReturnValue({
    mutate: vi.fn(),
    reset: vi.fn(),
    isPending: false,
    isError: false,
  }),
}));

vi.mock('@/companions/queries', async () => {
  const actual =
    await vi.importActual<typeof import('@/companions/queries')>('@/companions/queries');
  return {
    ...actual,
    useCompanionArchetypes: vi.fn().mockReturnValue({ data: [], isLoading: false }),
  };
});

// Stub PersonaAvatar to avoid color computation in section tests
// The viewer's own faces: a stored roll is theirs when its roller_persona_id is one of these.
vi.mock('@/checks/useViewerPersonaIds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/checks/useViewerPersonaIds')>()),
  useViewerPersonaIds: () => new Set([500]),
}));

vi.mock('@/components/PersonaAvatar', () => ({
  PersonaAvatar: ({ source }: { source: { name: string } }) => (
    <span data-testid="persona-avatar">{source.name[0]?.toUpperCase()}</span>
  ),
}));

// Stub YourTurn to prevent full render complexity
vi.mock('../sections/YourTurn', () => ({
  YourTurn: ({ encounterId, roundNumber }: { encounterId: number; roundNumber: number }) => (
    <div data-testid="your-turn-stub">
      YourTurn enc={encounterId} round={roundNumber}
    </div>
  ),
}));

// Stub ActionDeclarationCard
vi.mock('@/actions/ActionDeclarationCard', () => ({
  ActionDeclarationCard: () => <div data-testid="action-declaration-card-stub" />,
}));

// Stub ConditionBadge — the real one dispatches to Redux (no Provider here).
vi.mock('../components/ConditionBadge', () => ({
  ConditionBadge: ({ condition }: { condition: { id: number; name: string } }) => (
    <span data-testid={`condition-badge-stub-${condition.id}`}>{condition.name}</span>
  ),
}));

import * as combatQueries from '@/combat/queries';
import * as magicQueries from '@/magic/queries';
import { DEFAULT_PLAY_PREFERENCES, savePlayPreferences } from '@/game/playPreferences';
import { store } from '@/store/store';
import { dismissRoulette, enqueueRoulette, setRouletteLanded } from '@/store/rouletteSlice';
import type { CheckWheelPayload } from '@/checks/types';
import { CombatTurnPanel } from '../CombatTurnPanel';
import type { EncounterDetail, Opponent, Participant } from '../types';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <Provider store={store}>
        <QueryClientProvider client={queryClient}>
          <MemoryRouter>{children}</MemoryRouter>
        </QueryClientProvider>
      </Provider>
    );
  };
}

const mockedUseCombatEncounter = combatQueries.useCombatEncounter as ReturnType<typeof vi.fn>;

function mockEncounter(overrides?: Partial<EncounterDetail>) {
  const encounter: EncounterDetail = {
    id: 1,
    scene: 1,
    round_number: 1,
    is_participant: true,
    is_gm: false,
    objective: null,
    standoff: null,
    gm_standoff: null,
    standoff_summary: null,
    participants: [],
    opponents: [],
    current_round_actions: [],
    clashes: [],
    engagement_locks: [],
    marks: [],
    pending_attacks: [],
    created_at: '2026-05-24T00:00:00Z',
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
    waiting_for: [],
    ...overrides,
  };
  mockedUseCombatEncounter.mockReturnValue({
    data: encounter,
    isLoading: false,
    isError: false,
  });
  return encounter;
}

/**
 * Viewer participant fixture. The viewer's own row is matched by character_sheet_id
 * (= the characterSheetId prop passed in these tests), not by health presence. (#918)
 */
function makeParticipant(overrides: Partial<Participant> = {}): Participant {
  return {
    id: 1,
    character_sheet_id: 100,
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

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------

beforeEach(() => {
  vi.clearAllMocks();
  (combatQueries.useAvailableActions as ReturnType<typeof vi.fn>).mockReturnValue({
    data: [],
    isLoading: false,
    isError: false,
  });
  (combatQueries.useAvailableCombos as ReturnType<typeof vi.fn>).mockReturnValue({
    data: [],
    isLoading: false,
  });
  (combatQueries.useUpgradeCombo as ReturnType<typeof vi.fn>).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  });
  (combatQueries.useDispatchPlayerAction as ReturnType<typeof vi.fn>).mockReturnValue({
    mutateAsync: vi.fn().mockResolvedValue({}),
    isPending: false,
  });
  (combatQueries.useEndEncounter as ReturnType<typeof vi.fn>).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  });
  (combatQueries.useJoinMutation as ReturnType<typeof vi.fn>).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  });
  (combatQueries.useLeaveMutation as ReturnType<typeof vi.fn>).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  });
});

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('CombatTurnPanel — render smoke', () => {
  it('renders loading state while encounter is loading', () => {
    mockedUseCombatEncounter.mockReturnValue({
      data: undefined,
      isLoading: true,
      isError: false,
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('combat-panel-loading')).toBeInTheDocument();
  });

  it('renders error state when encounter fails to load', () => {
    mockedUseCombatEncounter.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('combat-panel-error')).toBeInTheDocument();
  });

  it('renders the panel with header and YourTurn stub when participant', () => {
    mockEncounter({ round_number: 3, is_participant: true });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('combat-turn-panel')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Round 3' })).toBeInTheDocument();
    expect(screen.getByTestId('your-turn-stub')).toBeInTheDocument();
  });

  it('shows observer badge and no YourTurn when not a participant', () => {
    mockEncounter({ is_participant: false });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByText(/Observer/i)).toBeInTheDocument();
    expect(screen.queryByTestId('your-turn-stub')).not.toBeInTheDocument();
  });

  it('shows the threat strip to observers without buttons (#3572)', () => {
    mockEncounter({
      is_participant: false,
      pending_attacks: [
        {
          id: 1,
          opponent_id: 10,
          opponent_name: 'Ogre',
          target_participant_id: 5,
          target_name: 'Kira',
          declared_round: 1,
          resolves_round: 3,
          rounds_until_landing: 1,
          downgrades: 0,
          called_out: false,
          damage_scale: 1,
          cancelled: false,
          attack_name: 'Strike',
          covered_position_id: null,
          covered_position_name: null,
        },
      ],
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('pending-attack-1')).toBeInTheDocument();
    expect(screen.queryByTestId('pending-attack-guard-1')).toBeNull();
    expect(screen.queryByTestId('pending-attack-strike-1')).toBeNull();
  });

  it('passes encounterId and roundNumber to YourTurn stub', () => {
    mockEncounter({ id: 7, round_number: 5, is_participant: true });

    render(<CombatTurnPanel encounterId={7} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('your-turn-stub')).toHaveTextContent('enc=7');
    expect(screen.getByTestId('your-turn-stub')).toHaveTextContent('round=5');
  });
});

describe('CombatTurnPanel: a paused fight says whom it waits for (#5770)', () => {
  function renderPanel() {
    render(
      <CombatTurnPanel
        encounterId={1}
        characterId={42}
        characterSheetId={100}
        onPositionShapeChange={vi.fn()}
      />,
      { wrapper: createWrapper() }
    );
  }

  it.each([
    [['Bram'], 'The fight is paused. The fight waits for Bram.'],
    [['Bram', 'Orla'], 'The fight is paused. The fight waits for Bram and Orla.'],
    [['Bram', 'Orla', 'Wynn'], 'The fight is paused. The fight waits for Bram, Orla, and Wynn.'],
    [[], 'The fight is paused.'],
  ])('waiting for %j', (waiting_for, words) => {
    mockEncounter({ is_paused: true, waiting_for });
    renderPanel();
    expect(screen.getByTestId('pause-notice')).toHaveTextContent(words);
    expect(screen.getByTestId('pause-notice').textContent).toBe(words);
  });

  it('says nothing while the fight is not paused', () => {
    mockEncounter({ is_paused: false, waiting_for: [] });
    renderPanel();
    expect(screen.queryByTestId('pause-notice')).toBeNull();
  });
});

describe('CombatTurnPanel — Phase 8 rail sections', () => {
  it('shows only the standoff card, no round sections, while a standoff is open', () => {
    mockEncounter({
      round_number: 0,
      is_participant: true,
      standoff: {
        place: '',
        groups: [],
        approaches: [],
        terms: [],
        angles: [],
        shared_angles: [],
        display_techniques: [],
      },
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    const panel = screen.getByTestId('combat-turn-panel');
    expect(within(panel).getByTestId('standoff-card')).toBeInTheDocument();
    expect(within(panel).queryByText(/Round 0/)).toBeNull();
    expect(within(panel).getAllByText('Standoff').length).toBeGreaterThan(0);
    expect(within(panel).queryByTestId('your-turn-stub')).toBeNull();
    expect(within(panel).queryByTestId('vital-pools-section')).toBeNull();
    expect(within(panel).queryByTestId('combatants-list-section')).toBeNull();
    expect(within(panel).queryByTestId('round-flow-section')).toBeNull();
  });

  it('shows the standoff summary and Standoff header to an onlooker', () => {
    mockEncounter({
      round_number: 0,
      is_participant: false,
      standoff_summary: {
        place: 'the Corle gate',
        participants: ['Aubrin Rennick'],
        groups: [
          {
            group_id: 1,
            name: 'Sellswords',
            member_count: 6,
            state: 'open',
            morale_state: 'steady',
            emboldened: false,
          },
        ],
      },
    });
    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });
    const panel = screen.getByTestId('combat-turn-panel');
    expect(within(panel).getByTestId('standoff-summary-card')).toBeInTheDocument();
    expect(within(panel).getByRole('heading', { name: 'Standoff' })).toBeInTheDocument();
    expect(within(panel).queryByText(/Round 0/)).toBeNull();
    expect(within(panel).getByText('Observer')).toBeInTheDocument();
  });

  it('renders all six sections in spec order', () => {
    mockEncounter({ is_participant: true });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    const panel = screen.getByTestId('combat-turn-panel');

    // All section testids must be present
    expect(within(panel).getByTestId('your-turn-stub')).toBeInTheDocument();
    expect(within(panel).getByTestId('resonance-budget-section')).toBeInTheDocument();
    expect(within(panel).getByTestId('vital-pools-section')).toBeInTheDocument();
    expect(within(panel).getByTestId('combatants-list-section')).toBeInTheDocument();
    expect(within(panel).getByTestId('active-state-section')).toBeInTheDocument();
    expect(within(panel).getByTestId('round-flow-section')).toBeInTheDocument();
  });

  it('sections appear in the correct top-to-bottom DOM order', () => {
    mockEncounter({ is_participant: true });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    const panel = screen.getByTestId('combat-turn-panel');
    const allChildren = Array.from(panel.querySelectorAll('[data-testid]'));
    const sectionOrder = allChildren
      .map((el) => el.getAttribute('data-testid'))
      .filter((id) =>
        [
          'your-turn-stub',
          'resonance-budget-section',
          'vital-pools-section',
          'combatants-list-section',
          'active-state-section',
          'round-flow-section',
        ].includes(id ?? '')
      );

    expect(sectionOrder).toEqual([
      'your-turn-stub',
      'resonance-budget-section',
      'vital-pools-section',
      'combatants-list-section',
      'active-state-section',
      'round-flow-section',
    ]);
  });

  it('shows the Audere active strip from audere_state whatever the condition is called', () => {
    // Staff renamed the Audere condition; the server still reports audere_state (#4739).
    mockEncounter({
      is_participant: true,
      participants: [
        makeParticipant({
          audere_state: 'audere',
          active_conditions: [
            { id: 7, name: 'Breakthrough', display_priority: 10 } as unknown as {
              [key: string]: unknown;
            },
          ],
        }),
      ],
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('audere-active-strip')).toHaveTextContent(/^Audere$/);
  });

  it('labels the strip Audere Majora during Audere Majora', () => {
    mockEncounter({
      is_participant: true,
      participants: [makeParticipant({ audere_state: 'audere_majora' })],
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('audere-active-strip')).toHaveTextContent('Audere Majora');
  });

  it('does not show the strip for a condition merely named Audere', () => {
    mockEncounter({
      is_participant: true,
      participants: [
        makeParticipant({
          audere_state: null,
          active_conditions: [
            { id: 7, name: 'Audere', display_priority: 10 } as unknown as {
              [key: string]: unknown;
            },
          ],
        }),
      ],
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('audere-active-strip')).not.toBeInTheDocument();
  });

  it('hides the Audere active strip when no Audere condition is active', () => {
    mockEncounter({
      is_participant: true,
      participants: [
        makeParticipant({
          active_conditions: [
            { id: 8, name: 'Bleeding Out', display_priority: 5 } as unknown as {
              [key: string]: unknown;
            },
          ],
        }),
      ],
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('audere-active-strip')).not.toBeInTheDocument();
  });

  it('keys the Audere strip off the viewer own row, not the first participant', () => {
    // A non-viewer participant listed first carries Audere; the viewer's own row
    // does not. The strip reflects the VIEWER's conditions (matched by sheet id),
    // so it stays hidden — the old health-presence heuristic would have picked the
    // first row and shown it. (#918)
    mockEncounter({
      is_participant: true,
      participants: [
        makeParticipant({
          id: 2,
          character_sheet_id: 2002,
          character_name: 'Other',
          audere_state: 'audere',
        }),
        makeParticipant({ id: 1, character_sheet_id: 100, character_name: 'Self' }),
      ],
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('audere-active-strip')).not.toBeInTheDocument();
  });

  it('shows the Audere strip when the viewer own row carries Audere even if listed last', () => {
    mockEncounter({
      is_participant: true,
      participants: [
        makeParticipant({ id: 2, character_sheet_id: 2002, character_name: 'Other' }),
        makeParticipant({
          id: 1,
          character_sheet_id: 100,
          character_name: 'Self',
          audere_state: 'audere',
        }),
      ],
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('audere-active-strip')).toBeInTheDocument();
  });

  it('all sections start expanded by default', () => {
    mockEncounter({ is_participant: true });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    // All toggle buttons should report aria-expanded=true
    const toggles = screen.getAllByRole('button', {
      name: /round flow|resonance budget|vital pools|combatants|active state/i,
    });
    toggles.forEach((toggle) => {
      expect(toggle).toHaveAttribute('aria-expanded', 'true');
    });
  });
});

describe('CombatTurnPanel: her kindled resonances outside Your Turn (#5618)', () => {
  const reason = 'Your Medita is kindled by an insight';

  beforeEach(() => {
    vi.mocked(magicQueries.useKindledResonances).mockReturnValue({
      data: {
        results: [
          {
            id: 9,
            name: 'Medita',
            affinity_name: 'Primal',
            kindled: true,
            strength_name: 'Strong',
            reasons: [reason],
            waiting_trickle: 0,
          },
        ],
        impulses: [],
      },
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof magicQueries.useKindledResonances>);
  });

  afterEach(() => {
    vi.mocked(magicQueries.useKindledResonances).mockReturnValue({
      data: undefined,
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof magicQueries.useKindledResonances>);
  });

  it.each([
    ['someone who watches the fight', { is_participant: false }],
    [
      'a fighter before the first round',
      {
        round_number: 0,
        is_participant: true,
        standoff: {
          place: '',
          groups: [],
          approaches: [],
          terms: [],
          angles: [],
          shared_angles: [],
          display_techniques: [],
        },
      },
    ],
    [
      'a fighter when the fight is over',
      { status: 'completed', outcome: 'victory', completed_at: '2026-06-12T00:00:00Z' },
    ],
  ])('shows them to %s', (_who, encounter) => {
    mockEncounter(encounter as Parameters<typeof mockEncounter>[0]);

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByText(reason)).toBeInTheDocument();
  });
});

describe('CombatTurnPanel — encounter outcome banner (#876)', () => {
  it('renders the outcome banner in place of live sections when completed', () => {
    mockEncounter({
      status: 'completed',
      outcome: 'victory',
      completed_at: '2026-06-12T00:00:00Z',
      scene: 8,
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    const banner = screen.getByRole('status');
    expect(banner).toHaveTextContent('Victory');
    // #2197: no more "Return to Scene" link — the banner renders in-scene now.
    expect(screen.queryByRole('link', { name: /return to scene/i })).not.toBeInTheDocument();
    // Live sections are replaced by the banner.
    expect(screen.queryByTestId('your-turn-stub')).not.toBeInTheDocument();
    expect(screen.queryByTestId('round-flow-section')).not.toBeInTheDocument();
  });

  it('does not render the banner while the encounter is active', () => {
    mockEncounter({ status: 'declaring' });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    expect(screen.queryByText('Victory')).not.toBeInTheDocument();
    expect(screen.getByTestId('round-flow-section')).toBeInTheDocument();
  });

  it('falls back to Abandoned for a completed encounter with an empty outcome', () => {
    mockEncounter({
      status: 'completed',
      outcome: '',
      completed_at: '2026-06-12T00:00:00Z',
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByRole('status')).toHaveTextContent('Abandoned');
  });
});

describe('CombatTurnPanel, aftermath digest (#3551)', () => {
  it('renders the digest sections and legend text, and dismisses via the banner button', () => {
    const onDismissOutcome = vi.fn();
    const aftermath = {
      outcome: 'victory',
      consequence: null,
      conditions: [{ id: 7, name: 'Bleeding Out', icon: '🩸', color_hex: '#cc0000' }],
      legend: [
        { title: 'Held the Line', description: 'Stood fast against the tide.', base_value: 3 },
      ],
      beat: {
        outcome: 'victory',
        tier_name: 'Moderate',
        resolution_text: 'The line holds.',
      },
      peril_round_active: true,
      won_over: [],
    } as unknown as NonNullable<Participant['aftermath']>;

    mockEncounter({
      status: 'completed',
      outcome: 'victory',
      participants: [
        makeParticipant({ id: 1, character_sheet_id: 100, character_name: 'Aerande', aftermath }),
      ],
    });

    render(
      <CombatTurnPanel
        encounterId={1}
        characterId={10}
        characterSheetId={100}
        onDismissOutcome={onDismissOutcome}
      />,
      { wrapper: createWrapper() }
    );

    expect(screen.getByTestId('aftermath-digest')).toBeInTheDocument();
    expect(screen.queryByTestId('aftermath-consequence')).not.toBeInTheDocument();
    expect(screen.getByTestId('aftermath-conditions')).toBeInTheDocument();
    expect(screen.getByTestId('aftermath-legend')).toHaveTextContent('Held the Line (+3 legend)');
    expect(screen.getByTestId('aftermath-beat')).toHaveTextContent(
      'The line holds. (Moderate, Victory)'
    );
    expect(screen.getByTestId('aftermath-peril')).toHaveTextContent(
      'The danger continues in scene rounds.'
    );

    fireEvent.click(screen.getByTestId('aftermath-dismiss'));
    expect(onDismissOutcome).toHaveBeenCalledTimes(1);
  });

  it('hides Settle on a won-over row when the encounter has no scene (#4091)', () => {
    const aftermath = {
      outcome: 'victory',
      consequence: null,
      conditions: [],
      legend: [],
      beat: null,
      peril_round_active: false,
      won_over: [
        {
          opponent_id: 7,
          name: 'Road Bandit',
          verb: 'calmed',
          source_label: 'Wren',
          nameless: false,
          persona_id: 99,
          present: true,
          condition: null,
          holds_until_settled: true,
          strength: 3,
          can_bind: false,
          can_take_into_service: false,
          can_send_away: false,
          can_settle: true,
        },
      ],
    } as unknown as NonNullable<Participant['aftermath']>;
    const participants = [
      makeParticipant({ id: 1, character_sheet_id: 100, character_name: 'Aerande', aftermath }),
    ];

    mockEncounter({
      status: 'completed',
      outcome: 'victory',
      scene: null as unknown as number,
      participants,
    });
    // A persona-backed row's name opens the persona menu, which reads the store.
    const { unmount } = render(
      <Provider store={store}>
        <CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />
      </Provider>,
      { wrapper: createWrapper() }
    );
    expect(screen.getByText('Road Bandit')).toBeInTheDocument();
    expect(screen.queryByText('Settle')).not.toBeInTheDocument();
    unmount();

    mockEncounter({ status: 'completed', outcome: 'victory', scene: 4, participants });
    render(
      <Provider store={store}>
        <CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />
      </Provider>,
      { wrapper: createWrapper() }
    );
    expect(screen.getByText('Settle')).toBeInTheDocument();
  });

  it('renders no digest for a participant with a null aftermath', () => {
    mockEncounter({
      status: 'completed',
      outcome: 'victory',
      participants: [
        makeParticipant({
          id: 1,
          character_sheet_id: 100,
          character_name: 'Aerande',
          aftermath: null,
          reactions_used: null,
          dodge_plan: null,
          compulsion: null,
          dig_deep: null,
          conjure: null,
          strike_weapons: null,
          rally_eases: null,
        }),
      ],
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('aftermath-digest')).not.toBeInTheDocument();
    expect(screen.queryByTestId('aftermath-dismiss')).not.toBeInTheDocument();
  });

  it('renders the roll as a check line and a character-name title for each of several digests', () => {
    const aftermathWithConsequence = {
      outcome: 'victory',
      consequence: {
        outcome_id: 9,
        roller_persona_id: 500,
        roller_name: 'Aerande',
        check_name: '<Melee Combat>',
        difficulty_word: 'Normal',
        rank_gap: 1,
        success_level: 1,
        success_level_name: 'Success',
        outcome_label: 'Solid Hit',
        can_kill: false,
        is_critical: false,
        modifiers: [],
        summary: 'A clean strike.',
      },
      conditions: [],
      legend: [],
      beat: null,
      peril_round_active: false,
      won_over: [],
    } as unknown as NonNullable<Participant['aftermath']>;

    const secondAftermath = {
      outcome: 'victory',
      consequence: null,
      conditions: [],
      legend: [],
      beat: null,
      peril_round_active: false,
      won_over: [],
    } as unknown as NonNullable<Participant['aftermath']>;

    mockEncounter({
      status: 'completed',
      outcome: 'victory',
      participants: [
        makeParticipant({
          id: 1,
          character_sheet_id: 100,
          character_name: 'Aerande',
          aftermath: aftermathWithConsequence,
        }),
        makeParticipant({
          id: 2,
          character_sheet_id: 200,
          character_name: 'Ravi',
          aftermath: secondAftermath,
        }),
      ],
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getAllByTestId('aftermath-digest')).toHaveLength(2);
    expect(screen.getByTestId('aftermath-consequence')).toBeInTheDocument();
    expect(screen.getByTestId('check-line')).toHaveTextContent('Solid Hit');
    // Titles only render once there's more than one digest to distinguish (#3551).
    expect(screen.getByRole('heading', { name: 'Aerande' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Ravi' })).toBeInTheDocument();
  });
});

describe('CombatTurnPanel, concluded panel while a wheel spins (#5373)', () => {
  const WHEEL: CheckWheelPayload = {
    title: '<Wheel>',
    roller_name: 'Aerande',
    roller_persona_id: 500,
    check_name: '<Other check>',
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
  };
  const aftermath = {
    outcome: 'victory',
    consequence: {
      outcome_id: 9,
      roller_persona_id: 500,
      roller_name: 'Aerande',
      check_name: '<Melee Combat>',
      difficulty_word: 'Normal',
      rank_gap: 1,
      success_level: -1,
      success_level_name: 'Failure',
      outcome_label: 'Bruised',
      can_kill: false,
      is_critical: false,
    },
    conditions: [],
    legend: [],
    beat: null,
    peril_round_active: false,
    won_over: [],
  } as unknown as NonNullable<Participant['aftermath']>;

  afterEach(() => {
    act(() => {
      while (store.getState().roulette.current) store.dispatch(dismissRoulette());
    });
  });

  // Regression for #5373. The wheel here does not match the line's shape; the panel names
  // the roll's result in its heading, its banner and its aftermath line.
  it('shows nothing of the conclusion until the wheel lands', () => {
    mockEncounter({
      status: 'completed',
      outcome: 'victory',
      round_number: 0,
      participants: [
        makeParticipant({ id: 1, character_sheet_id: 100, character_name: 'Aerande', aftermath }),
      ],
    });
    act(() => {
      store.dispatch(enqueueRoulette(WHEEL));
    });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByText(/Encounter Concluded/)).toBeNull();
    expect(screen.queryByTestId('aftermath-digest')).toBeNull();
    expect(screen.queryByText('Bruised')).toBeNull();

    act(() => {
      store.dispatch(setRouletteLanded(true));
    });
    expect(screen.getByText(/Encounter Concluded/)).toBeInTheDocument();
    expect(screen.getByTestId('check-line')).toHaveTextContent('Bruised');
  });
});

describe('CombatTurnPanel — forced escape banner wiring (#983)', () => {
  it('renders the ForcedEscapeBanner in live panel state when forced_escape is true', () => {
    mockEncounter({ is_participant: true, forced_escape: true });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    const banner = screen.getByRole('alert');
    expect(banner).toHaveTextContent(/cannot win this fight/i);
    // Wired into the live panel alongside the normal sections, not in place of them.
    expect(screen.getByTestId('round-flow-section')).toBeInTheDocument();
  });

  it('does not render the ForcedEscapeBanner when forced_escape is false', () => {
    mockEncounter({ is_participant: true, forced_escape: false });

    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByText(/cannot win this fight/i)).not.toBeInTheDocument();
  });
});

/** Only the fields the panel reads to find the viewer among the opponents. */
const mockOpponent = (fields: Pick<Opponent, 'persona_id' | 'status'>) =>
  ({
    id: 7,
    name: 'Corwin',
    allegiance: 'enemy',
    active_conditions: [],
    harvest_offers: [],
    ...fields,
  }) as unknown as Opponent;

describe('CombatTurnPanel — Open Encounter join/leave', () => {
  it('shows Join button for non-participant in open encounter between rounds', () => {
    mockEncounter({
      encounter_type: 'open_encounter',
      status: 'between_rounds',
      is_participant: false,
    });
    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });
    expect(screen.getByTestId('open-encounter-join-btn')).toBeInTheDocument();
  });

  it('shows Leave button for participant in open encounter between rounds', () => {
    mockEncounter({
      encounter_type: 'open_encounter',
      status: 'between_rounds',
      is_participant: true,
    });
    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });
    expect(screen.getByTestId('open-encounter-leave-btn')).toBeInTheDocument();
  });

  it('puts Leave below the YourTurn section, where the compulsion banner sits', () => {
    mockEncounter({
      encounter_type: 'open_encounter',
      status: 'between_rounds',
      is_participant: true,
    });
    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });
    const yourTurn = screen.getByTestId('your-turn-stub');
    const leave = screen.getByTestId('open-encounter-leave-btn');
    expect(yourTurn.compareDocumentPosition(leave) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('hides both buttons for party_combat encounters', () => {
    mockEncounter({
      encounter_type: 'party_combat',
      status: 'between_rounds',
      is_participant: false,
    });
    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });
    expect(screen.queryByTestId('open-encounter-join-btn')).not.toBeInTheDocument();
    expect(screen.queryByTestId('open-encounter-leave-btn')).not.toBeInTheDocument();
  });

  it('hides join button when encounter is not between_rounds', () => {
    mockEncounter({
      encounter_type: 'open_encounter',
      status: 'declaring',
      is_participant: false,
    });
    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });
    expect(screen.queryByTestId('open-encounter-join-btn')).not.toBeInTheDocument();
  });

  // Regression for a fight begun by a cast at a player: the round waited for them to join, and
  // their page called them an observer and had no way in. 500 is the viewer's own persona.
  it.each(['declaring', 'between_rounds'] as const)(
    'lets the player whom a cast struck join while the fight is %s',
    (status) => {
      mockEncounter({
        encounter_type: 'party_combat',
        status,
        is_participant: false,
        opponents: [mockOpponent({ persona_id: 500, status: 'active' })],
      });
      render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
        wrapper: createWrapper(),
      });
      expect(screen.getByRole('button', { name: 'Join Encounter' })).toBeEnabled();
      expect(screen.getByText(/You were attacked/)).toBeInTheDocument();
    }
  );

  it.each([
    ['somebody else', { persona_id: 501, status: 'active' }],
    ['a beaten viewer', { persona_id: 500, status: 'defeated' }],
  ] as const)('offers no way in when the opponent is %s', (_who, opponent) => {
    mockEncounter({
      encounter_type: 'party_combat',
      status: 'declaring',
      is_participant: false,
      opponents: [mockOpponent(opponent)],
    });
    render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });
    expect(screen.queryByTestId('open-encounter-join-btn')).not.toBeInTheDocument();
  });
});

/** One stored roll as the consequence-outcomes API returns it, newest first in a list. */
const storedRoll = (
  id: number,
  checkName: string,
  extra: Record<string, unknown> = {}
): Record<string, unknown> => ({
  outcome_id: id,
  roller_persona_id: 500,
  roller_name: 'Aerande',
  check_name: checkName,
  difficulty_word: 'Hard',
  rank_gap: -1,
  success_level: 1,
  success_level_name: 'Success',
  outcome_label: '',
  can_kill: false,
  is_critical: false,
  id,
  character: 10,
  check_type: 3,
  pool: null,
  selected_consequence: null,
  summary: '',
  modifiers: [],
  combat_interaction_id: 40,
  challenge_record_id: null,
  action_interaction_id: null,
  roll_breakdown: null,
  combat_round: 1,
  created_at: '2026-11-01T06:00:00Z',
  ...extra,
});

function showRolls(data: unknown[]) {
  mockEncounter({
    is_participant: true,
    participants: [makeParticipant({ character_sheet_id: 100, character_name: 'Aerande' })],
  });
  vi.mocked(combatQueries.useConsequenceOutcomes).mockReturnValueOnce({
    data,
    isLoading: false,
    isError: false,
  } as unknown as ReturnType<typeof combatQueries.useConsequenceOutcomes>);
  render(<CombatTurnPanel encounterId={1} characterId={10} characterSheetId={100} />, {
    wrapper: createWrapper(),
  });
}

describe('CombatTurnPanel: the Last Outcome area draws check lines (#5373)', () => {
  it('draws a roll as a line with the difficulty word and the result, and no percent pool', () => {
    showRolls([
      storedRoll(2, '<Melee Combat>', {
        success_level_name: 'Partial Success',
        outcome_label: 'Bruised',
      }),
    ]);

    const line = within(screen.getByTestId('outcome-roulette-section')).getByTestId('check-line');
    expect(line).toHaveTextContent('Aerande');
    expect(line).toHaveTextContent('<Melee Combat>');
    expect(within(line).getByTestId('difficulty-word')).toHaveTextContent('Hard');
    expect(line).toHaveTextContent('Partial Success');
    expect(line).toHaveTextContent('Bruised');
    expect(line).not.toHaveTextContent('%');
    expect(within(line).getByRole('button', { name: 'Modifiers' })).toBeInTheDocument();
  });

  it("hides other people's lines and keeps her own when she turns their rolls off", () => {
    savePlayPreferences({ ...DEFAULT_PLAY_PREFERENCES, showOthersRolls: false });
    try {
      showRolls([
        storedRoll(3, '<Their strike>', { roller_persona_id: 600, roller_name: 'Brant' }),
        storedRoll(2, '<Her strike>'),
      ]);

      const lines = screen.getAllByTestId('check-line');
      expect(lines).toHaveLength(1);
      expect(lines[0]).toHaveTextContent('<Her strike>');
    } finally {
      savePlayPreferences(DEFAULT_PLAY_PREFERENCES);
    }
  });

  it("shows no Last Outcome area when every line in it is another person's and they are off", () => {
    savePlayPreferences({ ...DEFAULT_PLAY_PREFERENCES, showOthersRolls: false });
    try {
      showRolls([
        storedRoll(3, '<Their strike>', { roller_persona_id: 600, roller_name: 'Brant' }),
      ]);

      expect(screen.queryByTestId('outcome-roulette-section')).not.toBeInTheDocument();
    } finally {
      savePlayPreferences(DEFAULT_PLAY_PREFERENCES);
    }
  });

  it("shows no open control on another player's roll", () => {
    showRolls([storedRoll(2, '<Melee Combat>', { roller_persona_id: 600, roller_name: 'Brant' })]);

    expect(screen.getByTestId('check-line')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Modifiers' })).not.toBeInTheDocument();
  });

  it('draws a Strike as two lines, hit roll first, with no breakdown rows until opened', () => {
    showRolls([
      storedRoll(3, '<Damage>', { roll_breakdown: { heading: 'Damage roll', lines: [] } }),
      storedRoll(2, '<Hit>', { roll_breakdown: { heading: 'Hit roll', lines: [] } }),
    ]);

    const names = screen.getAllByTestId('check-line').map((el) => el.textContent ?? '');
    expect(names[0]).toContain('<Hit>');
    expect(names[1]).toContain('<Damage>');
    expect(screen.queryByTestId('roll-heading')).not.toBeInTheDocument();
  });

  it('shows only the latest roll when the one before it came from another action', () => {
    showRolls([
      storedRoll(5, '<Flee>', { combat_interaction_id: 41, combat_round: null }),
      storedRoll(4, '<Hit>', { combat_round: null }),
    ]);

    const lines = screen.getAllByTestId('check-line');
    expect(lines).toHaveLength(1);
    expect(lines[0]).toHaveTextContent('<Flee>');
  });

  it('shows her Strike and the defense against the blow she took in the same round', () => {
    showRolls([
      storedRoll(13, '<Defense>', { combat_interaction_id: 51, combat_round: 2 }),
      storedRoll(12, '<Damage>', { combat_interaction_id: 50, combat_round: 2 }),
      storedRoll(11, '<Hit>', { combat_interaction_id: 50, combat_round: 2 }),
      storedRoll(10, '<Defense>', { combat_interaction_id: 49, combat_round: 1 }),
    ]);

    const lines = screen.getAllByTestId('check-line').map((el) => el.textContent ?? '');
    expect(lines).toHaveLength(3);
    expect(lines[0]).toContain('<Hit>');
    expect(lines[1]).toContain('<Damage>');
    expect(lines[2]).toContain('<Defense>');
  });
});
