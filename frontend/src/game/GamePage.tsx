import { poseReceiptKey } from '@/scenes/sceneFeedCache';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ComponentProps, ReactNode } from 'react';
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query';
import { GameLayout } from './components/GameLayout';
import { GameTopBar } from './components/GameTopBar';
import { GameWindow } from './components/GameWindow';
import { CharacterCardDrawer } from './components/CharacterCardDrawer';
import { PlaySidebar, type SidebarMode } from './components/PlaySidebar';
import { ChannelsPanel } from '@/channels/components/ChannelsPanel';
import type { JoinedChannel } from '@/channels/types';
import { isFeedChannel, useChannelFeedNotes } from '@/channels/feedLines';
import {
  useChannelUnreadTotal,
  useChannelsQuery,
  useMarkChannelRead,
  useOpenLaneRegistration,
} from '@/channels/queries';
import { fetchPlayContext, fetchPlayPoses, PlayFetchError } from './playQueries';
import type { PlayPage } from './playTypes';
import { FocusPanel } from './components/FocusPanel';
import { SidebarTabPanel } from './components/SidebarTabPanel';
import { DreamspacePanel } from '@/dreams/components/DreamspacePanel';
import { dreamKeys, useDreamState } from '@/dreams/queries';
import { useActionResult } from '@/hooks/actionResultBus';
import type { ActionResultPayload } from '@/hooks/types';
import { CityMapPanel } from '@/directions/CityMapPanel';
import { PresencePanel } from './components/PresencePanel';
import { CeremonyRoomCard } from '@/ceremonies/CeremonyRoomCard';
import { EventsSidebarPanel } from '@/events/components/EventsSidebarPanel';
import { useEncounterForScene, combatKeys } from '@/combat/queries';
import { CombatRail } from '@/combat/components/CombatRail';
import { KindledResonancesPanel } from '@/magic/components/KindledResonancesPanel';
import { OwnConditionsPanel } from '@/conditions/components/OwnConditionsPanel';
import { CombatMainMap } from '@/combat/components/CombatMainMap';
import { CombatPickProvider } from '@/combat/CombatPickContext';
import { useBattleForSceneQuery } from '@/battles/queries';
import { StoryTray } from '@/missions/components/StoryTray';
import { useJournal } from '@/missions/queries';
import { JournalTab } from '@/journals/components/JournalTab';
import { StatusPanel } from '@/status/components/StatusPanel';
import { InventorySidebarPanel } from '@/inventory/components/InventorySidebarPanel';
import { VoyagePanel } from '@/travel/components/VoyagePanel';
import { actingPersonaId, isStoryNpc } from '@/roster/persona';
import type { MyRosterEntry } from '@/roster/types';
import { useMyRosterEntriesQuery } from '@/roster/queries';
import { useFocusStack, type FocusEntry } from '@/inventory/hooks/useFocusStack';
import { Link, useSearchParams } from 'react-router-dom';
import { useAccount } from '@/store/hooks';
import { useAppSelector, useAppDispatch } from '@/store/hooks';
import type { AppDispatch, RootState } from '@/store/store';
import { useStore } from 'react-redux';
import { saveBeforeSocket, unsavedEntryId } from '@/store/switchTabCharacter';
import { useGameSocket } from '@/hooks/useGameSocket';
import { useWakeResume } from './hooks/useWakeResume';
import {
  markThreadSeen,
  setSceneBaseline,
  setActiveThreadTab,
  startSession,
  minimizeFeedItems,
  dismissFeedItems,
  restoreAllFeed,
  restoreDismissedFeed,
} from '@/store/gameSlice';
import { useSceneInteractions, wsPayloadToInteraction } from '@/scenes/hooks/useSceneInteractions';
import { useViewerPersonaIds } from '@/checks/useViewerPersonaIds';
import { useRoomPeople } from '@/scenes/hooks/useRoomPeople';
import { useThreading, getThreadKey } from '@/scenes/hooks/useThreading';
import { ConversationRail, type RailPersonActions } from './components/ConversationRail';
import { usePlayPreferences } from './playPreferences';
import {
  allRailRows,
  buildRailRows,
  channelRowKey,
  isChannelRowKey,
  isPageRowKey,
  pageRowKey,
} from './railRows';
import { feedItemKey } from './feedChips';
import { normalizeFind } from './feedFind';
import type { FeedNote, InteractionWsPayload } from '@/hooks/types';
import {
  channelRowComposerMode,
  replyComposerMode,
  tabKeyToComposerMode,
} from '@/scenes/hooks/threadToComposerMode';
import { usePendingUnlinkedActions } from '@/scenes/hooks/usePendingUnlinkedActions';
import { NpcOfferCard } from '@/gm/npcs/NpcOfferCard';
import { NpcNotesCard } from '@/gm/npcs/NpcNotesCard';
import { NpcResponseCard } from '@/gm/npcs/NpcResponseCard';
import { pendingNpcResponse, poseCarryingAction } from '@/gm/npcs/pendingNpcResponse';
import { useNpcOffersQuery } from '@/gm/npcs/queries';
import { useLoanEndFallback } from '@/gm/npcs/useLoanEndFallback';
import { ConsentPrompt } from '@/scenes/components/ConsentPrompt';
import { CheckCallPromptCard } from '@/scenes/components/CheckCallPromptCard';
import { NudgeConsentPrompt } from '@/conditions/NudgeConsentPrompt';
import { AnimaRitualEndorsementCard } from '@/magic/components/AnimaRitualEndorsementCard';
import { TradeWindow } from '@/trade';
import { PlaceBar } from '@/scenes/components/PlaceBar';
import { TavernGameWidget } from '@/scenes/components/TavernGameWidget';
import { SpeakerQueueBar } from '@/scenes/components/SpeakerQueueBar';
import { ActionPanel } from '@/scenes/components/ActionPanel';
import { PendingActionAttachments } from '@/scenes/components/PendingActionAttachments';
import { fetchPlaces } from '@/scenes/actionQueries';
import { useAttachedAction } from '@/scenes/attachedActionRequest';
import { fetchScene } from '@/scenes/queries';
import { loginAddress } from '@/lib/siteAddress';
import { useDetachedActionIds } from '@/scenes/useDetachedActionIds';
import type { Interaction, SceneDetail } from '@/scenes/types';
import { newestId } from '@/scenes/arrivalOrder';
import type { PoseUnitAvatarClickPersona } from '@/scenes/components/PoseUnit';
import { PersonaCardContext } from './persona-menu/PersonaCardContext';
import type { ComposerMode } from './components/CommandInput';

const DEFAULT_ROOM_ENTRY: FocusEntry = {
  kind: 'room',
  room: null,
  sceneSummary: null,
};

// Stable empty-object reference so `useThreading`'s memo doesn't see a "changed"
// lastSeenByThread on every render when there's no active session yet (#2156).
const EMPTY_THREAD_LAST_SEEN: Record<string, number> = {};
// Stable empty-array references — same reasoning as EMPTY_THREAD_LAST_SEEN.
const EMPTY_AMBIENT: InteractionWsPayload[] = [];
const EMPTY_NOTES: FeedNote[] = [];
const EMPTY_CHANNELS: JoinedChannel[] = [];

/**
 * Derive the tab label from the current focus entry, falling back to the
 * room name (or "Room" when there's no active session yet).
 */
function deriveRoomTabLabel(focus: FocusEntry, roomName: string | undefined): string {
  switch (focus.kind) {
    case 'room':
      return roomName ?? focus.room?.name ?? 'Room';
    case 'character':
      return focus.character.name;
    case 'item':
      return focus.item.name;
    default:
      return 'Room';
  }
}

/** The composer mode All resets to when it is selected. */
function roomComposerMode(roomName: string): ComposerMode {
  return { command: 'pose', targets: [], label: `Pose in ${roomName}` };
}

/** The feed props GameWindow takes, present only when we are inside a scene. */
function sceneFeedProps(
  sceneId: string | undefined,
  interactions: ComponentProps<typeof GameWindow>['sceneFeed'] extends infer T
    ? T extends { interactions: infer I }
      ? I
      : never
    : never,
  hasNextPage: boolean,
  fetchNextPage: () => void,
  later?: { hasLaterPage: boolean; fetchLaterPage: () => void }
): ComponentProps<typeof GameWindow>['sceneFeed'] {
  if (!sceneId) return undefined;
  return { sceneId, interactions, hasNextPage, fetchNextPage, ...later };
}

/** How the composer labels the speaker, when a character is assumed. */
function speakingAsProps(
  entry: { name: string; profile_picture_url?: string | null } | null
): ComponentProps<typeof GameWindow>['speakingAs'] {
  if (!entry) return undefined;
  return { name: entry.name, thumbnailUrl: entry.profile_picture_url ?? null };
}

/** The three widgets that only exist while standing in a place. */
function placeWidgets(
  placesRoomId: string | null | undefined,
  character: string | null,
  currentPlaceId: number | null,
  actorId: number | null,
  accountId: number
) {
  if (!placesRoomId || !character) return {};
  return {
    placeBar: (
      <PlaceBar
        // A refusal belongs to one room and one character (#5774).
        key={`${character}-${placesRoomId}`}
        sceneId={placesRoomId}
        character={character}
        currentPlaceId={currentPlaceId}
        actorId={actorId}
        accountId={accountId}
      />
    ),
    tavernGameWidget: <TavernGameWidget roomId={placesRoomId} />,
    speakerQueueBar: <SpeakerQueueBar roomId={placesRoomId} />,
  };
}

interface GameRightSidebarProps {
  accountId: number;
  roomTabLabel: string;
  isDreaming: boolean;
  activeCharacterId: number | null;
  active: string | null;
  focus: ComponentProps<typeof FocusPanel>['focus'];
  roomData: ComponentProps<typeof FocusPanel>['roomData'];
  sceneData: ComponentProps<typeof FocusPanel>['sceneData'];
  hasActiveEncounter: boolean;
  hasActiveBattle: boolean;
  showCombatRail: boolean;
  /** The player asked for the fight, which stands below the whole room panel. */
  combatAsked: boolean;
  onCombatShown: () => void;
  railEncounterId: number;
  combatSceneDetail?: SceneDetail;
  onDismissOutcome: () => void;
  activeTab: string;
  onTabChange: (tab: string) => void;
}

interface InViewWhenAskedProps {
  asked: boolean;
  onShown: () => void;
  children: ReactNode;
}

/** Scrolls to its contents once each time the player asks for them. */
function InViewWhenAsked({ asked, onShown, children }: InViewWhenAskedProps) {
  const contents = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!asked) return;
    contents.current?.scrollIntoView({ block: 'start' });
    onShown();
  }, [asked, onShown]);
  return <div ref={contents}>{children}</div>;
}

/** The right-hand tab rail: room/focus, stories, events, presence, sheet panels. */
function GameRightSidebar({
  accountId,
  roomTabLabel,
  isDreaming,
  activeCharacterId,
  active,
  focus,
  roomData,
  sceneData,
  hasActiveEncounter,
  hasActiveBattle,
  showCombatRail,
  combatAsked,
  onCombatShown,
  railEncounterId,
  combatSceneDetail,
  onDismissOutcome,
  activeTab,
  onTabChange,
}: GameRightSidebarProps) {
  const inRoomView = focus.current.kind === 'room';
  const { data: journal } = useJournal({ poll: false });
  const openStories = (journal?.results ?? []).filter((entry) => entry.status === 'active').length;
  return (
    <SidebarTabPanel
      openStories={openStories}
      activeTab={activeTab}
      onTabChange={onTabChange}
      roomTabLabel={roomTabLabel}
      roomPanel={
        isDreaming && activeCharacterId && active ? (
          <DreamspacePanel characterId={activeCharacterId} characterName={active} />
        ) : (
          <>
            <FocusPanel
              focus={focus}
              accountId={accountId}
              roomCharacter={active}
              roomData={roomData}
              sceneData={sceneData}
              hasActiveEncounter={hasActiveEncounter}
              hasActiveBattle={hasActiveBattle}
            />
            {/* #5124 Your resonances: in a scene with no fight rail (the rail carries its own),
                and never under another person or a thing in focus (#6054). */}
            {sceneData && inRoomView && !showCombatRail && activeCharacterId && (
              <div className="mt-2">
                <KindledResonancesPanel
                  characterSheetId={activeCharacterId}
                  refreshKey={roomData?.id ?? null}
                />
              </div>
            )}
            {/* #3771 Your conditions, with or without a scene: a place lays them on arrival.
                The combat rail's turn lists them itself. */}
            {inRoomView && !showCombatRail && activeCharacterId && (
              <div className="mt-2">
                <OwnConditionsPanel
                  characterId={activeCharacterId}
                  refreshKey={roomData?.id ?? null}
                />
              </div>
            )}
            {sceneData && showCombatRail && (
              <InViewWhenAsked asked={combatAsked} onShown={onCombatShown}>
                <CombatRail
                  sceneId={sceneData.id}
                  encounterId={railEncounterId}
                  viewerCanGm={combatSceneDetail?.viewer_can_gm ?? false}
                  scene={combatSceneDetail}
                  onDismissOutcome={onDismissOutcome}
                />
              </InViewWhenAsked>
            )}
          </>
        )
      }
      storiesPanel={<StoryTray roomKey={roomData?.name ?? 'nowhere'} />}
      eventsPanel={
        <>
          <CeremonyRoomCard roomId={roomData ? String(roomData.id) : undefined} />
          <EventsSidebarPanel />
        </>
      }
      presencePanel={<PresencePanel roomId={roomData?.id ?? null} />}
      mapPanel={
        <CityMapPanel
          characterId={activeCharacterId}
          roomId={roomData?.id ?? null}
          areaId={roomData?.area_id ?? null}
          directions={roomData?.directions ?? null}
        />
      }
      statusPanel={
        activeCharacterId ? (
          <StatusPanel characterId={activeCharacterId} characterName={active ?? undefined} />
        ) : undefined
      }
      inventoryPanel={
        activeCharacterId ? <InventorySidebarPanel characterId={activeCharacterId} /> : undefined
      }
      journalPanel={<JournalTab />}
      travelPanel={activeCharacterId ? <VoyagePanel characterId={activeCharacterId} /> : undefined}
    />
  );
}

/** Start the selected session once when the game page first mounts. */
function useAutoStartSession(
  active: string | null,
  sessions: Record<string, unknown>,
  dispatch: AppDispatch,
  connect: (name: string) => Promise<unknown>
): void {
  const store = useStore<RootState>();
  const autoStartSpent = useRef(false);
  const hasActiveSession = active ? Boolean(sessions[active]) : false;
  useEffect(() => {
    if (!active || autoStartSpent.current) return;
    autoStartSpent.current = true;
    if (hasActiveSession) return;
    dispatch(startSession(active));
    const open = () => void connect(active).catch(() => {});
    // #5844: login puts the socket on the saved character, so it has to be this one.
    const { auth } = store.getState();
    const entryId = unsavedEntryId(auth.account, active);
    if (entryId === undefined) {
      open();
      return;
    }
    void saveBeforeSocket(entryId).then(() => {
      // The player may have left the world while the save was out.
      if (store.getState().game.sessions[active]) open();
    });
  }, [active, hasActiveSession, dispatch, connect, store]);
}

interface SceneThreadStateSyncArgs {
  sceneId: string | undefined;
  active: string | null;
  sceneBaselineId: number | null | undefined;
  allInteractions: Interaction[];
  /** The quiet room's interactions (#4129): their rows are read the same way. */
  ambientInteractions: Interaction[];
  activeThreadTab: string | null;
  resetForNewScene: () => void;
  setComposerMode: (mode: undefined) => void;
  setReplyTarget: (target: Interaction | null) => void;
  dispatch: AppDispatch;
}

/** Keep scene baselines, thread filters, composer state, and read cursors in sync. */
function useSceneThreadStateSync({
  sceneId,
  active,
  sceneBaselineId,
  allInteractions,
  ambientInteractions,
  activeThreadTab,
  resetForNewScene,
  setComposerMode,
  setReplyTarget,
  dispatch,
}: SceneThreadStateSyncArgs): void {
  useEffect(() => {
    if (!sceneId || !active || sceneBaselineId != null) return;
    const maxId = newestId(allInteractions.map((interaction) => Number(interaction.id)));
    dispatch(setSceneBaseline({ character: active, baselineId: maxId ?? 0 }));
  }, [sceneId, active, sceneBaselineId, allInteractions, dispatch]);

  useEffect(() => {
    resetForNewScene();
  }, [active, sceneId, resetForNewScene]);

  useEffect(() => {
    setComposerMode(undefined);
    setReplyTarget(null);
  }, [active, sceneId, setComposerMode, setReplyTarget]);

  // The filter chips, pages and temporary lines still use local selection
  // marks. The rail ignores those marks for saved poses (#5494).
  useEffect(() => {
    if (!active || document.visibilityState === 'hidden') return;
    const seenKey = activeThreadTab ?? 'room';
    let maxId: number | undefined;
    if (isPageRowKey(seenKey)) {
      maxId = Date.now();
    } else {
      maxId = newestId(
        [...allInteractions, ...ambientInteractions]
          .filter((interaction) => getThreadKey(interaction) === seenKey)
          .map((interaction) => Number(interaction.id))
      );
    }
    if (maxId === undefined) return;
    const timer = window.setTimeout(() => {
      if (document.visibilityState !== 'hidden') {
        dispatch(markThreadSeen({ character: active, threadKey: seenKey, interactionId: maxId }));
      }
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [sceneId, active, allInteractions, ambientInteractions, activeThreadTab, dispatch]);
}

interface NpcPlayCardsProps {
  activeEntry: MyRosterEntry | null;
  interactions: Interaction[];
  onPoseAs: (interaction: Interaction) => void;
}

/**
 * The Guide's play cards (#4418): offers waiting for an answer, the GM's notes for
 * the NPC being played, and the latest action aimed at that NPC with no reply yet.
 */
function NpcPlayCards({ activeEntry, interactions, onPoseAs }: NpcPlayCardsProps) {
  const { data: offers = [] } = useNpcOffersQuery();
  const { data: characters = [] } = useMyRosterEntriesQuery();
  // Offers are the account's, not a character's: they show with no character selected, and
  // the answer goes out as the account's own PC, never as a lent NPC (the server refuses).
  const actor = characters.find((c) => !isStoryNpc(c)) ?? null;
  const isNpc = isStoryNpc(activeEntry);
  const npcPersonaId = isNpc ? actingPersonaId(activeEntry) : null;
  const pending = useMemo(
    () => (npcPersonaId === null ? null : pendingNpcResponse(interactions, npcPersonaId)),
    [interactions, npcPersonaId]
  );

  if (!actor) return null;
  if (offers.length === 0 && !isNpc) return null;
  return (
    <div className="space-y-2 border-b p-2">
      {offers.map((offer) => (
        <NpcOfferCard key={offer.loan_id} loan={offer} characterId={actor.character_id} />
      ))}
      {isNpc && activeEntry && <NpcNotesCard entry={activeEntry} />}
      {pending && activeEntry && (
        <NpcResponseCard
          interaction={pending}
          excerpt={poseCarryingAction(interactions, pending)}
          npcName={activeEntry.name}
          onPoseAs={onPoseAs}
        />
      )}
    </div>
  );
}

interface GameCenterProps {
  sceneId?: string;
  accountId: number;
  /** The active character's pk, for the nudges held for her answer (#5347). */
  characterId: number | null;
  gameWindow: ComponentProps<typeof GameWindow>;
  /** Who the character sees in the room, for the trade window (#5758); null until known. */
  present: ComponentProps<typeof TradeWindow>['present'];
  /** The encounter whose battle map leads the center column while a fight is on (#4670). */
  mapEncounterId?: number;
}

function GameCenter({
  sceneId,
  accountId,
  characterId,
  gameWindow,
  present,
  mapEncounterId,
}: GameCenterProps) {
  return (
    <>
      <NudgeConsentPrompt characterId={characterId} />
      <TradeWindow characterId={characterId} present={present} />
      {sceneId && <ConsentPrompt sceneId={sceneId} />}
      {sceneId && <CheckCallPromptCard />}
      {sceneId && <AnimaRitualEndorsementCard sceneId={sceneId} />}
      {sceneId && mapEncounterId ? (
        <CombatMainMap sceneId={Number(sceneId)} encounterId={mapEncounterId} yieldsHeight />
      ) : null}
      <GameWindow {...gameWindow} draftScopePrefix={`account:${accountId}`} />
      {sceneId && <ActionPanel sceneId={sceneId} />}
    </>
  );
}

/** The cursor that asks for the page before or after the ones a reference has loaded. */
interface ReferencePageParam {
  before?: string;
  after?: string;
}

/** Keep the historical reader and browser navigation in sync. */
function usePlayReference() {
  const [searchParams, setSearchParams] = useSearchParams();
  // The address bar holds the conversation's key and never its title, so the titles opened
  // here are kept by key. A link opened fresh has none, and the banner then names no title:
  // the key ("scene:412") is not a name a player knows.
  const titles = useRef(new Map<string, string>());
  const [reference, setReference] = useState<{
    kind: string;
    key: string;
    title: string;
    poseId?: string;
    timestamp?: string;
  } | null>(() => {
    const kind = searchParams.get('referenceKind');
    const key = searchParams.get('referenceKey');
    return kind && key
      ? {
          kind,
          key,
          title: searchParams.get('referenceTitle') ?? '',
          poseId: searchParams.get('referencePose') ?? undefined,
          timestamp: searchParams.get('referenceTimestamp') ?? undefined,
        }
      : null;
  });
  // React Router updates searchParams on browser back/forward. Keep the
  // historical reader synchronized with that URL rather than only its opener.
  useEffect(() => {
    const kind = searchParams.get('referenceKind');
    const key = searchParams.get('referenceKey');
    setReference(
      kind && key
        ? {
            kind,
            key,
            title: searchParams.get('referenceTitle') ?? titles.current.get(key) ?? '',
            poseId: searchParams.get('referencePose') ?? undefined,
            timestamp: searchParams.get('referenceTimestamp') ?? undefined,
          }
        : null
    );
  }, [searchParams]);

  const openReference = useCallback(
    (next: { kind: string; key: string; title: string; poseId?: string; timestamp?: string }) => {
      titles.current.set(next.key, next.title);
      setReference(next);
      setSearchParams((current) => {
        const params = new URLSearchParams(current);
        params.set('referenceKind', next.kind);
        params.set('referenceKey', next.key);
        if (next.poseId) params.set('referencePose', next.poseId);
        else params.delete('referencePose');
        if (next.timestamp) params.set('referenceTimestamp', next.timestamp);
        else params.delete('referenceTimestamp');
        params.delete('referenceTitle');
        return params;
      });
    },
    [setSearchParams]
  );
  const returnToLive = useCallback(() => {
    setReference(null);
    setSearchParams((current) => {
      const params = new URLSearchParams(current);
      params.delete('referenceKind');
      params.delete('referenceKey');
      params.delete('referencePose');
      params.delete('referenceTimestamp');
      params.delete('referenceTitle');
      return params;
    });
  }, [setSearchParams]);
  const referenceSceneId = reference?.key.startsWith('scene:') ? reference.key.slice(6) : undefined;
  const {
    data: referencePages,
    error: referenceError,
    isPending: referenceLoading,
    refetch: refetchReference,
    hasPreviousPage: hasEarlierPage,
    fetchPreviousPage: fetchEarlierPage,
    hasNextPage: hasLaterPage,
    fetchNextPage: fetchLaterPage,
  } = useInfiniteQuery({
    queryKey: [
      'play-reference',
      reference?.kind,
      reference?.key,
      reference?.poseId,
      reference?.timestamp,
    ],
    // The first page is the passage around the target (or the latest page of the
    // conversation); each cursor the server returns pages one step further away. Every
    // later request repeats the first one's filters, because the server binds a cursor
    // to them.
    initialPageParam: {} as ReferencePageParam,
    queryFn: ({ pageParam }): Promise<PlayPage<Interaction>> =>
      reference?.poseId
        ? fetchPlayContext({
            id: reference.poseId,
            scene: referenceSceneId,
            timestamp: reference.timestamp,
            conversation: reference.key,
            from: reference.timestamp
              ? (() => {
                  const start = new Date(reference.timestamp);
                  start.setDate(start.getDate() - 90);
                  return start.toISOString();
                })()
              : undefined,
            ...pageParam,
          }).then((context) => ({
            results: context.results,
            before: context.before,
            after: context.after,
            snapshot: new Date().toISOString(),
          }))
        : fetchPlayPoses({ scene: referenceSceneId, conversation: reference?.key, ...pageParam }),
    getPreviousPageParam: (firstPage): ReferencePageParam | undefined =>
      firstPage.before ? { before: firstPage.before } : undefined,
    getNextPageParam: (lastPage): ReferencePageParam | undefined =>
      lastPage.after ? { after: lastPage.after } : undefined,
    enabled: Boolean(reference),
  });
  // Pages arrive in reading order (earlier ones prepended, later ones appended); a row
  // the server returns on two pages is shown once.
  const referenceResults = useMemo(() => {
    const seen = new Set<number>();
    return (referencePages?.pages ?? [])
      .flatMap((page) => page.results)
      .filter((row) => !seen.has(row.id) && seen.add(row.id));
  }, [referencePages]);
  // A failed earlier or later page leaves the passage already read in place: only a
  // reference with nothing loaded yet shows the unavailable or retry states, and the
  // page's own button tries it again.
  const referenceHasPages = Boolean(referencePages);
  const referenceStatus =
    referenceError instanceof PlayFetchError ? referenceError.status : undefined;
  const referenceUnavailable =
    !referenceHasPages && (referenceStatus === 403 || referenceStatus === 404);
  const referenceRetryable = !referenceHasPages && Boolean(referenceError) && !referenceUnavailable;
  return {
    reference,
    openReference,
    returnToLive,
    referenceSceneId,
    referenceResults,
    referencePaging: {
      hasEarlierPage,
      fetchEarlierPage: () => void fetchEarlierPage(),
      hasLaterPage,
      fetchLaterPage: () => void fetchLaterPage(),
    },
    referenceLoading: Boolean(reference && referenceLoading),
    refetchReference,
    referenceUnavailable: Boolean(reference && referenceUnavailable),
    referenceRetryable: Boolean(reference && referenceRetryable),
  };
}

function useSceneCombatState(sceneId: number | undefined) {
  // RoomHeader combat/battle badges (#2157) — GamePage is the composition root,
  // so it calls both hooks once here and threads the derived booleans down
  // through FocusPanel -> RoomPanel -> RoomHeader.
  const { data: activeEncounter } = useEncounterForScene(sceneId ?? 0);

  // #3761 — CombatRail's GM tab and outcome-dismiss need the full SceneDetail
  // (viewer_can_gm specifically), which the websocket-derived `sceneData`
  // (a lighter SceneSummary) doesn't carry. Only fetched once an encounter
  // actually exists, mirroring SceneDetailPage.tsx's own plain useQuery shape.
  const { data: combatSceneDetail } = useQuery<SceneDetail>({
    queryKey: ['scene', String(sceneId ?? '')],
    queryFn: () => fetchScene(String(sceneId)),
    enabled: activeEncounter != null && sceneId != null,
  });

  const { data: activeBattle } = useBattleForSceneQuery(sceneId ?? null);
  const hasActiveEncounter = activeEncounter != null;
  const hasActiveBattle = activeBattle != null && activeBattle.outcome === 'unresolved';

  // Final-review Finding I1 — ported from SceneDetailPage.tsx (#3551): the
  // scene's active-encounter poll (useEncounterForScene, 15s interval) drops
  // a completed encounter from its result, which would otherwise unmount
  // CombatRail (and its outcome banner) before the player can see/dismiss
  // it. lingeringEncounterId remembers the last real encounter id and keeps
  // the rail mounted on it until CombatRail's onDismissOutcome fires;
  // dismissedEncounterId hides the rail immediately on dismiss rather than
  // waiting up to 15s for the next poll. Deliberately does NOT feed
  // `hasActiveEncounter` (the banner/nav-icon signal stays the raw "an
  // encounter genuinely exists" boolean) — only the rail itself lingers.
  const [lingeringEncounterId, setLingeringEncounterId] = useState(0);
  const [dismissedEncounterId, setDismissedEncounterId] = useState(0);
  const encounterId = activeEncounter?.id ?? 0;
  const prevSceneIdForEncounterRef = useRef(sceneId ?? 0);
  useEffect(() => {
    const currentSceneId = sceneId ?? 0;
    if (prevSceneIdForEncounterRef.current !== currentSceneId) {
      prevSceneIdForEncounterRef.current = currentSceneId;
      setLingeringEncounterId(encounterId > 0 ? encounterId : 0);
      setDismissedEncounterId(0);
      return;
    }
    if (encounterId > 0) {
      setLingeringEncounterId(encounterId);
    }
  }, [sceneId, encounterId]);
  const railEncounterId = encounterId || lingeringEncounterId;
  const showCombatRail = railEncounterId > 0 && railEncounterId !== dismissedEncounterId;
  return {
    activeEncounter,
    combatSceneDetail,
    hasActiveEncounter,
    hasActiveBattle,
    railEncounterId,
    showCombatRail,
    setDismissedEncounterId,
    setLingeringEncounterId,
  };
}

function scenePlacesRoomId(sceneId: string | undefined, room: { id: number } | null) {
  return sceneId && room ? String(room.id) : undefined;
}

function activeConversationRail(active: boolean, props: ComponentProps<typeof ConversationRail>) {
  return active ? <ConversationRail {...props} /> : undefined;
}

function combatMapId(show: boolean, id: number): number | undefined {
  return show ? id : undefined;
}

function validRailSelection(key: string | null, rows: { key: string }[]): string | null {
  return key !== null && rows.some((row) => row.key === key) ? key : null;
}

function visibleSidebarMode(mode: SidebarMode, channelsInSidebar: boolean): SidebarMode {
  return mode === 'channels' && !channelsInSidebar ? 'here' : mode;
}

function sidebarChannels(enabled: boolean, mode: SidebarMode) {
  return enabled ? <ChannelsPanel active={mode === 'channels'} /> : undefined;
}

export function GamePage() {
  const account = useAccount();
  const dispatch = useAppDispatch();
  const { connect, resume, disconnect } = useGameSocket();
  // #3774 -- the game screen is the one place that polls this. Focus and the
  // 60s timer are what make a badge clear on this device after the player read
  // the poses on another one; nothing pushes read state.
  const { data: characters = [] } = useMyRosterEntriesQuery({
    // Also how an ended NPC loan reaches this page (#4418): nothing pushes it.
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  });
  const { sessions, active } = useAppSelector((state) => state.game);
  const dropSession = useCallback((name: string) => disconnect(name), [disconnect]);
  const hasSession = useCallback((name: string) => Boolean(sessions[name]), [sessions]);
  useLoanEndFallback(characters, active, hasSession, dropSession);

  // Enter-the-world auto-start (#3412): a fresh hydration (reload survival,
  // or arriving here via the header's docked chip) sets `active` with no
  // `sessions[active]` entry yet — until now, GameTopBar's clickable avatar
  // was the ONLY way to actually connect from that state, i.e. selecting a
  // character always cost a second click once you got to /game. This is the
  // ONE deliberate selection->presence crossing (selection precedes
  // puppeting): GamePage's own mount path auto-starts the session instead of
  // waiting for that click. Scoped strictly to "no session object exists
  // yet" (via the boolean below, not the raw `sessions` object, so the
  // effect doesn't re-run on every unrelated session mutation once started)
  // — once a session exists, reconnection on a drop is useGameSocket's own
  // backoff-driven job, and re-dispatching `startSession` here would zero
  // its accumulated `unread` count on every rerun. A session that already
  // exists (connected or not — e.g. GameTopBar was used to switch puppets
  // before this effect ever saw a gap) is therefore left entirely alone.
  // The crossing is once-per-mount: the ref spends the auto-start on the
  // FIRST session-less active name this mount observes (present at mount, or
  // arriving via the initial account hydration on a hard reload of /game).
  // Any LATER change of `active` while mounted — a cross-tab selection
  // surfacing through a focus refetch, a failed select POST reverting to the
  // server value — must not connect a session nobody asked this tab to start:
  // that would be selection summoning presence, which the state model forbids
  // outside this one mount-path crossing (ADR-0241). Switching puppets
  // mid-mount stays what it always was: GameTopBar's explicit avatar click.
  // The ref is spent on the first run that OBSERVES an active name at all —
  // whether or not a connect fires. A mount that finds a live session already
  // in place (SPA re-nav to /game while Redux still holds the connection) has
  // its world entry too; leaving the ref unspent there would let a later
  // cross-tab flip of `active` slip past the guard. Only null-before-hydration
  // runs leave the crossing unspent.
  useAutoStartSession(active, sessions, dispatch, connect);

  // Replace the socket when the page wakes from a freeze, and only then: a
  // return from another window keeps its healthy socket (#3992, #4026).
  const hasActiveSession = active ? Boolean(sessions[active]) : false;
  useWakeResume(active, hasActiveSession, resume);

  const focus = useFocusStack(DEFAULT_ROOM_ENTRY);

  // Resolve the active character name to its underlying ObjectDB pk (copied
  // from WardrobePage's snippet — CharacterSheet is OneToOne with ObjectDB
  // via primary_key=True, so the same id doubles as the character sheet pk).
  const activeEntry = useMemo(
    () => characters.find((entry) => entry.name === active) ?? null,
    [characters, active]
  );
  const activeCharacterId = activeEntry?.character_id ?? null;
  // Lifted from GameWindow (#2156 review fold-in) — dedupes the roster query
  // that both GamePage and GameWindow used to call independently.
  const personaId = actingPersonaId(activeEntry);
  // The active character's own RosterEntry id (#2156 Task 7) — the FriendButton's
  // `viewerEntryId` inside the character-card drawer.
  const viewerEntryId = activeEntry?.id ?? null;
  // Dreamspace takeover (#3003): the right sidebar's Room tab renders
  // DreamspacePanel instead of FocusPanel whenever the active character is
  // dreamside — the same rule the server already applies to `look` and the
  // `room_state` websocket push, so web and telnet agree by construction.
  const { data: dreamState } = useDreamState(activeCharacterId ?? 0);
  const isDreaming = Boolean(activeCharacterId && active && dreamState?.is_dreamside);

  // Dreamspace takeover trigger (#3003 review fix, finding 2): the global
  // query client's 5-minute `staleTime` (queryClient.ts) means `useDreamState`
  // above never refetches on its own — its only prior invalidator lived
  // inside `DreamspacePanel`, which isn't mounted until AFTER the takeover
  // has already happened, so falling asleep never re-triggered the check that
  // would swap `FocusPanel` for `DreamspacePanel`. Chose the `useActionResult`
  // bus over driving `isDreaming` off the `room_state` frame: `room_state`
  // (a) carries no `is_dreamside` field today, and (b) isn't re-sent when
  // Sleeping/Unconscious is applied (only movement re-sends it), so "driving
  // off it" would need new backend plumbing on both counts. The action-result
  // bus is the mechanism `DreamspacePanel` itself already relies on for this
  // exact purpose (see its own `handleActionResult` — "peril outcomes, forced
  // wakes, and a co-dreamer's arrival all surface without polling"); mirroring
  // it here at the GamePage level just gives entry the same trigger exit
  // already had, with no new backend surface.
  const dreamActionResultClient = useQueryClient();
  const handleDreamStateActionResult = useCallback(
    (_payload: ActionResultPayload) => {
      if (!activeCharacterId) return;
      dreamActionResultClient
        .invalidateQueries({ queryKey: dreamKeys.state(activeCharacterId) })
        .catch(() => {});
    },
    [activeCharacterId, dreamActionResultClient]
  );
  useActionResult(handleDreamStateActionResult);

  const activeSession = active ? sessions[active] : null;
  const roomData = activeSession?.room ?? null;
  const sceneData = activeSession?.scene ?? null;
  const sceneId = sceneData ? String(sceneData.id) : undefined;
  const roomName = sceneData?.name ?? roomData?.name ?? 'Room';

  const {
    activeEncounter,
    combatSceneDetail,
    hasActiveEncounter,
    hasActiveBattle,
    railEncounterId,
    showCombatRail,
    setDismissedEncounterId,
    setLingeringEncounterId,
  } = useSceneCombatState(sceneData?.id);

  // GamePage is the composition root (#2156): it calls the scene-feed +
  // threading hooks once for the active session's scene and feeds both the
  // conversation rail (#4129) and the center (the reader + composer). Called unconditionally — sceneId is simply
  // undefined with no active scene, which both hooks handle without firing
  // network calls or producing threads.
  const { allInteractions, hasNextPage, fetchNextPage } = useSceneInteractions(sceneId, active);
  const threadLastSeen = activeSession?.threadLastSeen ?? EMPTY_THREAD_LAST_SEEN;
  const sceneBaselineId = activeSession?.sceneBaselineId ?? null;
  const ownPersonaIds = useViewerPersonaIds();
  const roomPeople = useRoomPeople();
  const threading = useThreading(allInteractions, roomName, {
    useReadReceipts: true,
    lastSeenByThread: threadLastSeen,
    viewerPersonaId: personaId,
    sceneBaselineId,
    people: roomPeople,
  });

  // The conversation rail's rows (#4129): the scene's threads, the quiet
  // room's interactions grouped the same way, and the session's pages.
  const ambientPayloads = activeSession?.ambientInteractions ?? EMPTY_AMBIENT;
  const ambientInteractions = useMemo(() => {
    if (ambientPayloads.length === 0) return [];
    // A stored scene copy carries the viewer's receipt and takes precedence.
    const seen = new Set(allInteractions.map(poseReceiptKey));
    return ambientPayloads
      .filter((item) => {
        const key = poseReceiptKey(item);
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      })
      .map(wsPayloadToInteraction);
  }, [ambientPayloads, allInteractions]);
  const sessionNotes = activeSession?.notes ?? EMPTY_NOTES;
  // Channels (#3299): lines in the main column and a rail group, unless the
  // player opted them into the sidebar (the Display settings choice).
  const { preferences: playPreferences } = usePlayPreferences(account?.id);
  const channelsInSidebar = playPreferences.channelsInSidebar;
  const { data: channelList } = useChannelsQuery();
  const railChannels = useMemo(
    () => (channelsInSidebar ? EMPTY_CHANNELS : (channelList ?? []).filter(isFeedChannel)),
    [channelsInSidebar, channelList]
  );
  const joinableChannels = useMemo(
    () =>
      channelsInSidebar
        ? undefined
        : channelList?.filter((channel) => channel.subscription === null),
    [channelsInSidebar, channelList]
  );
  const channelNotes = useChannelFeedNotes(!channelsInSidebar);
  const railGroups = useMemo(
    () =>
      buildRailRows({
        threads: sceneId ? threading.threads : [],
        ambientInteractions,
        notes: sessionNotes,
        channels: railChannels,
        // The row names the room; the composer's label names the scene.
        roomName: roomData?.name ?? roomName,
        viewerPersonaId: personaId,
        ownPersonaIds,
        people: roomPeople,
        lastSeenByThread: threadLastSeen,
        sceneBaselineId,
      }),
    [
      sceneId,
      threading.threads,
      ambientInteractions,
      sessionNotes,
      railChannels,
      roomData?.name,
      roomName,
      personaId,
      ownPersonaIds,
      roomPeople,
      threadLastSeen,
      sceneBaselineId,
    ]
  );
  const railRows = useMemo(() => allRailRows(railGroups), [railGroups]);
  const activeThreadTabRaw = activeSession?.activeThreadTab ?? null;
  // Guard against a stale pointer: only a row the rail offers may be the
  // selection; anything else reads as All.
  const activeThreadTab = validRailSelection(activeThreadTabRaw, railRows);
  const selectedRow = railRows.find((row) => row.key === activeThreadTab) ?? null;

  // #3761 Task 1: lifted from PlaySidebar/SidebarTabPanel so a later top-bar
  // combat banner (Task 3) can also drive the sidebar into view.
  // `jumpToCombat` (Task 2) is the first real caller of this state — it jumps
  // to Here mode + the Room tab, where `CombatRail` already renders.
  const [sidebarModeState, setSidebarMode] = useState<SidebarMode>('here');
  // Turning the opt-in off while Channels is the open mode falls back to Here.
  const sidebarMode = visibleSidebarMode(sidebarModeState, channelsInSidebar);
  const channelsUnread = useChannelUnreadTotal();
  // A selected channel row is a lane being read: no unread bump, and its count clears.
  const selectedChannel = isChannelRowKey(activeThreadTab) ? (selectedRow?.channel ?? null) : null;
  useOpenLaneRegistration(selectedChannel?.id ?? 0, selectedChannel !== null);
  const { mutate: markChannelRead } = useMarkChannelRead(selectedChannel?.id ?? 0);
  const selectedChannelSubId = selectedChannel?.subscription.id;
  const selectedChannelUnread = selectedChannel?.subscription.unread_count ?? 0;
  useEffect(() => {
    if (selectedChannelSubId !== undefined && selectedChannelUnread > 0) {
      markChannelRead(selectedChannelSubId);
    }
  }, [selectedChannelSubId, selectedChannelUnread, markChannelRead]);
  const [hereActiveTab, setHereActiveTab] = useState('room');
  const [combatAsked, setCombatAsked] = useState(false);
  const onCombatShown = useCallback(() => setCombatAsked(false), []);
  const jumpToCombat = useCallback(() => {
    setSidebarMode('here');
    setHereActiveTab('room');
    setCombatAsked(true);
  }, []);

  const [composerMode, setComposerMode] = useState<ComposerMode | undefined>();
  // Find in this session (#4129, decision 7): the rail's find box narrows the
  // feed GameWindow draws; the text lives here, with the feed it narrows, and
  // goes with every character or scene change.
  const [findText, setFindText] = useState('');
  const find = normalizeFind(findText);

  // The rail's selection narrows the feed to its conversation (#4129): All is
  // the whole filtered feed, the room row the room's own lines, a thread its
  // lines, a page row nothing structured (its lines are notes, below). The
  // composer's audience is DERIVED from the selection every render (never
  // stored) — that derivation is the mis-send guard.
  const tabInteractions = useMemo(() => {
    if (activeThreadTab === null) return threading.filteredInteractions;
    if (isPageRowKey(activeThreadTab) || isChannelRowKey(activeThreadTab)) return [];
    return threading.interactionsByThread.get(activeThreadTab) ?? [];
  }, [activeThreadTab, threading.filteredInteractions, threading.interactionsByThread]);
  const feedAmbient = useMemo(() => {
    if (activeThreadTab === null) return ambientPayloads;
    if (isPageRowKey(activeThreadTab) || isChannelRowKey(activeThreadTab)) return EMPTY_AMBIENT;
    return ambientPayloads.filter(
      (item) => getThreadKey(wsPayloadToInteraction(item)) === activeThreadTab
    );
  }, [activeThreadTab, ambientPayloads]);
  // Notes belong to the room (a look, an arrival) or to a page correspondent;
  // a whisper or a table has none.
  const feedNotes = useMemo(() => {
    // Channel lines (#3299) belong to All and to their own rail row.
    if (activeThreadTab === null) return [...channelNotes, ...sessionNotes];
    if (activeThreadTab === 'room') return sessionNotes;
    if (isChannelRowKey(activeThreadTab)) {
      return channelNotes.filter(
        (note) => channelRowKey(note.channel?.id ?? 0) === activeThreadTab
      );
    }
    if (isPageRowKey(activeThreadTab)) {
      return sessionNotes.filter(
        (note) =>
          note.kind === 'page' && note.from && pageRowKey(note.from.personaId) === activeThreadTab
      );
    }
    return EMPTY_NOTES;
  }, [activeThreadTab, sessionNotes, channelNotes]);

  // The label is the truth (#3857): with nothing chosen yet (a fresh connection,
  // or the reset on every character or scene change) All's mode is Pose, so a
  // typed line is a pose and never a raw command by accident. The default is
  // derived here, never stored, like the row-locked modes below it. The room
  // row keeps the choice of pose, say or emit: every one of them is the room's.
  const rowComposerMode = useMemo(() => {
    if (activeThreadTab === null) {
      return composerMode ?? roomComposerMode(roomName);
    }
    if (activeThreadTab === 'room') {
      return composerMode ?? roomComposerMode(roomName);
    }
    if (isChannelRowKey(activeThreadTab)) {
      return channelRowComposerMode(
        { id: selectedRow?.channel?.id ?? 0, name: selectedRow?.label ?? '' },
        selectedRow?.channel?.subscription.display_label ?? null
      );
    }
    return tabKeyToComposerMode(
      activeThreadTab,
      // The rail's own threads: the quiet room's whispers are answered too (#5759).
      railGroups.threads,
      roomName,
      ownPersonaIds,
      isPageRowKey(activeThreadTab) ? selectedRow?.label : undefined
    );
  }, [
    activeThreadTab,
    railGroups.threads,
    ownPersonaIds,
    roomName,
    composerMode,
    selectedRow?.label,
    selectedRow?.channel,
  ]);

  // #5778: while the player answers a line, the audience is the line's own, not the row's.
  const [replyTarget, setReplyTarget] = useState<Interaction | null>(null);
  const effectiveComposerMode = useMemo(
    () =>
      replyTarget
        ? replyComposerMode(replyTarget, rowComposerMode, roomName, ownPersonaIds)
        : rowComposerMode,
    [replyTarget, rowComposerMode, roomName, ownPersonaIds]
  );

  // The rail's selection (#4129, decision 3): one row at a time. Choosing All
  // or the room row resets the composer to the room's pose mode, so a locked
  // whisper or a drawer whisper never survives the switch.
  const handleRailSelect = useCallback(
    (key: string | null) => {
      if (!active) return;
      dispatch(setActiveThreadTab({ character: active, threadKey: key }));
      // An answer belongs to the conversation it was begun in (#5778).
      if (key !== activeThreadTab) setReplyTarget(null);
      if (key === null || key === 'room') {
        setComposerMode(roomComposerMode(roomName));
      }
    },
    [active, activeThreadTab, dispatch, roomName]
  );

  // The information-flow menu on a person's row (#4129, decision 5): the same
  // batch actions #4128's line menu offers per character, over every line of
  // theirs this session holds.
  const sceneInteractionsForKeys = activeSession?.sceneInteractions;
  const personActions = useMemo<RailPersonActions>(() => {
    const keysOf = (personaId: number) =>
      [...(sceneInteractionsForKeys ?? []), ...ambientPayloads]
        .filter((item) => item.persona.id === personaId)
        .map((item) => feedItemKey('interaction', item.id));
    return {
      minimizeAllFrom: (personaId) =>
        active && dispatch(minimizeFeedItems({ character: active, keys: keysOf(personaId) })),
      hideAllFrom: (personaId) =>
        active && dispatch(dismissFeedItems({ character: active, keys: keysOf(personaId) })),
      expandAll: () => active && dispatch(restoreAllFeed(active)),
      unhideAll: () => active && dispatch(restoreDismissedFeed(active)),
    };
  }, [active, dispatch, sceneInteractionsForKeys, ambientPayloads]);

  // Character-card drawer (#2156 Task 7): the clicked bubble's persona identity,
  // or null when the drawer is closed. GamePage owns this state (mirrored on
  // SceneDetailPage) since the drawer opens "in place" over whichever surface
  // the avatar was clicked on, not as a route navigation.
  const [cardPersona, setCardPersona] = useState<PoseUnitAvatarClickPersona | null>(null);
  // #4030: lets every persona-menu surface (room list, Who panel, the
  // quiet-room reader, pose names/avatars) open the same character-card
  // drawer GamePage already owns, not just PoseUnit's own avatar click.
  const cardContextValue = useMemo(() => ({ openCharacterCard: setCardPersona }), []);
  const {
    reference,
    openReference,
    returnToLive,
    referenceSceneId,
    referenceResults,
    referencePaging,
    referenceLoading,
    refetchReference,
    referenceUnavailable,
    referenceRetryable,
  } = usePlayReference();

  const handleWhisper = useCallback(
    ({ id, name }: PoseUnitAvatarClickPersona) => {
      if (active) dispatch(setActiveThreadTab({ character: active, threadKey: null }));
      setComposerMode({
        command: 'whisper',
        targets: [name],
        targetPersonaId: id,
        label: `Whisper to ${name}`,
      });
      setCardPersona(null);
      setReplyTarget(null);
    },
    [active, dispatch]
  );

  const handleReply = useCallback(
    (interaction: Interaction) => {
      setReplyTarget(interaction);
      if (active) {
        // The rail's own key, so the answer is written in the conversation the line is in.
        const key = getThreadKey(interaction);
        if (key !== 'room') dispatch(setActiveThreadTab({ character: active, threadKey: key }));
      }
    },
    [active, dispatch]
  );

  // Keep scene baselines, thread filters, composer state, and read cursors aligned
  // when the active scene or puppet changes.
  useSceneThreadStateSync({
    sceneId,
    active,
    sceneBaselineId: activeSession?.sceneBaselineId,
    allInteractions,
    ambientInteractions,
    activeThreadTab,
    resetForNewScene: threading.resetForNewScene,
    setComposerMode,
    setReplyTarget,
    dispatch,
  });
  useEffect(() => {
    setFindText('');
  }, [active, sceneId]);

  // Scene toolset (#2156 Task 6) — GamePage is the composition root, so it
  // owns the same handler state SceneDetailPage.tsx:120-178 owns, mirrored
  // exactly: consent, places, pending action attachments, and the action
  // panel. `PlaceBar`'s `sceneId` prop is actually used as the ROOM id in its
  // `fetchPlaces(?room=)` query (confirmed by reading PlaceBar.tsx +
  // actionQueries.ts) — so /game passes the real room id (`roomData.id`),
  // not the scene id. (`SceneDetailPage` passes the scene id, which is a
  // pre-existing latent bug in the places query on that page — left
  // untouched here; see the task report.)
  const placesRoomId = scenePlacesRoomId(sceneId, roomData);

  // #3810: `placesData` is kept ONLY to resolve a display NAME for the current
  // place (cosmetic, used only in the pre-emptive refusal's hint text). The
  // load-bearing boolean/id come from Redux's room_state push instead of this
  // query's own `viewer_is_present` field, which is read again only when the
  // viewer changes seat from the place bar (#5778), never when anyone else or a
  // typed command does. `currentPlaceId` below is correct the instant a fresh room_state
  // frame arrives instead.
  const { data: placesData } = useQuery({
    queryKey: ['scene-places', placesRoomId, ...(active ? [active] : [])],
    queryFn: () => fetchPlaces(placesRoomId!),
    enabled: !!placesRoomId,
  });
  // #3760 Task 10 fix: `currentPlaceId` is threaded down to CommandInput so tt
  // (tabletalk) can dispatch via executeAction with a real place kwarg, the
  // same way say/whisper already do.
  const currentPlaceId = roomData?.viewer_place_id ?? null;
  const isAtPlace = currentPlaceId !== null;
  const currentPlaceName =
    placesData?.results?.find((place) => place.id === currentPlaceId)?.name ?? null;

  // Pending unlinked actions for the chip strip — only fetched once a scene
  // is active (personaId gated to null otherwise disables the query).
  const { data: pendingActions } = usePendingUnlinkedActions(
    sceneId ?? '',
    sceneId ? personaId : null
  );
  const pendingActionIds = useMemo(() => pendingActions.map((a) => a.id), [pendingActions]);

  const { detachedActionIds, handleDetach, handleUndoDetach, handlePoseSubmitted } =
    useDetachedActionIds();

  const [targetToAppend, setPendingTarget] = useState<string | null>(null);
  const { actionAttachment, handleSubmitAction, handleActionAttach, handleActionDetach } =
    useAttachedAction(sceneId, personaId, activeEntry?.character_id ?? null);
  const queryClient = useQueryClient();

  const handleDismissOutcome = useCallback(() => {
    if (sceneData?.id != null) {
      queryClient.invalidateQueries({ queryKey: combatKeys.encountersForScene(sceneData.id) });
    }
    // Final-review Finding I1: hide the rail immediately (mirrors
    // SceneDetailPage.tsx's handleDismissOutcome) rather than waiting on the
    // next 15s poll to drop it.
    setDismissedEncounterId(railEncounterId);
    setLingeringEncounterId(0);
  }, [queryClient, sceneData?.id, railEncounterId]);

  const handleTargetConsumed = useCallback(() => {
    setPendingTarget(null);
  }, []);

  const liveGameWindowHandlers = reference
    ? {
        onAvatarClick: undefined,
        onAddTarget: undefined,
        onAttachAction: undefined,
        onActionAttach: undefined,
        onActionDetach: undefined,
        onSubmitAction: undefined,
        onReply: undefined,
        replyTarget: null,
        selectedConversation: null,
        find: '',
      }
    : {
        onAvatarClick: setCardPersona,
        onAddTarget: setPendingTarget,
        onAttachAction: handleActionAttach,
        onActionAttach: handleActionAttach,
        onActionDetach: handleActionDetach,
        onSubmitAction: handleSubmitAction,
        onReply: handleReply,
        replyTarget,
        selectedConversation: activeThreadTab,
        find,
      };

  if (!account) {
    return (
      <div className="mx-auto max-w-sm text-center">
        <p className="mb-4">You must be logged in to access the game.</p>
        <div className="flex justify-center gap-4">
          <Link to={loginAddress('/game')} className="text-blue-500 hover:underline">
            Log in
          </Link>
          <Link to="/register" className="text-blue-500 hover:underline">
            Register
          </Link>
        </div>
      </div>
    );
  }

  // The tab label mirrors whatever is currently focused. While focused
  // on the room, fall back to the room name; defaults to "Room" when
  // there's no active session yet.
  const roomTabLabel = deriveRoomTabLabel(focus.current, roomData?.name);
  const displaySceneFeed = reference
    ? sceneFeedProps(
        referenceSceneId ?? 'history',
        referenceResults,
        referencePaging.hasEarlierPage,
        referencePaging.fetchEarlierPage,
        {
          hasLaterPage: referencePaging.hasLaterPage,
          fetchLaterPage: referencePaging.fetchLaterPage,
        }
      )
    : sceneFeedProps(sceneId, tabInteractions, hasNextPage, fetchNextPage);

  const gameWindowProps: ComponentProps<typeof GameWindow> = {
    characters,
    isStaff: account.is_staff,
    accountId: account.id,
    sceneFeed: displaySceneFeed,
    room: roomData,
    ambientInteractions: feedAmbient,
    notes: feedNotes,
    conversationKeys: railRows.map((row) => row.key),
    lifecycleState: activeEncounter ? 'encounter' : activeSession?.lifecycleState,
    composerMode: effectiveComposerMode,
    onModeChange: setComposerMode,
    personaId,
    ...liveGameWindowHandlers,
    targetToAppend,
    onTargetConsumed: handleTargetConsumed,
    actionAttachment,
    pendingActionIds,
    detachedActionIds,
    onPoseSubmitted: handlePoseSubmitted,
    onCancelReply: () => setReplyTarget(null),
    draftScopePrefix: `account:${account.id}`,
    roomId: roomData?.id ?? null,
    roomName,
    isAtPlace,
    currentPlaceId,
    currentPlaceName,
    speakingAs: speakingAsProps(activeEntry),
    reference,
    targetPoseId: reference?.poseId,
    onReturnToLive: returnToLive,
    referenceUnavailable,
    referenceLoading,
    referenceRetryable,
    onRetryReference: () => refetchReference(),
    ...placeWidgets(placesRoomId, active, currentPlaceId, activeCharacterId, account.id),
    pendingAttachments: sceneId ? (
      <PendingActionAttachments
        sceneId={sceneId}
        personaId={personaId}
        detachedIds={detachedActionIds}
        onDetach={handleDetach}
        onUndoDetach={handleUndoDetach}
      />
    ) : undefined,
  };

  return (
    <PersonaCardContext.Provider value={cardContextValue}>
      <CombatPickProvider encounterId={showCombatRail ? railEncounterId : null}>
        <GameLayout
          accountId={account?.id}
          topBar={
            <GameTopBar
              characters={characters}
              hasActiveEncounter={hasActiveEncounter}
              encounterId={activeEncounter?.id}
              onJumpToCombat={jumpToCombat}
            />
          }
          rail={activeConversationRail(Boolean(activeSession), {
            accountId: account.id,
            groups: railGroups,
            joinableChannels,
            selectedKey: activeThreadTab,
            onSelect: handleRailSelect,
            personActions,
            find: findText,
            onFindChange: setFindText,
          })}
          center={
            <GameCenter
              sceneId={sceneId}
              accountId={account.id}
              characterId={activeCharacterId}
              gameWindow={gameWindowProps}
              present={roomData ? [...roomData.characters, ...roomData.objects] : null}
              mapEncounterId={combatMapId(showCombatRail, railEncounterId)}
            />
          }
          sidebar={
            <PlaySidebar
              npcCards={
                <NpcPlayCards
                  activeEntry={activeEntry}
                  interactions={allInteractions}
                  onPoseAs={handleReply}
                />
              }
              accountId={account?.id}
              mode={sidebarMode}
              onModeChange={setSidebarMode}
              hasActiveEncounter={hasActiveEncounter}
              onJumpToCombat={jumpToCombat}
              channels={sidebarChannels(channelsInSidebar, sidebarMode)}
              channelsUnread={channelsUnread}
              here={
                <GameRightSidebar
                  accountId={account.id}
                  roomTabLabel={roomTabLabel}
                  isDreaming={isDreaming}
                  activeCharacterId={activeCharacterId}
                  active={active}
                  focus={focus}
                  roomData={roomData}
                  sceneData={sceneData}
                  hasActiveEncounter={hasActiveEncounter}
                  hasActiveBattle={hasActiveBattle}
                  showCombatRail={showCombatRail}
                  combatAsked={combatAsked}
                  onCombatShown={onCombatShown}
                  railEncounterId={railEncounterId}
                  combatSceneDetail={combatSceneDetail}
                  onDismissOutcome={handleDismissOutcome}
                  activeTab={hereActiveTab}
                  onTabChange={setHereActiveTab}
                />
              }
              onOpenReference={openReference}
            />
          }
        />
        <CharacterCardDrawer
          persona={cardPersona}
          onClose={() => setCardPersona(null)}
          viewerEntryId={viewerEntryId}
          onWhisper={handleWhisper}
          viewerCharacterId={activeCharacterId}
          viewerActivePersonaId={personaId}
        />
      </CombatPickProvider>
    </PersonaCardContext.Provider>
  );
}
