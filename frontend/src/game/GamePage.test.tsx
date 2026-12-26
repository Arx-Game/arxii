import * as checksApi from '@/checks/api';
import { act, fireEvent, render, screen, within, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, vi, beforeEach, afterEach, expect } from 'vitest';
import type { ReactNode } from 'react';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { fetchInteractions } from '@/scenes/queries';
import { GamePage } from './GamePage';
import { saveConversationAnchor } from './playPreferences';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { stubResizeObserver, type ResizeObserverStub } from '@/test/utils/resizeObserver';
import { HOLD_MS } from './hooks/useLineGestures';
import { store } from '@/store/store';
import { setAccount } from '@/store/authSlice';
import { mockAccount } from '@/test/mocks/account';
import {
  startSession,
  dismissFeedItem,
  setActiveSession,
  setSessionConnectionStatus,
  setSessionRoom,
  setSessionScene,
  addSceneInteraction,
  addAmbientInteraction,
  addFeedNote,
  addSessionMessage,
  setSceneBaseline,
  clearSceneInteractions,
  resetGame,
  hydrateActiveCharacter,
} from '@/store/gameSlice';
import type { MyRosterEntry } from '@/roster/types';
import type { InteractionWsPayload } from '@/hooks/types';
import type { DreamState } from '@/dreams/types';
import { dreamKeys } from '@/dreams/queries';
import { emitActionResult } from '@/hooks/actionResultBus';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fetchPlayContext } from './playQueries';
import { wsPayloadToInteraction } from '@/scenes/hooks/useSceneInteractions';
import * as playQueries from './playQueries';
import type { EncounterDetail } from '@/combat/types';
import { toast } from 'sonner';
import { throwApiError } from '@/lib/errors';
import type { ActionAttachmentInfo } from '@/scenes/actionTypes';

const ACTIVE_NAME = 'Aria';

// Dispatch inside act(): the page is mounted for most of these, and a store
// update outside act() is a React warning that fails the test (#4677).
function dispatch(action: Parameters<typeof store.dispatch>[0]): void {
  act(() => {
    store.dispatch(action);
  });
}

// ---------------------------------------------------------------------------
// Mock the roster query — GamePage now derives `personaId` from it directly
// (lifted from GameWindow, #2156 review fold-in) and GameWindow/PoseUnit's
// sub-components (ReactionStrip, PersonaContextMenu, EndorsementControl) all
// call the same hook.
// ---------------------------------------------------------------------------

const rosterEntry: MyRosterEntry = {
  id: 1,
  name: ACTIVE_NAME,
  character_id: 42,
  profile_picture_url: null,
  loan: null,
  npc_notes: null,
  is_crowd_voice: false,
  is_story_npc: false,
  primary_persona_id: 7,
  active_persona_id: 7,
  unread_narrative_count: 0,
  unread_direct: 0,
  has_ambient_unread: false,
  attention_as_of_id: 0,
  lifecycle_state: 'ALIVE',
  roster_type: 'Active',
  character_type: 'PC',
  activity_state: 'ACTIVE',
  activity_requirement: 'NONE',
  creation_provenance: 'player',
  thaw_available_at: null,
  session_count: 0,
  room_name: null,
};

// A second puppet (#2156 review fix — multi-puppet threading/baseline tests
// below need a real second roster entry so `active` can validly switch to it).
const SECOND_NAME = 'Bianca';
const rosterEntry2: MyRosterEntry = {
  id: 2,
  name: SECOND_NAME,
  character_id: 43,
  profile_picture_url: null,
  loan: null,
  npc_notes: null,
  is_crowd_voice: false,
  is_story_npc: false,
  primary_persona_id: 8,
  active_persona_id: 8,
  unread_narrative_count: 0,
  unread_direct: 0,
  has_ambient_unread: false,
  attention_as_of_id: 0,
  lifecycle_state: 'ALIVE',
  roster_type: 'Active',
  character_type: 'PC',
  activity_state: 'ACTIVE',
  activity_requirement: 'NONE',
  creation_provenance: 'player',
  thaw_available_at: null,
  session_count: 0,
  room_name: null,
};

vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: vi.fn(() => ({
    data: [rosterEntry, rosterEntry2],
    isLoading: false,
    isError: false,
  })),
  // #4321: the world menu's Disconnect Character reads this; not exercised here.
  useDisconnectEverywhereMutation: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
  // The character-card drawer (#2156 Task 7) always mounts (persona is null
  // unless an avatar was clicked) and calls these — stub them out since this
  // test suite isn't exercising the drawer's own identity resolution.
  useRosterEntryByNameQuery: vi.fn(() => ({ data: undefined, isLoading: false })),
  useRosterEntryQuery: vi.fn(() => ({ data: undefined, isLoading: false })),
  // #3479 (ADR-0302, reconciled with ADR-0294): GameTopBar/GameWindow's
  // switch handlers call this only when the switch opens a socket, awaiting
  // `mutateAsync` before the connect. Both spellings are stubbed so a switch
  // exercised from this suite neither hits the network nor rejects inside an
  // async handler.
  useSelectCharacterMutation: vi.fn(() => ({
    mutate: vi.fn(),
    mutateAsync: vi.fn(async () => {}),
  })),
}));

const answerDispatch = vi.hoisted(() => vi.fn());
vi.mock('@/combat/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/combat/api')>()),
  postDispatchAction: (...args: unknown[]) => answerDispatch(...args),
}));

// #4418: the Guide's offers; empty unless a test sets one.
const npcOffers = vi.hoisted(() => ({ current: [] as unknown[] }));
vi.mock('@/gm/npcs/queries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/gm/npcs/queries')>()),
  useNpcOffersQuery: () => ({ data: npcOffers.current }),
}));

// #3412 — GamePage's mount-path auto-start effect calls `connect()`. Mocked
// (mirroring GameTopBar.selection.test.tsx's own rationale) so no test in
// this file opens a real WebSocket; the dedicated describe block below
// exercises the effect's own contract via `connectMock`.
const connectMock = vi.fn(() => Promise.resolve());
const sendMock = vi.fn();
const executeActionMock = vi.fn();
vi.mock('@/hooks/useGameSocket', () => ({
  useGameSocket: () => ({
    connect: connectMock,
    reconnect: vi.fn(() => Promise.resolve()),
    send: sendMock,
    sendConsole: vi.fn(),
    disconnect: vi.fn(),
    disconnectAll: vi.fn(),
    executeAction: executeActionMock,
    requestRoomState: vi.fn(),
  }),
}));

// ---------------------------------------------------------------------------
// Mock the REST interaction backfill (useSceneInteractions calls this) so the
// test doesn't hit the network — the WS-seeded interaction below is enough to
// exercise the merged feed.
// ---------------------------------------------------------------------------

vi.mock('@/scenes/queries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/scenes/queries')>();
  return {
    ...actual,
    fetchInteractions: vi.fn(() => Promise.resolve({ results: [], next: undefined })),
    postInteractionReaction: vi.fn().mockResolvedValue(null),
    fetchReactionEmojiCatalog: vi.fn().mockResolvedValue([]),
    fetchPendingUnlinkedActions: vi.fn(() => Promise.resolve([])),
    fetchScene: vi.fn(() => Promise.reject(new Error('fetchScene not mocked for this test'))),
  };
});

// ---------------------------------------------------------------------------
// Historical reference mode's own fetch (GamePage's `play-reference` query) —
// stubbed so reference-mode tests don't hit the network.
// ---------------------------------------------------------------------------

vi.mock('@/game/playQueries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/game/playQueries')>();
  return {
    ...actual,
    fetchPlayContext: vi.fn(() =>
      Promise.resolve({
        results: [],
        before: null,
        after: null,
        threadId: null,
      })
    ),
  };
});

// ---------------------------------------------------------------------------
// Scene toolset (#2156 Task 6): ConsentPrompt/ActionPanel/PendingActionAttachments
// are self-fetching components with heavy internal query machinery unrelated to
// this test's concern (toolset mounting + isAtPlace wiring), stubbed out as
// lightweight divs, mirroring SceneDetailPage.test.tsx's proven pattern. PlaceBar
// is stubbed too. As of #3810, `isAtPlace`/`currentPlaceId` are derived from
// Redux's `roomData.viewer_place_id`, not from this query. GamePage's OWN
// `['scene-places', ...]` query is kept only to resolve the current place's
// display NAME, so `fetchPlaces` is still mocked here to control that name
// lookup, but it no longer drives whether `isAtPlace` is true.
// ---------------------------------------------------------------------------

vi.mock('@/scenes/components/ConsentPrompt', () => ({
  ConsentPrompt: () => <div data-testid="consent-prompt">ConsentPrompt</div>,
}));

vi.mock('@/conditions/NudgeConsentPrompt', () => ({
  NudgeConsentPrompt: () => <div data-testid="nudge-consent-prompt">NudgeConsentPrompt</div>,
}));

vi.mock('@/scenes/components/PlaceBar', () => ({
  PlaceBar: () => <div data-testid="place-bar">PlaceBar</div>,
}));

// Tavern games (#3292): TavernGameWidget is another self-fetching Place-bar
// component (fetchTavernGames/fetchTavernGameSessions), same rationale as
// PlaceBar above - stub it rather than let it hit the real actionQueries
// functions the mock below leaves un-overridden.
vi.mock('@/scenes/components/TavernGameWidget', () => ({
  TavernGameWidget: () => <div data-testid="tavern-game-widget">TavernGameWidget</div>,
}));

vi.mock('@/scenes/components/SpeakerQueueBar', () => ({
  SpeakerQueueBar: () => <div data-testid="speaker-queue-bar">SpeakerQueueBar</div>,
}));

vi.mock('@/scenes/components/ActionPanel', () => ({
  ActionPanel: () => <div data-testid="action-panel">ActionPanel</div>,
}));

// Wraps the real composer and records the props GamePage hands it, so a test can call
// `onSubmitAction` the way the composer does after a pose is accepted (#5412).
const mockCommandInputProps = vi.fn();
vi.mock('@/game/components/CommandInput', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/game/components/CommandInput')>();
  return {
    ...actual,
    CommandInput: (props: React.ComponentProps<typeof actual.CommandInput>) => {
      mockCommandInputProps(props);
      return <actual.CommandInput {...props} />;
    },
  };
});

vi.mock('@/scenes/components/PendingActionAttachments', () => ({
  PendingActionAttachments: () => (
    <div data-testid="pending-action-attachments">PendingActionAttachments</div>
  ),
}));

const mockFetchPlaces = vi.fn((_sceneId: string) =>
  Promise.resolve({
    results: [] as Array<{
      id: number;
      name: string;
      description: string;
      viewer_is_present: boolean;
    }>,
  })
);

const mockCreateActionRequest = vi.fn();
vi.mock('@/scenes/actionQueries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/scenes/actionQueries')>();
  return {
    ...actual,
    createActionRequest: (...args: unknown[]) => mockCreateActionRequest(...args),
    fetchPlaces: (...args: Parameters<typeof actual.fetchPlaces>) => mockFetchPlaces(...args),
  };
});

// PoseUnit → PersonaContextMenu pulls in combat/queries for the duel-challenge
// affordance; mirrors PoseUnit.test.tsx's mock to keep it from firing real fetches.
// Separate, module-level mock (mirrors `mockUseDreamState` below) so
// individual tests can flip its return value mid-test — used by the
// encounter/aftermath boundary regression guard (#3760 Task 13) to prove
// `hasActiveEncounter` flipping doesn't unmount the composer/draft tree.
const mockUseEncounterForScene = vi.fn().mockReturnValue({
  data: null,
  isLoading: false,
  isError: false,
});
vi.mock('@/combat/queries', () => ({
  useOutcomeDetails: vi.fn().mockReturnValue({ data: [], isLoading: false }),
  useDispatchPlayerAction: vi.fn().mockReturnValue({ mutateAsync: vi.fn(), isPending: false }),
  useEncounterForScene: (...args: [number]) => mockUseEncounterForScene(...args),
  useCombatEncounter: vi
    .fn()
    .mockReturnValue({ data: undefined, isLoading: false, isError: false }),
  useAvailableActions: vi.fn().mockReturnValue({ data: [], isLoading: false, isError: false }),
  useConsequenceOutcomes: vi
    .fn()
    .mockReturnValue({ data: undefined, isLoading: false, isError: false }),
  useJoinMutation: vi.fn().mockReturnValue({ mutateAsync: vi.fn(), isPending: false }),
  useLeaveMutation: vi.fn().mockReturnValue({ mutateAsync: vi.fn(), isPending: false }),
  combatKeys: {
    duelChallengesAll: () => ['combat', 'duel-challenges'],
    encountersForScene: (id: number) => ['combat', 'encounters-for-scene', id],
  },
}));

vi.mock('@/magic/components/KindledResonancesPanel', () => ({
  KindledResonancesPanel: ({ characterSheetId }: { characterSheetId: number }) => (
    <div data-testid="kindled-resonances-panel" data-sheet-id={characterSheetId} />
  ),
}));

vi.mock('@/conditions/components/OwnConditionsPanel', () => ({
  OwnConditionsPanel: () => <div data-testid="own-conditions-panel" />,
}));

vi.mock('@/combat/components/CombatTacticalMap', () => ({
  CombatTacticalMap: ({ encounterId, sceneId }: { encounterId: number; sceneId: number }) => (
    <div
      data-testid="combat-tactical-map"
      data-encounter-id={encounterId}
      data-scene-id={sceneId}
    />
  ),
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
  useBattleForSceneQuery: vi.fn().mockReturnValue({ data: null, isLoading: false, isError: false }),
}));

// Dreamspace takeover (#3003): defaults to "not dreaming" (data: undefined) so every
// pre-existing test in this file keeps exercising FocusPanel/RoomPanel unchanged; the
// dedicated describe block below overrides this per-test to exercise the swap.
const mockUseDreamState = vi.fn(
  (_characterId: number): { data: DreamState | undefined; isLoading: boolean } => ({
    data: undefined,
    isLoading: false,
  })
);
// Keeps `dreamKeys` real (imported from the actual module) while overriding
// only `useDreamState` — GamePage also imports `dreamKeys` directly (#3003
// review finding 2's action-result-driven invalidation), and a factory that
// omits it left `dreamKeys` `undefined` in GamePage's scope: harmless until
// the next test exercises an action-result callback against it (finding 4).
vi.mock('@/dreams/queries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/dreams/queries')>();
  return {
    ...actual,
    useDreamState: (characterId: number) => mockUseDreamState(characterId),
  };
});

// EndorsementControl mounts its own hook machinery per-pose (#1138); stubbed
// here since this test is about feed/threading composition, not endorsements.
vi.mock('@/scenes/components/EndorsementControl', () => ({
  EndorsementControl: () => null,
}));

function seedActiveSceneWithPose() {
  dispatch(startSession(ACTIVE_NAME));
  dispatch(
    setSessionScene({
      character: ACTIVE_NAME,
      scene: {
        id: 100,
        name: 'The Grand Ballroom',
        description: '',
        has_unseen_observer: false,
      },
    })
  );
  const interaction: InteractionWsPayload = {
    id: 1,
    persona: { id: 7, name: ACTIVE_NAME, thumbnail_url: '' },
    content: 'stretches languidly.',
    mode: 'pose',
    timestamp: '2026-01-01T00:00:00Z',
    scene_id: 100,
    place_id: null,
    place_name: null,
    receiver_persona_ids: [],
    target_persona_ids: [],
  };
  dispatch(addSceneInteraction({ character: ACTIVE_NAME, interaction }));
}

// Seeds a second, distinct thread (a whisper to persona 9) alongside the room
// pose from seedActiveSceneWithPose, so a test can click a thread and assert
// the feed actually narrows to it (#2156 review fix).
function seedWhisperThread() {
  const interaction: InteractionWsPayload = {
    id: 2,
    persona: { id: 7, name: ACTIVE_NAME, thumbnail_url: '' },
    content: 'meet me by the fountain at midnight.',
    mode: 'whisper',
    timestamp: '2026-01-01T00:01:00Z',
    scene_id: 100,
    place_id: null,
    place_name: null,
    receiver_persona_ids: [9],
    target_persona_ids: [],
  };
  dispatch(addSceneInteraction({ character: ACTIVE_NAME, interaction }));
}

// Seeds both room AND scene (#2156 Task 6) — real ROOM_STATE broadcasts always
// carry both together (see handleRoomStatePayload.ts), and GamePage derives the
// Place-bar/isAtPlace room id from `session.room.id`, so the toolset needs a
// seeded room to mount PlaceBar and derive `isAtPlace` at all.
function seedActiveSceneWithRoom(viewerPlaceId: number | null = null) {
  dispatch(startSession(ACTIVE_NAME));
  dispatch(
    setSessionRoom({
      character: ACTIVE_NAME,
      room: {
        id: 55,
        name: 'The Grand Ballroom',
        description: '',
        thumbnail_url: null,
        characters: [],
        objects: [],
        exits: [],
        is_owner: false,
        is_public: true,
        hub: null,
        viewer_place_id: viewerPlaceId,
      },
    })
  );
  dispatch(
    setSessionScene({
      character: ACTIVE_NAME,
      scene: {
        id: 100,
        name: 'The Grand Ballroom',
        description: '',
        has_unseen_observer: false,
      },
    })
  );
}

/** The sorting gestures (#4128): a quick right-click on a block folds it. */
function foldBlock(block: HTMLElement): void {
  fireEvent.pointerDown(block, { button: 2, clientX: 20, clientY: 10 });
  fireEvent.pointerUp(block, { button: 2 });
}

/** A held right-click opens the block's sorting menu; Hide takes it out of this view. */
async function hideBlock(block: HTMLElement): Promise<void> {
  fireEvent.pointerDown(block, { button: 2, clientX: 20, clientY: 10 });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, HOLD_MS + 20));
  });
  fireEvent.pointerUp(block, { button: 2 });
  const menu = await screen.findByRole('menu');
  fireEvent.click(within(menu).getByRole('menuitem', { name: 'Hide' }));
}

function blockOf(element: HTMLElement): HTMLElement {
  return element.closest('[data-feed-block]') as HTMLElement;
}

describe('GamePage', () => {
  beforeEach(() => {
    dispatch(setAccount(null));
    // #2165: the save effect now writes real localStorage during render, so
    // clear between tests to keep them isolated from each other.
    localStorage.clear();
    // useDraftStore (#3760) persists to sessionStorage; clear between tests
    // for the same reason.
    sessionStorage.clear();
    mockUseDreamState.mockReturnValue({ data: undefined, isLoading: false });
    mockUseEncounterForScene.mockReturnValue({ data: null, isLoading: false, isError: false });
    connectMock.mockClear();
    executeActionMock.mockClear();
    sendMock.mockClear();
  });

  afterEach(() => {
    dispatch(resetGame());
  });

  it('prompts to log in when not authenticated', () => {
    renderWithProviders(<GamePage />);
    expect(screen.getByText(/you must be logged in/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /log in/i })).toHaveAttribute(
      'href',
      '/login?next=%2Fgame'
    );
    expect(screen.getByRole('link', { name: /register/i })).toHaveAttribute('href', '/register');
  });

  it('a fresh connection poses what is typed instead of sending it verbatim (#3857)', async () => {
    dispatch(setAccount(mockAccount));
    dispatch(startSession(ACTIVE_NAME));
    dispatch(
      setSessionRoom({
        character: ACTIVE_NAME,
        room: {
          id: 2,
          name: 'Quiet courtyard',
          description: '',
          thumbnail_url: null,
          characters: [],
          objects: [],
          exits: [],
          is_owner: false,
          is_public: true,
          hub: null,
          viewer_place_id: null,
        },
      })
    );
    dispatch(setSessionConnectionStatus({ character: ACTIVE_NAME, status: true }));

    renderWithProviders(<GamePage />);

    expect(screen.getByRole('button', { name: /pose/i })).toBeInTheDocument();
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'hello everyone' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });
    // A pose goes as the pose action with a request id, so the text stays until the server
    // answers (#5482).
    expect(executeActionMock).toHaveBeenCalledWith(ACTIVE_NAME, 'pose', {
      text: 'hello everyone',
      client_request_id: expect.any(String),
    });
    expect(sendMock).not.toHaveBeenCalled();
  });

  it('shows game interface when authenticated', () => {
    dispatch(setAccount(mockAccount));
    renderWithProviders(<GamePage />);
    expect(screen.queryByText(/you must be logged in/i)).not.toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // Structured chat-bubble scene feed + threading sidebar (#2156)
  // ---------------------------------------------------------------------------

  describe('structured scene feed + conversation rail', () => {
    it('renders a pose-unit bubble and the conversation rail when a scene is active', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();

      renderWithProviders(<GamePage />);

      expect(await screen.findByTestId('pose-unit')).toBeInTheDocument();
      expect(screen.getByLabelText('Conversations')).toBeInTheDocument();
    });

    it('picking a row in the rail narrows the center feed to that conversation (#4129)', async () => {
      // The rail's selection drives `tabInteractions`: a row shows its
      // conversation alone, the room row the room's own lines, and All the
      // whole feed. See the "conversation rail (#4129)" block below for the
      // composer side of that contract.
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedWhisperThread();

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);

      // #3759 Wave 9 fix-round-1 re-review: this fixture's poses carry no
      // `thread_id`, so they all render as un-replied "legacy" poses (I-5) --
      // plain, always-visible, no per-thread collapse state to fight. The
      // "Expand loaded threads" setup step this test used to need (when
      // Task 8's default-collapse started the room thread collapsed) is now
      // a no-op with nothing to click, so it's been removed.

      // Both interactions show before any thread is selected.
      expect(screen.getByText('stretches languidly.')).toBeInTheDocument();
      expect(screen.getByText('meet me by the fountain at midnight.')).toBeInTheDocument();

      const sidebar = screen.getByLabelText('Conversations');
      const whisperButton = within(sidebar)
        .getByText(/whisper/i)
        .closest('button');
      expect(whisperButton).not.toBeNull();
      await user.click(whisperButton as HTMLElement);

      // Picking the whisper row narrows the feed to just that conversation —
      // the room pose disappears and the whisper stays.
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      expect(screen.getByText('meet me by the fountain at midnight.')).toBeInTheDocument();

      // The room row is the room's own conversation, without the whisper.
      const roomButton = within(sidebar).getByText('The Grand Ballroom').closest('button');
      await user.click(roomButton as HTMLElement);
      expect(screen.getByText('stretches languidly.')).toBeInTheDocument();
      expect(screen.queryByText('meet me by the fountain at midnight.')).not.toBeInTheDocument();

      // All is the whole feed.
      await user.click(within(sidebar).getByRole('button', { name: 'All' }));
      expect(screen.getByText('stretches languidly.')).toBeInTheDocument();
      expect(screen.getByText('meet me by the fountain at midnight.')).toBeInTheDocument();
    });

    it('keeps an older whisper unread after only the newer pose was seen and the reader reloads (#5494)', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();
      const whisper = (id: number): InteractionWsPayload => ({
        id,
        persona: { id: 99, name: 'Bystander', thumbnail_url: '' },
        content: 'whisper ' + id,
        mode: 'whisper',
        timestamp: '2026-01-01T00:0' + id + ':00Z',
        scene_id: 100,
        place_id: null,
        place_name: null,
        receiver_persona_ids: [7],
        target_persona_ids: [],
      });
      const incoming = [whisper(1), whisper(2)];
      const first = renderWithProviders(<GamePage />);
      for (const interaction of incoming) {
        dispatch(addSceneInteraction({ character: ACTIVE_NAME, interaction }));
      }
      const row = () =>
        within(screen.getByLabelText('Conversations'))
          .getByText(/whisper/i)
          .closest('button') as HTMLElement;
      expect(within(row()).getByText('2')).toBeInTheDocument();
      fireEvent.click(row());
      first.unmount();

      // Recreate the session and query cache. The server saw only the
      // newer pose on screen, so its receipt must not clear the older one.
      dispatch(resetGame());
      seedActiveSceneWithRoom();
      dispatch(setSceneBaseline({ character: ACTIVE_NAME, baselineId: 2 }));
      vi.mocked(fetchInteractions).mockResolvedValueOnce({
        results: incoming.map((pose) => ({
          ...wsPayloadToInteraction(pose),
          is_unread: pose.id === 1,
        })),
      });
      renderWithProviders(<GamePage />);
      await screen.findByText('whisper 2');
      expect(Number(within(row()).queryByText(/^\d+$/)?.textContent ?? 0)).toBe(1);
    });

    it('marks the selected thread seen as it grows, while other threads accumulate unread badges (#2156)', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedWhisperThread();

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);

      // Task 8's default-collapse can hide the room pose text inside a
      // collapsed thread; wait on the sidebar itself (always rendered
      // regardless of collapse state) rather than the pose content — this
      // test's real assertions are the sidebar unread badges below, not
      // center-feed content.
      const sidebar = await screen.findByLabelText('Conversations');

      // Baseline: both threads existed at scene load, so neither shows unread yet.
      const roomButton = () =>
        within(sidebar).getByText('The Grand Ballroom').closest('button') as HTMLElement;
      const whisperButton = () =>
        within(sidebar)
          .getByText(/whisper/i)
          .closest('button') as HTMLElement;

      await waitFor(() => {
        expect(within(roomButton()).queryByText(/^[1-9]/)).not.toBeInTheDocument();
        expect(within(whisperButton()).queryByText(/^[1-9]/)).not.toBeInTheDocument();
      });

      // Select the whisper thread — it's now the actively-viewed thread.
      await user.click(whisperButton());

      // A new pose arrives in the (unselected) room thread from someone else.
      dispatch(
        addSceneInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id: 3,
            persona: { id: 99, name: 'Bystander', thumbnail_url: '' },
            content: 'glances over curiously.',
            mode: 'pose',
            timestamp: '2026-01-01T00:02:00Z',
            scene_id: 100,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [],
            target_persona_ids: [],
          },
        })
      );

      // The room thread's badge increments; the selected whisper thread stays at 0.
      await waitFor(() => {
        expect(within(roomButton()).getByText('1')).toBeInTheDocument();
      });
      expect(within(whisperButton()).queryByText(/^[1-9]/)).not.toBeInTheDocument();
    });

    it('badges a brand-new thread that appears mid-session from its very first message (#2156 review fix)', async () => {
      // Regression for a reviewer-caught defect: the old per-thread-KEY
      // baseline zeroed out a brand-new thread's unread count the instant it
      // was first observed (it baselined to the thread's own first message
      // id), so a first-ever whisper never showed a badge. The fix baselines
      // the SCENE once at load instead, so a thread with no prior
      // `threadLastSeen` entry falls back to that scene baseline and counts
      // unread from message one.
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);

      await screen.findByText('stretches languidly.');

      const sidebar = screen.getByLabelText('Conversations');
      const roomButton = () =>
        within(sidebar).getByText('The Grand Ballroom').closest('button') as HTMLElement;

      // The pre-existing room pose is our own, so it contributes no unread.
      await waitFor(() => {
        expect(within(roomButton()).queryByText(/^[1-9]/)).not.toBeInTheDocument();
      });

      // A brand-new whisper thread arrives mid-session — the very first
      // message anyone has ever sent in it, from someone other than the
      // viewer, while it's unselected.
      dispatch(
        addSceneInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id: 5,
            persona: { id: 42, name: 'Mysterious Stranger', thumbnail_url: '' },
            content: 'psst -- a word, in private.',
            mode: 'whisper',
            timestamp: '2026-01-01T00:05:00Z',
            scene_id: 100,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [7],
            target_persona_ids: [],
          },
        })
      );

      const whisperButton = () =>
        within(sidebar)
          .getByText(/whisper/i)
          .closest('button') as HTMLElement;

      // The new thread badges unread from its first message, not 0.
      await waitFor(() => {
        expect(within(whisperButton()).getByText('1')).toBeInTheDocument();
      });

      // No intersection was reported. Even after the old selection timer
      // would have fired, the live whisper still awaits a receipt.
      await user.click(whisperButton());
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 1100));
      });
      expect(within(whisperButton()).queryByText('1')).toBeInTheDocument();
    });

    it('keeps the scene baseline across ordinary ROOM_STATE churn, so a first-ever whisper still badges (#2156 review fix 2)', async () => {
      // Regression for a reviewer-caught defect: `clearSceneInteractions` used
      // to null `sceneBaselineId` unconditionally, and
      // `handleRoomStatePayload` dispatches it on EVERY ROOM_STATE broadcast —
      // which the backend sends on ordinary room movement (anyone
      // entering/leaving), not just scene changes. GamePage's one-shot
      // baseline ref never re-fires for the same scene id, so the baseline
      // stayed null for the rest of the scene and new-thread badging died.
      // Fix: `clearSceneInteractions` no longer touches `sceneBaselineId` —
      // only an actual scene-id change (via `setSessionScene`) resets it.
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();

      renderWithProviders(<GamePage />);

      await screen.findByText('stretches languidly.');

      // Simulate room churn: someone enters/leaves, the backend broadcasts
      // ROOM_STATE for the SAME scene, and handleRoomStatePayload dispatches
      // clearSceneInteractions.
      dispatch(clearSceneInteractions(ACTIVE_NAME));

      const sidebar = screen.getByLabelText('Conversations');

      // A first-ever whisper arrives after the churn, from someone other than
      // the viewer, while it's unselected.
      dispatch(
        addSceneInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id: 5,
            persona: { id: 42, name: 'Mysterious Stranger', thumbnail_url: '' },
            content: 'psst -- a word, in private.',
            mode: 'whisper',
            timestamp: '2026-01-01T00:05:00Z',
            scene_id: 100,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [7],
            target_persona_ids: [],
          },
        })
      );

      const whisperButton = () =>
        within(sidebar)
          .getByText(/whisper/i)
          .closest('button') as HTMLElement;

      // The new thread still badges unread from its first message — the
      // scene baseline survived the churn.
      await waitFor(() => {
        expect(within(whisperButton()).getByText('1')).toBeInTheDocument();
      });
    });

    it('resets the thread filter when the active puppet moves into a new scene (#2156 review fix 4)', async () => {
      // Regression: useThreading's selectedThreadKey/enabledThreadKeys are
      // local component state that never reset on their own — GamePage is a
      // single long-lived composition root (unlike SceneDetailPage, which
      // remounts on route change). A thread filter picked in the OLD scene
      // must not silently keep hiding interactions once the puppet moves
      // into a brand-new scene.
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedWhisperThread();

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);
      // Task 8's default-collapse can hide the room pose text; wait on the
      // sidebar itself instead — this test's assertions are about the tab
      // filter resetting, not center-feed collapse state.
      await screen.findByLabelText('Conversations');

      const sidebar = () => screen.getByLabelText('Conversations');
      const whisperButton = () =>
        within(sidebar())
          .getByText(/whisper/i)
          .closest('button') as HTMLElement;

      // Filter down to just the whisper thread — the room pose is hidden.
      await user.click(whisperButton());
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();

      // The puppet moves into an entirely new scene.
      dispatch(
        setSessionScene({
          character: ACTIVE_NAME,
          scene: {
            id: 300,
            name: 'The Garden',
            description: '',
            has_unseen_observer: false,
          },
        })
      );
      dispatch(
        addSceneInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id: 10,
            persona: { id: 7, name: ACTIVE_NAME, thumbnail_url: '' },
            content: 'strolls among the roses.',
            mode: 'pose',
            timestamp: '2026-01-01T00:10:00Z',
            scene_id: 300,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [],
            target_persona_ids: [],
          },
        })
      );

      // The stale whisper-only filter from the OLD scene must not hide the
      // new scene's room pose.
      await waitFor(() => {
        expect(screen.getByText('strolls among the roses.')).toBeInTheDocument();
      });
    });

    it("preserves puppet A's accumulated unread badge across a round trip through puppet B's different scene (#2156 review fix 3)", async () => {
      // Regression: the old baseline gate was a single ref keyed only on
      // sceneId. Puppet A (scene 100, badge already accumulated) -> puppet B
      // (scene 200) -> back to puppet A re-triggered the baseline effect
      // (the ref now held "200") and wiped A's badge back to 0. Gating on the
      // per-puppet Redux `sceneBaselineId == null` instead means A's own
      // baseline, once set, survives any number of puppet round trips.
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedWhisperThread();
      dispatch(startSession(SECOND_NAME));
      dispatch(
        setSessionScene({
          character: SECOND_NAME,
          scene: {
            id: 200,
            name: 'The Kitchen',
            description: '',
            has_unseen_observer: false,
          },
        })
      );
      // startSession(SECOND_NAME) above made Bianca active — switch back to
      // Aria before rendering (this test starts with Aria in view).
      dispatch(setActiveSession(ACTIVE_NAME));

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);
      // Task 8's default-collapse can hide the room pose text; wait on the
      // sidebar itself instead — this test's assertions are the sidebar's
      // own unread badges, not center-feed collapse state.
      await screen.findByLabelText('Conversations');

      const sidebar = () => screen.getByLabelText('Conversations');
      const roomButton = () =>
        within(sidebar()).getByText('The Grand Ballroom').closest('button') as HTMLElement;
      const whisperButton = () =>
        within(sidebar())
          .getByText(/whisper/i)
          .closest('button') as HTMLElement;

      await waitFor(() => {
        expect(within(roomButton()).queryByText(/^[1-9]/)).not.toBeInTheDocument();
      });

      // Select the whisper thread so the (now unselected) room thread
      // accumulates unread from a new arrival.
      await user.click(whisperButton());
      dispatch(
        addSceneInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id: 3,
            persona: { id: 99, name: 'Bystander', thumbnail_url: '' },
            content: 'glances over curiously.',
            mode: 'pose',
            timestamp: '2026-01-01T00:02:00Z',
            scene_id: 100,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [],
            target_persona_ids: [],
          },
        })
      );
      await waitFor(() => {
        expect(within(roomButton()).getByText('1')).toBeInTheDocument();
      });

      // Round-trip through puppet B, who is in a completely different scene.
      dispatch(setActiveSession(SECOND_NAME));
      dispatch(setActiveSession(ACTIVE_NAME));

      // Puppet A's room-thread badge must still read 1 — not wiped by the
      // round trip.
      await waitFor(() => {
        expect(within(roomButton()).getByText('1')).toBeInTheDocument();
      });
    });

    it('badges the first message of a scene that had zero interactions at load (#2156 review fix 2)', async () => {
      // Regression for a reviewer-caught defect: GamePage stored `null` as the
      // baseline for a scene with zero interactions at load — indistinguishable
      // from "the baseline effect hasn't run yet" — so `countUnread` fell
      // through to its no-baseline branch (0 unread) and the scene's first
      // message never badged. Fix: store `0` as the "baselined empty" sentinel
      // (interaction ids are DB pks and never 0), and `countUnread` treats any
      // number, including 0, as a live threshold.
      dispatch(setAccount(mockAccount));
      dispatch(startSession(ACTIVE_NAME));
      dispatch(
        setSessionScene({
          character: ACTIVE_NAME,
          scene: {
            id: 200,
            name: 'An Empty Hall',
            description: '',
            has_unseen_observer: false,
          },
        })
      );
      // No interactions seeded — the scene is empty at load.

      renderWithProviders(<GamePage />);

      await screen.findByLabelText('Conversations');

      dispatch(
        addSceneInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id: 1,
            persona: { id: 42, name: 'Mysterious Stranger', thumbnail_url: '' },
            content: 'psst -- a word, in private.',
            mode: 'whisper',
            timestamp: '2026-01-01T00:00:01Z',
            scene_id: 200,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [7],
            target_persona_ids: [],
          },
        })
      );

      const sidebar = screen.getByLabelText('Conversations');
      const whisperButton = () =>
        within(sidebar)
          .getByText(/whisper/i)
          .closest('button') as HTMLElement;

      await waitFor(() => {
        expect(within(whisperButton()).getByText('1')).toBeInTheDocument();
      });
    });

    it('falls back to the quiet-room reader with no active scene; the rail stays, with the room row alone', () => {
      dispatch(setAccount(mockAccount));
      dispatch(startSession(ACTIVE_NAME));

      renderWithProviders(<GamePage />);

      expect(screen.getByText('Entering the world')).toBeInTheDocument();
      const rail = screen.getByLabelText('Conversations');
      expect(within(rail).getAllByTestId('rail-row')).toHaveLength(2);
      expect(screen.queryByTestId('pose-unit')).not.toBeInTheDocument();
    });
  });

  // ---------------------------------------------------------------------------
  // Speaking-as identity chip (#2166) — the composer always shows the active
  // character's identity, so a pose can never be mis-attributed.
  // ---------------------------------------------------------------------------

  it('shows the active character on the speaking-as composer chip', async () => {
    dispatch(setAccount(mockAccount));
    seedActiveSceneWithPose();

    renderWithProviders(<GamePage />);

    await screen.findByText('stretches languidly.');
    expect(screen.getByTestId('speaking-as-chip')).toHaveTextContent(ACTIVE_NAME);
  });

  // ---------------------------------------------------------------------------
  // Puppet session tab bar attention badge (#2166) — GameWindow's multi-puppet
  // tab strip (rendered when 2+ sessions are open) badges the SAME two-tier
  // `sessionAttention` result as GameTopBar's alt-character avatars.
  // ---------------------------------------------------------------------------

  describe('feed filter chips (#3856)', () => {
    it('shows the strip above the scene feed; All switches the column off, a chip brings one kind back', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();

      renderWithProviders(<GamePage />);

      expect(await screen.findByTestId('pose-unit')).toBeInTheDocument();
      const strip = screen.getByRole('toolbar', { name: 'Feed filters' });
      expect(within(strip).getByRole('button', { name: 'Roleplay' })).toHaveAttribute(
        'aria-pressed',
        'true'
      );
      fireEvent.click(within(strip).getByRole('button', { name: 'All' }));
      expect(screen.getByTestId('feed-all-off')).toHaveTextContent('All filters are off.');
      expect(screen.queryByTestId('pose-unit')).not.toBeInTheDocument();

      fireEvent.click(within(strip).getByRole('button', { name: 'Roleplay' }));
      expect(await screen.findByTestId('pose-unit')).toBeInTheDocument();
      expect(within(strip).getByRole('button', { name: 'Whispers' })).toHaveAttribute(
        'aria-pressed',
        'false'
      );
    });

    it('pressing Roleplay hides the poses while a note keeps showing, and the layout persists per account', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      dispatch(
        addFeedNote({
          character: ACTIVE_NAME,
          note: {
            kind: 'look',
            content: 'Rain rests on the stones.',
            timestamp: '2026-01-01T00:00:30.000Z',
          },
        })
      );

      renderWithProviders(<GamePage />);

      expect(await screen.findByTestId('pose-unit')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Roleplay' }));
      expect(screen.queryByTestId('pose-unit')).not.toBeInTheDocument();
      expect(screen.getByText('Rain rests on the stones.')).toBeInTheDocument();
      const stored = JSON.parse(
        localStorage.getItem(`arx:play-preferences:v2:account:${mockAccount.id}`) ?? '{}'
      ) as { feedChips: Array<{ id: string; on: boolean }> };
      expect(stored.feedChips.find((chip) => chip.id === 'rp')?.on).toBe(false);
    });

    it('minimizes a pose to a stub, reopens it, and dismisses it from this view only', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();

      renderWithProviders(<GamePage />);

      expect(await screen.findByTestId('pose-unit')).toBeInTheDocument();
      foldBlock(blockOf(screen.getByTestId('pose-unit')));
      expect(screen.queryByTestId('pose-unit')).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: new RegExp(`^${ACTIVE_NAME} at `) }));
      expect(await screen.findByTestId('pose-unit')).toBeInTheDocument();

      await hideBlock(blockOf(screen.getByTestId('pose-unit')));
      expect(screen.queryByTestId('pose-unit')).not.toBeInTheDocument();
      // Nothing was deleted: the interaction is still in the session and on the server.
      expect(store.getState().game.sessions[ACTIVE_NAME].sceneInteractions).toHaveLength(1);
    });
  });

  describe('Show hidden recovery (#4029)', () => {
    it('restores dismissed pose and note together in their prior order, then focuses All', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      dispatch(
        addFeedNote({
          character: ACTIVE_NAME,
          note: {
            kind: 'look',
            content: 'Rain rests on the stones.',
            timestamp: '2026-01-01T00:00:30.000Z',
          },
        })
      );
      renderWithProviders(<GamePage />);
      const pose = await screen.findByText('stretches languidly.');
      const note = screen.getByText('Rain rests on the stones.');
      const poseBlock = pose.closest('[data-feed-block]') as HTMLElement;
      expect(
        poseBlock.compareDocumentPosition(note.closest('[data-feed-block]') as HTMLElement) &
          Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
      await hideBlock(poseBlock);
      await hideBlock(
        screen.getByText('Rain rests on the stones.').closest('[data-feed-block]') as HTMLElement
      );
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      expect(screen.queryByText('Rain rests on the stones.')).not.toBeInTheDocument();
      expect(store.getState().game.sessions[ACTIVE_NAME].dismissedFeed).toHaveLength(2);
      fireEvent.click(screen.getByRole('button', { name: 'Show hidden' }));
      expect(screen.queryByRole('button', { name: 'Show hidden' })).not.toBeInTheDocument();
      expect(screen.getByText('stretches languidly.')).toBeInTheDocument();
      expect(screen.getByText('Rain rests on the stones.')).toBeInTheDocument();
      expect(
        (
          screen.getByText('stretches languidly.').closest('[data-feed-block]') as HTMLElement
        ).compareDocumentPosition(screen.getByText('Rain rests on the stones.')) &
          Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
      expect(
        within(screen.getByRole('toolbar', { name: 'Feed filters' })).getByRole('button', {
          name: 'All',
        })
      ).toHaveFocus();
      expect(store.getState().game.sessions[ACTIVE_NAME].dismissedFeed).toEqual([]);
    });

    it('remains available with All off, and respects All and chip filters when restoring', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      renderWithProviders(<GamePage />);
      const pose = await screen.findByText('stretches languidly.');
      await hideBlock(pose.closest('[data-feed-block]') as HTMLElement);
      const all = within(screen.getByRole('toolbar', { name: 'Feed filters' })).getByRole(
        'button',
        { name: 'All' }
      );
      fireEvent.click(all);
      expect(screen.getByTestId('feed-all-off')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Show hidden' }));
      expect(all).toHaveFocus();
      expect(all).toHaveAttribute('aria-pressed', 'false');
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      fireEvent.click(all);
      const restored = screen.getByText('stretches languidly.');
      await hideBlock(restored.closest('[data-feed-block]') as HTMLElement);
      const roleplay = within(screen.getByRole('toolbar', { name: 'Feed filters' })).getByRole(
        'button',
        { name: 'Roleplay' }
      );
      fireEvent.click(roleplay);
      fireEvent.click(screen.getByRole('button', { name: 'Show hidden' }));
      expect(roleplay).toHaveAttribute('aria-pressed', 'false');
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      fireEvent.click(roleplay);
      expect(screen.getByText('stretches languidly.')).toBeInTheDocument();
    });

    it('recovers from the keyboard with Enter and Space and returns focus to All', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      const user = userEvent.setup();
      renderWithProviders(<GamePage />);
      const all = within(screen.getByRole('toolbar', { name: 'Feed filters' })).getByRole(
        'button',
        { name: 'All' }
      );
      for (const key of ['{Enter}', ' ']) {
        const pose = await screen.findByText('stretches languidly.');
        foldBlock(blockOf(pose));
        const dismiss = within(
          document.querySelector('[data-feed-stub="i:1"]') as HTMLElement
        ).getByRole('button', { name: 'Hide' });
        dismiss.focus();
        await user.keyboard('{Enter}');
        expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
        const showHidden = screen.getByRole('button', { name: 'Show hidden' });
        showHidden.focus();
        expect(showHidden).toHaveFocus();
        await user.keyboard(key);
        expect(screen.queryByRole('button', { name: 'Show hidden' })).not.toBeInTheDocument();
        expect(screen.getByText('stretches languidly.')).toBeInTheDocument();
        expect(all).toHaveFocus();
      }
    });

    it('restores a quiet-room ambient interaction without a scene', async () => {
      dispatch(setAccount(mockAccount));
      dispatch(startSession(ACTIVE_NAME));
      dispatch(
        setSessionRoom({
          character: ACTIVE_NAME,
          room: {
            id: 55,
            name: 'Quiet courtyard',
            description: '',
            thumbnail_url: null,
            characters: [],
            objects: [],
            exits: [],
            is_owner: false,
            is_public: true,
            hub: null,
            viewer_place_id: null,
          },
        })
      );
      dispatch(
        addAmbientInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id: 87,
            persona: { id: 99, name: 'Visitor', thumbnail_url: '' },
            content: 'quietly crosses the courtyard.',
            mode: 'pose',
            timestamp: new Date().toISOString(),
            scene_id: null,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [],
            target_persona_ids: [],
          },
        })
      );
      renderWithProviders(<GamePage />);
      const ambient = await screen.findByText('quietly crosses the courtyard.');
      await hideBlock(ambient.closest('[data-feed-block]') as HTMLElement);
      expect(screen.queryByText('quietly crosses the courtyard.')).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Show hidden' }));
      expect(screen.getByText('quietly crosses the courtyard.')).toBeInTheDocument();
    });

    it('recovers a dismissed minimized stub as an expanded block', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      renderWithProviders(<GamePage />);
      const pose = await screen.findByText('stretches languidly.');
      foldBlock(pose.closest('[data-feed-block]') as HTMLElement);
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      fireEvent.click(
        within(document.querySelector('[data-feed-stub="i:1"]') as HTMLElement).getByRole(
          'button',
          { name: 'Hide' }
        )
      );
      fireEvent.click(screen.getByRole('button', { name: 'Show hidden' }));
      expect(screen.getByText('stretches languidly.')).toBeInTheDocument();
      expect(document.querySelector('[data-feed-stub="i:1"]')).toBeNull();
    });

    it('a picked conversation shows a hidden line in full; All keeps it hidden until Show hidden (#4129)', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedWhisperThread();
      renderWithProviders(<GamePage />);
      const rail = await screen.findByLabelText('Conversations');
      const whisper = screen.getByText('meet me by the fountain at midnight.');
      await hideBlock(whisper.closest('[data-feed-block]') as HTMLElement);
      expect(screen.queryByText('meet me by the fountain at midnight.')).not.toBeInTheDocument();
      const toolbar = screen.getByRole('toolbar', { name: 'Feed filters' });
      const showHidden = screen.getByRole('button', { name: 'Show hidden' });
      expect(
        toolbar.compareDocumentPosition(showHidden) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
      // The whisper row shows the conversation in full, hidden line included.
      fireEvent.click(
        within(rail)
          .getByText(/whisper/i)
          .closest('button') as HTMLElement
      );
      expect(screen.getByText('meet me by the fountain at midnight.')).toBeInTheDocument();
      // Back in All it is hidden still, until Show hidden.
      fireEvent.click(within(rail).getByRole('button', { name: 'All' }));
      expect(screen.queryByText('meet me by the fountain at midnight.')).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Show hidden' }));
      expect(screen.getByText('meet me by the fountain at midnight.')).toBeInTheDocument();
    });

    it('does not show live restore inside historical reference', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      dispatch(dismissFeedItem({ character: ACTIVE_NAME, key: 'i:1' }));
      renderWithProviders(<GamePage />, {
        initialEntries: ['/game?referenceKind=scene&referenceKey=scene:100'],
      });
      expect(await screen.findByTestId('history-banner')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Show hidden' })).not.toBeInTheDocument();
      expect(screen.queryByRole('toolbar', { name: 'Feed filters' })).not.toBeInTheDocument();
      expect(store.getState().game.sessions[ACTIVE_NAME].dismissedFeed).toEqual(['i:1']);
      fireEvent.click(screen.getByRole('button', { name: 'Return to live' }));
      expect(screen.getByRole('button', { name: 'Show hidden' })).toBeInTheDocument();
    });

    it('does not widen a restored whisper to another character outside its audience', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      dispatch(
        addSceneInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id: 90,
            persona: { id: 99, name: 'Visitor', thumbnail_url: '' },
            content: 'a secret only Aria hears.',
            mode: 'whisper',
            timestamp: '2026-01-01T00:01:00Z',
            scene_id: 100,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [7],
            target_persona_ids: [],
          },
        })
      );
      dispatch(startSession(SECOND_NAME));
      dispatch(
        setSessionScene({
          character: SECOND_NAME,
          scene: {
            id: 100,
            name: 'The Grand Ballroom',
            description: '',
            has_unseen_observer: false,
          },
        })
      );
      // Even an identical key on the other puppet's session must not fetch
      // or expose Aria's whisper; audience 7 does not include Bianca (8).
      dispatch(dismissFeedItem({ character: SECOND_NAME, key: 'i:90' }));
      dispatch(setActiveSession(ACTIVE_NAME));
      renderWithProviders(<GamePage />);
      const whisper = await screen.findByText('a secret only Aria hears.');
      await hideBlock(whisper.closest('[data-feed-block]') as HTMLElement);
      fireEvent.click(screen.getByRole('button', { name: SECOND_NAME }));
      expect(screen.getByRole('button', { name: 'Show hidden' })).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Show hidden' }));
      expect(store.getState().game.sessions[SECOND_NAME].dismissedFeed).toEqual([]);
      expect(screen.queryByText('a secret only Aria hears.')).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: ACTIVE_NAME }));
      expect(screen.queryByText('a secret only Aria hears.')).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Show hidden' }));
      expect(screen.getByText('a secret only Aria hears.')).toBeInTheDocument();
    });

    it('keeps a dismissed key across a real room transition, then clears it without phantom content', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();
      seedActiveSceneWithPose();
      renderWithProviders(<GamePage />);
      const oldPose = await screen.findByText('stretches languidly.');
      await hideBlock(oldPose.closest('[data-feed-block]') as HTMLElement);
      act(() => {
        store.dispatch(
          setSessionRoom({
            character: ACTIVE_NAME,
            room: {
              id: 56,
              name: 'The Garden',
              description: '',
              thumbnail_url: null,
              characters: [],
              objects: [],
              exits: [],
              is_owner: false,
              is_public: true,
              hub: null,
              viewer_place_id: null,
            },
            scene: {
              id: 200,
              name: 'The Garden',
              description: '',
              has_unseen_observer: false,
            },
            revision: { epoch: 'garden-visit', sequence: 1 },
          })
        );
        dispatch(
          addSceneInteraction({
            character: ACTIVE_NAME,
            interaction: {
              id: 88,
              persona: { id: 7, name: ACTIVE_NAME, thumbnail_url: '' },
              content: 'wanders through the roses.',
              mode: 'pose',
              timestamp: '2026-01-01T00:05:00Z',
              scene_id: 200,
              place_id: null,
              place_name: null,
              receiver_persona_ids: [],
              target_persona_ids: [],
            },
          })
        );
      });
      expect(await screen.findByText('wanders through the roses.')).toBeInTheDocument();
      expect(store.getState().game.sessions[ACTIVE_NAME].dismissedFeed).toEqual(['i:1']);
      const showHidden = screen.getByRole('button', { name: 'Show hidden' });
      expect(showHidden).toBeInTheDocument();
      fireEvent.click(showHidden);
      expect(store.getState().game.sessions[ACTIVE_NAME].dismissedFeed).toEqual([]);
      expect(screen.getByText('wanders through the roses.')).toBeInTheDocument();
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Show hidden' })).not.toBeInTheDocument();
    });

    it('clears only the active character, including stale keys', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      dispatch(startSession(SECOND_NAME));
      dispatch(dismissFeedItem({ character: ACTIVE_NAME, key: 'i:1' }));
      dispatch(dismissFeedItem({ character: ACTIVE_NAME, key: 'i:old-room' }));
      dispatch(dismissFeedItem({ character: SECOND_NAME, key: 'i:other' }));
      renderWithProviders(<GamePage />);
      expect(screen.getByRole('button', { name: 'Show hidden' })).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: SECOND_NAME }));
      expect(screen.getByRole('button', { name: 'Show hidden' })).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Show hidden' }));
      expect(store.getState().game.sessions[SECOND_NAME].dismissedFeed).toEqual([]);
      expect(store.getState().game.sessions[ACTIVE_NAME].dismissedFeed).toEqual([
        'i:1',
        'i:old-room',
      ]);
      fireEvent.click(screen.getByRole('button', { name: ACTIVE_NAME }));
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Show hidden' })).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Show hidden' }));
      expect(screen.getByText('stretches languidly.')).toBeInTheDocument();
      expect(store.getState().game.sessions[ACTIVE_NAME].dismissedFeed).toEqual([]);
    });
  });

  describe('puppet tab bar attention badge (#2166)', () => {
    it('badges a background puppet tab with a numeric direct count on an unseen whisper', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      dispatch(startSession(SECOND_NAME));
      dispatch(setSceneBaseline({ character: SECOND_NAME, baselineId: 0 }));
      dispatch(
        addSceneInteraction({
          character: SECOND_NAME,
          interaction: {
            id: 1,
            persona: { id: 99, name: 'Other', thumbnail_url: '' },
            content: 'psst.',
            mode: 'whisper',
            timestamp: '2026-01-01T00:00:00Z',
            scene_id: 200,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [8],
            target_persona_ids: [],
          },
        })
      );
      // Back to Aria active; Bianca stays a background session.
      dispatch(setActiveSession(ACTIVE_NAME));

      const { container } = renderWithProviders(<GamePage />);
      await screen.findByText('stretches languidly.');

      // Scope to the puppet session tab bar itself (GameWindow.tsx) — "Aria"
      // and "Bianca" also appear as persona names elsewhere in the feed.
      const tabBar = container.querySelector('.mb-2.flex.gap-2.border-b') as HTMLElement;
      const biancaTab = within(tabBar).getByText(SECOND_NAME).closest('button') as HTMLElement;
      expect(within(biancaTab).getByText('1')).toBeInTheDocument();
    });

    it('shows a muted ambient dot on a background puppet tab with unread but no direct attention', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      dispatch(startSession(SECOND_NAME));
      // Switch back to Aria BEFORE the message arrives, so addSessionMessage
      // sees an inactive Bianca session and increments her unread scalar.
      dispatch(setActiveSession(ACTIVE_NAME));
      dispatch(
        addSessionMessage({
          character: SECOND_NAME,
          message: { content: 'The kitchen stirs.', timestamp: Date.now(), type: 'text' },
        })
      );

      const { container } = renderWithProviders(<GamePage />);
      await screen.findByText('stretches languidly.');

      const tabBar = container.querySelector('.mb-2.flex.gap-2.border-b') as HTMLElement;
      const biancaTab = within(tabBar).getByText(SECOND_NAME).closest('button') as HTMLElement;
      expect(within(biancaTab).queryByText(/[0-9]/)).not.toBeInTheDocument();
      expect(biancaTab.querySelector('.bg-muted-foreground\\/60')).not.toBeNull();
    });

    it('renders no badge on the active puppet tab', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      dispatch(startSession(SECOND_NAME));
      dispatch(setActiveSession(ACTIVE_NAME));

      const { container } = renderWithProviders(<GamePage />);
      await screen.findByText('stretches languidly.');

      const tabBar = container.querySelector('.mb-2.flex.gap-2.border-b') as HTMLElement;
      const ariaTab = within(tabBar).getByText(ACTIVE_NAME).closest('button') as HTMLElement;
      expect(within(ariaTab).queryByText(/[0-9]/)).not.toBeInTheDocument();
      expect(ariaTab.querySelector('.bg-muted-foreground\\/60')).toBeNull();
      expect(ariaTab.querySelector('.bg-red-500')).toBeNull();
    });

    it('never badges the active puppet tab for its own unseen whisper on a non-selected thread, while a background character with the same shape does badge (#2166 review fold-in)', async () => {
      dispatch(setAccount(mockAccount));
      // Aria (active) has an unseen whisper on a thread she hasn't opened —
      // her own attention belongs to the conversation rail, not her puppet tab.
      seedActiveSceneWithPose();
      dispatch(setSceneBaseline({ character: ACTIVE_NAME, baselineId: 0 }));
      dispatch(
        addSceneInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id: 2,
            persona: { id: 99, name: 'Other', thumbnail_url: '' },
            content: 'psst, over here.',
            mode: 'whisper',
            timestamp: '2026-01-01T00:00:01Z',
            scene_id: 100,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [7],
            target_persona_ids: [],
          },
        })
      );

      // Bianca (background) gets an unseen whisper of the identical shape —
      // she still should badge, since #2166's routing is for background puppets.
      dispatch(startSession(SECOND_NAME));
      dispatch(setSceneBaseline({ character: SECOND_NAME, baselineId: 0 }));
      dispatch(
        addSceneInteraction({
          character: SECOND_NAME,
          interaction: {
            id: 1,
            persona: { id: 99, name: 'Other', thumbnail_url: '' },
            content: 'psst.',
            mode: 'whisper',
            timestamp: '2026-01-01T00:00:00Z',
            scene_id: 200,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [8],
            target_persona_ids: [],
          },
        })
      );
      dispatch(setActiveSession(ACTIVE_NAME));

      const { container } = renderWithProviders(<GamePage />);
      // Task 8's default-collapse can hide the room pose text; wait on the
      // sidebar itself instead — this test's assertions are the puppet tab
      // bar badges, not center-feed collapse state.
      await screen.findByLabelText('Conversations');

      const tabBar = container.querySelector('.mb-2.flex.gap-2.border-b') as HTMLElement;
      const ariaTab = within(tabBar).getByText(ACTIVE_NAME).closest('button') as HTMLElement;
      expect(within(ariaTab).queryByText(/[0-9]/)).not.toBeInTheDocument();
      expect(ariaTab.querySelector('.bg-muted-foreground\\/60')).toBeNull();
      expect(ariaTab.querySelector('.bg-red-500')).toBeNull();

      const biancaTab = within(tabBar).getByText(SECOND_NAME).closest('button') as HTMLElement;
      expect(within(biancaTab).getByText('1')).toBeInTheDocument();
    });
  });

  // ---------------------------------------------------------------------------
  // Scene toolset on /game + live tabletalk (#2156 Task 6)
  // ---------------------------------------------------------------------------

  describe('scene toolset', () => {
    beforeEach(() => {
      mockFetchPlaces.mockClear();
      mockFetchPlaces.mockResolvedValue({ results: [] });
    });

    it('renders ConsentPrompt/PlaceBar/ActionPanel/PendingActionAttachments when a scene is active', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();

      renderWithProviders(<GamePage />);

      expect(await screen.findByTestId('consent-prompt')).toBeInTheDocument();
      expect(screen.getByTestId('place-bar')).toBeInTheDocument();
      expect(screen.getByTestId('action-panel')).toBeInTheDocument();
      expect(screen.getByTestId('pending-action-attachments')).toBeInTheDocument();
    });

    it('Regression for the GM night: a player answers a check the GM called without leaving the game page', async () => {
      const call = {
        id: 1,
        call_id: 9,
        check_type_name: '<Search>',
        check_card: {
          check_name: '<Search>',
          difficulty_word: '<Easy>',
          rank_gap: 4,
          can_kill: false,
          modifiers: [],
          results: [],
        },
        caller_display_name: '<The GM>',
        scene_id: 100,
        created_at: '2026-01-01T00:00:00Z',
      };
      const callsSpy = vi.spyOn(checksApi, 'fetchMyCheckCalls').mockResolvedValue([call]);
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();

      renderWithProviders(<GamePage />);

      expect(await screen.findByTestId('check-call-answer')).toBeInTheDocument();
      expect(screen.getByTestId('check-call-decline')).toBeInTheDocument();
      callsSpy.mockRestore();
    });

    it("shows the server's sentence when an attached action is refused (#5412)", async () => {
      const errorSpy = vi.spyOn(toast, 'error').mockImplementation(() => 'toast-id');
      // The real error parser turns the 400 body into the thrown error, so this also proves
      // the sentence arrives bare, with no field name in front of it.
      mockCreateActionRequest.mockImplementation(() =>
        throwApiError(
          new Response(JSON.stringify({ detail: ['Kess is not receptive.'] }), { status: 400 }),
          'Failed to perform action'
        )
      );
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();
      renderWithProviders(<GamePage />);

      await screen.findByTestId('action-panel');
      const props = mockCommandInputProps.mock.calls.at(-1)?.[0] as {
        onSubmitAction: (action: ActionAttachmentInfo, clientRequestId?: string) => void;
      };
      const action: ActionAttachmentInfo = {
        actionKey: 'intimidate',
        name: 'Intimidate',
        requiresTarget: true,
        targetPersonaId: 9,
      };
      try {
        act(() => props.onSubmitAction(action, 'attempt-1'));

        await waitFor(() => expect(errorSpy).toHaveBeenCalledWith('Kess is not receptive.'));
        // The retry guard was released: the same attempt can be sent again.
        const latest = mockCommandInputProps.mock.calls.at(-1)?.[0] as typeof props;
        act(() => latest.onSubmitAction(action, 'attempt-1'));
        await waitFor(() => expect(mockCreateActionRequest).toHaveBeenCalledTimes(2));
      } finally {
        errorSpy.mockRestore();
        mockCreateActionRequest.mockReset();
      }
    });

    // Regression for #5777.
    it("shows the change in an NPC's regard from an action sent with a line", async () => {
      const successSpy = vi.spyOn(toast, 'success').mockImplementation(() => 'toast-id');
      mockCreateActionRequest.mockResolvedValue({
        status: 'resolved',
        result: { disposition_message: "Orrin's regard for you warms slightly." },
      });
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();
      renderWithProviders(<GamePage />);
      await screen.findByTestId('action-panel');
      const props = mockCommandInputProps.mock.calls.at(-1)?.[0] as {
        onSubmitAction: (action: ActionAttachmentInfo, clientRequestId?: string) => void;
      };
      try {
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
        mockCreateActionRequest.mockReset();
      }
    });

    it('does not render the scene toolset when there is no active scene', () => {
      dispatch(setAccount(mockAccount));
      dispatch(startSession(ACTIVE_NAME));

      renderWithProviders(<GamePage />);

      expect(screen.queryByTestId('consent-prompt')).not.toBeInTheDocument();
      expect(screen.queryByTestId('place-bar')).not.toBeInTheDocument();
      expect(screen.queryByTestId('action-panel')).not.toBeInTheDocument();
      expect(screen.queryByTestId('pending-action-attachments')).not.toBeInTheDocument();
    });

    it('passes isAtPlace=true to ModeSelector, offering the tt mode, when roomData.viewer_place_id is set (#3810)', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom(9);
      mockFetchPlaces.mockResolvedValue({
        results: [{ id: 9, name: 'The Fountain', description: '', viewer_is_present: true }],
      });

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);

      const trigger = await screen.findByRole('button', { name: 'Pose' });
      await user.click(trigger);

      expect(await screen.findByText('Tabletalk')).toBeInTheDocument();
    });

    it('does not offer the tt mode when roomData.viewer_place_id is null (#3810)', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom(null);
      mockFetchPlaces.mockResolvedValue({
        results: [{ id: 9, name: 'The Fountain', description: '', viewer_is_present: false }],
      });

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);

      const trigger = await screen.findByRole('button', { name: 'Pose' });
      await user.click(trigger);

      expect(screen.queryByText('Tabletalk')).not.toBeInTheDocument();
    });
  });

  // ---------------------------------------------------------------------------
  // Encounter/aftermath boundary (#3760 Task 13): `hasActiveEncounter`
  // (derived from `useEncounterForScene`) only ever flows into
  // `GameRightSidebar` -> `FocusPanel`, a subtree the composer/draft tree
  // (`GameWindow` -> `CommandInput` -> `useDraftStore`) is never nested
  // inside or keyed on. This is a regression guard, not a fix: reading
  // GamePage's render tree (the `center` prop always renders `GameWindow`
  // unconditionally; `hasActiveEncounter` is only threaded into the
  // `sidebar` prop's `GameRightSidebar`) confirms flipping the flag cannot
  // unmount the composer today. The test proves it by simulating a live,
  // uncommitted draft and flipping the encounter mock mid-test.
  // ---------------------------------------------------------------------------

  describe('encounter/aftermath boundary (#3760 Task 13)', () => {
    it('does not reset or unmount the draft-store-owning composer when hasActiveEncounter flips', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();

      // A single stable provider tree across both render calls: `render`'s
      // own `rerender` re-renders exactly the element it's given, so
      // reusing `renderWithProviders` for the second call would swap in a
      // bare `<GamePage />` with no Provider/QueryClientProvider/Router and
      // unmount+remount the whole tree — masking the very question this
      // test asks (same pattern as `SceneDetailPage.test.tsx`'s lingering-
      // encounter coverage).
      const queryClient = new QueryClient();
      function wrap(ui: ReactNode) {
        return (
          <Provider store={store}>
            <QueryClientProvider client={queryClient}>
              <MemoryRouter>{ui}</MemoryRouter>
            </QueryClientProvider>
          </Provider>
        );
      }

      const { rerender } = render(wrap(<GamePage />));

      const textarea = (await screen.findByRole('textbox')) as HTMLTextAreaElement;
      fireEvent.change(textarea, { target: { value: 'An uncommitted draft mid-fight.' } });
      expect(textarea).toHaveValue('An uncommitted draft mid-fight.');

      // Exactly one draft is persisted, under one storage key, before the
      // encounter starts.
      const draftKeysBefore = Object.keys(sessionStorage).filter((k) =>
        k.startsWith('arx:play-draft:v2:')
      );
      expect(draftKeysBefore).toHaveLength(1);
      const [draftKey] = draftKeysBefore;
      const storedBefore = sessionStorage.getItem(draftKey);
      expect(storedBefore).toContain('An uncommitted draft mid-fight.');

      // An encounter starts on the active scene — this is what GamePage's
      // own `hasActiveEncounter` flag would flip to true on the next poll.
      mockUseEncounterForScene.mockReturnValue({
        data: { id: 7 },
        isLoading: false,
        isError: false,
      });
      rerender(wrap(<GamePage />));

      // The composer must not have remounted: the same textarea instance
      // still shows the unsent draft...
      const textareaAfter = screen.getByRole('textbox') as HTMLTextAreaElement;
      expect(textareaAfter).toBe(textarea);
      expect(textareaAfter).toHaveValue('An uncommitted draft mid-fight.');

      // ...and the persisted draft is untouched: same key, same content. A
      // remount of `useDraftStore` would have re-hydrated from storage (a
      // no-op here) but a *reset* (unmount with no persist, or a fresh key)
      // would show up as either a missing/second key or altered content.
      const draftKeysAfter = Object.keys(sessionStorage).filter((k) =>
        k.startsWith('arx:play-draft:v2:')
      );
      expect(draftKeysAfter).toEqual(draftKeysBefore);
      expect(sessionStorage.getItem(draftKey)).toBe(storedBefore);
    });

    it('passes viewerCanGm and scene to CombatRail once the scene detail resolves (#3761)', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();
      mockUseEncounterForScene.mockReturnValue({
        data: { id: 5, scene: 42 },
        isLoading: false,
        isError: false,
      });
      const scenesQueries = await import('@/scenes/queries');
      vi.mocked(scenesQueries.fetchScene).mockResolvedValue({
        id: 42,
        name: 'Test Scene',
        description: '',
        date_started: '2026-09-01T00:00:00Z',
        location: null,
        participants: [],
        is_active: true,
        is_owner: false,
        viewer_can_gm: true,
        positions: [],
        position_adjacency: [],
        persona_positions: [],
        active_round: null,
        position_nodes: [],
        position_edges: [],
        running_beat: null,
        declared_risk: null,
        clock: null,
        art_url: null,
      });

      renderWithProviders(<GamePage />);
      await waitFor(() => {
        expect(screen.getByTestId('rail-tab-gm')).toBeInTheDocument();
      });
    });
  });

  describe('your resonances panel (#5124)', () => {
    it('sits in the room sidebar while a scene is active and no fight is shown', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();
      mockUseEncounterForScene.mockReturnValue({ data: null, isLoading: false, isError: false });

      renderWithProviders(<GamePage />);

      const panel = await screen.findByTestId('kindled-resonances-panel');
      expect(panel).toHaveAttribute('data-sheet-id', String(rosterEntry.character_id));
    });

    it('is not mounted outside a scene', async () => {
      dispatch(setAccount(mockAccount));
      dispatch(startSession(ACTIVE_NAME));

      renderWithProviders(<GamePage />);

      await screen.findByLabelText('Conversations');
      expect(screen.queryByTestId('kindled-resonances-panel')).not.toBeInTheDocument();
    });

    it('leaves the fight rail to carry it once a fight is shown', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();
      mockUseEncounterForScene.mockReturnValue({
        data: { id: 7 },
        isLoading: false,
        isError: false,
      });

      renderWithProviders(<GamePage />);

      await screen.findByTestId('combat-tactical-map');
      expect(screen.queryByTestId('kindled-resonances-panel')).not.toBeInTheDocument();
    });
  });

  describe('battle map in the center (#4670)', () => {
    it('renders the map above the feed during a fight', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();
      mockUseEncounterForScene.mockReturnValue({
        data: { id: 7 },
        isLoading: false,
        isError: false,
      });

      renderWithProviders(<GamePage />);

      const map = await screen.findByTestId('combat-tactical-map');
      expect(map).toHaveAttribute('data-encounter-id', '7');
      expect(screen.getByTestId('combat-main-map')).toBeInTheDocument();
    });

    it('renders no map outside a fight', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();
      mockUseEncounterForScene.mockReturnValue({
        data: null,
        isLoading: false,
        isError: false,
      });

      renderWithProviders(<GamePage />);

      await screen.findByLabelText('Conversations');
      expect(screen.queryByTestId('combat-tactical-map')).not.toBeInTheDocument();
    });
  });

  // ---------------------------------------------------------------------------
  // Outcome banner lingering (final-review Finding I1, ported from
  // SceneDetailPage.tsx's own #3551 pattern): the scene's active-encounter
  // poll (useEncounterForScene, 15s interval) drops a completed encounter
  // from its result — without lingeringEncounterId, that would unmount
  // CombatRail (and its outcome banner) before the player has a chance to
  // see/dismiss it. This proves the rail survives the drop and only
  // disappears once the player actually clicks Dismiss.
  // ---------------------------------------------------------------------------

  describe('outcome banner lingering (final-review Finding I1)', () => {
    it('keeps CombatRail mounted after the poll drops the encounter, until the player dismisses it', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithRoom();

      mockUseEncounterForScene.mockReturnValue({
        data: { id: 7 },
        isLoading: false,
        isError: false,
      });

      // The encounter itself has already completed by the time the player
      // sees it — CombatTurnPanel renders the outcome banner (with a real
      // Dismiss button) for a `status: 'completed'` encounter.
      const combatQueries = await import('@/combat/queries');
      vi.mocked(combatQueries.useCombatEncounter).mockReturnValue({
        data: {
          id: 7,
          scene: 100,
          round_number: 3,
          is_participant: true,
          is_gm: false,
          status: 'completed',
          outcome: 'attacker_decisive',
          participants: [],
        } as unknown as EncounterDetail,
        isLoading: false,
        isError: false,
      } as ReturnType<typeof combatQueries.useCombatEncounter>);

      // One stable provider tree across both render calls (mirrors the
      // #3760 Task 13 boundary test above) — `renderWithProviders` on a
      // second call would remount the whole tree and mask the question.
      const queryClient = new QueryClient();
      function wrap(ui: ReactNode) {
        return (
          <Provider store={store}>
            <QueryClientProvider client={queryClient}>
              <MemoryRouter>{ui}</MemoryRouter>
            </QueryClientProvider>
          </Provider>
        );
      }

      const { rerender } = render(wrap(<GamePage />));

      expect(await screen.findByTestId('combat-rail')).toBeInTheDocument();
      expect(await screen.findByTestId('aftermath-dismiss')).toBeInTheDocument();

      // The scene's active-encounter list poll drops the completed encounter
      // (as it does 15s after completion) WITHOUT the player having clicked
      // dismiss yet.
      mockUseEncounterForScene.mockReturnValue({
        data: null,
        isLoading: false,
        isError: false,
      });
      rerender(wrap(<GamePage />));

      // The rail (and its outcome banner) must still be mounted — this is
      // the lingering behavior the fix adds.
      expect(screen.getByTestId('combat-rail')).toBeInTheDocument();
      expect(screen.getByTestId('aftermath-dismiss')).toBeInTheDocument();

      // Now the player actually dismisses the outcome.
      fireEvent.click(screen.getByTestId('aftermath-dismiss'));

      expect(screen.queryByTestId('combat-rail')).not.toBeInTheDocument();
    });
  });

  // ---------------------------------------------------------------------------
  // Conversation tabs (#2165): sidebar-click opens/focuses a tab; the tab
  // strip narrows the feed + locks the composer; close falls back to the
  // room anchor; a scene change clears every open tab.
  // ---------------------------------------------------------------------------

  describe('conversation rail (#4129)', () => {
    const railWhisperRow = (rail: HTMLElement) =>
      within(rail)
        .getByText(/whisper/i)
        .closest('button') as HTMLElement;
    const railRoomRow = (rail: HTMLElement) =>
      within(rail).getByText('The Grand Ballroom').closest('button') as HTMLElement;
    const railAll = (rail: HTMLElement) => within(rail).getByRole('button', { name: 'All' });

    it('picking a whisper row narrows the feed, locks the composer to it and marks the row', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedWhisperThread();

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);

      const rail = await screen.findByLabelText('Conversations');
      // Nothing is picked: All is the current row, and the rail lists the
      // room and the whisper under Here.
      expect(railAll(rail)).toHaveAttribute('aria-current', 'true');
      expect(within(rail).getByTestId('rail-here')).toBeInTheDocument();
      expect(within(rail).queryByTestId('rail-pages')).not.toBeInTheDocument();

      await user.click(railWhisperRow(rail));
      expect(railWhisperRow(rail)).toHaveAttribute('aria-current', 'true');
      expect(railAll(rail)).not.toHaveAttribute('aria-current');

      // The feed narrows to ONLY the whisper's interactions.
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      expect(screen.getByText('meet me by the fountain at midnight.')).toBeInTheDocument();

      // The composer is locked to the whisper audience.
      const lockedMode = screen.getByTitle('Locked to this tab');
      expect(lockedMode).toHaveTextContent(/whisper/i);
      expect(screen.queryByRole('button', { name: 'Pose' })).not.toBeInTheDocument();
    });

    it('All restores the full feed and re-enables the mode dropdown', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedWhisperThread();

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);

      const rail = await screen.findByLabelText('Conversations');
      await user.click(railWhisperRow(rail));
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      await user.click(railAll(rail));

      expect(await screen.findByText('stretches languidly.')).toBeInTheDocument();
      expect(screen.getByText('meet me by the fountain at midnight.')).toBeInTheDocument();
      expect(await screen.findByRole('button', { name: 'Pose' })).toBeInTheDocument();
      expect(screen.queryByTitle('Locked to this tab')).not.toBeInTheDocument();
      expect(railAll(rail)).toHaveAttribute('aria-current', 'true');
    });

    it('counts a whisper on its row while All is current and after selecting it', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedWhisperThread();

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);
      const rail = await screen.findByLabelText('Conversations');

      dispatch(
        addSceneInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id: 3,
            persona: { id: 9, name: 'Bystander', thumbnail_url: '' },
            content: 'psst, did you hear?',
            mode: 'whisper',
            timestamp: '2026-01-01T00:02:00Z',
            scene_id: 100,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [7],
            target_persona_ids: [],
          },
        })
      );

      // The whisper row names the other party once they have spoken, and counts.
      const bystanderRow = () =>
        within(rail).getByText('Bystander').closest('button') as HTMLElement;
      await waitFor(() => {
        expect(within(bystanderRow()).getByText('1')).toBeInTheDocument();
      });
      // The All row sums the counts only while it is not current.
      expect(within(railAll(rail)).queryByText('1')).not.toBeInTheDocument();

      await user.click(bystanderRow());
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 1100));
      });
      expect(within(bystanderRow()).queryByText('1')).toBeInTheDocument();
    });

    it('resets the selection to All when the active puppet moves into a new scene', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedWhisperThread();

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);
      const rail = await screen.findByLabelText('Conversations');
      await user.click(railWhisperRow(rail));
      expect(railWhisperRow(rail)).toHaveAttribute('aria-current', 'true');

      dispatch(
        setSessionScene({
          character: ACTIVE_NAME,
          scene: {
            id: 300,
            name: 'The Garden',
            description: '',
            has_unseen_observer: false,
          },
        })
      );

      await waitFor(() => {
        expect(railAll(rail)).toHaveAttribute('aria-current', 'true');
      });
    });

    it('the room row resets a stale composer mode left by a drawer whisper', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);
      await screen.findByText('stretches languidly.');

      // Drawer-whisper (#2156): the pose's avatar opens the play menu (#4128),
      // whose "View sheet" opens the character card; "Whisper" there sets an
      // UNLOCKED composer mode targeting the persona.
      await user.click(within(screen.getAllByTestId('pose-avatar')[0]).getByRole('button'));
      await user.click(await screen.findByRole('menuitem', { name: 'View sheet' }));
      await user.click(await screen.findByRole('button', { name: 'Whisper' }));
      expect(screen.getByText(`Whisper to ${ACTIVE_NAME}`)).toBeInTheDocument();

      const rail = screen.getByLabelText('Conversations');
      await user.click(railRoomRow(rail));

      expect(await screen.findByRole('button', { name: 'Pose' })).toBeInTheDocument();
      expect(screen.getByText('Pose in The Grand Ballroom')).toBeInTheDocument();
      expect(screen.queryByText(`Whisper to ${ACTIVE_NAME}`)).not.toBeInTheDocument();
    });

    it('lists a page correspondent under OOC Pages and addresses the composer to them', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      dispatch(
        addFeedNote({
          character: ACTIVE_NAME,
          note: {
            kind: 'page',
            content: 'Bram pages: Are you around for the Sunday scene?',
            from: { personaId: 31, name: 'Bram' },
            timestamp: '2026-01-01T00:03:00Z',
          },
        })
      );

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);
      const rail = await screen.findByLabelText('Conversations');
      const pages = within(rail).getByTestId('rail-pages');
      const bramRow = within(pages).getByText('Bram').closest('button') as HTMLElement;
      expect(within(bramRow).getByText('page')).toBeInTheDocument();

      await user.click(bramRow);
      // The feed holds the page alone; the room pose is not part of it.
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      expect(screen.getByText(/Are you around for the Sunday scene/)).toBeInTheDocument();
      const lockedMode = screen.getByTitle('Locked to this tab');
      expect(lockedMode).toHaveTextContent('page');
      expect(screen.getByText('Page Bram')).toBeInTheDocument();
    });

    it('the find box narrows the feed to matching lines, marks them, and Esc clears', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedWhisperThread();

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);
      await screen.findByText('stretches languidly.');

      const find = screen.getByTestId('feed-find');
      await user.type(find, 'fountain');
      await waitFor(() => {
        expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      });
      const mark = screen.getByText('fountain', { selector: 'mark' });
      expect(mark).toHaveAttribute('data-find-match');

      await user.type(find, 'zzz');
      expect(await screen.findByTestId('feed-find-empty')).toHaveTextContent('No matches.');

      await user.keyboard('{Escape}');
      expect(await screen.findByText('stretches languidly.')).toBeInTheDocument();
      expect(screen.getByText('meet me by the fountain at midnight.')).toBeInTheDocument();
      expect(find).toHaveValue('');
    });
  });

  // ---------------------------------------------------------------------------
  // Dreamspace takeover (#3003): the Room tab renders DreamspacePanel instead of
  // FocusPanel whenever the active character is dreamside.
  // ---------------------------------------------------------------------------

  describe('answering a line (#5778)', () => {
    /** A line somebody else wrote in the running scene. */
    function seedLine(id: number, content: string, extra: Partial<InteractionWsPayload>) {
      dispatch(
        addSceneInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id,
            persona: { id: 9, name: 'Hobb', thumbnail_url: '' },
            content,
            mode: 'pose',
            timestamp: `2026-01-01T00:0${id}:00Z`,
            scene_id: 100,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [],
            target_persona_ids: [],
            ...extra,
          },
        })
      );
    }

    async function reply(content: string) {
      const user = userEvent.setup();
      // The conversation list quotes the line too, so take the one inside a pose.
      const unit = (await screen.findAllByText(content))
        .map((line) => line.closest<HTMLElement>('[data-testid="pose-unit"]'))
        .find((found) => found !== null)!;
      await user.click(within(within(unit).getByTestId('pose-avatar')).getByRole('button'));
      await user.click(await screen.findByRole('menuitem', { name: 'Reply' }));
      return user;
    }

    it('a whisper that is itself an answer is whispered back, never posed', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedLine(3, 'Which stone.', {
        mode: 'whisper',
        receiver_persona_ids: [7],
        target_persona_ids: [7],
        thread_id: 'whisper-thread',
      });
      renderWithProviders(<GamePage />);
      await reply('Which stone.');

      expect(screen.getByTestId('reply-context')).toHaveTextContent('Which stone.');
      expect(screen.getByText('Whisper to Hobb')).toBeInTheDocument();
      // With the answer dropped, the box still speaks to the same person.
      fireEvent.click(screen.getByRole('button', { name: 'Cancel reply' }));
      expect(screen.getByText('Whisper to Hobb')).toBeInTheDocument();
    });

    it('picking another conversation drops the answer', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedLine(3, 'Which stone.', { mode: 'whisper', receiver_persona_ids: [7] });
      renderWithProviders(<GamePage />);
      const user = await reply('Which stone.');
      await user.click(within(screen.getByLabelText('Conversations')).getByText('All'));
      expect(screen.queryByTestId('reply-context')).not.toBeInTheDocument();
      expect(screen.getByText('Pose in The Grand Ballroom')).toBeInTheDocument();
    });

    it('a line of a fight is answered to the room', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedLine(3, 'The blow splits the shield.', {
        mode: 'outcome',
        persona: { id: 99, name: 'Narrator', thumbnail_url: '' },
        target_persona_ids: [7],
      });
      const user = userEvent.setup();
      renderWithProviders(<GamePage />);
      await user.click(await screen.findByRole('button', { name: 'Answer this' }));

      expect(screen.getByTestId('reply-context')).toHaveTextContent('The blow splits the shield.');
      expect(screen.getByText('Pose in The Grand Ballroom')).toBeInTheDocument();
      expect(screen.queryByTestId('tag-refusal')).not.toBeInTheDocument();
    });
  });

  describe('dreamspace takeover (#3003)', () => {
    it('renders DreamspacePanel in the Room tab when the active character is dreamside', () => {
      dispatch(setAccount(mockAccount));
      dispatch(startSession(ACTIVE_NAME));
      mockUseDreamState.mockReturnValue({
        data: {
          is_dreamside: true,
          dream_room: null,
          co_dreamers: [],
          dreamwalk_host: null,
          dreamwalk_candidates: [],
          can_descend: false,
          descent_name: '',
          can_ascend: false,
          wake_blocked: false,
        },
        isLoading: false,
      });

      renderWithProviders(<GamePage />);

      expect(screen.getByTestId('dreamspace-panel')).toBeInTheDocument();
      expect(screen.queryByText(/no location data available/i)).not.toBeInTheDocument();
    });

    it('keeps FocusPanel/RoomPanel mounted for every other state', () => {
      dispatch(setAccount(mockAccount));
      dispatch(startSession(ACTIVE_NAME));
      // Default mock from beforeEach: data undefined (not dreaming).

      renderWithProviders(<GamePage />);

      expect(screen.queryByTestId('dreamspace-panel')).not.toBeInTheDocument();
      expect(screen.getByText(/location not confirmed yet/i)).toBeInTheDocument();
    });

    // Review finding 2: GamePage stays mounted across a sleep/knockout
    // transition, and DreamspacePanel (the only prior invalidator of
    // dreamKeys) isn't mounted until AFTER the takeover already happened —
    // so nothing ever refetched and the panel never swapped on entry. This
    // proves the fix: GamePage itself now subscribes to the action-result
    // bus (mirroring DreamspacePanel's own subscription) and invalidates the
    // active character's dream-state query on every action result, the same
    // trigger that already drove the (working) exit transition.
    it('invalidates the active character dream-state query on the next action result', () => {
      dispatch(setAccount(mockAccount));
      dispatch(startSession(ACTIVE_NAME));
      // Default mock from beforeEach: data undefined (not dreaming) — the
      // FocusPanel-mounted state the transition starts from.

      renderWithProviders(<GamePage />);
      expect(screen.queryByTestId('dreamspace-panel')).not.toBeInTheDocument();

      const invalidateSpy = vi.spyOn(QueryClient.prototype, 'invalidateQueries');

      // The server has no dedicated "you fell asleep" push; the actual swap
      // is React Query's job once invalidated (already proven above and in
      // DreamspacePanel.test.tsx) — what this test proves is that GamePage
      // asks for that refetch, on the right query key, the moment ANY action
      // result arrives (self-dispatched sleep, a wake attempt, or any other
      // action fired while this trigger is armed).
      emitActionResult({ success: true, message: null, data: null });

      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: dreamKeys.state(rosterEntry.character_id),
      });

      invalidateSpy.mockRestore();
    });
  });

  // ---------------------------------------------------------------------------
  // Enter-the-world auto-start (#3412) — a durable selection with no live
  // session yet (reload hydration, or arriving via the header's docked chip)
  // auto-puppets on mount instead of requiring a manual click.
  // ---------------------------------------------------------------------------

  describe('Enter-the-world auto-start (#3412)', () => {
    it('auto-starts and connects a hydrated selection that has no session yet', async () => {
      dispatch(setAccount(mockAccount));
      // Reload-hydration shape: `active` set via `hydrateActiveCharacter`,
      // deliberately WITHOUT `startSession` — mirrors what `useAccountQuery`
      // actually dispatches, unlike this file's other tests which seed a
      // session directly.
      dispatch(hydrateActiveCharacter({ name: ACTIVE_NAME, entryId: rosterEntry.id }));

      renderWithProviders(<GamePage />);

      await waitFor(() => {
        expect(connectMock).toHaveBeenCalledWith(ACTIVE_NAME);
      });
      expect(store.getState().game.sessions[ACTIVE_NAME]).toBeDefined();
      expect(store.getState().game.active).toBe(ACTIVE_NAME);
    });

    it('does not re-start or reconnect a session that already exists', async () => {
      dispatch(setAccount(mockAccount));
      // A live session already exists (e.g. GameTopBar was used to switch
      // puppets) — the mount-path effect must leave it alone: no second
      // `connect()` call, and no `startSession` re-dispatch that would zero
      // its accumulated `unread` count.
      seedActiveSceneWithPose();

      renderWithProviders(<GamePage />);

      await screen.findByText('stretches languidly.');
      expect(connectMock).not.toHaveBeenCalled();
    });

    it('spends the auto-start once per mount: a later selection change never connects', async () => {
      dispatch(setAccount(mockAccount));
      dispatch(hydrateActiveCharacter({ name: ACTIVE_NAME, entryId: rosterEntry.id }));

      renderWithProviders(<GamePage />);

      await waitFor(() => {
        expect(connectMock).toHaveBeenCalledWith(ACTIVE_NAME);
      });
      connectMock.mockClear();

      // A selection change surfacing MID-MOUNT (cross-tab select arriving via
      // an account refetch, or a failed select POST reverting to the server
      // value) hydrates a new session-less name. The mount's one crossing is
      // already spent — connecting here would be selection summoning presence
      // (ADR-0241), so the effect must stay quiet and no session may appear.
      act(() => {
        store.dispatch(hydrateActiveCharacter({ name: 'Corvin', entryId: rosterEntry.id + 1 }));
      });

      expect(connectMock).not.toHaveBeenCalled();
      expect(store.getState().game.sessions['Corvin']).toBeUndefined();
      expect(store.getState().game.active).toBe('Corvin');
    });

    it('a mount that finds a live session also spends the crossing', async () => {
      dispatch(setAccount(mockAccount));
      // SPA re-nav shape: GamePage remounts while Redux still holds a live
      // session for the active character. No connect fires (existing-session
      // rule) — but the mount's one crossing must be SPENT anyway, or a later
      // cross-tab flip of `active` would slip past the guard and connect.
      seedActiveSceneWithPose();

      renderWithProviders(<GamePage />);

      await screen.findByText('stretches languidly.');
      expect(connectMock).not.toHaveBeenCalled();

      act(() => {
        store.dispatch(hydrateActiveCharacter({ name: 'Corvin', entryId: rosterEntry.id + 1 }));
      });

      expect(connectMock).not.toHaveBeenCalled();
      expect(store.getState().game.sessions['Corvin']).toBeUndefined();
    });

    it('does nothing when there is no selection at all', () => {
      dispatch(setAccount(mockAccount));
      // No hydration, no session — the logged-in-but-no-selection state.

      renderWithProviders(<GamePage />);

      expect(connectMock).not.toHaveBeenCalled();
      expect(store.getState().game.active).toBeNull();
    });
  });

  describe('historical reference query identity', () => {
    it('threads reference.timestamp through to fetchPlayContext, not just the pose id', async () => {
      dispatch(setAccount(mockAccount));

      renderWithProviders(<GamePage />, {
        initialEntries: [
          '/game?referenceKind=room&referenceKey=room&referencePose=42' +
            '&referenceTimestamp=2026-01-15T10%3A00%3A00.000Z',
        ],
      });

      await waitFor(() => {
        expect(fetchPlayContext).toHaveBeenCalledWith(
          expect.objectContaining({
            id: '42',
            timestamp: '2026-01-15T10:00:00.000Z',
          })
        );
      });
    });
  });

  describe('historical reference paging (#3751)', () => {
    const referenceUrl =
      '/game?referenceKind=scene&referenceKey=scene:100&referencePose=5' +
      '&referenceTimestamp=2026-01-15T10%3A05%3A00.000Z';
    const pose = (id: number, content: string) =>
      wsPayloadToInteraction({
        id,
        persona: { id: 7, name: 'Mirelle', thumbnail_url: '' },
        content,
        mode: 'pose',
        timestamp: `2026-01-15T10:0${id}:00Z`,
        scene_id: 100,
        place_id: null,
        place_name: null,
        receiver_persona_ids: [],
        target_persona_ids: [],
      });

    it('loads earlier and later passages with the server cursors, keeping what is already read', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      vi.mocked(fetchPlayContext)
        .mockResolvedValueOnce({
          results: [pose(5, 'The middle passage.')],
          before: 'cursor-before',
          after: 'cursor-after',
          threadId: null,
        })
        .mockResolvedValueOnce({
          results: [pose(3, 'An earlier passage.')],
          before: null,
          after: null,
          threadId: null,
        })
        .mockResolvedValueOnce({
          results: [pose(8, 'A later passage.')],
          before: null,
          after: null,
          threadId: null,
        });
      renderWithProviders(<GamePage />, { initialEntries: [referenceUrl] });
      const user = userEvent.setup();

      await screen.findByText('The middle passage.');
      await user.click(await screen.findByRole('button', { name: /load earlier history/i }));
      await screen.findByText('An earlier passage.');
      expect(fetchPlayContext).toHaveBeenLastCalledWith(
        expect.objectContaining({
          id: '5',
          conversation: 'scene:100',
          timestamp: '2026-01-15T10:05:00.000Z',
          before: 'cursor-before',
        })
      );
      await user.click(await screen.findByRole('button', { name: /load later history/i }));
      await screen.findByText('A later passage.');
      expect(fetchPlayContext).toHaveBeenLastCalledWith(
        expect.objectContaining({ id: '5', after: 'cursor-after' })
      );

      const text = document.body.textContent ?? '';
      expect(text.indexOf('An earlier passage.')).toBeLessThan(text.indexOf('The middle passage.'));
      expect(text.indexOf('The middle passage.')).toBeLessThan(text.indexOf('A later passage.'));
      // The ends are reached: neither control is left.
      expect(screen.queryByRole('button', { name: /load earlier history/i })).toBeNull();
      expect(screen.queryByRole('button', { name: /load later history/i })).toBeNull();
    });

    it('keeps the passage on screen when an earlier page fails and tries again from the button', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      vi.mocked(fetchPlayContext)
        .mockResolvedValueOnce({
          results: [pose(5, 'The middle passage.')],
          before: 'cursor-before',
          after: null,
          threadId: null,
        })
        .mockRejectedValueOnce(new Error('network down'))
        .mockResolvedValueOnce({
          results: [pose(3, 'An earlier passage.')],
          before: null,
          after: null,
          threadId: null,
        });
      renderWithProviders(<GamePage />, { initialEntries: [referenceUrl] });
      const user = userEvent.setup();

      await screen.findByText('The middle passage.');
      await user.click(await screen.findByRole('button', { name: /load earlier history/i }));
      await waitFor(() => expect(fetchPlayContext).toHaveBeenCalledTimes(2));

      expect(screen.getByText('The middle passage.')).toBeInTheDocument();
      await user.click(await screen.findByRole('button', { name: /load earlier history/i }));
      await screen.findByText('An earlier passage.');
      expect(screen.getByText('The middle passage.')).toBeInTheDocument();
    });
  });

  // ---------------------------------------------------------------------------
  // "Mark conversation read" wiring (#3759 review finding C1)
  // ---------------------------------------------------------------------------

  describe('mark conversation read wiring (#3759 review finding C1)', () => {
    it('sends the real server-format conversation ref ("scene:<id>"), not GameWindow\'s bare conversationKey, through the actual GameWindow -> ThreadedNarrativeReader wiring', async () => {
      // This is the test that would have caught the production bug: it
      // renders the REAL GameWindow (not a fixture handing the reader a
      // pre-built prop) and asserts what the wiring actually sends the
      // service call, not just that the call happened.
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      const markSpy = vi
        .spyOn(playQueries, 'markConversationRead')
        .mockResolvedValue({ marked: 0 });

      renderWithProviders(<GamePage />);
      const user = userEvent.setup();
      await user.click(await screen.findByRole('button', { name: /mark conversation read/i }));

      // seedActiveSceneWithPose() sets the active scene's id to 100 --
      // GameWindow must send "scene:100" (matching _conversation()'s own
      // format), never the bare "100" it uses for the localStorage
      // conversationKey.
      expect(markSpy).toHaveBeenCalledWith('scene:100', expect.any(String));

      markSpy.mockRestore();
    });
  });

  // ---------------------------------------------------------------------------
  // Return to live restores the prior live reading position (#3759 Decision #5)
  // ---------------------------------------------------------------------------

  describe('return to live', () => {
    it('flips the reader back out of read-only mode on the same instance, not a remount (Decision #5 precondition)', async () => {
      // The exact pixel-level anchor restoration this depends on is unit-
      // tested exhaustively in ThreadedNarrativeReader.test.tsx (readOnly
      // true->false transition). This test proves the WIRING precondition
      // that makes that mechanism reachable from GamePage: referencing a
      // pose inside the SAME live scene (scene:100, matching
      // seedActiveSceneWithPose's scene id) keeps `sceneFeed.sceneId` — and
      // therefore GameWindow's `key={sceneFeed.sceneId}` — unchanged across
      // the reference/live boundary, so clicking "Return to live" updates
      // props on the existing ThreadedNarrativeReader instance instead of
      // mounting a fresh one.
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();

      renderWithProviders(<GamePage />, {
        initialEntries: [
          '/game?referenceKind=scene&referenceKey=scene:100&referencePose=1' +
            '&referenceTimestamp=2026-01-01T00%3A00%3A00.000Z',
        ],
      });

      // In reference mode: the history banner is up, and the live pose's avatar
      // play menu (#4128) is off the page with the live feed (the mocked
      // reference page is empty, so no avatar renders at all here).
      await waitFor(() => {
        expect(screen.getByTestId('history-banner')).toBeInTheDocument();
      });
      expect(screen.queryByText('stretches languidly.')).not.toBeInTheDocument();
      expect(screen.queryByTestId('pose-avatar')).not.toBeInTheDocument();

      const user = userEvent.setup();
      await user.click(screen.getByRole('button', { name: /return to live/i }));

      // Back in live mode: the live pose is showing again and Reply is back
      // — readOnly flipped false on GameWindow's ThreadedNarrativeReader,
      // which is exactly the transition ThreadedNarrativeReader's own
      // return-to-live effect (Effect B) restores the prior anchor on.
      await waitFor(() => {
        expect(screen.queryByTestId('history-banner')).not.toBeInTheDocument();
      });
      expect(screen.getByText('stretches languidly.')).toBeInTheDocument();
      expect(
        within(screen.getAllByTestId('pose-avatar')[0]).getByRole('button')
      ).toBeInTheDocument();
    });
  });

  // ---------------------------------------------------------------------------
  // GameWindow.tsx's #2165 per-tab scroll memory vs #3759's anchor bypass
  // (review findings I2/I5)
  // ---------------------------------------------------------------------------

  describe('per-tab scroll memory vs anchor bypass (#3759 review findings I2/I5)', () => {
    it('keeps remembering the room tab scroll position after its first anchor-based visit, instead of being permanently disabled (#3759 review finding I2)', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      seedWhisperThread();
      // A persisted anchor for this scene, present from the very first
      // render -- this is what makes GameWindow.tsx's bypass condition
      // (`activeConvKey === 'room' && no per-tab entry yet && an anchor
      // exists`) true on this FIRST room visit.
      saveConversationAnchor(
        '100',
        {
          anchors: { threads: { poseId: '1', threadId: null, offsetPx: 0 }, chronological: null },
          expanded: [],
        },
        1
      );

      const user = userEvent.setup();
      renderWithProviders(<GamePage />);
      // #3759 Wave 9 fix-round-1 re-review: this fixture's poses carry no
      // `thread_id`, so they all render as un-replied "legacy" poses (I-5) --
      // plain, always-visible, no per-thread collapse state to fight. The
      // "Expand loaded threads" setup step this test used to need is now a
      // no-op with nothing to click, so it's been removed.

      const feedContainer = screen.getByTestId('feed-scroll-container');
      // jsdom has no layout engine, so scrollHeight/clientHeight default to
      // 0 -- handleFeedScroll's "is this near the bottom" check
      // (`scrollHeight - scrollTop - clientHeight < 8`) would then read as
      // true for ANY scrollTop, spuriously marking the feed "pinned" and
      // making a later, unrelated re-render snap back to the bottom. Real
      // dimensions make 300 genuinely NOT near the bottom, matching what a
      // real browser would compute.
      Object.defineProperty(feedContainer, 'scrollHeight', { value: 2000, configurable: true });
      Object.defineProperty(feedContainer, 'clientHeight', { value: 700, configurable: true });
      // Simulate the user scrolling the room feed to some specific spot —
      // handleFeedScroll records this under the 'room' key.
      feedContainer.scrollTop = 300;
      fireEvent.scroll(feedContainer);

      const sidebar = screen.getByLabelText('Conversations');
      const whisperButton = within(sidebar)
        .getByText(/whisper/i)
        .closest('button');
      await user.click(whisperButton as HTMLElement);
      const roomButton = within(sidebar).getByText('The Grand Ballroom').closest('button');
      await user.click(roomButton as HTMLElement);

      // On this SECOND visit to the room tab, a `saved` entry now exists
      // (recorded above), so GameWindow.tsx's normal #2165 per-tab-memory
      // path applies — not the anchor bypass (scoped to the FIRST visit
      // only), and not a fresh scroll-to-bottom. A pre-fix, overly broad
      // bypass ("any anchor exists for this scene" rather than "no `saved`
      // entry yet") would have ignored the remembered 300 here every time,
      // permanently disabling #2165's memory for the room tab the moment
      // any anchor was ever saved.
      expect(feedContainer.scrollTop).toBe(300);
    });

    it('never records a raw room-tab scroll position while reading a historical reference, so it cannot corrupt the position restored on Return to live (#3759 review finding I5)', async () => {
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();

      renderWithProviders(<GamePage />, {
        initialEntries: [
          '/game?referenceKind=scene&referenceKey=scene:100&referencePose=1' +
            '&referenceTimestamp=2026-01-01T00%3A00%3A00.000Z',
        ],
      });
      await waitFor(() => {
        expect(screen.getByTestId('history-banner')).toBeInTheDocument();
      });

      // Reference mode falls `activeConvKey` back to 'room' (`conversationTabs`
      // is undefined while referencing), so a scroll here targets the SAME
      // per-tab memory key the live room view reads from.
      const feedContainer = screen.getByTestId('feed-scroll-container');
      // Real dimensions (jsdom otherwise defaults scrollHeight/clientHeight
      // to 0, which makes ANY scrollTop spuriously read as "pinned near the
      // bottom" and would let an unrelated later pin-to-bottom re-render
      // reset scrollTop to 0 for a reason that has nothing to do with the
      // read-only guard this test is actually checking).
      Object.defineProperty(feedContainer, 'scrollHeight', { value: 2000, configurable: true });
      Object.defineProperty(feedContainer, 'clientHeight', { value: 700, configurable: true });
      feedContainer.scrollTop = 999;
      fireEvent.scroll(feedContainer);

      const user = userEvent.setup();
      await user.click(screen.getByRole('button', { name: /return to live/i }));

      // Without the read-only guard on handleFeedScroll, this 999 would have
      // been recorded under 'room' while browsing the reference, and
      // GameWindow's normal per-tab-memory path (no anchor exists in this
      // test, so its bypass never applies either) would restore exactly that
      // corrupted value here.
      expect(feedContainer.scrollTop).not.toBe(999);
    });
  });

  describe('the scene feed follows its newest line', () => {
    afterEach(() => {
      vi.unstubAllGlobals();
    });

    /** jsdom lays nothing out: report the heights a browser would, then let the observer see them. */
    function growFeed(feed: HTMLElement, observer: ResizeObserverStub, height: number): void {
      Object.defineProperty(feed, 'scrollHeight', { value: height, configurable: true });
      Object.defineProperty(feed, 'clientHeight', { value: 700, configurable: true });
      act(() => observer.resize());
    }

    it('stays at the bottom as the feed grows, and leaves a reader who scrolled up where they are', () => {
      const observer = stubResizeObserver();
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      renderWithProviders(<GamePage />);
      const feed = screen.getByTestId('feed-scroll-container');

      // Any growth counts, not only a new pose: a note, a row measured taller
      // than its estimate. The old effect watched the pose count alone.
      growFeed(feed, observer, 2000);
      expect(feed.scrollTop).toBe(2000);

      // The reader turns the wheel; a move with no input behind it is not theirs.
      fireEvent.wheel(feed);
      feed.scrollTop = 300;
      fireEvent.scroll(feed);
      growFeed(feed, observer, 2400);
      expect(feed.scrollTop).toBe(300);
    });

    it('keeps following when a pose arrives after the reader position was recorded (#5154)', () => {
      const observer = stubResizeObserver();
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      renderWithProviders(<GamePage />);
      const feed = screen.getByTestId('feed-scroll-container');
      growFeed(feed, observer, 2000);
      // The follow's own scroll event records 2000 as this conversation's offset.
      fireEvent.scroll(feed);

      // A pose arrives: the page renders again and the content is taller. The
      // rail's keys are a new array on that render; restoring the recorded
      // offset then would leave the reader short of the new end and unpinned. (jsdom
      // does not clamp scrollTop, so the growth has to exceed the container's
      // height for the recorded offset to read as away from the bottom.)
      Object.defineProperty(feed, 'scrollHeight', { value: 3000, configurable: true });
      dispatch(
        addSceneInteraction({
          character: ACTIVE_NAME,
          interaction: {
            id: 2,
            persona: { id: 9, name: 'Nyx', thumbnail_url: '' },
            content: 'counts on.',
            mode: 'pose',
            timestamp: '2026-01-01T00:01:00Z',
            scene_id: 100,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [],
            target_persona_ids: [],
          },
        })
      );
      act(() => observer.resize());

      expect(feed.scrollTop).toBe(3000);
    });

    it('does not pull a reader off the reading position the room tab restores', () => {
      const observer = stubResizeObserver();
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      saveConversationAnchor(
        '100',
        {
          anchors: { threads: { poseId: '1', threadId: null, offsetPx: 0 }, chronological: null },
          expanded: [],
        },
        1
      );
      renderWithProviders(<GamePage />);
      const feed = screen.getByTestId('feed-scroll-container');
      const restored = feed.scrollTop;

      growFeed(feed, observer, 2000);

      expect(feed.scrollTop).toBe(restored);
    });

    it('does not follow while a historical reference is being read', async () => {
      const observer = stubResizeObserver();
      dispatch(setAccount(mockAccount));
      seedActiveSceneWithPose();
      renderWithProviders(<GamePage />, {
        initialEntries: [
          '/game?referenceKind=scene&referenceKey=scene:100&referencePose=1' +
            '&referenceTimestamp=2026-01-01T00%3A00%3A00.000Z',
        ],
      });
      await waitFor(() => {
        expect(screen.getByTestId('history-banner')).toBeInTheDocument();
      });
      const feed = screen.getByTestId('feed-scroll-container');

      growFeed(feed, observer, 2000);

      expect(feed.scrollTop).toBe(0);
    });
  });

  describe('NPC offers with no selected character (#4418)', () => {
    afterEach(async () => {
      npcOffers.current = [];
      const { useMyRosterEntriesQuery } = await import('@/roster/queries');
      vi.mocked(useMyRosterEntriesQuery).mockImplementation(
        () =>
          ({
            data: [rosterEntry, rosterEntry2],
            isLoading: false,
            isError: false,
          }) as unknown as ReturnType<typeof useMyRosterEntriesQuery>
      );
    });

    it('shows an offer card although no character is selected', async () => {
      npcOffers.current = [
        {
          loan_id: 5,
          roster_entry_id: 13,
          name: 'Sergeant Mira',
          thumbnail_url: null,
          scene_id: 3,
          scene_title: 'Scene at Low Gate',
          offered_by_name: 'Ravenna',
          notes_for_player: 'She distrusts the Guild.',
        },
      ];
      dispatch(setAccount(mockAccount));
      dispatch(hydrateActiveCharacter(null));

      renderWithProviders(<GamePage />);

      expect(await screen.findByTestId('npc-offer-card')).toHaveTextContent(
        'Sergeant Mira, offered by Ravenna'
      );
    });

    it('answers an offer as the account own character while a lent NPC tab is active', async () => {
      answerDispatch.mockResolvedValue({ success: true, message: 'Done.' });
      const mira: MyRosterEntry = {
        ...rosterEntry2,
        id: 9,
        name: 'Sergeant Mira',
        character_id: 99,
        roster_type: 'NPC',
        is_story_npc: true,
        loan: { id: 7, scene_title: 'Low Gate', offered_by_name: 'Ravenna' },
      };
      const { useMyRosterEntriesQuery } = await import('@/roster/queries');
      vi.mocked(useMyRosterEntriesQuery).mockReturnValue({
        data: [mira, rosterEntry],
        isLoading: false,
        isError: false,
      } as unknown as ReturnType<typeof useMyRosterEntriesQuery>);
      npcOffers.current = [
        {
          loan_id: 5,
          roster_entry_id: 13,
          name: 'Captain Vael',
          thumbnail_url: null,
          scene_id: 3,
          scene_title: 'Scene at Low Gate',
          offered_by_name: 'Ravenna',
          notes_for_player: '',
        },
      ];
      dispatch(setAccount(mockAccount));
      dispatch(hydrateActiveCharacter({ name: 'Sergeant Mira', entryId: 9 }));

      renderWithProviders(<GamePage />);
      await userEvent.click(await screen.findByRole('button', { name: 'Accept' }));

      await waitFor(() => expect(answerDispatch).toHaveBeenCalled());
      expect(answerDispatch.mock.calls[0][0]).toBe(rosterEntry.character_id);
      expect(answerDispatch.mock.calls[0][1]).toMatchObject({
        ref: { backend: 'registry', registry_key: 'answer_npc_loan' },
        kwargs: { loan_id: 5, accept: true },
      });
    });
  });
});
