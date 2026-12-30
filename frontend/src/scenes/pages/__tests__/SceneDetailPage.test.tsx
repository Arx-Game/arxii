/**
 * SceneDetailPage smoke test
 *
 * Verifies that SoulTetherRescuePrompt is mounted on the scene detail page alongside
 * ConsentPrompt when a scene is active.
 *
 * Heavily mocks scene queries, action queries, and magic queries so this test
 * doesn't require a live backend. The new components are self-fetching; when
 * no offers exist they return null, so this test asserts they are attempted
 * (i.e., their query hooks are called) rather than asserting DOM presence.
 *
 * Pattern: mocks modelled after StoryDetailPage.test.tsx.
 */

import type { ReactNode } from 'react';
import { Routes, Route, MemoryRouter, useNavigate } from 'react-router-dom';
import { describe, it, vi, beforeEach, expect } from 'vitest';
import userEvent from '@testing-library/user-event';
import { act, render, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider, useMutation } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Provider } from 'react-redux';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { store } from '@/store/store';
import { SceneDetailPage } from '../SceneDetailPage';
import { createActionRequest, fetchPlaces } from '../../actionQueries';
import { throwApiError } from '@/lib/errors';
import type { ActionAttachmentInfo, AttachedActionFields } from '../../actionTypes';

// ---------------------------------------------------------------------------
// Mock scene queries
// ---------------------------------------------------------------------------

// Mutable so individual tests can override the scene detail payload (e.g. to
// set `location`) while keeping the default shape for the other tests.
let mockSceneData: Record<string, unknown> = {
  id: '1',
  name: 'Test Scene',
  is_active: true,
  description: '',
};

vi.mock('@tanstack/react-query', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@tanstack/react-query')>();
  return {
    ...actual,
    // SceneDetailPage makes two direct useQuery calls: the scene detail query
    // (queryKey ['scene', id]) and the places-room-id derived query (queryKey
    // ['scene-places', placesRoomId]). Route by queryKey so the second call
    // actually invokes its queryFn (calling the mocked fetchPlaces) instead of
    // returning a fixed canned value regardless of arguments.
    useQuery: vi.fn(
      (config: { queryKey: readonly unknown[]; queryFn?: () => unknown; enabled?: boolean }) => {
        if (config.queryKey[0] === 'scene') {
          return { data: mockSceneData, isLoading: false, refetch: vi.fn() };
        }
        if (config.enabled !== false) {
          config.queryFn?.();
        }
        return { data: undefined, isLoading: false, refetch: vi.fn() };
      }
    ),
    useMutation: vi.fn(() => ({
      mutate: vi.fn(),
      isPending: false,
    })),
    useQueryClient: vi.fn(() => ({
      invalidateQueries: vi.fn(),
    })),
  };
});

// ---------------------------------------------------------------------------
// Mock action queries (used by ConsentPrompt + ActionPanel)
// ---------------------------------------------------------------------------

vi.mock('../../actionQueries', async (importOriginal) => {
  const { useQuery } = await import('@tanstack/react-query');
  const { toastDispositionMessage } = await importOriginal<typeof import('../../actionQueries')>();
  const fetchAvailableActions = vi.fn(() =>
    Promise.resolve({ count: 0, next: null, previous: null, results: [] })
  );
  return {
    toastDispositionMessage,
    fetchPendingRequests: vi.fn(() =>
      Promise.resolve({ count: 0, next: null, previous: null, results: [] })
    ),
    createActionRequest: vi.fn(),
    respondToRequest: vi.fn(),
    fetchActionPanelData: vi.fn(() => Promise.resolve({ techniques: [], pending_requests: [] })),
    fetchPlaces: vi.fn(() => Promise.resolve({ results: [] })),
    // Tavern games (#3292): TavernGameWidget mounts alongside PlaceBar and
    // pulls these in - empty results so it renders nothing in this suite,
    // which isn't exercising the coin-stakes widget itself.
    fetchTavernGames: vi.fn(() => Promise.resolve({ results: [] })),
    fetchTavernGameSessions: vi.fn(() => Promise.resolve({ results: [] })),
    openTavernGameSession: vi.fn(),
    joinTavernGameSession: vi.fn(),
    rollTavernGameSession: vi.fn(),
    leaveTavernGameSession: vi.fn(),
    fetchAvailableActions,
    useAvailableActionsQuery: (
      characterId: number | null,
      options: { enabled?: boolean; staleTime?: number; refetchInterval?: number } = {}
    ) =>
      useQuery({
        queryKey: ['available-actions', characterId ?? 0],
        queryFn: () => fetchAvailableActions(),
        enabled: (options.enabled ?? true) && characterId !== null && characterId > 0,
        staleTime: options.staleTime ?? 10_000,
        refetchInterval: options.refetchInterval,
      }),
  };
});

// ---------------------------------------------------------------------------
// Mock roster queries — SceneDetailPage uses useMyRosterEntriesQuery to
// resolve the active persona for Phase 10's pending-action-attachment chip
// strip. The global useQuery mock above returns Scene data for every query,
// so we override the roster hook explicitly to return an array.
// ---------------------------------------------------------------------------

const mockUseMyRosterEntriesQuery = vi.fn(
  (): { data: unknown[]; isLoading: boolean; isError: boolean } => ({
    data: [],
    isLoading: false,
    isError: false,
  })
);

vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: () => mockUseMyRosterEntriesQuery(),
  // The character-card drawer (#2156 Task 7) always mounts (persona is null
  // unless an avatar was clicked) and calls these — stub them out since this
  // test suite isn't exercising the drawer's own identity resolution.
  useRosterEntryByNameQuery: vi.fn(() => ({ data: undefined, isLoading: false })),
  useRosterEntryQuery: vi.fn(() => ({ data: undefined, isLoading: false })),
}));

// ---------------------------------------------------------------------------
// Mock battles queries — SceneDetailPage calls useBattleForSceneQuery to show
// a Battle Writeup link when a battle exists for the scene (#1735).
// ---------------------------------------------------------------------------

const mockUseBattleForSceneQuery = vi.fn(
  (): {
    data: { id: number; outcome: string } | null;
    isLoading: boolean;
    isError: boolean;
  } => ({
    data: null,
    isLoading: false,
    isError: false,
  })
);

// The cast panel (#4418) has its own tests; here it would fetch the real network.
vi.mock('@/gm/npcs/CastListPanel', () => ({
  CastListPanel: () => <div data-testid="cast-panel" />,
}));

// The partner's anima ritual endorsement card (#5280) loads the rituals waiting for an
// answer in this scene; none are waiting here.
vi.mock('@/rituals/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/rituals/api')>()),
  fetchAnimaRitualEndorsements: vi.fn(() =>
    Promise.resolve({ count: 0, next: null, previous: null, results: [] })
  ),
}));

vi.mock('@/battles/queries', () => ({
  useBattleForSceneQuery: () => mockUseBattleForSceneQuery(),
}));

// ---------------------------------------------------------------------------
// Mock combat queries/CombatRail — the combat-rail fold-in (#2197). Default:
// no active encounter, so the page stays single-column with no rail.
// ---------------------------------------------------------------------------

const mockUseEncounterForScene = vi.fn(
  (): {
    data: { id: number } | null | undefined;
    isLoading: boolean;
    isError: boolean;
  } => ({
    data: null,
    isLoading: false,
    isError: false,
  })
);

vi.mock('@/combat/queries', async (importOriginal) => {
  // SceneTacticalMap (rendered in the header) also pulls real hooks (e.g.
  // useDispatchPlayerAction) from this module — preserve everything else and
  // only override useEncounterForScene. (#3557: the page no longer calls
  // useCombatEncounter itself; CombatRail's own GM tab fetches encounter
  // detail, and CombatRail is stubbed below, so this mock doesn't need to
  // override useCombatEncounter any more.)
  const actual = await importOriginal<typeof import('@/combat/queries')>();
  return {
    ...actual,
    useEncounterForScene: () => mockUseEncounterForScene(),
  };
});

vi.mock('@/combat/components/CombatTacticalMap', () => ({
  CombatTacticalMap: ({ encounterId, sceneId }: { encounterId: number; sceneId: number }) => (
    <div
      data-testid="combat-tactical-map"
      data-encounter-id={encounterId}
      data-scene-id={sceneId}
    />
  ),
}));

vi.mock('@/combat/components/CombatRail', () => ({
  CombatRail: ({
    sceneId,
    encounterId,
    viewerCanGm,
    onDismissOutcome,
  }: {
    sceneId: number;
    encounterId: number;
    viewerCanGm?: boolean;
    onDismissOutcome?: () => void;
  }) => (
    <div
      data-testid="combat-rail-stub"
      data-scene-id={sceneId}
      data-encounter-id={encounterId}
      data-viewer-can-gm={String(viewerCanGm ?? false)}
    >
      CombatRail [{encounterId}]
      {onDismissOutcome && (
        <button type="button" data-testid="combat-rail-dismiss-stub" onClick={onDismissOutcome}>
          Dismiss
        </button>
      )}
    </div>
  ),
}));

// GMEncounterControls (#3067) calls useCombatEncounter directly (real fetch) —
// stub it out here the same way CombatRail is stubbed above, so this page
// test doesn't need to mock @/combat/queries' useCombatEncounter too.
vi.mock('@/combat/sections/GMEncounterControls', () => ({
  GMEncounterControls: ({
    sceneId,
    encounter,
    viewerCanGm,
  }: {
    sceneId: number;
    encounter: { id: number } | null;
    viewerCanGm: boolean;
  }) => (
    <div
      data-testid="gm-encounter-controls-stub"
      data-scene-id={sceneId}
      data-encounter-id={encounter?.id ?? 'none'}
      data-viewer-can-gm={String(viewerCanGm)}
    >
      GMEncounterControls
    </div>
  ),
}));

// ---------------------------------------------------------------------------
// Mock pending-unlinked-actions hook — Phase 10's chip strip queries this.
// ---------------------------------------------------------------------------

vi.mock('../../hooks/usePendingUnlinkedActions', () => ({
  usePendingUnlinkedActions: vi.fn(() => ({
    data: [],
    isLoading: false,
    isError: false,
  })),
}));

// ---------------------------------------------------------------------------
// Mock magic queries — both inbox components self-fetch with these hooks
// ---------------------------------------------------------------------------

const mockUsePendingStageAdvanceOffers = vi.fn(() => ({
  data: { count: 0, next: null, previous: null, results: [] },
  isLoading: false,
  isError: false,
}));

vi.mock('@/magic/queries', () => ({
  useKindledResonances: () => ({ data: { results: [], impulses: [] } }),
  usePendingStageAdvanceOffers: () => mockUsePendingStageAdvanceOffers(),
  useRespondToStageAdvance: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
  usePendingEntryFlourishOffers: () => ({ data: { results: [] } }),
  useRespondToEntryFlourish: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
  useCharacterResonances: vi.fn(() => ({ data: [], isLoading: false })),
  // The journal composer in the character-card drawer (#5403: offered for any face).
  useRefreshRecordedActs: () => () => {},
}));

// SelfCheckPanel + CheckCallPromptCard (#3295) self-fetching queries — same
// "mock the query module so the real fetch never fires" pattern as every
// other panel query module in this file (jsdom's fetch cannot resolve a
// relative URL, so an unmocked queryFn crashes any test that reaches it).
vi.mock('@/checks/queries', () => ({
  usePlayerCheckTypeCatalog: vi.fn(() => ({ data: [] })),
  useMyCheckCalls: vi.fn(() => ({ data: [] })),
  useDifficultyWords: vi.fn(() => ({ data: [] })),
  useCheckCard: vi.fn(() => ({ data: undefined })),
}));

// SelfCheckPanel's Context (#5381) reads the character's goals, quirks and reveries through
// its own queries, which the same mocked useQuery would call unanswered.
vi.mock('@/quirks/components/CheckContext', () => ({
  CheckContext: () => null,
  ContextField: () => null,
}));

// ---------------------------------------------------------------------------
// Mock redux selectors (game.active character + auth.account)
// ---------------------------------------------------------------------------

// Mutable so #3412 S4's speakingAs tests can drive `state.game.active`
// without a real store — every other test relies on the null default.
let mockGameActive: string | null = null;
// Mutable so the Finding 1 fix-wave tests below (#3760 final review) can
// drive `state.game.sessions` — default `undefined`, matching the real store
// shape when `connect()` has never been called on this page (the exact
// condition that triggered the bug: nothing on `/scenes/:id` ever connects a
// socket, so `sessions` never gains an entry for the active character here).
let mockAccountFlags: { is_staff?: boolean; is_gm?: boolean } | null = {};
interface MockSession {
  isConnected: boolean;
  room?: { id: number; viewer_place_id: number | null };
}
let mockGameSessions: Record<string, MockSession> | undefined = undefined;

vi.mock('@/store/hooks', () => ({
  useAppSelector: vi.fn((selector: (state: unknown) => unknown) =>
    selector({
      game: { active: mockGameActive, sessions: mockGameSessions },
      auth: {
        account: {
          id: 1,
          username: 'testuser',
          available_characters: [],
        },
      },
    })
  ),
  useAccount: vi.fn(
    () =>
      mockAccountFlags && {
        id: 1,
        username: 'testuser',
        available_characters: [],
        ...mockAccountFlags,
      }
  ),
}));

// ---------------------------------------------------------------------------
// Mock sub-components that have heavy deps
// ---------------------------------------------------------------------------

vi.mock('../../components/SceneHeader', () => ({
  SceneHeader: () => <div data-testid="scene-header">SceneHeader</div>,
}));

// #4030 fix round 1: the stub also reads `usePersonaCard()` and exposes a test
// button that calls it exactly the way PersonaMenu's "View sheet" item does —
// this is what proves SceneDetailPage's PersonaCardContext.Provider actually
// reaches a descendant, without pulling in the whole PoseUnit/PersonaMenu tree.
vi.mock('../../components/SceneInteractionPanel', async () => {
  const { usePersonaCard } = await import('@/game/persona-menu/PersonaCardContext');
  return {
    SceneInteractionPanel: () => {
      const personaCard = usePersonaCard();
      return (
        <div data-testid="scene-interaction-panel">
          SceneInteractionPanel
          <button
            type="button"
            onClick={() =>
              personaCard?.openCharacterCard({
                id: 10,
                name: 'Cassia Vell',
                thumbnail_url: null,
              })
            }
          >
            Open persona card (test)
          </button>
        </div>
      );
    },
  };
});

// #3565 - ScenarioCard is self-fetching (useSceneScenarioQuery); this smoke
// test's generic useQuery mock invokes any enabled queryFn for real, which
// would fire a live `fetch()` against a relative URL and reject. Stub it out
// like the other self-fetching page components below.
vi.mock('../../components/ScenarioCard', () => ({
  ScenarioCard: () => <div data-testid="scenario-card">ScenarioCard</div>,
}));

vi.mock('../../components/ActionPanel', () => ({
  ActionPanel: () => <div data-testid="action-panel">ActionPanel</div>,
}));

vi.mock('../../components/PlaceBar', () => ({
  PlaceBar: () => <div data-testid="place-bar">PlaceBar</div>,
}));

vi.mock('../../components/SpeakerQueueBar', () => ({
  SpeakerQueueBar: () => <div data-testid="speaker-queue-bar">SpeakerQueueBar</div>,
}));

vi.mock('../../components/ConsentPrompt', () => ({
  ConsentPrompt: () => <div data-testid="consent-prompt-stub">ConsentPrompt</div>,
}));

vi.mock('@/conditions/NudgeConsentPrompt', () => ({
  NudgeConsentPrompt: () => <div data-testid="nudge-consent-prompt-stub">NudgeConsentPrompt</div>,
}));

// #2987: the witness gate polls /api/reaction-windows/pending/ while the scene
// is active; stubbed like the other answer-needing prompts so this suite never
// opens a real fetch (jsdom has no origin to resolve the relative URL against).
vi.mock('@/justice/components/WitnessReactionOfferGate', () => ({
  WitnessReactionOfferGate: () => (
    <div data-testid="witness-reaction-gate-stub">WitnessReactionOfferGate</div>
  ),
}));

vi.mock('@/boundaries/components/SceneLinesAndVeilsCard', () => ({
  SceneLinesAndVeilsCard: () => (
    <div data-testid="lines-and-veils-card">SceneLinesAndVeilsCard</div>
  ),
}));

vi.mock('../../components/HighlightReel', () => ({
  HighlightReel: () => <div data-testid="highlight-reel-stub">HighlightReel</div>,
}));

vi.mock('../../components/SceneTacticalMap', () => ({
  SceneTacticalMap: () => <div data-testid="scene-tactical-map-stub" />,
}));

// Fetches her conditions (#3771); this suite's `useQuery` mock would call the real fetch.
vi.mock('@/conditions/components/OwnConditionsPanel', () => ({
  OwnConditionsPanel: () => <div data-testid="own-conditions-panel" />,
}));

vi.mock('../../components/CheckCallPromptCard', () => ({
  CheckCallPromptCard: () => <div data-testid="check-call-prompt-stub" />,
}));

vi.mock('../../components/GMAdjudicationPanel', async () => {
  const actual = await vi.importActual<typeof import('../../components/GMAdjudicationPanel')>(
    '../../components/GMAdjudicationPanel'
  );
  return {
    ...actual,
    GMAdjudicationPanel: ({ tabs }: { tabs?: readonly string[] }) => (
      <div data-testid="gm-adjudication-panel-stub" data-tabs={(tabs ?? []).join(',')} />
    ),
  };
});

vi.mock('@/rituals/components/RitualProposedChip', () => ({
  RitualProposedChip: () => <div data-testid="ritual-proposed-chip">RitualProposedChip</div>,
}));

// #2075: LinkedStoriesPanel calls apiFetch for episode-scenes; mock the crossover
// module so the scene test doesn't hit real fetch.
vi.mock('@/crossover/components/LinkedStoriesPanel', () => ({
  LinkedStoriesPanel: () => <div data-testid="linked-stories-panel" />,
}));

// #4101: GMPromptQueue self-fetches the GM prompt queue; mock it so the scene
// test doesn't hit real fetch (same pattern as LinkedStoriesPanel above).
vi.mock('../../components/GMPromptQueue', () => ({
  GMPromptQueue: () => <div data-testid="gm-prompt-queue-mount" />,
}));

// Captures the props each render passes so #3412 S4's speakingAs assertion
// can inspect them without deep-rendering the real composer.
const mockCommandInput = vi.fn();
vi.mock('@/game/components/CommandInput', () => ({
  CommandInput: (props: unknown) => {
    mockCommandInput(props);
    return <div data-testid="command-input">CommandInput</div>;
  },
}));

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('SceneDetailPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockSceneData = {
      id: '1',
      name: 'Test Scene',
      is_active: true,
      description: '',
    };
    // Reset battle query to default (no battle) by default.
    mockUseBattleForSceneQuery.mockReturnValue({
      data: null,
      isLoading: false,
      isError: false,
    });
    // Reset encounter query to default (no active encounter) by default.
    mockUseEncounterForScene.mockReturnValue({
      data: null,
      isLoading: false,
      isError: false,
    });
    // Reset roster entries to default (empty) by default.
    mockUseMyRosterEntriesQuery.mockReturnValue({ data: [], isLoading: false, isError: false });
    // Reset the mocked game.active selector to default (no active character).
    mockGameActive = null;
    // Reset the mocked game.sessions selector to default (no session at all —
    // the common case on this page, since nothing here ever calls connect()).
    mockGameSessions = undefined;
    mockAccountFlags = {};
  });

  describe('cast panel gating (#4418)', () => {
    function renderScene() {
      mockSceneData = {
        id: '1',
        name: 'Test Scene',
        is_active: true,
        description: '',
        viewer_can_gm: true,
      };
      return renderWithProviders(
        <Routes>
          <Route path="/scenes/:id" element={<SceneDetailPage />} />
        </Routes>,
        { initialEntries: ['/scenes/1'] }
      );
    }

    it('shows the cast panel to a GM who can run the scene', () => {
      mockAccountFlags = { is_gm: true };
      renderScene();
      expect(screen.getByTestId('cast-panel')).toBeInTheDocument();
    });

    it('shows it to staff', () => {
      mockAccountFlags = { is_staff: true };
      renderScene();
      expect(screen.getByTestId('cast-panel')).toBeInTheDocument();
    });

    it('hides it from a plain player who co-owns the scene', () => {
      renderScene();
      expect(screen.queryByTestId('cast-panel')).not.toBeInTheDocument();
    });
  });

  it('renders without crashing', () => {
    const { container } = renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(container.firstChild).not.toBeNull();
  });

  // #4030 fix round 1: PersonaMenu's "View sheet" calls `usePersonaCard()`
  // from anywhere it renders (here, inside SceneInteractionPanel via PoseUnit).
  // Before this fix SceneDetailPage never provided PersonaCardContext, so the
  // call silently no-opped. Proven here via the SceneInteractionPanel stub's
  // test button rather than the full PoseUnit tree (see its mock above).
  it('View sheet (via PersonaCardContext) opens the character-card drawer', async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    await user.click(screen.getByRole('button', { name: 'Open persona card (test)' }));

    expect(await screen.findByText('Cassia Vell')).toBeInTheDocument();
    expect(screen.getByText('Not on the public roster.')).toBeInTheDocument();
  });

  it('queries pending stage-advance offers (SoulTetherRescuePrompt is mounted)', () => {
    renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    // If the hook was called, the rescue prompt is mounted
    expect(mockUsePendingStageAdvanceOffers).toHaveBeenCalled();
  });

  // Regression for #6109: a signed-out reader's live scene asked for a player's offers,
  // was refused, and the refusal replaced the page.
  it('asks for no offers while nobody is signed in', () => {
    mockAccountFlags = null;
    mockUsePendingStageAdvanceOffers.mockClear();

    renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(screen.getByTestId('scene-header')).toBeInTheDocument();
    expect(mockUsePendingStageAdvanceOffers).not.toHaveBeenCalled();
  });

  it('fetches places by the scene’s room id, not the scene id (fold-in fix, #2156)', () => {
    // The route/scene id is '5', but the scene's location (room) is 777 —
    // fetchPlaces filters ?room=<id>, so it must be called with the room id.
    mockSceneData = {
      id: '5',
      name: 'Test Scene',
      is_active: true,
      description: '',
      location: { id: 777, name: 'The Hall' },
    };

    renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/5'] }
    );

    expect(fetchPlaces).toHaveBeenCalledWith('777');
  });

  // Regression for #5993. Whoever ran a scene could still press Start Encounter on its page
  // after it had ended.
  it('offers nothing to play with once the scene has ended', () => {
    mockAccountFlags = { is_gm: true };
    mockSceneData = {
      id: '5',
      name: 'Test Scene',
      is_active: false,
      description: '',
      location: { id: 777, name: 'The Hall' },
      viewer_can_gm: true,
    };

    renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/5'] }
    );

    for (const control of [
      'gm-encounter-controls-stub',
      'place-bar',
      'speaker-queue-bar',
      'scene-tactical-map-stub',
      'cast-panel',
    ]) {
      expect(screen.queryByTestId(control)).not.toBeInTheDocument();
    }
    // What was played is paid for after the scene, too.
    // The panel then shows those of the two that the server would accept.
    expect(screen.getByTestId('gm-adjudication-panel-stub')).toHaveAttribute(
      'data-tabs',
      'award,grantitem'
    );
  });

  it('shows a Battle Writeup link when a concluded battle exists for the scene (#1735)', () => {
    mockUseBattleForSceneQuery.mockReturnValue({
      data: { id: 42, outcome: 'attacker_decisive' },
      isLoading: false,
      isError: false,
    });

    const { getByTestId } = renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    const link = getByTestId('scene-battle-writeup-link');
    expect(link).toHaveAttribute('href', '/battles/42');
    expect(link).toHaveTextContent('Battle Writeup');
  });

  it('does not show a Battle Writeup link when no battle exists (#1735)', () => {
    const { queryByTestId } = renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(queryByTestId('scene-battle-writeup-link')).not.toBeInTheDocument();
  });

  it('links to the live battle map, not the writeup, while the battle is unresolved (#2157)', () => {
    mockUseBattleForSceneQuery.mockReturnValue({
      data: { id: 42, outcome: 'unresolved' },
      isLoading: false,
      isError: false,
    });

    const { getByTestId, queryByTestId } = renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    const link = getByTestId('scene-battle-map-link');
    expect(link).toHaveAttribute('href', '/scenes/1/battle');
    expect(link).toHaveTextContent('Battle Map');
    expect(queryByTestId('scene-battle-writeup-link')).not.toBeInTheDocument();
  });

  // -------------------------------------------------------------------------
  // Combat rail fold-in (#2197) — CombatRail renders in-scene instead of a
  // dedicated /scenes/:id/combat route.
  // -------------------------------------------------------------------------

  it('renders CombatRail when the scene has an active encounter (#2197)', () => {
    mockUseEncounterForScene.mockReturnValue({
      data: { id: 7 },
      isLoading: false,
      isError: false,
    });

    const { getByTestId } = renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    const rail = getByTestId('combat-rail-stub');
    expect(rail).toBeInTheDocument();
    expect(rail).toHaveAttribute('data-encounter-id', '7');
    expect(rail).toHaveAttribute('data-scene-id', '1');
  });

  it('puts the battle map at the top of the left column in a fight (#4670)', () => {
    mockUseEncounterForScene.mockReturnValue({
      data: { id: 7 },
      isLoading: false,
      isError: false,
    });

    const { getByTestId } = renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    const left = getByTestId('scene-detail-left');
    const map = getByTestId('combat-tactical-map');
    expect(left).toContainElement(map);
    expect(map).toHaveAttribute('data-encounter-id', '7');
    expect(getByTestId('scene-detail-combat-rail')).not.toContainElement(map);
  });

  it('shows no battle map outside a fight (#4670)', () => {
    mockUseEncounterForScene.mockReturnValue({
      data: null,
      isLoading: false,
      isError: false,
    });

    const { queryByTestId } = renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(queryByTestId('combat-tactical-map')).not.toBeInTheDocument();
    expect(queryByTestId('combat-main-map')).not.toBeInTheDocument();
  });

  it('does not render CombatRail when there is no active encounter (#2197)', () => {
    mockUseEncounterForScene.mockReturnValue({
      data: null,
      isLoading: false,
      isError: false,
    });

    const { queryByTestId } = renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(queryByTestId('combat-rail-stub')).not.toBeInTheDocument();
  });

  it('keeps CombatRail mounted on the lingering encounter id until dismissed (#3551)', () => {
    mockUseEncounterForScene.mockReturnValue({
      data: { id: 7 },
      isLoading: false,
      isError: false,
    });

    // renderWithProviders' own rerender re-renders a bare element with no
    // providers, which would unmount+remount the whole tree and lose the
    // page's lingering-encounter state, so this keeps one stable provider tree
    // across both render calls (same pattern as Compass.test.tsx).
    const queryClient = new QueryClient();
    function wrap(ui: ReactNode) {
      return (
        <Provider store={store}>
          <QueryClientProvider client={queryClient}>
            <MemoryRouter initialEntries={['/scenes/1']}>{ui}</MemoryRouter>
          </QueryClientProvider>
        </Provider>
      );
    }
    const page = (
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>
    );

    const { getByTestId, queryByTestId, rerender } = render(wrap(page));

    expect(getByTestId('combat-rail-stub')).toHaveAttribute('data-encounter-id', '7');

    // The list poll drops the completed encounter from useEncounterForScene.
    mockUseEncounterForScene.mockReturnValue({
      data: null,
      isLoading: false,
      isError: false,
    });
    rerender(wrap(page));

    const lingeringRail = getByTestId('combat-rail-stub');
    expect(lingeringRail).toHaveAttribute('data-encounter-id', '7');
    // One map while the fight's map lingers: the header map stays out (#4670).
    expect(getByTestId('combat-tactical-map')).toBeInTheDocument();
    expect(queryByTestId('scene-tactical-map-stub')).not.toBeInTheDocument();

    fireEvent.click(getByTestId('combat-rail-dismiss-stub'));

    expect(queryByTestId('combat-rail-stub')).not.toBeInTheDocument();
  });

  it('hides the rail immediately on dismiss, before the list poll drops the encounter (#3551 minor 4)', () => {
    mockUseEncounterForScene.mockReturnValue({
      data: { id: 7 },
      isLoading: false,
      isError: false,
    });

    const { getByTestId, queryByTestId } = renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(getByTestId('combat-rail-stub')).toHaveAttribute('data-encounter-id', '7');

    // Dismiss before useEncounterForScene's own poll has dropped the completed
    // encounter, so hasActiveEncounter is still true at click time.
    fireEvent.click(getByTestId('combat-rail-dismiss-stub'));

    expect(queryByTestId('combat-rail-stub')).not.toBeInTheDocument();
  });

  it('closes the rail GM tab once the encounter completes, but keeps the rail lingering (#3551 important 2)', () => {
    // #3557/ADR-0272 moved the GM lifecycle levers off the rail column and into
    // CombatRail's own GM tab, so the invariant this test protects -- the levers
    // go away when the fight ends, while the rail lingers for the aftermath --
    // is now expressed as the tab being closed (viewerCanGm false on the rail).
    mockSceneData = {
      id: '1',
      name: 'Test Scene',
      is_active: true,
      description: '',
      viewer_can_gm: true,
    };
    mockUseEncounterForScene.mockReturnValue({
      data: { id: 7 },
      isLoading: false,
      isError: false,
    });

    const queryClient = new QueryClient();
    function wrap(ui: ReactNode) {
      return (
        <Provider store={store}>
          <QueryClientProvider client={queryClient}>
            <MemoryRouter initialEntries={['/scenes/1']}>{ui}</MemoryRouter>
          </QueryClientProvider>
        </Provider>
      );
    }
    // A fresh <Routes>/<Route> element each call (not one `page` const reused
    // for both render calls): react-router's useRoutes memoizes its rendered
    // match on `children` identity, so reusing the same element reference
    // across a rerender would silently skip SceneDetailPage's re-render
    // entirely, so the mocked hook update below would never be observed.
    function makePage() {
      return (
        <Routes>
          <Route path="/scenes/:id" element={<SceneDetailPage />} />
        </Routes>
      );
    }

    const { getByTestId, rerender } = render(wrap(makePage()));

    const railBefore = getByTestId('scene-detail-combat-rail');
    expect(within(railBefore).getByTestId('combat-rail-stub')).toHaveAttribute(
      'data-viewer-can-gm',
      'true'
    );
    expect(getByTestId('combat-rail-stub')).toHaveAttribute('data-encounter-id', '7');

    // The list poll drops the completed encounter (the rail lingers, previous
    // test) but the GM lifecycle levers (add-opponent/settings) must not, since
    // the backend has no COMPLETED guard on those actions -- and the header's
    // own "Start Encounter" GMEncounterControls is back by then, so leaving the
    // tab open would give those levers two homes (ADR-0272).
    mockUseEncounterForScene.mockReturnValue({
      data: null,
      isLoading: false,
      isError: false,
    });
    rerender(wrap(makePage()));

    const railAfter = getByTestId('scene-detail-combat-rail');
    expect(within(railAfter).getByTestId('combat-rail-stub')).toHaveAttribute(
      'data-viewer-can-gm',
      'false'
    );
    expect(getByTestId('combat-rail-stub')).toHaveAttribute('data-encounter-id', '7');
  });

  it('resets the lingering rail when the scene id changes (#3551 important 1)', () => {
    mockUseEncounterForScene.mockReturnValue({
      data: { id: 7 },
      isLoading: false,
      isError: false,
    });

    function NavigateToScene2() {
      const navigate = useNavigate();
      return (
        <button type="button" data-testid="nav-to-scene-2" onClick={() => navigate('/scenes/2')}>
          Go to scene 2
        </button>
      );
    }

    const { getByTestId, queryByTestId } = render(
      <Provider store={store}>
        <QueryClientProvider client={new QueryClient()}>
          <MemoryRouter initialEntries={['/scenes/1']}>
            <NavigateToScene2 />
            <Routes>
              <Route path="/scenes/:id" element={<SceneDetailPage />} />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>
      </Provider>
    );

    expect(getByTestId('combat-rail-stub')).toHaveAttribute('data-encounter-id', '7');

    // Scene 1's fight completed and the poll already dropped it before the
    // player navigates away, so scene 1's rail is lingering at click time.
    mockUseEncounterForScene.mockReturnValue({ data: null, isLoading: false, isError: false });

    fireEvent.click(getByTestId('nav-to-scene-2'));

    // /scenes/:id matches the same Route element on both scenes, so React
    // reuses the SceneDetailPage instance instead of remounting it (#3551), so
    // scene 1's lingering rail must not survive onto scene 2.
    expect(queryByTestId('combat-rail-stub')).not.toBeInTheDocument();
  });

  // -------------------------------------------------------------------------
  // #3412 S4 — speakingAs threading. SceneDetailPage IS the combat composer
  // now (#2197 folded the standalone CombatScenePage in here, encounter rail
  // included) — this covers the "CombatScenePage passes speakingAs" item for
  // that reason. Shallow: asserts the prop shape CommandInput receives,
  // mirroring GamePage's own construction (activeEntry ? {name,
  // thumbnailUrl} : undefined).
  // -------------------------------------------------------------------------

  it('threads speakingAs to CommandInput from the active roster entry (#3412 S4)', () => {
    mockUseMyRosterEntriesQuery.mockReturnValue({
      data: [
        {
          id: 1,
          name: 'Aria',
          character_id: 42,
          profile_picture_url: 'https://example.com/aria.png',
          primary_persona_id: 7,
          active_persona_id: 7,
          unread_narrative_count: 0,
          lifecycle_state: 'ALIVE',
        },
      ],
      isLoading: false,
      isError: false,
    });
    mockGameActive = 'Aria';

    renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(mockCommandInput).toHaveBeenCalledWith(
      expect.objectContaining({
        speakingAs: { name: 'Aria', thumbnailUrl: 'https://example.com/aria.png' },
      })
    );
  });

  it("shows the server's sentence when an attached action is refused (#5412)", async () => {
    // This suite stubs useMutation; this case needs the real one to run the page's onError.
    const stubbed = vi.mocked(useMutation).getMockImplementation();
    const actual =
      await vi.importActual<typeof import('@tanstack/react-query')>('@tanstack/react-query');
    vi.mocked(useMutation).mockImplementation(actual.useMutation as typeof useMutation);
    const errorSpy = vi.spyOn(toast, 'error').mockImplementation(() => 'toast-id');
    // The real error parser turns the 400 body into the thrown error, so this also proves the
    // sentence arrives bare, with no field name in front of it.
    vi.mocked(createActionRequest).mockImplementation(() =>
      throwApiError(
        new Response(JSON.stringify({ detail: ['Kess is not receptive.'] }), { status: 400 }),
        'Failed to perform action'
      )
    );
    mockUseMyRosterEntriesQuery.mockReturnValue({
      data: [
        {
          id: 1,
          name: 'Aria',
          character_id: 42,
          profile_picture_url: null,
          primary_persona_id: 7,
          active_persona_id: 7,
          unread_narrative_count: 0,
          lifecycle_state: 'ALIVE',
        },
      ],
      isLoading: false,
      isError: false,
    });
    mockGameActive = 'Aria';
    try {
      renderWithProviders(
        <Routes>
          <Route path="/scenes/:id" element={<SceneDetailPage />} />
        </Routes>,
        { initialEntries: ['/scenes/1'] }
      );
      const props = mockCommandInput.mock.calls.at(-1)?.[0] as {
        onSubmitAction: (action: ActionAttachmentInfo, clientRequestId?: string) => void;
      };
      const action: ActionAttachmentInfo = {
        actionKey: 'intimidate',
        name: 'Intimidate',
        requiresTarget: true,
        targetPersonaId: 9,
      };
      act(() => props.onSubmitAction(action, 'attempt-1'));

      await waitFor(() => expect(errorSpy).toHaveBeenCalledWith('Kess is not receptive.'));
      // The retry guard was released: the same attempt can be sent again.
      act(() => props.onSubmitAction(action, 'attempt-1'));
      await waitFor(() => expect(createActionRequest).toHaveBeenCalledTimes(2));
    } finally {
      errorSpy.mockRestore();
      if (stubbed) vi.mocked(useMutation).mockImplementation(stubbed);
    }
  });

  // Regression for #5777.
  it("shows the change in an NPC's regard from an action sent with a pose", async () => {
    // This suite stubs useMutation; this case needs the real one to run the page's onSuccess.
    const stubbed = vi.mocked(useMutation).getMockImplementation();
    const actual =
      await vi.importActual<typeof import('@tanstack/react-query')>('@tanstack/react-query');
    vi.mocked(useMutation).mockImplementation(actual.useMutation as typeof useMutation);
    const successSpy = vi.spyOn(toast, 'success').mockImplementation(() => 'toast-id');
    vi.mocked(createActionRequest).mockResolvedValue({
      status: 'resolved',
      result: { disposition_message: "Orrin's regard for you warms slightly." },
    } as never);
    mockUseMyRosterEntriesQuery.mockReturnValue({
      data: [{ id: 1, name: 'Aria', character_id: 42, primary_persona_id: 7 }],
      isLoading: false,
      isError: false,
    });
    mockGameActive = 'Aria';
    try {
      renderWithProviders(
        <Routes>
          <Route path="/scenes/:id" element={<SceneDetailPage />} />
        </Routes>,
        { initialEntries: ['/scenes/1'] }
      );
      const props = mockCommandInput.mock.calls.at(-1)?.[0] as {
        onSubmitAction: (action: ActionAttachmentInfo, clientRequestId?: string) => void;
      };
      act(() =>
        props.onSubmitAction(
          { actionKey: 'flirt', name: 'Flirt', requiresTarget: true, targetPersonaId: 9 },
          'attempt-1'
        )
      );

      await waitFor(() =>
        expect(successSpy).toHaveBeenCalledWith("Orrin's regard for you warms slightly.")
      );
    } finally {
      successSpy.mockRestore();
      vi.mocked(createActionRequest).mockReset();
      if (stubbed) vi.mocked(useMutation).mockImplementation(stubbed);
    }
  });

  it('sends an attached action with the face it is done as (#5759)', async () => {
    // Regression for #5759. The server refuses a request with no initiator persona, so the
    // pose went out alone. This suite stubs useMutation; this case needs the real one.
    const stubbed = vi.mocked(useMutation).getMockImplementation();
    const actual =
      await vi.importActual<typeof import('@tanstack/react-query')>('@tanstack/react-query');
    vi.mocked(useMutation).mockImplementation(actual.useMutation as typeof useMutation);
    vi.mocked(createActionRequest).mockReset();
    vi.mocked(createActionRequest).mockResolvedValue({} as never);
    mockUseMyRosterEntriesQuery.mockReturnValue({
      data: [
        {
          id: 1,
          name: 'Aria',
          character_id: 42,
          profile_picture_url: null,
          primary_persona_id: 7,
          // She wears a mask: the action is the mask's, never the primary face's.
          active_persona_id: 70,
          unread_narrative_count: 0,
          lifecycle_state: 'ALIVE',
        },
      ],
      isLoading: false,
      isError: false,
    });
    mockGameActive = 'Aria';
    try {
      renderWithProviders(
        <Routes>
          <Route path="/scenes/:id" element={<SceneDetailPage />} />
        </Routes>,
        { initialEntries: ['/scenes/1'] }
      );
      const props = mockCommandInput.mock.calls.at(-1)?.[0] as {
        onSubmitAction: (
          action: ActionAttachmentInfo,
          clientRequestId?: string,
          context?: AttachedActionFields
        ) => void;
      };
      act(() =>
        props.onSubmitAction(
          {
            actionKey: 'intimidate',
            name: 'Intimidate',
            requiresTarget: true,
            targetPersonaId: 9,
            techniqueId: 5,
          },
          'attempt-1',
          { effort_level: 'high' }
        )
      );

      await waitFor(() => expect(createActionRequest).toHaveBeenCalledTimes(1));
      expect(createActionRequest).toHaveBeenCalledWith('1', {
        action_key: 'intimidate',
        target_persona_id: 9,
        technique_id: 5,
        initiator_persona: 70,
        effort_level: 'high',
        interaction_request_id: 'attempt-1',
      });
    } finally {
      vi.mocked(createActionRequest).mockReset();
      if (stubbed) vi.mocked(useMutation).mockImplementation(stubbed);
    }
  });

  it('omits speakingAs from CommandInput when there is no active roster entry (#3412 S4)', () => {
    mockGameActive = 'Aria';
    // Deliberately leave mockUseMyRosterEntriesQuery at its default empty
    // array — activeEntry resolves to null even though a session is active.

    renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(mockCommandInput).toHaveBeenCalledWith(
      expect.objectContaining({ speakingAs: undefined })
    );
  });

  // -------------------------------------------------------------------------
  // Final review Finding 1 (#3760) — a WS session only exists in
  // `state.game.sessions` once `connect()` has been called, and nothing on
  // `/scenes/:id` ever calls it (only GamePage/GameWindow/GameTopBar do,
  // mounted only inside `/game`). The composer's `ready` prop must not read
  // "no session exists yet" as "disconnected" — that permanently disables
  // Send on a fresh load of this page (bookmark, direct link, reload), since
  // nothing here ever flips a session into existence.
  // -------------------------------------------------------------------------

  it('passes ready=true to CommandInput when no WS session exists for the active character (Finding 1)', () => {
    mockGameActive = 'Aria';
    // mockGameSessions stays at its default `undefined` — no session at all.

    renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(mockCommandInput).toHaveBeenCalledWith(expect.objectContaining({ ready: true }));
  });

  it('passes ready=false when a session exists for the active character but is disconnected (Finding 1, preserves Task 12)', () => {
    mockGameActive = 'Aria';
    mockGameSessions = { Aria: { isConnected: false } };

    renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(mockCommandInput).toHaveBeenCalledWith(expect.objectContaining({ ready: false }));
  });

  it('passes ready=true when a session exists for the active character and is connected (Finding 1, preserves Task 12)', () => {
    mockGameActive = 'Aria';
    mockGameSessions = { Aria: { isConnected: true } };

    renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(mockCommandInput).toHaveBeenCalledWith(expect.objectContaining({ ready: true }));
  });

  // The list of places is empty in this suite, so only the room state can seat her.
  it.each([
    { when: 'she is seated in this room', room: 777, isConnected: true, seat: 4 },
    { when: 'she stands in another room', room: 778, isConnected: true, seat: null },
    { when: 'the connection is down', room: 777, isConnected: false, seat: null },
  ])('Regression for #5778: the seat in the live room state, when $when', (live) => {
    mockSceneData = { ...mockSceneData, location: { id: 777, name: 'The Hall' } };
    mockGameActive = 'Aria';
    mockGameSessions = {
      Aria: { isConnected: live.isConnected, room: { id: live.room, viewer_place_id: 4 } },
    };

    renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );

    expect(mockCommandInput).toHaveBeenLastCalledWith(
      expect.objectContaining({ isAtPlace: live.seat !== null, currentPlaceId: live.seat })
    );
  });

  // -------------------------------------------------------------------------
  // #3557 combat layout: one map, GM levers in the rail, idle panels folded.
  // -------------------------------------------------------------------------

  function renderCombat(sceneOverrides: Record<string, unknown> = {}) {
    mockSceneData = {
      id: '1',
      name: 'Test Scene',
      is_active: true,
      description: '',
      viewer_can_gm: true,
      ...sceneOverrides,
    };
    mockUseEncounterForScene.mockReturnValue({ data: { id: 7 }, isLoading: false, isError: false });
    return renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );
  }

  it('unmounts the header map while an encounter is active (#3557)', () => {
    const { queryByTestId } = renderCombat();
    expect(queryByTestId('scene-tactical-map-stub')).not.toBeInTheDocument();
  });

  it('keeps the header map when no encounter is active (#3557)', () => {
    const { getByTestId, queryByTestId } = renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );
    expect(getByTestId('scene-tactical-map-stub')).toBeInTheDocument();
    expect(queryByTestId('scene-tools-accordion')).not.toBeInTheDocument();
    expect(getByTestId('check-call-prompt-stub')).toBeInTheDocument();
  });

  it('folds the idle panels behind a closed Scene tools accordion during a fight (#3557)', async () => {
    const user = userEvent.setup();
    const { getByTestId, queryByTestId } = renderCombat();
    expect(getByTestId('scene-tools-accordion')).toBeInTheDocument();
    expect(queryByTestId('highlight-reel-stub')).not.toBeInTheDocument();
    expect(queryByTestId('gm-adjudication-panel-stub')).not.toBeInTheDocument();
    await user.click(getByTestId('scene-tools-trigger'));
    expect(getByTestId('highlight-reel-stub')).toBeInTheDocument();
    expect(getByTestId('gm-adjudication-panel-stub')).toHaveAttribute(
      'data-tabs',
      'check,callforcheck,award,situation,summon,grantitem,stage,runbeat'
    );
  });

  it('keeps prompts inline, outside the accordion, during a fight (#3557)', () => {
    const { getByTestId } = renderCombat();
    expect(getByTestId('consent-prompt-stub')).toBeInTheDocument();
    expect(getByTestId('check-call-prompt-stub')).toBeInTheDocument();
  });

  it('passes viewerCanGm to the rail and mounts no encounter controls of its own (#3557)', () => {
    const { getByTestId, queryByTestId } = renderCombat();
    expect(getByTestId('combat-rail-stub')).toHaveAttribute('data-viewer-can-gm', 'true');
    expect(queryByTestId('gm-encounter-controls-stub')).not.toBeInTheDocument();
  });

  it('gives the header panel every tab when no encounter is active (#3557)', () => {
    mockSceneData = {
      id: '1',
      name: 'Test Scene',
      is_active: true,
      description: '',
      viewer_can_gm: true,
    };
    const { getByTestId } = renderWithProviders(
      <Routes>
        <Route path="/scenes/:id" element={<SceneDetailPage />} />
      </Routes>,
      { initialEntries: ['/scenes/1'] }
    );
    expect(getByTestId('gm-adjudication-panel-stub')).toHaveAttribute(
      'data-tabs',
      'check,callforcheck,award,condition,situation,dramaticbeat,summon,grantitem,stage,traps,runbeat'
    );
  });
});
