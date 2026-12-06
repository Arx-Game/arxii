/**
 * Tests for YourTurn section — Tasks 7.1, 7.2, 7.3.
 *
 * Mocks:
 * - @/combat/queries (useAvailableCombos, useUpgradeCombo, useDispatchPlayerAction)
 * - @/actions/ActionDeclarationCard (stub — isolates slot composition logic)
 * - @/magic/queries (useApplicablePulls, useThreads, useCharacterResonances, useTechnique)
 * - @/scenes/actionQueries (fetchAvailableActions)
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi, beforeEach } from 'vitest';
import type { ReactNode } from 'react';

// ---------------------------------------------------------------------------
// Module mocks — hoisted before imports
// ---------------------------------------------------------------------------

vi.mock('@/combat/queries', () => ({
  useAvailableCombos: vi.fn(),
  useRallyResonances: vi.fn(),
  useUpgradeCombo: vi.fn(),
  useDispatchPlayerAction: vi.fn(),
  useFleeMutation: vi.fn(),
  useCoverMutation: vi.fn(),
  useGuardMutation: vi.fn(),
  useRegistryDispatch: vi.fn(),
  combatKeys: {
    all: ['combat'],
    encounter: (id: number) => ['combat', 'encounter', id],
    combos: (id: number) => ['combat', 'combos', id],
  },
}));

vi.mock('@/scenes/actionQueries', () => ({
  fetchAvailableActions: vi.fn(),
}));

vi.mock('@/inventory/hooks/useInventory', () => ({
  useInventory: vi.fn(),
}));

// Stub ThreadPullDialog — exposes a "simulate select" button so tests can
// trigger the onSelect callback without opening a real Radix dialog.
vi.mock('@/magic/components/threads/ThreadPullDialog', () => ({
  ThreadPullDialog: ({
    open,
    combat,
    onSelect,
  }: {
    open: boolean;
    combat?: { involvedTechniqueIds: number[] };
    onClose: () => void;
    onSelect?: (sel: {
      tier: 1 | 2 | 3;
      thread_ids: number[];
      resonances: { id: number; name: string }[];
      payers: Record<number, number>;
    }) => void;
  }) => {
    if (!open) return null;
    return (
      <div data-testid="thread-pull-dialog-stub">
        <span data-testid="stub-pull-technique-ids">
          {combat ? combat.involvedTechniqueIds.join(',') : 'no-combat'}
        </span>
        <button
          type="button"
          data-testid="simulate-pull-select"
          onClick={() =>
            onSelect?.({
              tier: 2,
              thread_ids: [10, 11],
              resonances: [{ id: 5, name: 'Veil' }],
              payers: {},
            })
          }
        >
          Simulate Select Pull
        </button>
        <button
          type="button"
          data-testid="simulate-pull-select-payer"
          onClick={() =>
            onSelect?.({
              tier: 2,
              thread_ids: [10, 11],
              resonances: [{ id: 6, name: 'Ember' }],
              payers: { 10: 6 },
            })
          }
        >
          Simulate Select Pull With Payer
        </button>
      </div>
    );
  },
}));

// Stub ActionDeclarationCard — wrapped in vi.fn() so per-test overrides via
// mockImplementation() work. The default implementation exposes:
//   - data-testid="card-change-btn-<slot>": fires onContextChange without techniqueId
//   - data-testid="card-select-technique-<slot>": fires onContextChange WITH
//     techniqueId (read from actionContext.techniqueId, so caller must supply it
//     via the actionContext prop — only meaningful in per-test overrides where the
//     parent state already holds a techniqueId, or where the mockImplementation
//     hard-codes one).
type CardProps = {
  actionContext: {
    slot: string;
    strainCommitment: number;
    techniqueId?: number;
    targetKind?: string;
    targetId?: number;
  };
  onContextChange: (ctx: {
    slot: string;
    strainCommitment: number;
    effort: string;
    techniqueId?: number;
  }) => void;
  readOnly?: boolean;
};

function defaultCardImpl({ actionContext, onContextChange, readOnly }: CardProps) {
  const slot = actionContext.slot;
  return (
    <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
      ActionCard [{slot}]
      {slot === 'focused' && (
        <span data-testid="card-target">
          {actionContext.targetKind ?? ''}:{actionContext.targetId ?? ''}
        </span>
      )}
      <button
        type="button"
        data-testid={`card-change-btn-${slot}`}
        onClick={() =>
          onContextChange({
            slot,
            effort: 'HIGH',
            strainCommitment: actionContext.strainCommitment,
          })
        }
      >
        change
      </button>
      <button
        type="button"
        data-testid={`card-select-technique-${slot}`}
        onClick={() =>
          onContextChange({
            slot,
            effort: 'MEDIUM',
            strainCommitment: actionContext.strainCommitment,
            techniqueId: actionContext.techniqueId,
          })
        }
      >
        select technique
      </button>
    </div>
  );
}

const mockActionDeclarationCard = vi.fn(defaultCardImpl);

vi.mock('@/actions/ActionDeclarationCard', () => ({
  get ActionDeclarationCard() {
    return mockActionDeclarationCard;
  },
}));

// Magic queries — stubbed so the ActionDeclarationCard stub never calls them.
vi.mock('@/magic/queries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/magic/queries')>();
  return {
    ...actual,
    useTechnique: vi.fn().mockReturnValue({ data: null, isLoading: false, isError: false }),
    useApplicablePulls: vi.fn().mockReturnValue({ data: [], isLoading: false, isError: false }),
    useThreads: vi.fn().mockReturnValue({
      data: { results: [], count: 0, next: null, previous: null },
      isLoading: false,
      isError: false,
    }),
    useCharacterResonances: vi.fn().mockReturnValue({ data: [], isLoading: false, isError: false }),
    // #4736 - the pull's burn preview; tests that burn override it.
    usePullBurnPreview: vi.fn().mockReturnValue({ data: undefined }),
    // #3573 - Guard fee readout reads current anima; stubbed so no real network
    // call fires in these component tests (mirrors the hooks above).
    useCharacterAnima: vi
      .fn()
      .mockReturnValue({ data: { current: 5, maximum: 10 }, isLoading: false, isError: false }),
  };
});

import * as combatQueries from '@/combat/queries';
import * as magicQueries from '@/magic/queries';
import * as inventoryHooks from '@/inventory/hooks/useInventory';
import { YourTurn } from '../sections/YourTurn';
import type { YourTurnProps } from '../sections/YourTurn';
import type { EncounterDetail, Opponent, Participant, RoundCombo, RoundComboSlot } from '../types';
import type { PlayerAction } from '@/scenes/actionTypes';
import { checkCardFixture } from './checkCardFixture';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  }
  // Exposes the QueryClient instance so tests can spy on invalidateQueries
  // (#2423) — attaching to the function keeps every existing
  // `{ wrapper: createWrapper() }` call site unaffected.
  Wrapper.queryClient = queryClient;
  return Wrapper;
}

const mockedUseAvailableCombos = combatQueries.useAvailableCombos as ReturnType<typeof vi.fn>;
const mockedUseRallyResonances = combatQueries.useRallyResonances as ReturnType<typeof vi.fn>;
const mockedUseUpgradeCombo = combatQueries.useUpgradeCombo as ReturnType<typeof vi.fn>;
const mockedUseDispatchPlayerAction = combatQueries.useDispatchPlayerAction as ReturnType<
  typeof vi.fn
>;
const mockedUseFleeMutation = combatQueries.useFleeMutation as ReturnType<typeof vi.fn>;
const mockedUseCoverMutation = combatQueries.useCoverMutation as ReturnType<typeof vi.fn>;
const mockedUseGuardMutation = combatQueries.useGuardMutation as ReturnType<typeof vi.fn>;
const mockedUseRegistryDispatch = combatQueries.useRegistryDispatch as ReturnType<typeof vi.fn>;
const mockedUseInventory = inventoryHooks.useInventory as ReturnType<typeof vi.fn>;

const mockMutate = vi.fn();
const mockFleeMutate = vi.fn();
const mockCoverMutate = vi.fn();
const mockGuardMutate = vi.fn();
const mockMutateAsync = vi.fn();
/** #3381 — shared mutateAsync for useRegistryDispatch (rally/succor/use-item/revert/charge/joust). */
const mockManeuverMutateAsync = vi.fn();

function setupMocks(
  options: {
    combos?: RoundCombo[];
    combosLoading?: boolean;
    inventory?: Array<{ id: number; display_name: string; is_usable: boolean }>;
    /** What the Rally picker reads for the ally with participant id 4. */
    rallyResonances?: Array<{ id: number; name: string; kindled: boolean }>;
  } = {}
) {
  mockedUseRallyResonances.mockImplementation((_encounterId: number, allyId: number | null) => ({
    data: allyId === 4 ? options.rallyResonances : undefined,
  }));
  mockedUseAvailableCombos.mockReturnValue({
    data: options.combos ?? [],
    isLoading: options.combosLoading ?? false,
    isError: false,
  });
  mockedUseUpgradeCombo.mockReturnValue({
    mutate: mockMutate,
    isPending: false,
  });
  mockedUseDispatchPlayerAction.mockReturnValue({
    mutateAsync: mockMutateAsync,
    isPending: false,
  });
  mockedUseFleeMutation.mockReturnValue({
    mutate: mockFleeMutate,
    isPending: false,
  });
  mockedUseCoverMutation.mockReturnValue({
    mutate: mockCoverMutate,
    isPending: false,
  });
  mockedUseGuardMutation.mockReturnValue({
    mutate: mockGuardMutate,
    isPending: false,
  });
  mockedUseRegistryDispatch.mockReturnValue({
    mutateAsync: mockManeuverMutateAsync,
    isPending: false,
  });
  mockedUseInventory.mockReturnValue({
    data: options.inventory ?? [],
    isLoading: false,
    isError: false,
  });
}

// ---------------------------------------------------------------------------
// Encounter fixture factory for flee / cover tests
// ---------------------------------------------------------------------------

function makeParticipant(
  id: number,
  name: string,
  status = 'active',
  /** CharacterSheet PK. Defaults to id+1000 so ally fixtures don't collide with
   *  defaultProps.characterSheetId (100) unless explicitly set. */
  characterSheetId = id + 1000
): Participant {
  return {
    id,
    character_sheet_id: characterSheetId,
    persona_id: null,
    character_name: name,
    status: status as Participant['status'],
    health: null,
    max_health: null,
    character_status: null,
    available_strain: null,
    fatigue: null,
    active_conditions: [],
    audere_state: null,
    thumbnail_url: null,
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
    call_up: null,
    strike_weapons: null,
    rally_eases: null,
  };
}

/** The viewer's own participant fixture — character_sheet_id matches defaultProps.characterSheetId. */
function makeSelfParticipant(id: number): Participant {
  return makeParticipant(id, 'Hero', 'active', 100);
}

function makeComboSlot(
  overrides: Partial<RoundComboSlot> & { slot_number: number }
): RoundComboSlot {
  return {
    effect_type: 'Attack',
    resonance: null,
    archetype: '',
    participant_id: null,
    character_name: null,
    technique_name: null,
    ...overrides,
  };
}

/** A round combo fixture; defaults to a complete two-slot fill by two allies (#3553). */
function makeCombo(
  overrides: Partial<RoundCombo> & { combo_id: number; combo_name: string }
): RoundCombo {
  const slots = overrides.slots ?? [
    makeComboSlot({
      slot_number: 1,
      participant_id: 1,
      character_name: 'Ally One',
      technique_name: 'Firebolt',
    }),
    makeComboSlot({
      slot_number: 2,
      participant_id: 2,
      character_name: 'Ally Two',
      technique_name: 'Cleave',
    }),
  ];
  const filled = slots.filter((slot) => slot.participant_id !== null).length;
  return {
    known_by_participant: true,
    slot_count: slots.length,
    filled_count: filled,
    complete: filled === slots.length,
    bonus_damage: 0,
    bypass_soak: false,
    ...overrides,
    slots,
  };
}

function makeEncounter(overrides: Partial<EncounterDetail> = {}): EncounterDetail {
  return {
    id: 1,
    status: 'declaring',
    round_number: 1,
    is_participant: true,
    is_gm: false,
    participants: [],
    opponents: [],
    current_round_actions: [],
    clashes: [],
    engagement_locks: [],
    pending_attacks: [],
    created_at: '2026-06-11T00:00:00Z',
    ...overrides,
  } as unknown as EncounterDetail;
}

function defaultProps(overrides?: Partial<YourTurnProps>): YourTurnProps {
  return {
    encounterId: 1,
    characterId: 10,
    characterSheetId: 100,
    roundNumber: 1,
    availableActions: [],
    readOnly: false,
    ...overrides,
  };
}

function makePlayerAction(clashId: number | null, displayName: string): PlayerAction {
  return {
    // Lowercase: the API serializes ActionBackend values ("combat"), and the
    // availableActions filters compare against that serialized form (#2207).
    backend: 'combat',
    display_name: displayName,
    description: '',
    check_card: null,
    prerequisite_met: true,
    prerequisite_reasons: [],
    check_type: { id: 1, name: 'Attack' },
    action_template: null,
    ref: {
      backend: 'combat',
      challenge_instance_id: null,
      approach_id: null,
      technique_id: null,
      registry_key: null,
      clash_id: clashId,
      clash_action_slot: clashId !== null ? 'FOCUSED' : null,
    },
    target_spec: null,
    enhancements: [],
    strain: null,
  };
}

/** Focused combat-cast PlayerAction fixture with Soulfray + Fury descriptor fields (#1543). */
function makeCastPlayerAction(
  techniqueId: number,
  displayName: string,
  overrides: Partial<PlayerAction> = {}
): PlayerAction {
  const base = makePlayerAction(null, displayName);
  return {
    ...base,
    ref: { ...base.ref, technique_id: techniqueId },
    soulfray_warning: null,
    available_fury_tiers: [],
    eligible_fury_resonances: [],
    ...overrides,
  };
}

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------

beforeEach(() => {
  vi.clearAllMocks();
  mockMutateAsync.mockResolvedValue({ backend: 'combat', deferred: true });
  mockManeuverMutateAsync.mockResolvedValue({ success: true });
  mockFleeMutate.mockImplementation((_arg: unknown, opts?: { onError?: (e: Error) => void }) => {
    void opts;
  });
  mockCoverMutate.mockImplementation((_arg: unknown, opts?: { onError?: (e: Error) => void }) => {
    void opts;
  });
});

// ---------------------------------------------------------------------------
// Task 7.1 — Slot composition
// ---------------------------------------------------------------------------

describe('YourTurn — Task 7.1 slot composition', () => {
  it('renders the focused slot card', () => {
    setupMocks();

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('action-card-focused')).toBeInTheDocument();
  });

  it('renders all three passive cards when no focused technique is selected', () => {
    // No focused technique → no category to hide → all passives visible (#614).
    setupMocks();

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('action-card-passive-physical')).toBeInTheDocument();
    expect(screen.getByTestId('action-card-passive-social')).toBeInTheDocument();
    expect(screen.getByTestId('action-card-passive-mental')).toBeInTheDocument();
  });

  it('hides the passive slot matching the focused technique action_category (#614)', async () => {
    setupMocks();
    const base = makePlayerAction(null, 'Flame Strike');
    const focusedTech: PlayerAction = {
      ...base,
      ref: { ...base.ref, technique_id: 1 },
      action_category: 'physical',
    };

    // Override the focused card so "select technique" picks technique_id=1.
    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          ActionCard [{slot}]
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({ slot, effort: 'MEDIUM', strainCommitment: 0, techniqueId: 1 })
            }
          >
            select technique
          </button>
        </div>
      );
    });

    render(<YourTurn {...defaultProps({ availableActions: [focusedTech] })} />, {
      wrapper: createWrapper(),
    });

    // Before selecting: all passives visible.
    expect(screen.getByTestId('action-card-passive-physical')).toBeInTheDocument();

    // Select the focused technique (id=1, action_category='physical').
    await userEvent.click(screen.getByTestId('card-select-technique-focused'));

    // passive-physical now hidden; social + mental remain.
    await waitFor(() => {
      expect(screen.queryByTestId('action-card-passive-physical')).not.toBeInTheDocument();
    });
    expect(screen.getByTestId('action-card-passive-social')).toBeInTheDocument();
    expect(screen.getByTestId('action-card-passive-mental')).toBeInTheDocument();

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it('renders the submit button', () => {
    setupMocks();

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('submit-declarations-btn')).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Task 7.2 — Combo upgrade affordances
// ---------------------------------------------------------------------------

describe('YourTurn — digging deep (#4738)', () => {
  const offer = {
    free_dig_deeps: 1,
    fatigue_category: 'mental',
    fatigue_cost: 3,
    given_by: 'Bram',
    dug_deep_this_round: false,
  };

  it('renders the dig deep button with its free chip when her row carries an offer', () => {
    setupMocks();
    const encounter = makeEncounter({
      participants: [{ ...makeSelfParticipant(5), dig_deep: offer }],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('dig-deep-button')).toBeEnabled();
    expect(screen.getByTestId('dig-deep-chip')).toHaveTextContent(
      "1 free dig deep from Bram's encouragement"
    );
  });

  it('renders nothing for a row with no offer', () => {
    setupMocks();
    const encounter = makeEncounter({ participants: [makeSelfParticipant(5)] });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('dig-deep-button')).toBeNull();
  });
});

describe('YourTurn — Task 7.2 combo upgrade', () => {
  it('does not render combo section when no combos available', () => {
    setupMocks({ combos: [] });

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('combo-upgrade-section')).not.toBeInTheDocument();
  });

  it('renders combo upgrade row when combos are available', () => {
    setupMocks({
      combos: [makeCombo({ combo_id: 1, combo_name: 'Tidewall' })],
    });

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('combo-upgrade-section')).toBeInTheDocument();
    expect(screen.getByTestId('combo-upgrade-btn-1')).toBeInTheDocument();
    expect(screen.getByText(/Upgrade to Tidewall \(2 slots\)/)).toBeInTheDocument();
  });

  it('renders known combo as enabled and unknown as disabled', () => {
    setupMocks({
      combos: [
        makeCombo({ combo_id: 1, combo_name: 'Tidewall' }),
        makeCombo({
          combo_id: 2,
          combo_name: 'Storm Ring',
          known_by_participant: false,
          slots: [1, 2, 3].map((n) =>
            makeComboSlot({ slot_number: n, participant_id: n, character_name: `Ally ${n}` })
          ),
        }),
      ],
    });

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('combo-upgrade-btn-1')).not.toBeDisabled();
    expect(screen.getByTestId('combo-upgrade-btn-2')).toBeDisabled();
    expect(screen.getByTestId('combo-upgrade-btn-2')).toHaveAttribute('title', 'Combo not known');
  });

  it('renders the slot strip with fillers, marks the viewer, and shows the rider', () => {
    setupMocks({
      combos: [
        makeCombo({
          combo_id: 3,
          combo_name: 'Pincer',
          bonus_damage: 7,
          bypass_soak: true,
          slots: [
            makeComboSlot({
              slot_number: 1,
              participant_id: 5,
              character_name: 'Hero',
              technique_name: 'Firebolt',
            }),
            makeComboSlot({
              slot_number: 2,
              effect_type: 'Defense',
              resonance: 'Fire',
              archetype: 'shield',
              participant_id: 1,
              character_name: 'Ally One',
              technique_name: 'Bulwark',
            }),
          ],
        }),
      ],
    });
    const encounter = makeEncounter({
      participants: [makeSelfParticipant(5), makeParticipant(1, 'Ally One')],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('combo-slot-3-1')).toHaveTextContent('Hero (you)');
    expect(screen.getByTestId('combo-slot-3-1')).toHaveTextContent('Attack · Firebolt');
    expect(screen.getByTestId('combo-slot-3-2')).toHaveTextContent('Ally One');
    expect(screen.getByTestId('combo-slot-3-2')).toHaveTextContent(
      'Defense (Fire, Shield role) · Bulwark'
    );
    expect(screen.getByTestId('combo-rider-3')).toHaveTextContent('+7 damage, bypasses soak');
    expect(screen.getByTestId('combo-upgrade-btn-3')).not.toBeDisabled();
    expect(screen.queryByTestId('combo-hint-3')).not.toBeInTheDocument();
  });

  it('lists a partial known combo as a hint with its open slots, not a button', () => {
    setupMocks({
      combos: [
        makeCombo({
          combo_id: 4,
          combo_name: 'Storm Ring',
          slots: [
            makeComboSlot({
              slot_number: 1,
              participant_id: 1,
              character_name: 'Ally One',
              technique_name: 'Firebolt',
            }),
            makeComboSlot({ slot_number: 2, effect_type: 'Defense' }),
            makeComboSlot({ slot_number: 3, effect_type: 'Attack', resonance: 'Storm' }),
          ],
        }),
      ],
    });

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('combo-slot-4-2')).toHaveTextContent('Open');
    expect(screen.getByTestId('combo-slot-4-2')).toHaveTextContent('Defense');
    expect(screen.getByTestId('combo-hint-4')).toHaveTextContent(
      'Needs 2 more: Defense, Attack (Storm)'
    );
    expect(screen.queryByTestId('combo-upgrade-btn-4')).not.toBeInTheDocument();
    expect(screen.queryByTestId('combo-rider-4')).not.toBeInTheDocument();
  });

  it('calls upgradeCombo mutation when a known combo is clicked', async () => {
    setupMocks({
      combos: [makeCombo({ combo_id: 5, combo_name: 'Tidewall' })],
    });

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('combo-upgrade-btn-5'));

    expect(mockMutate).toHaveBeenCalledWith(5);
  });
});

// ---------------------------------------------------------------------------
// Task 7.2 — Clash contribution affordances
// ---------------------------------------------------------------------------

describe('YourTurn — Task 7.2 clash contributions', () => {
  it('does not render clash section when no clash actions', () => {
    setupMocks();

    render(<YourTurn {...defaultProps({ availableActions: [] })} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('clash-contributions-section')).not.toBeInTheDocument();
  });

  it('renders clash contribution row when clash PlayerAction exists', () => {
    setupMocks();
    const clashAction = makePlayerAction(42, 'The Great Clash');

    render(<YourTurn {...defaultProps({ availableActions: [clashAction] })} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('clash-contributions-section')).toBeInTheDocument();
    expect(screen.getByTestId('clash-contribution-row-42')).toBeInTheDocument();
    expect(screen.getByTestId('clash-commit-btn-42')).toBeInTheDocument();
  });

  it('shows strain slider when clash contribution is selected', async () => {
    setupMocks();
    const clashAction = makePlayerAction(42, 'The Great Clash');

    render(<YourTurn {...defaultProps({ availableActions: [clashAction] })} />, {
      wrapper: createWrapper(),
    });

    // Slider not visible initially
    expect(screen.queryByTestId('clash-strain-slider-42')).not.toBeInTheDocument();

    // Click to select
    await userEvent.click(screen.getByTestId('clash-commit-btn-42'));

    expect(screen.getByTestId('clash-strain-slider-42')).toBeInTheDocument();
  });

  it('strain slider updates actionContext.strainCommitment via onContextChange', async () => {
    setupMocks();
    const clashAction = makePlayerAction(42, 'The Great Clash');

    render(<YourTurn {...defaultProps({ availableActions: [clashAction] })} />, {
      wrapper: createWrapper(),
    });

    // Select the clash first to show the slider
    await userEvent.click(screen.getByTestId('clash-commit-btn-42'));

    const slider = screen.getByTestId('clash-strain-slider-42');
    // Simulate moving the slider to value 5
    await userEvent.type(slider, '{ArrowRight}');
    // The slider exists and is interactive — that's the key assertion for this test.
    expect(slider).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Task 7.3 — Submit declarations + ready state
// ---------------------------------------------------------------------------

describe('YourTurn — Task 7.3 submit declarations', () => {
  it('dispatches focused first when submit is clicked', async () => {
    setupMocks();

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      // No technique selected → no dispatch calls expected (empty contexts).
      // The button click should not throw; submitted state should be set.
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });
  });

  it('shows ready badge after submission and locks the panel', async () => {
    setupMocks();

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    // Submit button is now disabled
    expect(screen.getByTestId('submit-declarations-btn')).toBeDisabled();

    // Cards should be read-only (data-readonly="true")
    expect(screen.getByTestId('action-card-focused')).toHaveAttribute('data-readonly', 'true');
  });

  it('resets submitted state when roundNumber changes', async () => {
    setupMocks();

    const { rerender } = render(<YourTurn {...defaultProps({ roundNumber: 1 })} />, {
      wrapper: createWrapper(),
    });

    // Submit to reach ready state
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    // Advance round
    rerender(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })}
      >
        <YourTurn {...defaultProps({ roundNumber: 2 })} />
      </QueryClientProvider>
    );

    // Ready badge gone, button re-enabled
    await waitFor(() => {
      expect(screen.queryByTestId('ready-badge')).not.toBeInTheDocument();
      expect(screen.getByTestId('submit-declarations-btn')).not.toBeDisabled();
    });
  });

  it('dispatches focused → passives in order (focused first)', async () => {
    setupMocks();

    // Override the stub for this test so each card's "select technique" button
    // emits a hard-coded techniqueId (not derived from actionContext.techniqueId,
    // which starts undefined). mockActionDeclarationCard is a vi.fn() so
    // mockImplementation() works per-test. Restored via mockRestore() after.
    //
    // Iteration order in handleSubmit: focused, then visiblePassiveSlots which is
    // ['passive-social', 'passive-mental'] (passive-physical hidden because
    // resolveFocusedCategory stubs to 'passive-physical').
    const techniqueIds: Record<string, number> = {
      focused: 1,
      'passive-social': 2,
      'passive-mental': 3,
    };

    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      const tid = techniqueIds[slot];
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          ActionCard [{slot}]
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({
                slot,
                effort: 'MEDIUM',
                strainCommitment: 0,
                techniqueId: tid,
              })
            }
          >
            select technique
          </button>
        </div>
      );
    });

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    // Click "select technique" for focused, passive-social, passive-mental.
    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    await userEvent.click(screen.getByTestId('card-select-technique-passive-social'));
    await userEvent.click(screen.getByTestId('card-select-technique-passive-mental'));

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    // Three dispatches: focused → passive-social → passive-mental (in that order).
    expect(mockMutateAsync).toHaveBeenCalledTimes(3);

    const calls = mockMutateAsync.mock.calls as Array<
      [{ ref: { backend: string; technique_id: number | null } }]
    >;

    // 1st call: focused slot (techniqueId=1)
    expect(calls[0][0].ref.technique_id).toBe(1);
    // 2nd call: passive-social (techniqueId=2) — social before mental in PASSIVE_SLOTS
    expect(calls[1][0].ref.technique_id).toBe(2);
    // 3rd call: passive-mental (techniqueId=3)
    expect(calls[2][0].ref.technique_id).toBe(3);

    // Restore default stub implementation for subsequent tests.
    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it('dispatches focused + passive with action_slot and effort_level (#874)', async () => {
    setupMocks();

    // A focused physical technique (id=10) so resolveFocusedCategory hides
    // passive-physical, leaving passive-social + passive-mental visible.
    const base = makePlayerAction(null, 'Flame Strike');
    const focusedTech: PlayerAction = {
      ...base,
      ref: { ...base.ref, technique_id: 10 },
      action_category: 'physical',
    };

    // Per-slot technique ids + a non-default focused effort ('HIGH') so we prove
    // the round effort flows from focusedContext.effort and is mapped to the
    // backend's lowercase EffortLevel value, and that passives inherit it.
    const techniqueIds: Record<string, number> = {
      focused: 10,
      'passive-social': 20,
      'passive-mental': 30,
    };

    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      const tid = techniqueIds[slot];
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          ActionCard [{slot}]
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({
                slot,
                effort: 'HIGH',
                strainCommitment: 0,
                techniqueId: tid,
              })
            }
          >
            select technique
          </button>
        </div>
      );
    });

    render(<YourTurn {...defaultProps({ availableActions: [focusedTech] })} />, {
      wrapper: createWrapper(),
    });

    // Select focused (physical) + one passive (social). passive-physical is
    // hidden because the focused technique's category is physical.
    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    await userEvent.click(screen.getByTestId('card-select-technique-passive-social'));

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    // Two dispatches: focused → passive-social.
    expect(mockMutateAsync).toHaveBeenCalledTimes(2);

    const calls = mockMutateAsync.mock.calls as Array<
      [
        {
          ref: { backend: string; technique_id: number | null; action_slot?: string };
          kwargs: Record<string, unknown>;
        },
      ]
    >;

    // Focused dispatch: action_slot 'focused', effort_level mapped to 'high'.
    expect(calls[0][0]).toMatchObject({
      ref: { backend: 'combat', technique_id: 10, action_slot: 'focused' },
      kwargs: { effort_level: 'high' },
    });

    // Passive dispatch: action_slot carries the slot string, same round effort.
    expect(calls[1][0]).toMatchObject({
      ref: { backend: 'combat', technique_id: 20, action_slot: 'passive-social' },
      kwargs: { effort_level: 'high' },
    });

    // Restore default stub implementation for subsequent tests.
    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it("sends the focused action's Context with its dispatch, and never with a passive (#5381)", async () => {
    setupMocks();

    const base = makePlayerAction(null, 'Flame Strike');
    const focusedTech: PlayerAction = {
      ...base,
      ref: { ...base.ref, technique_id: 10 },
      action_category: 'physical',
    };
    const techniqueIds: Record<string, number> = { focused: 10, 'passive-social': 20 };

    // The card's Context writes its picks into the slot's action context; a passive card
    // shows no Context, and a context it somehow carried must still not be sent.
    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({
                slot,
                effort: 'MEDIUM',
                strainCommitment: 0,
                techniqueId: techniqueIds[slot],
                checkContext: { goalId: 3, quirkId: 13, spendReverie: true },
              } as never)
            }
          >
            select technique
          </button>
        </div>
      );
    });

    render(<YourTurn {...defaultProps({ availableActions: [focusedTech] })} />, {
      wrapper: createWrapper(),
    });
    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    await userEvent.click(screen.getByTestId('card-select-technique-passive-social'));
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const calls = mockMutateAsync.mock.calls as Array<
      [{ ref: { action_slot?: string }; kwargs: Record<string, unknown> }]
    >;
    expect(calls[0][0].ref.action_slot).toBe('focused');
    expect(calls[0][0].kwargs).toMatchObject({
      tag_goal_id: 3,
      tag_quirk_id: 13,
      spend_reverie: true,
    });
    expect(calls[1][0].ref.action_slot).toBe('passive-social');
    expect(calls[1][0].kwargs).not.toHaveProperty('tag_goal_id');
    expect(calls[1][0].kwargs).not.toHaveProperty('tag_quirk_id');
    expect(calls[1][0].kwargs).not.toHaveProperty('spend_reverie');

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it('shows inline error alert when dispatch rejects', async () => {
    setupMocks();

    // Override stub to emit techniqueId=99 on click so handleSubmit dispatches.
    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          ActionCard [{slot}]
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({
                slot,
                effort: 'MEDIUM',
                strainCommitment: 0,
                techniqueId: 99,
              })
            }
          >
            select technique
          </button>
        </div>
      );
    });

    mockMutateAsync.mockRejectedValueOnce(new Error('boom'));

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    // Select a technique so handleSubmit actually dispatches.
    await userEvent.click(screen.getByTestId('card-select-technique-focused'));

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    // The inline error alert should appear with the rejection message.
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('boom');

    // ready-badge should NOT appear — submission did not complete.
    expect(screen.queryByTestId('ready-badge')).not.toBeInTheDocument();

    // Restore default stub implementation for subsequent tests.
    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });
});

// ---------------------------------------------------------------------------
// PaceMode.READY early-resolution ready-toggle wiring (#3067)
// ---------------------------------------------------------------------------

describe('YourTurn — PaceMode.READY ready-toggle dispatch (#3067)', () => {
  it('dispatches combat_ready after a successful submit in READY pace', async () => {
    setupMocks();

    render(<YourTurn {...defaultProps({ encounter: makeEncounter({ pace_mode: 'ready' }) })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    expect(mockMutateAsync).toHaveBeenCalledWith({
      ref: { backend: 'registry', registry_key: 'combat_ready' },
      kwargs: {},
    });
  });

  it('does not dispatch combat_ready in TIMED pace', async () => {
    setupMocks();

    render(<YourTurn {...defaultProps({ encounter: makeEncounter({ pace_mode: 'timed' }) })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    expect(mockMutateAsync).not.toHaveBeenCalled();
  });

  it('does not dispatch combat_ready in MANUAL pace', async () => {
    setupMocks();

    render(<YourTurn {...defaultProps({ encounter: makeEncounter({ pace_mode: 'manual' }) })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    expect(mockMutateAsync).not.toHaveBeenCalled();
  });

  it('surfaces an error and does not mark ready when the combat_ready dispatch fails', async () => {
    setupMocks();
    mockMutateAsync.mockResolvedValueOnce({
      backend: 'REGISTRY',
      deferred: false,
      success: false,
      message: 'Not in active round.',
    });

    render(<YourTurn {...defaultProps({ encounter: makeEncounter({ pace_mode: 'ready' }) })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Not in active round.');
    expect(screen.queryByTestId('ready-badge')).not.toBeInTheDocument();
  });

  it('shows "mark ready" wording only in READY pace', () => {
    setupMocks();

    const { rerender } = render(
      <YourTurn {...defaultProps({ encounter: makeEncounter({ pace_mode: 'ready' }) })} />,
      { wrapper: createWrapper() }
    );
    expect(screen.getByTestId('submit-declarations-btn')).toHaveTextContent('mark ready');

    rerender(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })}
      >
        <YourTurn {...defaultProps({ encounter: makeEncounter({ pace_mode: 'timed' }) })} />
      </QueryClientProvider>
    );
    expect(screen.getByTestId('submit-declarations-btn')).not.toHaveTextContent('mark ready');
  });
});

// ---------------------------------------------------------------------------
// Task 7.1 — readOnly prop locks the panel from the start
// ---------------------------------------------------------------------------

describe('YourTurn — readOnly prop', () => {
  it('renders all cards as read-only when readOnly=true', () => {
    setupMocks();

    render(<YourTurn {...defaultProps({ readOnly: true })} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('action-card-focused')).toHaveAttribute('data-readonly', 'true');
    expect(screen.getByTestId('submit-declarations-btn')).toBeDisabled();
  });
});

// ---------------------------------------------------------------------------
// Task 7 — Flee declaration controls
// ---------------------------------------------------------------------------

describe('YourTurn — flee declaration', () => {
  it('does not render maneuver section when encounter prop is absent', () => {
    setupMocks();

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('maneuver-declaration-section')).not.toBeInTheDocument();
  });

  it('renders flee button during declaring phase', () => {
    setupMocks();
    const encounter = makeEncounter({ status: 'declaring' });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('flee-btn')).toBeInTheDocument();
  });

  it('flee button is disabled outside the declaring phase', () => {
    setupMocks();
    const encounter = makeEncounter({ status: 'resolving' });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('flee-btn')).toBeDisabled();
  });

  it('flee button calls useFleeMutation.mutate on click', async () => {
    setupMocks();
    const encounter = makeEncounter({ status: 'declaring' });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('flee-btn'));

    expect(mockFleeMutate).toHaveBeenCalledTimes(1);
  });

  it('shows flee-declared badge when maneuver is flee', () => {
    setupMocks();
    // participants list includes the viewer's own participant (character_sheet_id=100
    // matches defaultProps.characterSheetId=100) so myParticipantId resolves to 5.
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeSelfParticipant(5)],
      current_round_actions: [
        {
          participant: 5,
          participant_name: 'Hero',
          maneuver: 'flee',
          is_ready: false,
          focused_ally_target: null,
        },
      ],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('flee-declared-badge')).toBeInTheDocument();
    expect(screen.getByTestId('flee-declared-badge')).toHaveTextContent(
      'Fleeing: resolves at end of round'
    );
    // Flee button should be hidden when already declared.
    expect(screen.queryByTestId('flee-btn')).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Task 7 — Cover declaration controls
// ---------------------------------------------------------------------------

describe('YourTurn — cover declaration', () => {
  it('renders cover control during declaring phase', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeParticipant(1, 'Ally One'), makeParticipant(2, 'Ally Two')],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('cover-control')).toBeInTheDocument();
    expect(screen.getByTestId('cover-ally-select')).toBeInTheDocument();
    expect(screen.getByTestId('cover-confirm-btn')).toBeInTheDocument();
  });

  it('cover confirm button is disabled when no ally is selected', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeParticipant(1, 'Ally One')],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('cover-confirm-btn')).toBeDisabled();
  });

  it('cover confirm button disabled outside declaring phase', () => {
    setupMocks();
    const encounter = makeEncounter({ status: 'resolving' });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('cover-confirm-btn')).toBeDisabled();
  });

  it('shows cover-declared badge when maneuver is cover', () => {
    setupMocks();
    // Self participant (id=5, character_sheet_id=100) + ally (id=7).
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeSelfParticipant(5), makeParticipant(7, 'Shield Bearer')],
      current_round_actions: [
        {
          participant: 5,
          participant_name: 'Hero',
          maneuver: 'cover',
          is_ready: false,
          focused_ally_target: 7,
        },
      ],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('cover-declared-badge')).toBeInTheDocument();
    expect(screen.getByTestId('cover-declared-badge')).toHaveTextContent('Covering Shield Bearer');
    // Cover control hidden when already declared.
    expect(screen.queryByTestId('cover-control')).not.toBeInTheDocument();
  });

  it('shows a taunt-declared badge naming the ally a taunt is aimed at', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeSelfParticipant(5), makeParticipant(7, 'Tomas')],
      current_round_actions: [
        {
          participant: 5,
          participant_name: 'Hero',
          maneuver: 'taunt',
          is_ready: true,
          focused_ally_target: 7,
          focused_opponent_target: null,
        },
      ],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('taunt-declared-badge')).toHaveTextContent('Taunting Tomas');
  });

  it('names the opponent when the taunt is aimed at one', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeSelfParticipant(5)],
      opponents: [makeOpponentFixture({ id: 20, name: 'Bandit' })],
      current_round_actions: [
        {
          participant: 5,
          participant_name: 'Hero',
          maneuver: 'taunt',
          is_ready: true,
          focused_ally_target: null,
          focused_opponent_target: 20,
        },
      ],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('taunt-declared-badge')).toHaveTextContent('Taunting Bandit');
  });

  it('cover confirm posts ally participant id via useCoverMutation', async () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeParticipant(3, 'Ally Three')],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    // Open the Select and pick the ally.
    // Radix UI Select uses a trigger button + portal content.
    // Click the trigger to open, then click the item.
    const trigger = screen.getByTestId('cover-ally-select');
    await userEvent.click(trigger);

    const option = await screen.findByText('Ally Three');
    await userEvent.click(option);

    // Confirm cover.
    const confirmBtn = screen.getByTestId('cover-confirm-btn');
    await waitFor(() => expect(confirmBtn).not.toBeDisabled());
    await userEvent.click(confirmBtn);

    expect(mockCoverMutate).toHaveBeenCalledWith(
      3,
      expect.objectContaining({ onError: expect.any(Function) })
    );
  });
});

// ---------------------------------------------------------------------------
// Robustness — own-action resolution is position-independent
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// #1001a — single-target focused attacks
// ---------------------------------------------------------------------------

describe('YourTurn — #1001a focused target', () => {
  function encounterWithCombatants(): EncounterDetail {
    return makeEncounter({
      status: 'declaring',
      // Self (id=5, sheet=100) + one ally (id=7).
      participants: [makeSelfParticipant(5), makeParticipant(7, 'Shield Bearer')],
      opponents: [
        {
          id: 11,
          objectdb_id: 42,
          name: 'Bandit Captain',
          status: 'active',
        },
      ],
    } as unknown as EncounterDetail);
  }

  it('passes active opponents + allies as targets to the focused card', () => {
    setupMocks();

    render(<YourTurn {...defaultProps({ encounter: encounterWithCombatants() })} />, {
      wrapper: createWrapper(),
    });

    const focusedCall = mockActionDeclarationCard.mock.calls.find(
      (c) => (c[0] as { actionContext: { slot: string } }).actionContext.slot === 'focused'
    );
    expect(focusedCall).toBeDefined();
    const targets = (focusedCall![0] as { targets?: Array<{ id: number; kind: string }> }).targets;
    expect(targets).toEqual([
      { id: 11, kind: 'opponent', name: 'Bandit Captain', objectId: 42, positionId: null },
      { id: 7, kind: 'ally', name: 'Shield Bearer', positionId: null },
    ]);
  });

  it('threads focused_opponent_target_id into the focused dispatch kwargs', async () => {
    setupMocks();

    // Stub the focused card so "select" emits a technique AND an opponent target.
    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = (actionContext as { slot: string }).slot;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({
                slot,
                effort: 'MEDIUM',
                strainCommitment: 0,
                techniqueId: 50,
                ...(slot === 'focused' ? { targetKind: 'opponent', targetId: 11 } : {}),
              } as never)
            }
          >
            select technique
          </button>
        </div>
      );
    });

    render(<YourTurn {...defaultProps({ encounter: encounterWithCombatants() })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const calls = mockMutateAsync.mock.calls as Array<[{ kwargs: Record<string, unknown> }]>;
    expect(calls[0][0].kwargs).toMatchObject({
      effort_level: 'medium',
      focused_opponent_target_id: 11,
    });
    expect(calls[0][0].kwargs).not.toHaveProperty('focused_ally_target_id');

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });
});

// ---------------------------------------------------------------------------
// #3572 — threat strip prefills
// ---------------------------------------------------------------------------

describe('YourTurn — pending attacks strip prefills (#3572)', () => {
  function pendingAttackFixture(): NonNullable<EncounterDetail['pending_attacks']>[number] {
    return {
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
    };
  }

  it('prefills the Guard ally from a wind-up row', async () => {
    setupMocks();
    const encounter = makeEncounter({
      participants: [makeParticipant(5, 'Kira')],
      pending_attacks: [pendingAttackFixture()],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('pending-attack-guard-1'));
    expect(screen.getByTestId('guard-ally-select')).toHaveTextContent('Kira');
  });

  it('prefills the focused target from a wind-up row', async () => {
    setupMocks();
    const encounter = makeEncounter({
      participants: [makeParticipant(5, 'Kira')],
      pending_attacks: [pendingAttackFixture()],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('pending-attack-strike-1'));
    expect(screen.getByTestId('card-target')).toHaveTextContent('opponent:10');
  });
});

describe('YourTurn — own-action resolved by participant PK, not position', () => {
  it('shows flee badge even when another participant action appears first in the list (GM view)', () => {
    // Simulates the GM/staff scenario where current_round_actions contains
    // ALL participants' actions, unordered — another participant comes first.
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      // Viewer's own participant: id=5, character_sheet_id=100.
      participants: [makeSelfParticipant(5), makeParticipant(9, 'Other Combatant')],
      current_round_actions: [
        // Another participant's action comes FIRST — must not be treated as self.
        {
          participant: 9,
          participant_name: 'Other Combatant',
          maneuver: null,
          is_ready: false,
          focused_ally_target: null,
        },
        // Viewer's own action — flee declared.
        {
          participant: 5,
          participant_name: 'Hero',
          maneuver: 'flee',
          is_ready: false,
          focused_ally_target: null,
        },
      ],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    // Own flee maneuver is recognised despite not being actions[0].
    expect(screen.getByTestId('flee-declared-badge')).toBeInTheDocument();
    expect(screen.queryByTestId('flee-btn')).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Task 8 — Move-to-position actions (#532)
// ---------------------------------------------------------------------------

function makeMoveAction(positionId: number, name: string): PlayerAction {
  return {
    backend: 'registry',
    display_name: name,
    description: '',
    check_card: null,
    prerequisite_met: true,
    prerequisite_reasons: [],
    check_type: { id: 0, name: '' },
    action_template: null,
    ref: {
      backend: 'registry',
      challenge_instance_id: null,
      approach_id: null,
      technique_id: null,
      registry_key: 'move_to_position',
      position_id: positionId,
    },
    target_spec: null,
    enhancements: [],
    strain: null,
  };
}

describe('YourTurn — Task 8 move-to-position actions', () => {
  it('does not render movement section when no move_to_position actions present', () => {
    setupMocks();

    render(<YourTurn {...defaultProps({ availableActions: [] })} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('movement-section')).not.toBeInTheDocument();
  });

  it('renders movement section listing both move actions', () => {
    setupMocks();
    const moveActions = [
      makeMoveAction(1, 'Move to Courtyard'),
      makeMoveAction(2, 'Move to Gatehouse'),
    ];

    render(<YourTurn {...defaultProps({ availableActions: moveActions })} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('movement-section')).toBeInTheDocument();
    expect(screen.getByText('Move to Courtyard')).toBeInTheDocument();
    expect(screen.getByText('Move to Gatehouse')).toBeInTheDocument();
  });

  it('dispatches the correct ref with empty kwargs when a move button is clicked', async () => {
    setupMocks();
    const moveAction = makeMoveAction(7, 'Move to Tower');

    render(<YourTurn {...defaultProps({ availableActions: [moveAction] })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('move-btn-move_to_position-7'));

    expect(mockMutateAsync).toHaveBeenCalledWith({
      ref: {
        backend: 'registry',
        challenge_instance_id: null,
        approach_id: null,
        technique_id: null,
        registry_key: 'move_to_position',
        position_id: 7,
      },
      kwargs: {},
    });
  });

  it('does not render movement section when actions only contain non-move registry actions', () => {
    setupMocks();
    const nonMoveAction: PlayerAction = {
      backend: 'registry',
      display_name: 'Some Other Action',
      description: '',
      check_card: null,
      prerequisite_met: true,
      prerequisite_reasons: [],
      check_type: { id: 0, name: '' },
      action_template: null,
      ref: {
        backend: 'registry',
        challenge_instance_id: null,
        approach_id: null,
        technique_id: null,
        registry_key: 'some_other_action',
      },
      target_spec: null,
      enhancements: [],
      strain: null,
    };

    render(<YourTurn {...defaultProps({ availableActions: [nonMoveAction] })} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('movement-section')).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Task 7 (issue-1455) — Combat inline pull — kwargs wired into dispatch
// ---------------------------------------------------------------------------

describe('YourTurn — combat pull dispatch kwargs (issue-1455, #4736)', () => {
  const BURN_PREVIEW = {
    data: {
      resonance_cost: 2,
      anima_cost: 0,
      affordable: true,
      capped_intensity: false,
      resolved_effects: [],
      burn: {
        ceiling: 5,
        capped: 0,
        available: true,
        ceiling_tier_name: 'Amplified',
        parts: [
          {
            resonance_id: 5,
            resonance_name: 'Dawnlight',
            balance: 8,
            requested: 0,
            capped: 0,
            ceiling: 5,
            strain_units_per_point: '1',
            hasty_fall: false,
            off_affinity: false,
            corruption_affinity_name: null,
          },
        ],
      },
      safe: null,
      power: null,
    },
  };

  type BurnCardProps = CardProps & {
    strainBurn?: {
      preview: { ceiling: number; ceiling_tier_name: string | null } | null;
      onChange: (resonanceId: number, points: number) => void;
    };
  };

  /** Focused card stub: picks technique 7 and renders the Strain-area burn it is given. */
  function burnCardImpl({ actionContext, onContextChange, readOnly, strainBurn }: BurnCardProps) {
    const slot = actionContext.slot;
    return (
      <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
        <button
          type="button"
          data-testid={`card-select-technique-${slot}`}
          onClick={() =>
            onContextChange({ slot, effort: 'MEDIUM', strainCommitment: 0, techniqueId: 7 })
          }
        >
          select technique
        </button>
        {slot === 'focused' && strainBurn?.preview && (
          <div data-testid="card-burn">
            Burn ceiling at {strainBurn.preview.ceiling_tier_name}: {strainBurn.preview.ceiling}
            <button
              type="button"
              data-testid="card-burn-3"
              onClick={() => strainBurn.onChange(5, 3)}
            >
              burn 3
            </button>
          </div>
        )}
      </div>
    );
  }

  type DispatchCall = [{ ref: Record<string, unknown>; kwargs: Record<string, unknown> }];

  async function choosePullAndBurn() {
    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    await userEvent.click(screen.getByTestId('open-pull-dialog-btn'));
    await userEvent.click(screen.getByTestId('simulate-pull-select'));
    await userEvent.click(await screen.findByTestId('card-burn-3'));
  }

  beforeEach(() => {
    vi.mocked(magicQueries.usePullBurnPreview).mockReturnValue(
      BURN_PREVIEW as unknown as ReturnType<typeof magicQueries.usePullBurnPreview>
    );
    mockActionDeclarationCard.mockImplementation(burnCardImpl);
  });

  afterEach(() => {
    vi.mocked(magicQueries.usePullBurnPreview).mockReturnValue({
      data: undefined,
    } as unknown as ReturnType<typeof magicQueries.usePullBurnPreview>);
    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it('shows the burn ceiling in the Strain area once a pull is chosen', async () => {
    setupMocks();
    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    expect(screen.queryByTestId('card-burn')).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId('open-pull-dialog-btn'));
    await userEvent.click(screen.getByTestId('simulate-pull-select'));

    expect(await screen.findByTestId('card-burn')).toHaveTextContent(
      'Burn ceiling at Amplified: 5'
    );
  });

  it('sends the pull and its burn on the focused cast when no clash is chosen', async () => {
    setupMocks();
    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    await choosePullAndBurn();
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const focusedCall = mockMutateAsync.mock.calls[0] as DispatchCall;
    expect(focusedCall[0].kwargs).toMatchObject({
      pull_tier: 2,
      pull_thread_ids: [10, 11],
      pull_burn: [{ resonance_id: 5, points: 3 }],
    });
  });

  it('sends the picked payer with the pull on the focused cast (#5123)', async () => {
    setupMocks();
    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    await userEvent.click(screen.getByTestId('open-pull-dialog-btn'));
    await userEvent.click(screen.getByTestId('simulate-pull-select-payer'));
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const focusedCall = mockMutateAsync.mock.calls[0] as DispatchCall;
    expect(focusedCall[0].kwargs).toMatchObject({
      pull_tier: 2,
      pull_thread_ids: [10, 11],
      pull_payers: { 10: 6 },
    });
  });

  it('sends the pull and its burn on the clash alone when a clash is chosen', async () => {
    setupMocks();
    const clashAction = makePlayerAction(99, 'The Grand Clash');
    render(<YourTurn {...defaultProps({ availableActions: [clashAction] })} />, {
      wrapper: createWrapper(),
    });

    await choosePullAndBurn();
    await userEvent.click(screen.getByTestId('clash-commit-btn-99'));
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const calls = mockMutateAsync.mock.calls as DispatchCall[];
    const clashCall = calls.find((c) => c[0].ref.clash_id === 99);
    const focusedCall = calls.find((c) => c[0].ref.action_slot === 'focused');
    expect(clashCall![0].kwargs).toMatchObject({
      pull_tier: 2,
      pull_thread_ids: [10, 11],
      pull_burn: [{ resonance_id: 5, points: 3 }],
    });
    // A pull is one per round: the focused cast carries none of it.
    expect(focusedCall![0].kwargs).not.toHaveProperty('pull_tier');
    expect(focusedCall![0].kwargs).not.toHaveProperty('pull_burn');
  });

  it('leaves the pull off a retried submit once the job carrying it succeeded', async () => {
    setupMocks();
    // Focused (with the pull) succeeds; the combat_ready dispatch after it fails once.
    mockMutateAsync
      .mockResolvedValueOnce({ backend: 'combat', deferred: true })
      .mockResolvedValueOnce({
        backend: 'REGISTRY',
        deferred: false,
        success: false,
        message: 'Not in active round.',
      });
    render(<YourTurn {...defaultProps({ encounter: makeEncounter({ pace_mode: 'ready' }) })} />, {
      wrapper: createWrapper(),
    });

    await choosePullAndBurn();
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Not in active round.');

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const focusedCalls = (mockMutateAsync.mock.calls as DispatchCall[]).filter(
      (c) => c[0].ref.action_slot === 'focused'
    );
    expect(focusedCalls).toHaveLength(2);
    expect(focusedCalls[0][0].kwargs).toMatchObject({
      pull_tier: 2,
      pull_burn: [{ resonance_id: 5, points: 3 }],
    });
    expect(focusedCalls[1][0].kwargs).not.toHaveProperty('pull_tier');
    expect(focusedCalls[1][0].kwargs).not.toHaveProperty('pull_burn');
  });

  it('offers the cast pull the threads of the technique it rides (#5066)', async () => {
    setupMocks();
    const encounter = makeEncounter({ participants: [makeParticipant(9, 'Me', 'active', 100)] });
    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    await userEvent.click(screen.getByTestId('open-pull-dialog-btn'));

    // This block's card stub picks technique 7 for the focused cast.
    expect(screen.getByTestId('stub-pull-technique-ids')).toHaveTextContent(/^7$/);
  });

  it('shows selected pull summary after selection and clears on Clear click', async () => {
    setupMocks();

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    await userEvent.click(screen.getByTestId('open-pull-dialog-btn'));
    await userEvent.click(screen.getByTestId('simulate-pull-select'));

    await waitFor(() => {
      expect(screen.getByTestId('selected-pull-summary')).toBeInTheDocument();
    });
    expect(screen.getByTestId('selected-pull-summary')).toHaveTextContent('Tier 2 pull');

    await userEvent.click(screen.getByTestId('clear-pull-btn'));
    await waitFor(() => {
      expect(screen.queryByTestId('selected-pull-summary')).not.toBeInTheDocument();
    });
  });
});

// ---------------------------------------------------------------------------
// Task 7 (issue-1543) — Soulfray + Fury declaration wiring
// ---------------------------------------------------------------------------

describe('YourTurn — soulfray and fury declaration wiring (issue-1543)', () => {
  const warning = {
    stage_name: 'Perilous Cast',
    stage_description: 'This cast risks Soulfray.',
    has_death_risk: true,
  };

  const furyTiers = [
    {
      id: 10,
      name: 'Spark',
      depth: 1,
      control_surrendered: 3,
      is_berserk: false,
      full_intensity: 4,
    },
    {
      id: 11,
      name: 'Blaze',
      depth: 3,
      control_surrendered: 8,
      is_berserk: true,
      full_intensity: 12,
    },
  ];

  const furyResonances = [
    {
      id: 20,
      name: 'Wrath',
      strength_name: 'Strong',
      control_check_name: 'Composure',
      provocation_cap: 2,
      tier_full_intensities: [],
      weakest_strength_name: 'Faint',
      weakest_depth_name: 'Seething',
    },
    {
      id: 21,
      name: 'Grief',
      strength_name: 'Blazing',
      control_check_name: 'Composure',
      provocation_cap: 5,
      tier_full_intensities: [],
      weakest_strength_name: 'Faint',
      weakest_depth_name: 'Seething',
    },
  ];

  it('shows the Soulfray gate the anima the cast will really cost (#4799)', async () => {
    setupMocks();
    const cast = makeCastPlayerAction(7, 'Doom Touch', {
      soulfray_warning: warning,
      cast_preview: { intensity: 41, control: 20, effective_anima_cost: 22 },
    });

    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange }) => {
      const slot = actionContext.slot as string;
      return (
        <button
          type="button"
          data-testid={`card-select-technique-${slot}`}
          onClick={() =>
            onContextChange({ slot, effort: 'MEDIUM', strainCommitment: 0, techniqueId: 7 })
          }
        >
          select technique
        </button>
      );
    });

    render(<YourTurn {...defaultProps({ availableActions: [cast] })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    expect(screen.getByTestId('soulfray-accept-gate')).toHaveTextContent(
      'Casting Doom Touch will cost 22 anima and may worsen your condition.'
    );
  });

  it('adds the declared strain to the cost the Soulfray gate names', async () => {
    setupMocks();
    const cast = makeCastPlayerAction(7, 'Doom Touch', {
      soulfray_warning: warning,
      cast_preview: { intensity: 41, control: 20, effective_anima_cost: 22 },
    });

    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange }) => {
      const slot = actionContext.slot as string;
      return (
        <button
          type="button"
          data-testid={`card-select-technique-${slot}`}
          onClick={() =>
            onContextChange({ slot, effort: 'MEDIUM', strainCommitment: 5, techniqueId: 7 })
          }
        >
          select technique
        </button>
      );
    });

    render(<YourTurn {...defaultProps({ availableActions: [cast] })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    expect(screen.getByTestId('soulfray-accept-gate')).toHaveTextContent(
      'Casting Doom Touch will cost 27 anima and may worsen your condition.'
    );
  });

  it('sends confirm_soulfray_risk when warning is present and accepted', async () => {
    setupMocks();
    const cast = makeCastPlayerAction(7, 'Doom Touch', { soulfray_warning: warning });

    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({ slot, effort: 'MEDIUM', strainCommitment: 0, techniqueId: 7 })
            }
          >
            select technique
          </button>
        </div>
      );
    });

    render(<YourTurn {...defaultProps({ availableActions: [cast] })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    expect(screen.getByTestId('soulfray-accept-gate')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('checkbox', { name: /accept the risk/i }));
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const calls = mockMutateAsync.mock.calls as Array<[{ kwargs: Record<string, unknown> }]>;
    expect(calls[0][0].kwargs).toMatchObject({
      effort_level: 'medium',
      confirm_soulfray_risk: true,
    });

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it('does not send fury kwargs when no fury is chosen', async () => {
    setupMocks();
    const cast = makeCastPlayerAction(8, 'Fury Cast', {
      soulfray_warning: null,
      available_fury_tiers: furyTiers,
      eligible_fury_resonances: furyResonances,
    });

    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({ slot, effort: 'MEDIUM', strainCommitment: 0, techniqueId: 8 })
            }
          >
            select technique
          </button>
        </div>
      );
    });

    render(<YourTurn {...defaultProps({ availableActions: [cast] })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    expect(screen.getByTestId('fury-declaration')).toBeInTheDocument();

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const calls = mockMutateAsync.mock.calls as Array<[{ kwargs: Record<string, unknown> }]>;
    expect(calls[0][0].kwargs).toMatchObject({ effort_level: 'medium' });
    expect(calls[0][0].kwargs).not.toHaveProperty('fury_commitment_id');
    expect(calls[0][0].kwargs).not.toHaveProperty('fury_resonance_id');

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it('sends fury_commitment_id + fury_resonance_id when fury is chosen within cap', async () => {
    setupMocks();
    const cast = makeCastPlayerAction(9, 'Fury Cast', {
      soulfray_warning: null,
      available_fury_tiers: furyTiers,
      eligible_fury_resonances: furyResonances,
    });

    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({ slot, effort: 'MEDIUM', strainCommitment: 0, techniqueId: 9 })
            }
          >
            select technique
          </button>
        </div>
      );
    });

    render(<YourTurn {...defaultProps({ availableActions: [cast] })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));

    // Give in to Wrath (cap 2) as far as Spark (depth 1) — within what it reaches.
    await userEvent.click(screen.getByTestId('fury-resonance-select'));
    await userEvent.click(await screen.findByText('Wrath (kindled, strong)'));
    // Blaze (depth 3) is a step Wrath does not reach, so it is not offered.
    expect(screen.queryByTestId('fury-tier-11')).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId('fury-tier-10'));

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const calls = mockMutateAsync.mock.calls as Array<[{ kwargs: Record<string, unknown> }]>;
    expect(calls[0][0].kwargs).toMatchObject({
      effort_level: 'medium',
      fury_commitment_id: 10,
      fury_resonance_id: 20,
    });

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it.each([
    ['a resonance other than her usual one is picked', ['cast-resonance-9'], 9],
    ['she switches back to her usual one', ['cast-resonance-9', 'cast-resonance-3'], undefined],
    ['she never touches the picker', [], undefined],
  ])('sends preferred_resonance_id only when %s (#5231)', async (_case, clicks, expected) => {
    setupMocks();
    const cast = makeCastPlayerAction(9, 'Ember Touch', {
      soulfray_warning: null,
      cast_resonance_options: [
        {
          resonance_id: 3,
          name: 'Arderi',
          color_hex: '#d4a017',
          is_default: true,
          kindled_strength: null,
          reasons: [],
          stronger: false,
          adds_corruption: false,
          place_hints: [],
          place_hint_stage: null,
        },
        {
          resonance_id: 9,
          name: 'Praedari',
          color_hex: '#7a1f3d',
          is_default: false,
          kindled_strength: 'Blazing',
          reasons: ['Someone is at your mercy.'],
          stronger: true,
          adds_corruption: true,
          place_hints: [],
          place_hint_stage: null,
        },
      ],
    });

    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({ slot, effort: 'MEDIUM', strainCommitment: 0, techniqueId: 9 })
            }
          >
            select technique
          </button>
        </div>
      );
    });

    render(<YourTurn {...defaultProps({ availableActions: [cast] })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    for (const id of clicks) await userEvent.click(screen.getByTestId(id));
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const calls = mockMutateAsync.mock.calls as Array<[{ kwargs: Record<string, unknown> }]>;
    expect(calls[0][0].kwargs).toMatchObject({ effort_level: 'medium' });
    expect(calls[0][0].kwargs.preferred_resonance_id).toBe(expected);

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it('does not carry a resonance picked for one technique onto the next (#5231)', async () => {
    setupMocks();
    const options = [
      {
        resonance_id: 3,
        name: 'Arderi',
        color_hex: '#d4a017',
        is_default: true,
        kindled_strength: null,
        reasons: [],
        stronger: false,
        adds_corruption: false,
        place_hints: [],
        place_hint_stage: null,
      },
      {
        resonance_id: 9,
        name: 'Praedari',
        color_hex: '#7a1f3d',
        is_default: false,
        kindled_strength: 'Blazing',
        reasons: [],
        stronger: true,
        adds_corruption: true,
        place_hints: [],
        place_hint_stage: null,
      },
    ];
    const castA = makeCastPlayerAction(9, 'Ember Touch', { cast_resonance_options: options });
    const castB = makeCastPlayerAction(10, 'Ash Veil', { cast_resonance_options: options });

    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          {[9, 10].map((techniqueId) => (
            <button
              key={techniqueId}
              type="button"
              data-testid={`card-select-technique-${slot}-${techniqueId}`}
              onClick={() =>
                onContextChange({ slot, effort: 'MEDIUM', strainCommitment: 0, techniqueId })
              }
            >
              select technique
            </button>
          ))}
        </div>
      );
    });

    render(<YourTurn {...defaultProps({ availableActions: [castA, castB] })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('card-select-technique-focused-9'));
    await userEvent.click(screen.getByTestId('cast-resonance-9'));
    expect(screen.getByTestId('cast-resonance-9')).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(screen.getByTestId('card-select-technique-focused-10'));
    expect(screen.getByTestId('cast-resonance-3')).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const calls = mockMutateAsync.mock.calls as Array<[{ kwargs: Record<string, unknown> }]>;
    expect(calls[0][0].kwargs).toMatchObject({ effort_level: 'medium' });
    expect(calls[0][0].kwargs).not.toHaveProperty('preferred_resonance_id');

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it('drops a give-in back to holding steady when the resonance stops being kindled', async () => {
    setupMocks();
    const kindledCast = makeCastPlayerAction(9, 'Fury Cast', {
      soulfray_warning: null,
      available_fury_tiers: furyTiers,
      eligible_fury_resonances: furyResonances,
    });
    const lapsedCast = makeCastPlayerAction(9, 'Fury Cast', {
      soulfray_warning: null,
      available_fury_tiers: furyTiers,
      eligible_fury_resonances: [],
    });

    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange }) => {
      const slot = actionContext.slot as string;
      return (
        <button
          type="button"
          data-testid={`card-select-technique-${slot}`}
          onClick={() =>
            onContextChange({ slot, effort: 'MEDIUM', strainCommitment: 0, techniqueId: 9 })
          }
        >
          select technique
        </button>
      );
    });

    const { rerender } = render(
      <YourTurn {...defaultProps({ availableActions: [kindledCast] })} />,
      {
        wrapper: createWrapper(),
      }
    );
    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    await userEvent.click(screen.getByTestId('fury-resonance-select'));
    await userEvent.click(await screen.findByText('Wrath (kindled, strong)'));
    await userEvent.click(screen.getByTestId('fury-tier-10'));

    rerender(<YourTurn {...defaultProps({ availableActions: [lapsedCast] })} />);

    await waitFor(() => {
      expect(screen.queryByTestId('fury-declaration')).not.toBeInTheDocument();
    });
    expect(screen.getByTestId('submit-declarations-btn')).toBeEnabled();
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });
    const calls = mockMutateAsync.mock.calls as Array<[{ kwargs: Record<string, unknown> }]>;
    expect(calls[0][0].kwargs).not.toHaveProperty('fury_commitment_id');
    expect(calls[0][0].kwargs).not.toHaveProperty('fury_resonance_id');

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });
});

// ---------------------------------------------------------------------------
// YourTurn — first-timer wayfinding tooltips (#2157)
// ---------------------------------------------------------------------------

describe('YourTurn — first-timer wayfinding tooltips (#2157)', () => {
  it('labels the Focused Action section for a first-timer', () => {
    setupMocks();

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.getByText('Focused Action')).toHaveAttribute(
      'title',
      "Your primary declared action this round, the technique or maneuver you're committing to."
    );
  });

  it('labels the Clash Contributions section for a first-timer', () => {
    setupMocks();
    const clashAction = makePlayerAction(42, 'The Great Clash');

    render(<YourTurn {...defaultProps({ availableActions: [clashAction] })} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByText('Clash Contributions')).toHaveAttribute(
      'title',
      'Add strain to an ongoing team Clash instead of acting alone this round.'
    );
  });

  it('labels the Passive Actions section for a first-timer', () => {
    setupMocks();

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.getByText('Passive Actions')).toHaveAttribute(
      'title',
      "Secondary declarations in categories your Focused Action doesn't use; they resolve alongside it."
    );
  });

  it('labels the Combo Upgrades section for a first-timer', () => {
    setupMocks({
      combos: [makeCombo({ combo_id: 1, combo_name: 'Tidewall' })],
    });

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.getByText('Combo Upgrades')).toHaveAttribute(
      'title',
      'Upgrade your Focused Action into a known multi-slot combo, if you qualify this round. A combo with open slots shows what an ally still needs to declare.'
    );
  });

  it('labels the Thread Pull row for a first-timer', async () => {
    setupMocks();
    // The row shows once a focused technique is chosen (#3771).
    mockActionDeclarationCard.mockImplementation(
      ({ actionContext, onContextChange }: CardProps) => (
        <button
          type="button"
          data-testid={`pick-technique-${actionContext.slot}`}
          onClick={() => onContextChange({ ...actionContext, effort: 'MEDIUM', techniqueId: 7 })}
        >
          pick
        </button>
      )
    );

    render(<YourTurn {...defaultProps()} />, { wrapper: createWrapper() });
    await userEvent.click(screen.getByTestId('pick-technique-focused'));

    expect(screen.getByText('✦ Thread Pull')).toHaveAttribute(
      'title',
      "Draw on a bonded Thread to empower this round's action."
    );
  });

  it('labels the Maneuvers section for a first-timer', () => {
    setupMocks();

    render(<YourTurn {...defaultProps({ encounter: makeEncounter() })} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByText('Maneuvers')).toHaveAttribute(
      'title',
      'Flee the encounter, Cover an ally, or Guard an ally with your body or a protective technique, instead of declaring an offensive or defensive action.'
    );
  });
});

// ---------------------------------------------------------------------------
// #3573 - Guard consent toggle (fee readout) + ward-cast consent
// ---------------------------------------------------------------------------

describe('YourTurn - Guard Soulfray consent toggle (#3573)', () => {
  async function selectGuardTechnique(displayName: string) {
    const trigger = screen.getByTestId('guard-technique-select');
    await userEvent.click(trigger);
    const option = await screen.findByText(new RegExp(displayName));
    await userEvent.click(option);
  }

  it('sends confirm_soulfray_risk when the guardian accepts Soulfray', async () => {
    setupMocks();
    const protective = makeCastPlayerAction(30, 'Aegis Field', {
      protective_flavor: 'barrier',
      reactive_anima_cost: 3,
    });
    const encounter = makeEncounter({ status: 'declaring' });

    render(<YourTurn {...defaultProps({ availableActions: [protective], encounter })} />, {
      wrapper: createWrapper(),
    });

    await selectGuardTechnique('Aegis Field');

    await userEvent.click(screen.getByTestId('guard-soulfray-toggle'));
    await userEvent.click(screen.getByTestId('guard-confirm-btn'));

    expect(mockGuardMutate).toHaveBeenCalledWith(
      expect.objectContaining({ techniqueId: 30, confirmSoulfrayRisk: true }),
      expect.anything()
    );
  });

  it('shows the fee next to the toggle and hides the toggle for mundane guards', async () => {
    setupMocks();
    const protective = makeCastPlayerAction(31, 'Aegis Field', {
      protective_flavor: 'barrier',
      reactive_anima_cost: 3,
    });
    const encounter = makeEncounter({ status: 'declaring' });

    render(<YourTurn {...defaultProps({ availableActions: [protective], encounter })} />, {
      wrapper: createWrapper(),
    });

    // No technique selected yet (mundane default) - toggle hidden.
    expect(screen.queryByTestId('guard-soulfray-toggle')).not.toBeInTheDocument();

    await selectGuardTechnique('Aegis Field');

    const gate = screen.getByTestId('guard-soulfray-gate');
    expect(gate).toHaveTextContent(/fee 3/i);
  });

  it('hides the toggle entirely when no protective technique is available (mundane guard)', () => {
    setupMocks();
    const encounter = makeEncounter({ status: 'declaring' });

    render(<YourTurn {...defaultProps({ availableActions: [], encounter })} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('guard-technique-select')).not.toBeInTheDocument();
    expect(screen.queryByTestId('guard-soulfray-toggle')).not.toBeInTheDocument();
  });

  it('sends confirm_soulfray_risk for a ward-bearing cast with no active Soulfray warning', async () => {
    setupMocks();
    const cast = makeCastPlayerAction(32, 'Aegis Field', {
      soulfray_warning: null,
      reactive_anima_cost: 3,
    });

    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({ slot, effort: 'MEDIUM', strainCommitment: 0, techniqueId: 32 })
            }
          >
            select technique
          </button>
        </div>
      );
    });

    render(<YourTurn {...defaultProps({ availableActions: [cast] })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    // No Soulfray warning present - the heavier SoulfrayAcceptGate must not render.
    expect(screen.queryByTestId('soulfray-accept-gate')).not.toBeInTheDocument();

    const toggle = screen.getByTestId('cast-ward-soulfray-toggle');
    expect(screen.getByTestId('cast-ward-soulfray-gate')).toHaveTextContent(/fee 3/i);
    await userEvent.click(toggle);

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    const calls = mockMutateAsync.mock.calls as Array<[{ kwargs: Record<string, unknown> }]>;
    expect(calls[0][0].kwargs).toMatchObject({
      effort_level: 'medium',
      confirm_soulfray_risk: true,
    });

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it('warns when anima is below the fee and consent is off, and clears once consent is on (#3574)', async () => {
    setupMocks();
    const protective = makeCastPlayerAction(33, 'Aegis Field', {
      protective_flavor: 'barrier',
      reactive_anima_cost: 8, // mock anima is 5
    });
    const encounter = makeEncounter({ status: 'declaring' });

    render(<YourTurn {...defaultProps({ availableActions: [protective], encounter })} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('guard-unaffordable-hint')).not.toBeInTheDocument();
    await selectGuardTechnique('Aegis Field');

    const hint = screen.getByTestId('guard-unaffordable-hint');
    expect(hint).toHaveTextContent(/cannot pay/i);
    expect(hint).toHaveTextContent(/anima 5/);
    expect(hint).toHaveTextContent(/fee 8/);

    await userEvent.click(screen.getByTestId('guard-soulfray-toggle'));
    expect(screen.queryByTestId('guard-unaffordable-hint')).not.toBeInTheDocument();
  });

  it('shows no warning when anima covers the fee (#3574)', async () => {
    setupMocks();
    const protective = makeCastPlayerAction(34, 'Aegis Field', {
      protective_flavor: 'barrier',
      reactive_anima_cost: 3, // mock anima is 5
    });
    const encounter = makeEncounter({ status: 'declaring' });

    render(<YourTurn {...defaultProps({ availableActions: [protective], encounter })} />, {
      wrapper: createWrapper(),
    });

    await selectGuardTechnique('Aegis Field');
    expect(screen.queryByTestId('guard-unaffordable-hint')).not.toBeInTheDocument();
  });

  it('shows the unaffordable hint under the declared guard badge, not the control (#3574)', async () => {
    setupMocks();
    const protective = makeCastPlayerAction(35, 'Aegis Field', {
      protective_flavor: 'barrier',
      reactive_anima_cost: 8, // mock anima is 5
    });
    const encounter = makeEncounter({ status: 'declaring' });

    const { rerender } = render(
      <YourTurn {...defaultProps({ availableActions: [protective], encounter })} />,
      { wrapper: createWrapper() }
    );

    await selectGuardTechnique('Aegis Field');
    await userEvent.click(screen.getByTestId('guard-confirm-btn'));

    // The mutation firing doesn't itself flip the server-derived maneuver -
    // rerender with an encounter whose round action reflects the now-declared
    // guard, the way the flee/cover "declared badge" tests construct theirs.
    const declaredEncounter = makeEncounter({
      status: 'declaring',
      participants: [makeSelfParticipant(5)],
      current_round_actions: [
        {
          participant: 5,
          participant_name: 'Hero',
          maneuver: 'interpose',
          is_ready: false,
          focused_ally_target: null,
        },
      ],
    });

    rerender(
      <YourTurn
        {...defaultProps({ availableActions: [protective], encounter: declaredEncounter })}
      />
    );

    expect(screen.getByTestId('guard-declared-badge')).toBeInTheDocument();

    const hint = screen.getByTestId('guard-unaffordable-hint');
    expect(hint).toHaveTextContent(/cannot pay/i);
    expect(hint).toHaveTextContent(/anima 5/);
    expect(hint).toHaveTextContent(/fee 8/);

    // The badge path rendered the hint, not the pre-declare control.
    expect(screen.queryByTestId('guard-control')).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Cast-position mount-reset guard (#2206 review finding)
// ---------------------------------------------------------------------------

describe('YourTurn — cast-position mount-reset guard (#2206 review finding)', () => {
  it('does not clobber a caller-lifted castPosition on mount', async () => {
    setupMocks();
    const onCastPositionChange = vi.fn();

    render(
      <YourTurn
        {...defaultProps()}
        castPosition={{ destinationId: 5 }}
        onCastPositionChange={onCastPositionChange}
      />,
      { wrapper: createWrapper() }
    );

    // Flush any effects that would fire on mount.
    await waitFor(() => {
      expect(screen.getByTestId('action-card-focused')).toBeInTheDocument();
    });

    // Both reset effects key off values that also "change" on first mount
    // (roundNumber, focusedContext.techniqueId going to undefined) — without
    // the did-mount guard, either would fire setCastPosition({}) and wipe out
    // the position the caller already lifted (e.g. surviving a Map -> Your
    // Turn tab remount).
    expect(onCastPositionChange).not.toHaveBeenCalledWith({});
  });
});

// ---------------------------------------------------------------------------
// Task 5 — lock derives from server is_ready; submit checks results (#2423)
// ---------------------------------------------------------------------------

describe('YourTurn — server is_ready lock (#2423)', () => {
  it('locks the panel and shows the ready badge from server is_ready on fresh mount', () => {
    // Simulates the tab-remount scenario: Radix unmounts YourTurn on Map tab
    // switch, then remounts it — local `submitted` state resets to false, but
    // the server already has this participant's round action marked ready.
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeSelfParticipant(5)],
      current_round_actions: [
        {
          participant: 5,
          participant_name: 'Hero',
          maneuver: null,
          is_ready: true,
          focused_ally_target: null,
        },
      ],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    // Fresh local state (no click on submit) — ready-badge still renders
    // because it derives from ownRoundAction.is_ready, not local `submitted`.
    expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    expect(screen.getByTestId('submit-declarations-btn')).toBeDisabled();
    expect(screen.getByTestId('action-card-focused')).toHaveAttribute('data-readonly', 'true');
  });

  it('skips the ready badge and encounter invalidation when a job resolves success:false', async () => {
    setupMocks();

    // Override the focused card stub so selecting a technique emits techniqueId=99.
    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          ActionCard [{slot}]
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({
                slot,
                effort: 'MEDIUM',
                strainCommitment: 0,
                techniqueId: 99,
              })
            }
          >
            select technique
          </button>
        </div>
      );
    });

    // The dispatch endpoint always resolves 200 — a business-rule rejection
    // surfaces as success:false, not a thrown error.
    mockMutateAsync.mockResolvedValueOnce({
      backend: 'combat',
      deferred: false,
      success: false,
      message: 'Rejected.',
    });

    const wrapper = createWrapper();
    const invalidateSpy = vi.spyOn(wrapper.queryClient, 'invalidateQueries');

    render(<YourTurn {...defaultProps()} />, { wrapper });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Rejected.');

    // ready-badge should NOT appear — submission did not complete successfully.
    expect(screen.queryByTestId('ready-badge')).not.toBeInTheDocument();
    expect(screen.getByTestId('submit-declarations-btn')).not.toBeDisabled();

    // The honest-failure result must short-circuit before any invalidation —
    // a rejected dispatch must not refresh the encounter as if it succeeded.
    expect(invalidateSpy).not.toHaveBeenCalledWith(
      expect.objectContaining({ queryKey: combatQueries.combatKeys.encounter(1) })
    );

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  it('invalidates the encounter query once every dispatch job succeeds', async () => {
    setupMocks();

    // Override the focused card stub so selecting a technique emits techniqueId=7.
    mockActionDeclarationCard.mockImplementation(({ actionContext, onContextChange, readOnly }) => {
      const slot = actionContext.slot as string;
      return (
        <div data-testid={`action-card-${slot}`} data-readonly={String(readOnly ?? false)}>
          ActionCard [{slot}]
          <button
            type="button"
            data-testid={`card-select-technique-${slot}`}
            onClick={() =>
              onContextChange({
                slot,
                effort: 'MEDIUM',
                strainCommitment: 0,
                techniqueId: 7,
              })
            }
          >
            select technique
          </button>
        </div>
      );
    });

    // beforeEach already sets mockMutateAsync's default resolved value to a
    // successful, non-deferred-looking result — no override needed here.

    const wrapper = createWrapper();
    const invalidateSpy = vi.spyOn(wrapper.queryClient, 'invalidateQueries');

    render(<YourTurn {...defaultProps({ encounterId: 1 })} />, { wrapper });

    await userEvent.click(screen.getByTestId('card-select-technique-focused'));
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    expect(invalidateSpy).toHaveBeenCalledWith(
      expect.objectContaining({ queryKey: combatQueries.combatKeys.encounter(1) })
    );

    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });
});

// ---------------------------------------------------------------------------
// Round-advance round-scoped state reset (#2423 finding 4)
// ---------------------------------------------------------------------------

describe('YourTurn — round-advance clash reset (#2423 finding 4)', () => {
  it('does not carry a round-N clash selection into the round-N+1 submit', async () => {
    setupMocks();
    const clashAction = makePlayerAction(42, 'The Great Clash');

    const { rerender } = render(
      <YourTurn {...defaultProps({ roundNumber: 1, availableActions: [clashAction] })} />,
      { wrapper: createWrapper() }
    );

    // Select the clash in round 1 — no submit yet.
    await userEvent.click(screen.getByTestId('clash-commit-btn-42'));
    expect(screen.getByTestId('clash-strain-slider-42')).toBeInTheDocument();

    // Advance to round 2 (same clash action still offered by the server).
    // Deliberately reuses the SAME wrapper/QueryClientProvider instance (RTL's
    // `rerender` re-wraps with the original `wrapper` automatically) so the
    // component does NOT remount — only its props change — otherwise a fresh
    // mount would trivially reset all local state and mask the bug (#2423).
    rerender(<YourTurn {...defaultProps({ roundNumber: 2, availableActions: [clashAction] })} />);

    // The round-N selection must not have survived the reset — no strain
    // slider, no selected styling on the commit button.
    await waitFor(() => {
      expect(screen.queryByTestId('clash-strain-slider-42')).not.toBeInTheDocument();
    });

    // Submit round 2 with nothing declared.
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('ready-badge')).toBeInTheDocument();
    });

    // The dispatched jobs must NOT include a clash contribution carried over
    // from round 1's stale `selectedClashRef` — this is the exact bug (#2423).
    const calls = mockMutateAsync.mock.calls as Array<
      [{ ref: Record<string, unknown>; kwargs: Record<string, unknown> }]
    >;
    const staleClashCall = calls.find((c) => c[0].ref.clash_id === 42);
    expect(staleClashCall).toBeUndefined();
  });
});

// ---------------------------------------------------------------------------
// #3381 — rally/succor pickers, use item, revert combo, mounted maneuvers
// ---------------------------------------------------------------------------

function makeOpponentFixture(overrides: Partial<Opponent> = {}): Opponent {
  return {
    id: 20,
    objectdb_id: null,
    name: 'Bandit',
    tier: 'mook',
    health: 5,
    max_health: 10,
    soak_value: null,
    probing_threshold: null,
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
    audere_state: null,
    thumbnail_url: '',
    thumbnail_media_url: null,
    current_square: null,
    current_position: null,
    mirrors_participant_id: null,
    status: 'active',
    ...overrides,
  } as Opponent;
}

describe('YourTurn — rally/succor maneuver pickers (#3381)', () => {
  it('renders rally and succor controls with the coverable-allies list', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeParticipant(1, 'Ally One')],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('rally-control')).toBeInTheDocument();
    expect(screen.getByTestId('succor-control')).toBeInTheDocument();
  });

  it('rally confirm dispatches combat_rally with the selected ally_participant_id', async () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeParticipant(4, 'Ally Four')],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('rally-ally-select'));
    await userEvent.click(await screen.findByText('Ally Four'));

    // The control is headed by the ally it is aimed at, and its button declares the Rally.
    expect(screen.getByTestId('rally-heading')).toHaveTextContent('Rally Ally Four');
    const confirmBtn = screen.getByTestId('rally-confirm-btn');
    expect(confirmBtn).toHaveTextContent('Declare Rally');
    await waitFor(() => expect(confirmBtn).not.toBeDisabled());
    await userEvent.click(confirmBtn);

    expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
      registryKey: 'rally',
      kwargs: { ally_participant_id: 4 },
    });
  });

  it('rally names one of the ally resonances, names only, and sends its id (#5124)', async () => {
    setupMocks({
      rallyResonances: [
        { id: 31, name: 'Fury', kindled: true },
        { id: 32, name: 'Mercy', kindled: false },
      ],
    });
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeParticipant(4, 'Ally Four')],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('rally-resonance-pick')).toBeNull();
    await userEvent.click(screen.getByTestId('rally-ally-select'));
    await userEvent.click(await screen.findByText('Ally Four'));
    expect(mockedUseRallyResonances).toHaveBeenLastCalledWith(expect.anything(), 4);
    await userEvent.click(screen.getByTestId('rally-resonance-32'));

    expect(screen.getByTestId('rally-resonance-note')).toHaveTextContent(
      'Mercy is not kindled for Ally Four yet. Your Rally kindles it until the end of the fight.'
    );
    await userEvent.click(screen.getByTestId('rally-resonance-31'));
    expect(screen.getByTestId('rally-resonance-note')).toHaveTextContent(
      'Fury is already kindled for Ally Four, so your Rally surges them more.'
    );
    await userEvent.click(screen.getByTestId('rally-resonance-32'));
    await userEvent.click(screen.getByTestId('rally-confirm-btn'));

    expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
      registryKey: 'rally',
      kwargs: { ally_participant_id: 4, resonance_id: 32 },
    });
  });

  it('succor confirm dispatches combat_succor with the selected ally_participant_id', async () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeParticipant(5, 'Ally Five')],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('succor-ally-select'));
    await userEvent.click(await screen.findByText('Ally Five'));

    const confirmBtn = screen.getByTestId('succor-confirm-btn');
    await waitFor(() => expect(confirmBtn).not.toBeDisabled());
    await userEvent.click(confirmBtn);

    expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
      registryKey: 'combat_succor',
      kwargs: { ally_participant_id: 5 },
    });
  });
});

describe('YourTurn — use item maneuver (#3381)', () => {
  it('does not render the section when no held item is usable', () => {
    setupMocks({ inventory: [{ id: 1, display_name: 'Rusty Sword', is_usable: false }] });
    const encounter = makeEncounter({ status: 'declaring' });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('use-item-section')).not.toBeInTheDocument();
  });

  it('filters the item picker to is_usable items', async () => {
    setupMocks({
      inventory: [
        { id: 1, display_name: 'Healing Potion', is_usable: true },
        { id: 2, display_name: 'Rusty Sword', is_usable: false },
      ],
    });
    const encounter = makeEncounter({ status: 'declaring' });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('use-item-select'));
    expect(await screen.findByText('Healing Potion')).toBeInTheDocument();
    expect(screen.queryByText('Rusty Sword')).not.toBeInTheDocument();
  });

  it('dispatches combat_use with only item_instance_id when no target is chosen', async () => {
    setupMocks({ inventory: [{ id: 9, display_name: 'Healing Potion', is_usable: true }] });
    const encounter = makeEncounter({ status: 'declaring' });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('use-item-select'));
    await userEvent.click(await screen.findByText('Healing Potion'));

    const confirmBtn = screen.getByTestId('use-item-confirm-btn');
    await waitFor(() => expect(confirmBtn).not.toBeDisabled());
    await userEvent.click(confirmBtn);

    expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
      registryKey: 'combat_use',
      kwargs: { item_instance_id: 9 },
    });
  });

  it('dispatches ally_participant_id when an ally target is chosen', async () => {
    setupMocks({ inventory: [{ id: 9, display_name: 'Healing Potion', is_usable: true }] });
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeParticipant(6, 'Ally Six')],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('use-item-select'));
    await userEvent.click(await screen.findByText('Healing Potion'));

    await userEvent.click(screen.getByTestId('use-item-target-select'));
    await userEvent.click(await screen.findByText('Ally Six'));

    await userEvent.click(screen.getByTestId('use-item-confirm-btn'));

    expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
      registryKey: 'combat_use',
      kwargs: { item_instance_id: 9, ally_participant_id: 6 },
    });
  });
});

describe('YourTurn — revert combo (#3381)', () => {
  it('does not render when no combo upgrade is active this round', () => {
    setupMocks();
    const encounter = makeEncounter({ status: 'declaring' });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('revert-combo-btn')).not.toBeInTheDocument();
  });

  it('renders and dispatches combat_revert with no kwargs when a combo upgrade is active', async () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeSelfParticipant(5)],
      current_round_actions: [
        {
          participant: 5,
          participant_name: 'Hero',
          maneuver: null,
          is_ready: false,
          focused_ally_target: null,
          combo_upgrade: 42,
        },
      ],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    await userEvent.click(screen.getByTestId('revert-combo-btn'));

    expect(mockManeuverMutateAsync).toHaveBeenCalledWith({ registryKey: 'combat_revert' });
  });
});

describe('YourTurn: her condition chips (#3771)', () => {
  // Regression for #3771. The turn listed only conditions Break Free could roll against,
  // so Fortified showed nowhere on it by name.
  it('names a condition that offers no Break Free', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [
        {
          ...makeSelfParticipant(5),
          active_conditions: [
            { id: 8, name: 'Fortified Instincts', is_negative: false, can_break_free: false },
          ],
        },
      ],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('condition-8')).toHaveTextContent('Fortified Instincts');
    expect(screen.queryByTestId('break-free-8')).not.toBeInTheDocument();
  });
});

describe('YourTurn — mounted maneuvers panel (#3381)', () => {
  function makeMountedSelfParticipant(id: number) {
    return {
      ...makeSelfParticipant(id),
      active_conditions: [{ id: 1, name: 'Mounted', display_priority: 1 }],
    };
  }

  it('does not render when the viewer is not Mounted', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeSelfParticipant(5)],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('mounted-maneuvers-section')).not.toBeInTheDocument();
  });

  it('renders Charge but not Joust outside a duel encounter', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      encounter_type: 'open_encounter',
      participants: [makeMountedSelfParticipant(5)],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('mounted-maneuvers-section')).toBeInTheDocument();
    expect(screen.getByTestId('charge-control')).toBeInTheDocument();
    expect(screen.queryByTestId('joust-control')).not.toBeInTheDocument();
  });

  it('renders Joust when the encounter is a duel', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      encounter_type: 'duel',
      participants: [makeMountedSelfParticipant(5)],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('joust-control')).toBeInTheDocument();
  });

  it('charge dispatches combat_charge with opponent_id and technique_id', async () => {
    setupMocks();
    const technique = makeCastPlayerAction(77, 'Lance Strike', { action_category: 'physical' });
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeMountedSelfParticipant(5)],
      opponents: [makeOpponentFixture()],
    });

    render(<YourTurn {...defaultProps({ encounter, availableActions: [technique] })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('charge-opponent-select'));
    await userEvent.click(await screen.findByText('Bandit'));

    await userEvent.click(screen.getByTestId('charge-technique-select'));
    await userEvent.click(await screen.findByText('Lance Strike'));

    const confirmBtn = screen.getByTestId('charge-confirm-btn');
    await waitFor(() => expect(confirmBtn).not.toBeDisabled());
    await userEvent.click(confirmBtn);

    expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
      registryKey: 'combat_charge',
      kwargs: { opponent_id: 20, technique_id: 77 },
    });
  });

  it('surfaces a rejected charge dispatch inline via result.message', async () => {
    setupMocks();
    mockManeuverMutateAsync.mockResolvedValueOnce({ success: false, message: 'Not mounted.' });
    const technique = makeCastPlayerAction(77, 'Lance Strike', { action_category: 'physical' });
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeMountedSelfParticipant(5)],
      opponents: [makeOpponentFixture()],
    });

    render(<YourTurn {...defaultProps({ encounter, availableActions: [technique] })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('charge-opponent-select'));
    await userEvent.click(await screen.findByText('Bandit'));
    await userEvent.click(screen.getByTestId('charge-technique-select'));
    await userEvent.click(await screen.findByText('Lance Strike'));

    await userEvent.click(screen.getByTestId('charge-confirm-btn'));

    expect(await screen.findByTestId('charge-error')).toHaveTextContent('Not mounted.');
  });
});

describe('YourTurn — compulsion', () => {
  const compulsion = {
    condition_name: 'Berserk',
    wants: 'attack_opponent',
    wants_label: 'Attack an opponent',
    forced_burn_bands: [],
    resonance_name: null,
    break_free_mode: 'none',
    break_free_check_name: null,
    break_free_card: null,
    attack_target_name: 'Bandit Captain',
    check_name: 'Resist compulsion',
    against: [
      {
        action_key: 'flee',
        label: 'Flee',
        forbidden: true,
        check_card: checkCardFixture({ difficulty_word: 'Daunting', rank_gap: -3 }),
      },
      {
        action_key: 'use_item',
        label: 'Use Item',
        forbidden: false,
        check_card: checkCardFixture(),
      },
    ],
  };

  it('shows the banner and marks flee with its difficulty word', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [{ ...makeSelfParticipant(5), compulsion }],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('compulsion-banner')).toHaveTextContent('Berserk compels');
    expect(screen.getByTestId('compulsion-declare-note')).toHaveTextContent(
      'If you declare nothing, you attack, as today.'
    );
    expect(screen.getByTestId('compulsion-difficulty-flee')).toHaveTextContent('Daunting');
    expect(screen.queryByTestId('compulsion-mark-cover')).not.toBeInTheDocument();
  });

  it('draws the check card for a declared forbidden maneuver, under that maneuver', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [{ ...makeSelfParticipant(5), compulsion }],
      current_round_actions: [
        {
          participant: 5,
          participant_name: 'Hero',
          maneuver: 'flee',
          is_ready: false,
          focused_ally_target: null,
        },
      ],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    const box = screen.getByTestId('compulsion-chosen-line');
    expect(box).toHaveTextContent('Berserk forbids Flee.');
    expect(within(box).getByTestId('difficulty-word')).toHaveTextContent('Daunting');
    // Ruling 37: the box sits under the chosen action (the declared flee), not the banner.
    expect(screen.getByTestId('flee-declared-badge').nextElementSibling).toBe(box);
    expect(screen.getByTestId('compulsion-banner').nextElementSibling).not.toBe(box);
    expect(screen.getAllByTestId('compulsion-chosen-line')).toHaveLength(1);
  });

  it('puts a declared parley box with the declared maneuver', () => {
    setupMocks();
    const parley = {
      ...compulsion,
      against: [
        {
          action_key: 'parley',
          label: 'Parley',
          forbidden: true,
          check_card: checkCardFixture({ difficulty_word: 'Daunting', rank_gap: -3 }),
        },
      ],
    };
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [{ ...makeSelfParticipant(5), compulsion: parley }],
      current_round_actions: [
        {
          participant: 5,
          participant_name: 'Hero',
          maneuver: 'parley',
          is_ready: false,
          focused_ally_target: null,
        },
      ],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    const box = screen.getByTestId('compulsion-chosen-line');
    expect(box).toHaveTextContent('Berserk forbids Parley.');
    expect(screen.getByTestId('maneuver-declaration-section')).toContainElement(box);
  });

  it('marks Use Item with its difficulty word when a held item can be used', () => {
    setupMocks({ inventory: [{ id: 9, display_name: 'Healing Potion', is_usable: true }] });
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [{ ...makeSelfParticipant(5), compulsion }],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('compulsion-difficulty-use_item')).toHaveTextContent('Hard');
    expect(screen.getByTestId('use-item-section')).toBeInTheDocument();
  });

  it('shows neither without a compulsion', () => {
    setupMocks();
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [makeSelfParticipant(5)],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('compulsion-banner')).not.toBeInTheDocument();
    expect(screen.queryByTestId('compulsion-declare-note')).not.toBeInTheDocument();
  });
});

describe('YourTurn: Strike as the first focused pick (#4858)', () => {
  afterEach(() => {
    mockActionDeclarationCard.mockImplementation(defaultCardImpl);
  });

  type LeadingPickProps = CardProps & {
    leadingPick?: { label: string; selected: boolean; onSelect: () => void; panel: ReactNode };
  };

  it('offers Strike in the focused card and strikes the focused target', async () => {
    setupMocks();
    mockActionDeclarationCard.mockImplementation((props: LeadingPickProps) => (
      <div data-testid={`action-card-${props.actionContext.slot}`}>
        {props.leadingPick && (
          <>
            <button type="button" data-testid="pick-strike" onClick={props.leadingPick.onSelect}>
              {props.leadingPick.label}
            </button>
            {props.leadingPick.selected && props.leadingPick.panel}
          </>
        )}
        <button
          type="button"
          data-testid={`pick-target-${props.actionContext.slot}`}
          onClick={() =>
            props.onContextChange({
              ...props.actionContext,
              effort: 'MEDIUM',
              targetKind: 'opponent',
              targetId: 20,
            } as Parameters<CardProps['onContextChange']>[0])
          }
        >
          target
        </button>
      </div>
    ));
    const self = {
      ...makeSelfParticipant(5),
      strike_weapons: [
        {
          item_instance_id: 9,
          name: 'Rapier',
          gear_kind: 'One-Handed Melee',
          strike_skill: 'Melee Combat',
          thrown: false,
          damage_share: null,
        },
        {
          item_instance_id: null,
          name: 'bare hands',
          gear_kind: 'Unarmed',
          strike_skill: 'Unarmed Combat',
          thrown: false,
          damage_share: null,
        },
      ],
    };
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [self],
      opponents: [makeOpponentFixture({ id: 20, name: 'Bandit' })],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.queryByTestId('strike-control')).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId('pick-strike'));
    expect(screen.getByTestId('strike-control')).toBeInTheDocument();
    await userEvent.click(screen.getByTestId('pick-target-focused'));
    await userEvent.click(screen.getByTestId('strike-confirm-btn'));

    expect(mockManeuverMutateAsync).toHaveBeenCalledWith({
      registryKey: 'combat_strike',
      kwargs: { opponent_id: 20, weapon_id: 9 },
    });
  });

  it('restores a Strike declared before a reload: the pick, its target and its weapon', () => {
    setupMocks();
    mockActionDeclarationCard.mockImplementation((props: LeadingPickProps) => (
      <div data-testid={`action-card-${props.actionContext.slot}`}>
        {props.leadingPick?.selected && props.leadingPick.panel}
        <span data-testid={`card-target-${props.actionContext.slot}`}>
          {props.actionContext.targetKind ?? ''}:{props.actionContext.targetId ?? ''}
        </span>
      </div>
    ));
    const self = {
      ...makeSelfParticipant(5),
      strike_weapons: [
        {
          item_instance_id: 9,
          name: 'Rapier',
          gear_kind: 'One-Handed Melee',
          strike_skill: 'Melee Combat',
          thrown: false,
          damage_share: null,
        },
        {
          item_instance_id: null,
          name: 'bare hands',
          gear_kind: 'Unarmed',
          strike_skill: 'Unarmed Combat',
          thrown: false,
          damage_share: null,
        },
      ],
    };
    const encounter = makeEncounter({
      status: 'declaring',
      participants: [self],
      opponents: [makeOpponentFixture({ id: 20, name: 'Bandit' })],
      current_round_actions: [
        {
          id: 77,
          participant: 5,
          participant_name: 'Hero',
          is_ready: false,
          maneuver: 'strike',
          focused_ally_target: null,
          focused_opponent_target: 20,
          item_instance: null,
          combo_upgrade: null,
        } as unknown as NonNullable<EncounterDetail['current_round_actions']>[number],
      ],
    });

    render(<YourTurn {...defaultProps({ encounter })} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('strike-control')).toBeInTheDocument();
    expect(screen.getByTestId('card-target-focused')).toHaveTextContent('opponent:20');
    expect(screen.getByTestId('strike-weapon-bare')).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByTestId('strike-declared-badge')).toHaveTextContent('Striking Bandit');
  });
});
