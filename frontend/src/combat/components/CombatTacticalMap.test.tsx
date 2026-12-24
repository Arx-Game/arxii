import { render, screen, within, fireEvent, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import type { ReactNode } from 'react';
import type { PlayerAction } from '@/scenes/actionTypes';

// ---------------------------------------------------------------------------
// Mocks — must come before importing the component under test
// ---------------------------------------------------------------------------

vi.mock('../queries', async () => {
  const actual = await vi.importActual<typeof import('../queries')>('../queries');
  return {
    ...actual,
    useCombatEncounter: vi.fn(),
    useDispatchPlayerAction: vi.fn(),
  };
});

vi.mock('@/scenes/actionQueries', async () => {
  const { useQuery } = await import('@tanstack/react-query');
  const actual =
    await vi.importActual<typeof import('@/scenes/actionQueries')>('@/scenes/actionQueries');
  const fetchAvailableActions = vi.fn();
  return {
    availableActionsKeys: actual.availableActionsKeys,
    fetchAvailableActions,
    useAvailableActionsQuery: (
      characterId: number | null,
      options: { enabled?: boolean; staleTime?: number; refetchInterval?: number } = {}
    ) =>
      useQuery({
        queryKey: ['available-actions', characterId ?? 0],
        queryFn: () => fetchAvailableActions(characterId),
        enabled: (options.enabled ?? true) && characterId !== null && characterId > 0,
        staleTime: options.staleTime ?? 10_000,
        refetchInterval: options.refetchInterval,
      }),
  };
});

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

vi.mock('@/scenes/queries', async () => {
  const actual = await vi.importActual<typeof import('@/scenes/queries')>('@/scenes/queries');
  return { ...actual, fetchScene: vi.fn() };
});

import { combatKeys, useCombatEncounter, useDispatchPlayerAction } from '../queries';
import { availableActionsKeys, fetchAvailableActions } from '@/scenes/actionQueries';
import { toast } from 'sonner';
import { CombatTacticalMap } from './CombatTacticalMap';
import type { EncounterDetail } from '../types';
import { makeGMPlaceAction } from '@/test/utils/playerActionFixtures';
import { fetchScene, sceneKeys } from '@/scenes/queries';
import type { SceneDetail } from '@/scenes/types';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

// Exposes the QueryClient (unlike createWrapper above) so a test can spy on
// invalidateQueries — #2423: the move dispatch must refresh the encounter on
// a genuine success and must not on a success:false rejection.
function createWrapperWithClient() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  return { Wrapper, queryClient };
}

function makeMoveAction(positionId: number, displayName: string): PlayerAction {
  return {
    backend: 'registry',
    display_name: displayName,
    description: '',
    check_card: null,
    prerequisite_met: true,
    prerequisite_reasons: [],
    check_type: { id: 1, name: 'Standard' },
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
  };
}

const BASE_ENCOUNTER = {
  id: 7,
  scene: 42,
  round_number: 1,
  is_participant: true,
  is_gm: false,
  current_round_actions: [],
  surge_beats: [],
  waiting_for: [],
  clashes: [],
  engagement_locks: [],
  resolution_order: [],
  forced_escape: false,
  position_adjacency: [],
  is_lethal: false,
  duel_winner: null,
  created_at: '2026-05-24T00:00:00Z',
  outcome: '',
  completed_at: null,
  escalation_curve_name: null,
  escalation_start_round: null,
  escalation_tick_narration: null,
} as unknown as EncounterDetail;

function makeEncounter(overrides: Partial<EncounterDetail>): EncounterDetail {
  return { ...BASE_ENCOUNTER, ...overrides } as EncounterDetail;
}

function makeScene(overrides: Partial<SceneDetail>): SceneDetail {
  return {
    id: 1,
    name: 'Test Scene',
    description: '',
    date_started: '2026-01-01T00:00:00Z',
    location: { id: 10, name: 'Room' },
    participants: [],
    is_active: true,
    is_owner: false,
    viewer_can_gm: false,
    personas: [],
    positions: [],
    position_adjacency: [],
    persona_positions: [],
    active_round: null,
    position_nodes: [],
    position_edges: [],
    running_beat: null,
    declared_risk: null,
    clock: null,
    ...overrides,
  } as SceneDetail;
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('CombatTacticalMap', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useDispatchPlayerAction).mockReturnValue({
      mutateAsync: vi.fn(() => Promise.resolve()),
      isPending: false,
    } as unknown as ReturnType<typeof useDispatchPlayerAction>);
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 0,
      next: null,
      previous: null,
      results: [],
    });
    vi.mocked(fetchScene).mockResolvedValue(makeScene({}));
  });

  it('renders the tactical map with the encounter position graph', () => {
    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: [],
        opponents: [],
        position_nodes: [
          {
            id: 101,
            name: 'North Wall',
            kind: 'feature',
            elevation_anchor_id: null,
            layout_x: null,
            layout_y: null,
            rampart_element: null,
            rampart_integrity: null,
            rampart_max_integrity: null,
            rampart_crack_state: null,
            is_roofed: false,
            screens_ranged: false,
            area_x: null,
            area_y: null,
            area_w: null,
            area_h: null,
            terrain_name: null,
            terrain_art_url: null,
            features: [],
          },
          {
            id: 102,
            name: 'Center',
            kind: 'primary',
            elevation_anchor_id: null,
            layout_x: null,
            layout_y: null,
            rampart_element: null,
            rampart_integrity: null,
            rampart_max_integrity: null,
            rampart_crack_state: null,
            is_roofed: false,
            screens_ranged: false,
            area_x: null,
            area_y: null,
            area_w: null,
            area_h: null,
            terrain_name: null,
            terrain_art_url: null,
            features: [],
          },
        ],
        position_edges: [
          {
            position_a_id: 101,
            position_b_id: 102,
            is_passable: true,
            flight_ward_level: 0,
            gating_challenge_name: null,
            integrity: null,
            max_integrity: null,
          },
        ],
      }),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);

    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={10} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('tactical-map')).toBeInTheDocument();
    expect(screen.getByTestId('tactical-map-node-101')).toBeInTheDocument();
    expect(screen.getByTestId('tactical-map-node-102')).toBeInTheDocument();
  });

  it('builds occupants from participant and opponent current_position', () => {
    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: [
          {
            id: 1,
            character_sheet_id: 10,
            persona_id: null,
            character_name: 'Aerande',
            status: 'active',
            health: 10,
            max_health: 10,
            character_status: null,
            fatigue: null,
            active_conditions: [],
            audere_state: null,
            thumbnail_url: 'https://example.com/aerande.png',
            thumbnail_media_url: null,
            escalation_level: null,
            intensity_modifier: null,
            control_modifier: null,
            fury_control_surrendered: null,
            current_square: null,
            current_position: { id: 101, name: 'North Wall' },
            aftermath: null,
            reactions_used: null,
            dodge_plan: null,
            compulsion: null,
            dig_deep: null,
            conjure: null,
            strike_weapons: null,
            rally_eases: null,
          },
        ],
        opponents: [
          {
            id: 2,
            objectdb_id: null,
            persona_id: null,
            name: 'Rival Knight',
            tier: 'mook',
            health: 10,
            max_health: 10,
            level: null,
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
            current_phase: 0,
            status: 'active',
            active_conditions: [],
            thumbnail_url: 'https://example.com/rival.png',
            thumbnail_media_url: null,
            current_square: null,
            current_position: { id: 101, name: 'North Wall' },
            harvest_offers: [],
            mirrors_participant_id: null,
          },
        ],
        position_nodes: [
          {
            id: 101,
            name: 'North Wall',
            kind: 'feature',
            elevation_anchor_id: null,
            layout_x: null,
            layout_y: null,
            rampart_element: null,
            rampart_integrity: null,
            rampart_max_integrity: null,
            rampart_crack_state: null,
            is_roofed: false,
            screens_ranged: false,
            area_x: null,
            area_y: null,
            area_w: null,
            area_h: null,
            terrain_name: null,
            terrain_art_url: null,
            features: [],
          },
        ],
        position_edges: [],
      }),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);

    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={10} />, {
      wrapper: createWrapper(),
    });

    const node = screen.getByTestId('tactical-map-node-101');
    expect(within(node).getByRole('img', { name: 'Aerande' })).toBeInTheDocument();
    expect(within(node).getByRole('img', { name: 'Rival Knight' })).toBeInTheDocument();
    const tokens = within(node).getAllByTestId('occupant-token');
    expect(tokens[0]).toHaveAttribute('data-side', 'ally');
    expect(tokens[0]).toHaveAttribute('data-viewer', 'true');
    expect(tokens[1]).toHaveAttribute('data-side', 'enemy');
  });

  // ---------------------------------------------------------------------------
  // Tactical overlays (#3555): the encounter's engagement locks and declared
  // cover maneuver resolve into occupant marks and a lock link on the map.
  // ---------------------------------------------------------------------------

  const overlayParticipants = [
    {
      id: 1,
      character_sheet_id: 10,
      persona_id: null,
      character_name: 'Aerande',
      status: 'active',
      health: 10,
      max_health: 10,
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
      current_position: { id: 101, name: 'North Wall' },
      aftermath: null,
      reactions_used: null,
      dodge_plan: null,
      compulsion: null,
      dig_deep: null,
      conjure: null,
      strike_weapons: null,
      rally_eases: null,
    },
    {
      id: 3,
      character_sheet_id: 30,
      persona_id: null,
      character_name: 'Sir Alaric',
      status: 'active',
      health: 10,
      max_health: 10,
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
      current_position: { id: 101, name: 'North Wall' },
      aftermath: null,
      reactions_used: null,
      dodge_plan: null,
      compulsion: null,
      dig_deep: null,
      conjure: null,
      strike_weapons: null,
      rally_eases: null,
    },
  ];
  const overlayOpponents = [
    {
      id: 2,
      objectdb_id: null,
      persona_id: null,
      name: 'Rival Knight',
      tier: 'mook',
      health: 10,
      max_health: 10,
      level: null,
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
      current_phase: 0,
      status: 'active',
      active_conditions: [],
      audere_state: null,
      thumbnail_url: null,
      thumbnail_media_url: null,
      current_square: null,
      current_position: { id: 102, name: 'Center' },
      harvest_offers: [],
      mirrors_participant_id: null,
    },
  ];
  const overlayNodes = [101, 102].map((id) => ({
    id,
    name: id === 101 ? 'North Wall' : 'Center',
    kind: 'feature',
    elevation_anchor_id: null,
    layout_x: null,
    layout_y: null,
    rampart_element: null,
    rampart_integrity: null,
    rampart_max_integrity: null,
    rampart_crack_state: null,
    is_roofed: false,
    screens_ranged: false,
    area_x: null,
    area_y: null,
    area_w: null,
    area_h: null,
    terrain_name: null,
    terrain_art_url: null,
    features: [],
  }));
  const overlayEdges = [
    {
      position_a_id: 101,
      position_b_id: 102,
      is_passable: true,
      flight_ward_level: 0,
      gating_challenge_name: null,
      integrity: null,
      max_integrity: null,
    },
  ];

  it('marks both sides of an engagement lock and links their positions', () => {
    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: overlayParticipants,
        opponents: overlayOpponents,
        position_nodes: overlayNodes,
        position_edges: overlayEdges,
        engagement_locks: [
          {
            id: 5,
            opponent_id: 2,
            participant_id: 1,
            status: 'active',
            initiated_by: 'pc_challenge',
            started_round: 1,
          },
        ],
      } as Partial<EncounterDetail>),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);

    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={10} />, {
      wrapper: createWrapper(),
    });

    const wall = screen.getByTestId('tactical-map-node-101');
    expect(within(wall).getByTestId('occupant-mark-locked')).toHaveAttribute(
      'aria-label',
      'Aerande: locked with Rival Knight'
    );
    const center = screen.getByTestId('tactical-map-node-102');
    expect(within(center).getByTestId('occupant-mark-locked')).toHaveAttribute(
      'aria-label',
      'Rival Knight: locked with Aerande'
    );
    expect(screen.getByTestId('battle-map-link-lock-5')).toBeInTheDocument();
  });

  it('marks the coverer and the covered ally from a declared cover maneuver', () => {
    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: overlayParticipants,
        opponents: overlayOpponents,
        position_nodes: overlayNodes,
        position_edges: overlayEdges,
        current_round_actions: [
          {
            participant: 3,
            participant_name: 'Sir Alaric',
            is_ready: true,
            maneuver: 'cover',
            focused_ally_target: 1,
            combo_upgrade: null,
          },
        ],
      } as Partial<EncounterDetail>),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);

    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={10} />, {
      wrapper: createWrapper(),
    });

    const wall = screen.getByTestId('tactical-map-node-101');
    expect(within(wall).getByTestId('occupant-mark-covering')).toHaveAttribute(
      'aria-label',
      'Sir Alaric: covering Aerande'
    );
    expect(within(wall).getByTestId('occupant-mark-covered')).toHaveAttribute(
      'aria-label',
      'Aerande: covered by Sir Alaric'
    );
    expect(screen.queryByTestId(/^battle-map-link-/)).not.toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // Dispatch contract (#2423) — the endpoint resolves HTTP 200 + success:false
  // for a business-rule rejection, so a resolved promise is not itself proof
  // of success.
  // ---------------------------------------------------------------------------

  function renderWithMoveAction(mockMutateAsync: ReturnType<typeof vi.fn>) {
    vi.mocked(useDispatchPlayerAction).mockReturnValue({
      mutateAsync: mockMutateAsync,
      isPending: false,
    } as unknown as ReturnType<typeof useDispatchPlayerAction>);

    const moveAction = makeMoveAction(102, 'Move to Center');
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [moveAction],
    });

    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: [],
        opponents: [],
        position_nodes: [
          {
            id: 101,
            name: 'North Wall',
            kind: 'feature',
            elevation_anchor_id: null,
            layout_x: null,
            layout_y: null,
            rampart_element: null,
            rampart_integrity: null,
            rampart_max_integrity: null,
            rampart_crack_state: null,
            is_roofed: false,
            screens_ranged: false,
            area_x: null,
            area_y: null,
            area_w: null,
            area_h: null,
            terrain_name: null,
            terrain_art_url: null,
            features: [],
          },
          {
            id: 102,
            name: 'Center',
            kind: 'primary',
            elevation_anchor_id: null,
            layout_x: null,
            layout_y: null,
            rampart_element: null,
            rampart_integrity: null,
            rampart_max_integrity: null,
            rampart_crack_state: null,
            is_roofed: false,
            screens_ranged: false,
            area_x: null,
            area_y: null,
            area_w: null,
            area_h: null,
            terrain_name: null,
            terrain_art_url: null,
            features: [],
          },
        ],
        position_edges: [
          {
            position_a_id: 101,
            position_b_id: 102,
            is_passable: true,
            flight_ward_level: 0,
            gating_challenge_name: null,
            integrity: null,
            max_integrity: null,
          },
        ],
      }),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);

    const { Wrapper, queryClient } = createWrapperWithClient();
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');

    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={10} />, {
      wrapper: Wrapper,
    });

    return { invalidateSpy };
  }

  it('toasts and skips encounter invalidation on a success:false move', async () => {
    const mockMutateAsync = vi.fn(() =>
      Promise.resolve({ backend: 'registry', deferred: false, success: false, message: 'Blocked.' })
    );
    const { invalidateSpy } = renderWithMoveAction(mockMutateAsync);

    const centerNode = await screen.findByTestId('tactical-map-node-102');
    fireEvent.click(centerNode);

    await vi.waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith('Blocked.');
    });
    expect(invalidateSpy).not.toHaveBeenCalledWith({ queryKey: combatKeys.encounter(7) });
    expect(invalidateSpy).not.toHaveBeenCalledWith({ queryKey: sceneKeys.detail(1) });
  });

  it('invalidates the encounter query on a success:true move', async () => {
    const mockMutateAsync = vi.fn(() =>
      Promise.resolve({ backend: 'registry', deferred: false, success: true })
    );
    const { invalidateSpy } = renderWithMoveAction(mockMutateAsync);

    const centerNode = await screen.findByTestId('tactical-map-node-102');
    fireEvent.click(centerNode);

    await vi.waitFor(() => {
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: combatKeys.encounter(7) });
    });
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('invalidates the scene query as well as the encounter on a success:true move (#3557)', async () => {
    const mockMutateAsync = vi.fn(() =>
      Promise.resolve({ backend: 'registry', deferred: false, success: true })
    );
    const { invalidateSpy } = renderWithMoveAction(mockMutateAsync);

    const centerNode = await screen.findByTestId('tactical-map-node-102');
    fireEvent.click(centerNode);

    await vi.waitFor(() => {
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: combatKeys.encounter(7) });
    });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: sceneKeys.detail(1) });
  });

  it('refreshes the available actions on a success:true move, so the hops line keeps up', async () => {
    const mockMutateAsync = vi.fn(() =>
      Promise.resolve({ backend: 'registry', deferred: false, success: true })
    );
    const { invalidateSpy } = renderWithMoveAction(mockMutateAsync);

    const centerNode = await screen.findByTestId('tactical-map-node-102');
    fireEvent.click(centerNode);

    await vi.waitFor(() => {
      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: availableActionsKeys.forCharacter(10),
      });
    });
  });

  // ---------------------------------------------------------------------------
  // Squares (#4670): a square in the viewer's own place is a free step; a square
  // in a place a move reaches rides the move as square_x/square_y.
  // ---------------------------------------------------------------------------

  function renderWithSquares(mockMutateAsync: ReturnType<typeof vi.fn>) {
    vi.mocked(useDispatchPlayerAction).mockReturnValue({
      mutateAsync: mockMutateAsync,
      isPending: false,
    } as unknown as ReturnType<typeof useDispatchPlayerAction>);
    const moveAction = makeMoveAction(102, 'Move to Center');
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [moveAction],
    });
    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: [{ ...overlayParticipants[0], current_square: { x: 0, y: 0 } }],
        opponents: [],
        position_nodes: overlayNodes.map((node) => ({
          ...node,
          area_x: node.id === 101 ? 0 : 4,
          area_y: 0,
          area_w: 3,
          area_h: 3,
        })),
        position_edges: overlayEdges,
        held_positions: [],
      } as Partial<EncounterDetail>),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);
    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={10} />, {
      wrapper: createWrapper(),
    });
    return moveAction;
  }

  it('dispatches step_to_square for a square in the viewer’s own place', async () => {
    const mockMutateAsync = vi.fn(() =>
      Promise.resolve({ backend: 'registry', deferred: false, success: true })
    );
    renderWithSquares(mockMutateAsync);

    fireEvent.click(screen.getByTestId('battle-map-square-101-2-1'));

    await vi.waitFor(() => {
      expect(mockMutateAsync).toHaveBeenCalledWith({
        ref: expect.objectContaining({ backend: 'registry', registry_key: 'step_to_square' }),
        kwargs: { square_x: 2, square_y: 1 },
      });
    });
  });

  it('dispatches the move with the clicked square of the target place', async () => {
    const mockMutateAsync = vi.fn(() =>
      Promise.resolve({ backend: 'registry', deferred: false, success: true })
    );
    const moveAction = renderWithSquares(mockMutateAsync);

    await screen.findByTestId('battle-map-target-102');
    fireEvent.click(screen.getByTestId('battle-map-square-102-5-2'));

    await vi.waitFor(() => {
      expect(mockMutateAsync).toHaveBeenCalledWith({
        ref: moveAction.ref,
        kwargs: { square_x: 5, square_y: 2 },
      });
    });
  });

  // ---------------------------------------------------------------------------
  // GM-place target picker (#3385)
  // ---------------------------------------------------------------------------

  it('dispatches gm_place_in_position with the selected target on node click', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const mockMutateAsync = vi.fn(() =>
      Promise.resolve({ backend: 'registry', deferred: false, success: true })
    );
    vi.mocked(useDispatchPlayerAction).mockReturnValue({
      mutateAsync: mockMutateAsync,
      isPending: false,
    } as unknown as ReturnType<typeof useDispatchPlayerAction>);

    const gmPlaceAction = makeGMPlaceAction(102);
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [gmPlaceAction],
    });

    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: [
          {
            id: 1,
            character_sheet_id: 10,
            persona_id: null,
            character_name: 'Aerande',
            status: 'active',
            health: 10,
            max_health: 10,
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
            conjure: null,
            strike_weapons: null,
            rally_eases: null,
          },
        ],
        opponents: [],
        position_nodes: [
          {
            id: 101,
            name: 'North Wall',
            kind: 'feature',
            elevation_anchor_id: null,
            layout_x: null,
            layout_y: null,
            rampart_element: null,
            rampart_integrity: null,
            rampart_max_integrity: null,
            rampart_crack_state: null,
            is_roofed: false,
            screens_ranged: false,
            area_x: null,
            area_y: null,
            area_w: null,
            area_h: null,
            terrain_name: null,
            terrain_art_url: null,
            features: [],
          },
          {
            id: 102,
            name: 'Center',
            kind: 'primary',
            elevation_anchor_id: null,
            layout_x: null,
            layout_y: null,
            rampart_element: null,
            rampart_integrity: null,
            rampart_max_integrity: null,
            rampart_crack_state: null,
            is_roofed: false,
            screens_ranged: false,
            area_x: null,
            area_y: null,
            area_w: null,
            area_h: null,
            terrain_name: null,
            terrain_art_url: null,
            features: [],
          },
        ],
        position_edges: [],
      }),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);

    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={10} />, {
      wrapper: createWrapper(),
    });

    await user.click(await screen.findByTestId('gm-place-toggle'));
    await user.click(screen.getByTestId('gm-place-target-select'));
    await user.click(await screen.findByRole('option', { name: 'Aerande' }));

    const centerNode = screen.getByTestId('tactical-map-node-102');
    fireEvent.click(centerNode);

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenCalledWith({
        ref: gmPlaceAction.ref,
        kwargs: { target_object_id: 10 },
      });
    });
    // The picker resets once the dispatched placement resolves.
    expect(await screen.findByText('Select a target…')).toBeInTheDocument();
  });

  it('does not show the Place toggle when no gm_place_in_position action is available', async () => {
    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: [],
        opponents: [],
        position_nodes: [],
        position_edges: [],
      }),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);

    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={10} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('gm-place-toggle')).not.toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // Bystanders (#3557): non-combatant scene personas drawn dimmed alongside
  // combatants, from the page's own cached scene detail.
  // ---------------------------------------------------------------------------

  it('draws a non-combatant scene persona as a dimmed bystander (#3557)', async () => {
    vi.mocked(fetchScene).mockResolvedValue(
      makeScene({
        personas: [
          { id: 100, name: 'Aerande', persona_type: 'primary', character_sheet: 10 },
          { id: 200, name: 'Onlooker', persona_type: 'primary', character_sheet: 20 },
          { id: 300, name: 'Wanderer', persona_type: 'primary', character_sheet: 30 },
        ],
        persona_positions: [
          {
            persona_id: 100,
            square_x: null,
            square_y: null,
            position: { id: 101, name: 'North Wall' },
          },
          {
            persona_id: 200,
            square_x: null,
            square_y: null,
            position: { id: 101, name: 'North Wall' },
          },
          { persona_id: 300, square_x: null, square_y: null, position: null },
        ],
      })
    );
    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: [
          {
            id: 1,
            character_sheet_id: 10,
            persona_id: null,
            character_name: 'Aerande',
            status: 'active',
            health: 10,
            max_health: 10,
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
            aftermath: null,
            reactions_used: null,
            dodge_plan: null,
            compulsion: null,
            dig_deep: null,
            conjure: null,
            strike_weapons: null,
            rally_eases: null,
            current_square: null,
            current_position: { id: 101, name: 'North Wall' },
          },
        ],
        opponents: [],
        position_nodes: [
          {
            id: 101,
            name: 'North Wall',
            kind: 'feature',
            elevation_anchor_id: null,
            layout_x: null,
            layout_y: null,
            rampart_element: null,
            rampart_integrity: null,
            rampart_max_integrity: null,
            rampart_crack_state: null,
            is_roofed: false,
            screens_ranged: false,
            area_x: null,
            area_y: null,
            area_w: null,
            area_h: null,
            terrain_name: null,
            terrain_art_url: null,
            features: [],
          },
        ],
        position_edges: [],
      }),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);

    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={10} />, {
      wrapper: createWrapper(),
    });

    const nodeEl = await screen.findByTestId('tactical-map-node-101');
    await vi.waitFor(() => {
      expect(within(nodeEl).getAllByTestId('occupant-token')).toHaveLength(2);
    });
    const avatars = within(nodeEl).getAllByTestId('occupant-token');
    // Aerande is a participant: drawn once, as a combatant, never as a bystander.
    expect(avatars[0]).not.toHaveAttribute('data-bystander');
    expect(avatars[1]).toHaveAttribute('data-bystander', 'true');
    expect(avatars[1].querySelector('title')).toHaveTextContent('Onlooker (bystander)');
    // Wanderer has no position: not drawn anywhere.
    expect(screen.queryByTitle('Wanderer (bystander)')).not.toBeInTheDocument();
  });

  it('keys another, masked fighter on the persona it presents, never a sheet id (#4802, #4888)', async () => {
    // What a stranger is sent: the mask carries no sheet, and only the face Aerande
    // presents now is positioned; his own face stands nowhere.
    vi.mocked(fetchScene).mockResolvedValue(
      makeScene({
        personas: [
          { id: 100, name: 'Aerande', persona_type: 'primary', character_sheet: 10 },
          { id: 400, name: 'a hooded man', persona_type: 'temporary', character_sheet: null },
          { id: 200, name: 'Onlooker', persona_type: 'primary', character_sheet: 20 },
          { id: 300, name: 'Wanderer', persona_type: 'primary', character_sheet: 30 },
          { id: 500, name: 'a veiled woman', persona_type: 'temporary', character_sheet: null },
        ],
        persona_positions: [
          { persona_id: 100, square_x: null, square_y: null, position: null },
          {
            persona_id: 400,
            square_x: null,
            square_y: null,
            position: { id: 101, name: 'North Wall' },
          },
          {
            persona_id: 200,
            square_x: null,
            square_y: null,
            position: { id: 101, name: 'North Wall' },
          },
          { persona_id: 300, square_x: null, square_y: null, position: null },
          {
            persona_id: 500,
            square_x: null,
            square_y: null,
            position: { id: 101, name: 'North Wall' },
          },
        ],
      })
    );
    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: [
          {
            id: 1,
            character_sheet_id: null,
            persona_id: 400,
            character_name: 'a hooded man',
            status: 'active',
            health: 10,
            max_health: 10,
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
            aftermath: null,
            reactions_used: null,
            dodge_plan: null,
            compulsion: null,
            strike_weapons: null,
            rally_eases: null,
            dig_deep: null,
            conjure: null,
            current_square: null,
            current_position: { id: 101, name: 'North Wall' },
          },
        ],
        opponents: [],
        position_nodes: [
          {
            id: 101,
            name: 'North Wall',
            kind: 'feature',
            elevation_anchor_id: null,
            layout_x: null,
            layout_y: null,
            rampart_element: null,
            rampart_integrity: null,
            rampart_max_integrity: null,
            rampart_crack_state: null,
            is_roofed: false,
            screens_ranged: false,
            area_x: null,
            area_y: null,
            area_w: null,
            area_h: null,
            terrain_name: null,
            terrain_art_url: null,
            features: [],
          },
        ],
        position_edges: [],
      }),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);

    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={20} />, {
      wrapper: createWrapper(),
    });

    const nodeEl = await screen.findByTestId('tactical-map-node-101');
    await vi.waitFor(() => {
      expect(within(nodeEl).getAllByTestId('occupant-token')).toHaveLength(3);
    });
    const avatars = within(nodeEl).getAllByTestId('occupant-token');
    // The masked fighter's row carries no sheet id; matched by the mask persona, the
    // mask is skipped as a bystander, so he is drawn once. A disguise that is not
    // fighting still stands as a bystander with no sheet to key on.
    expect(avatars[0]).not.toHaveAttribute('data-bystander');
    expect(avatars[1]).toHaveAttribute('data-bystander', 'true');
    expect(avatars[1].querySelector('title')).toHaveTextContent('Onlooker (bystander)');
    expect(avatars[2].querySelector('title')).toHaveTextContent('a veiled woman (bystander)');
    // Wanderer has no position: not drawn anywhere.
    expect(screen.queryByTitle('Aerande (bystander)')).not.toBeInTheDocument();
    expect(screen.queryByTitle('a hooded man (bystander)')).not.toBeInTheDocument();
  });

  it('excludes an opponent with a scene persona from the bystanders by objectdb_id (#3557)', async () => {
    vi.mocked(fetchScene).mockResolvedValue(
      makeScene({
        personas: [
          { id: 100, name: 'Rival Knight', persona_type: 'primary', character_sheet: 77 },
          { id: 200, name: 'Onlooker', persona_type: 'primary', character_sheet: 20 },
        ],
        persona_positions: [
          {
            persona_id: 100,
            square_x: null,
            square_y: null,
            position: { id: 101, name: 'North Wall' },
          },
          {
            persona_id: 200,
            square_x: null,
            square_y: null,
            position: { id: 101, name: 'North Wall' },
          },
        ],
      })
    );
    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: [],
        opponents: [
          {
            id: 2,
            objectdb_id: 77,
            persona_id: null,
            name: 'Rival Knight',
            tier: 'mook',
            health: 10,
            max_health: 10,
            level: null,
            soak_value: null,
            probing_threshold: null,
            current_phase: 0,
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
            status: 'active',
            active_conditions: [],
            thumbnail_url: 'https://example.com/rival.png',
            thumbnail_media_url: null,
            current_square: null,
            current_position: { id: 101, name: 'North Wall' },
            harvest_offers: [],
            mirrors_participant_id: null,
          },
        ],
        position_nodes: [
          {
            id: 101,
            name: 'North Wall',
            kind: 'feature',
            elevation_anchor_id: null,
            layout_x: null,
            layout_y: null,
            rampart_element: null,
            rampart_integrity: null,
            rampart_max_integrity: null,
            rampart_crack_state: null,
            is_roofed: false,
            screens_ranged: false,
            area_x: null,
            area_y: null,
            area_w: null,
            area_h: null,
            terrain_name: null,
            terrain_art_url: null,
            features: [],
          },
        ],
        position_edges: [],
      }),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);

    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={10} />, {
      wrapper: createWrapper(),
    });

    const nodeEl = await screen.findByTestId('tactical-map-node-101');
    await vi.waitFor(() => {
      expect(within(nodeEl).getAllByTestId('occupant-token')).toHaveLength(2);
    });
    const avatars = within(nodeEl).getAllByTestId('occupant-token');
    // Rival Knight is the opponent: drawn once, as a combatant, never as a bystander.
    expect(avatars[0]).not.toHaveAttribute('data-bystander');
    expect(avatars[1]).toHaveAttribute('data-bystander', 'true');
    expect(avatars[1].querySelector('title')).toHaveTextContent('Onlooker (bystander)');
    expect(screen.queryByTitle('Rival Knight (bystander)')).not.toBeInTheDocument();
  });

  it('excludes a character opponent from the bystanders by the face it shows (#5403)', async () => {
    vi.mocked(fetchScene).mockResolvedValue(
      makeScene({
        personas: [
          { id: 100, name: 'Rival Knight', persona_type: 'temporary', character_sheet: null },
          { id: 200, name: 'Onlooker', persona_type: 'primary', character_sheet: 20 },
        ],
        persona_positions: [
          {
            persona_id: 100,
            square_x: null,
            square_y: null,
            position: { id: 101, name: 'North Wall' },
          },
          {
            persona_id: 200,
            square_x: null,
            square_y: null,
            position: { id: 101, name: 'North Wall' },
          },
        ],
      })
    );
    vi.mocked(useCombatEncounter).mockReturnValue({
      data: makeEncounter({
        participants: [],
        opponents: [
          {
            id: 2,
            objectdb_id: null,
            persona_id: 100,
            name: 'Rival Knight',
            tier: 'mook',
            health: 10,
            max_health: 10,
            level: null,
            soak_value: null,
            probing_threshold: null,
            current_phase: 0,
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
            status: 'active',
            active_conditions: [],
            thumbnail_url: 'https://example.com/rival.png',
            thumbnail_media_url: null,
            current_square: null,
            current_position: { id: 101, name: 'North Wall' },
            harvest_offers: [],
            mirrors_participant_id: null,
          },
        ],
        position_nodes: [
          {
            id: 101,
            name: 'North Wall',
            kind: 'feature',
            elevation_anchor_id: null,
            layout_x: null,
            layout_y: null,
            rampart_element: null,
            rampart_integrity: null,
            rampart_max_integrity: null,
            rampart_crack_state: null,
            is_roofed: false,
            screens_ranged: false,
            area_x: null,
            area_y: null,
            area_w: null,
            area_h: null,
            terrain_name: null,
            terrain_art_url: null,
            features: [],
          },
        ],
        position_edges: [],
      }),
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useCombatEncounter>);

    render(<CombatTacticalMap sceneId={1} encounterId={7} characterId={10} />, {
      wrapper: createWrapper(),
    });

    const nodeEl = await screen.findByTestId('tactical-map-node-101');
    await vi.waitFor(() => {
      expect(within(nodeEl).getAllByTestId('occupant-token')).toHaveLength(2);
    });
    const avatars = within(nodeEl).getAllByTestId('occupant-token');
    // Rival Knight is the opponent: drawn once, as a combatant, never as a bystander.
    expect(avatars[0]).not.toHaveAttribute('data-bystander');
    expect(avatars[1]).toHaveAttribute('data-bystander', 'true');
    expect(avatars[1].querySelector('title')).toHaveTextContent('Onlooker (bystander)');
    expect(screen.queryByTitle('Rival Knight (bystander)')).not.toBeInTheDocument();
  });
});
