/**
 * The wound picker flow in YourTurn (#5436): a healer aims a mending technique at an ally,
 * the ally's wounds are listed, she picks one and declares, and the declaration carries
 * `focused_wound_id` for the wound she picked.
 *
 * Only the network boundary is mocked, as in the neighbouring YourTurn tests: the combat
 * hooks, the available-actions fetch, and `apiFetch` (the GET the real `useWounds` makes).
 * The declaration card is stubbed to choose the technique and the ally, and to render the
 * `targetExtra` slot where YourTurn puts the real picker.
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';

vi.mock('@/combat/queries', () => ({
  useAvailableCombos: vi.fn(),
  useRallyResonances: vi.fn(() => ({ data: undefined })),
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

vi.mock('@/evennia_replacements/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/evennia_replacements/api')>();
  return { ...actual, apiFetch: vi.fn() };
});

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
    usePullBurnPreview: vi.fn().mockReturnValue({ data: undefined }),
    useCharacterAnima: vi
      .fn()
      .mockReturnValue({ data: { current: 5, maximum: 10 }, isLoading: false, isError: false }),
  };
});

type CardProps = {
  actionContext: { slot: string };
  onContextChange: (ctx: unknown) => void;
  targetExtra?: ReactNode;
};

const MEND_TECHNIQUE_ID = 50;
const ALLY_PARTICIPANT_ID = 7;

// The focused card picks the mending technique and the ally; the real YourTurn supplies the
// picker through `targetExtra`.
function MendingCardStub({ actionContext, onContextChange, targetExtra }: CardProps) {
  const slot = actionContext.slot;
  return (
    <div data-testid={`action-card-${slot}`}>
      {slot === 'focused' && (
        <>
          <button
            type="button"
            data-testid="aim-mend-at-ally"
            onClick={() =>
              onContextChange({
                slot,
                effort: 'MEDIUM',
                techniqueId: MEND_TECHNIQUE_ID,
                targetKind: 'ally',
                targetId: ALLY_PARTICIPANT_ID,
              })
            }
          >
            aim
          </button>
          {targetExtra}
        </>
      )}
    </div>
  );
}

vi.mock('@/actions/ActionDeclarationCard', () => ({
  ActionDeclarationCard: (props: CardProps) => MendingCardStub(props),
}));

import * as combatQueries from '@/combat/queries';
import * as inventoryHooks from '@/inventory/hooks/useInventory';
import { apiFetch } from '@/evennia_replacements/api';
import type { WoundSummary } from '@/vitals/woundLabels';
import { YourTurn } from '../sections/YourTurn';
import type { EncounterDetail, Participant } from '../types';
import type { PlayerAction } from '@/scenes/actionTypes';

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

const mockMutateAsync = vi.fn();

function setupMocks() {
  const idle = { mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false };
  vi.mocked(combatQueries.useAvailableCombos).mockReturnValue({
    data: [],
    isLoading: false,
    isError: false,
  } as never);
  vi.mocked(combatQueries.useUpgradeCombo).mockReturnValue(idle as never);
  vi.mocked(combatQueries.useDispatchPlayerAction).mockReturnValue({
    mutateAsync: mockMutateAsync,
    isPending: false,
  } as never);
  vi.mocked(combatQueries.useFleeMutation).mockReturnValue(idle as never);
  vi.mocked(combatQueries.useCoverMutation).mockReturnValue(idle as never);
  vi.mocked(combatQueries.useGuardMutation).mockReturnValue(idle as never);
  vi.mocked(combatQueries.useRegistryDispatch).mockReturnValue(idle as never);
  vi.mocked(inventoryHooks.useInventory).mockReturnValue({
    data: [],
    isLoading: false,
    isError: false,
  } as never);
}

// Another participant's sheet id is null in the real payload; only the viewer's own is filled.
function participant(id: number, name: string, sheetId: number | null): Participant {
  return {
    id,
    character_sheet_id: sheetId,
    persona_id: null,
    character_name: name,
    status: 'active',
    health: null,
    max_health: null,
    character_status: null,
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

function wound(overrides: Partial<WoundSummary> & { id: number }): WoundSummary {
  return {
    kind: 'major',
    created_round: 2,
    damage_taken: 45,
    healable_left: 33,
    heals_next_round: false,
    ...overrides,
  };
}

// Round 3: a major wound, round 1's minor wound, and round 3's minor wound still filling.
const WOUNDS: WoundSummary[] = [
  wound({ id: 1 }),
  wound({ id: 3, kind: 'minor', created_round: 1, damage_taken: 21, healable_left: 14 }),
  wound({
    id: 4,
    kind: 'minor',
    created_round: 3,
    damage_taken: 8,
    healable_left: 0,
    heals_next_round: true,
  }),
];

const mendAction = {
  backend: 'combat',
  display_name: 'Field Mend',
  description: '',
  check_card: null,
  prerequisite_met: true,
  prerequisite_reasons: [],
  check_type: { id: 1, name: 'Healing' },
  action_template: null,
  ref: {
    backend: 'combat',
    challenge_instance_id: null,
    approach_id: null,
    technique_id: MEND_TECHNIQUE_ID,
    registry_key: null,
    clash_id: null,
    clash_action_slot: null,
  },
  target_spec: null,
  enhancements: [],
  soulfray_warning: null,
  available_fury_tiers: [],
  eligible_fury_resonances: [],
  mends: true,
} as unknown as PlayerAction;

function renderYourTurn() {
  const encounter = {
    id: 1,
    status: 'declaring',
    round_number: 3,
    is_participant: true,
    is_gm: false,
    participants: [participant(5, 'Cade', 100), participant(7, 'Garrick', null)],
    opponents: [],
    current_round_actions: [],
    clashes: [],
    engagement_locks: [],
    pending_attacks: [],
    created_at: '2026-06-11T00:00:00Z',
  } as unknown as EncounterDetail;
  render(
    <YourTurn
      encounterId={1}
      characterId={10}
      characterSheetId={100}
      roundNumber={3}
      availableActions={[mendAction]}
      readOnly={false}
      encounter={encounter}
    />,
    { wrapper: createWrapper() }
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  setupMocks();
  mockMutateAsync.mockResolvedValue({ backend: 'combat', deferred: true });
  // The wound list is the one read this flow cares about; every other read is refused.
  vi.mocked(apiFetch).mockImplementation(async (url) =>
    String(url).startsWith('/api/vitals/wounds/')
      ? ({
          ok: true,
          json: async () => ({ count: WOUNDS.length, next: null, previous: null, results: WOUNDS }),
        } as Response)
      : ({ ok: false, status: 404, json: async () => ({}) } as Response)
  );
});

function lastKwargs(): Record<string, unknown> {
  const calls = mockMutateAsync.mock.calls as Array<[{ kwargs: Record<string, unknown> }]>;
  return calls[0][0].kwargs;
}

describe('YourTurn wound picker (#5436)', () => {
  it('lists the ally wounds once a mending technique is aimed at the ally', async () => {
    renderYourTurn();
    expect(screen.queryByTestId('wound-picker')).not.toBeInTheDocument();

    await userEvent.click(screen.getByTestId('aim-mend-at-ally'));

    expect(await screen.findByTestId('wound-row-1')).toHaveTextContent('Major wound');
    expect(screen.getByTestId('wound-row-3')).toHaveTextContent('Round 1 injuries');
    expect(screen.getByTestId('wound-row-4')).toHaveTextContent('Heals next round');
    expect(screen.getByTestId('wound-row-4')).toBeDisabled();
    expect(apiFetch).toHaveBeenCalledWith(
      `/api/vitals/wounds/?participant=${ALLY_PARTICIPANT_ID}`,
      expect.objectContaining({ headers: { 'X-Character-ID': '10' } })
    );
  });

  it('declares the wound the healer picked', async () => {
    renderYourTurn();
    await userEvent.click(screen.getByTestId('aim-mend-at-ally'));
    await userEvent.click(await screen.findByTestId('wound-row-3'));
    expect(screen.getByTestId('wound-row-3')).toHaveAttribute('aria-pressed', 'true');

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => expect(mockMutateAsync).toHaveBeenCalled());
    expect(lastKwargs()).toMatchObject({
      focused_ally_target_id: ALLY_PARTICIPANT_ID,
      focused_wound_id: 3,
    });
  });

  it('declares the wound a bare heal would mend when the healer picks none', async () => {
    renderYourTurn();
    await userEvent.click(screen.getByTestId('aim-mend-at-ally'));
    await screen.findByTestId('wound-row-1');
    expect(screen.getByTestId('wound-row-1')).toHaveAttribute('aria-pressed', 'true');

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => expect(mockMutateAsync).toHaveBeenCalled());
    expect(lastKwargs()).toMatchObject({ focused_wound_id: 1 });
  });
});
