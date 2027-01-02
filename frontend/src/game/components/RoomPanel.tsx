import { LabelParts } from '@/components/LabelParts';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { myRosterEntry, switchTabCharacter } from '@/store/switchTabCharacter';
import { useGameSocket } from '@/hooks/useGameSocket';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { HighlightReel } from '@/scenes/components/HighlightReel';
import { startScene, finishScene } from '@/scenes/queries';
import { useAppDispatch, useAppSelector } from '@/store/hooks';
import { setSessionScene, type RoomStateResyncStatus } from '@/store/gameSlice';
import type {
  ChargeBlock,
  DirectionsBlock,
  HubTidings,
  NpcGiver,
  PrimumBlock,
  PlacedRoomObject,
  RoomStateObject,
  SceneSummary,
} from '@/hooks/types';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { dispatchRoomBuilder } from '@/buildings/api';
import { dispatchCanvasAction } from '@/map-canvas/dispatch';
import { buildingKeys, useBuildingForRoomQuery } from '@/buildings/queries';
import { BuildingBuilderDialog } from '@/buildings/components/BuildingBuilderDialog';
import { RoomRituals } from '@/rituals/components/RoomRituals';
import { RoomHeader } from './room-panel/RoomHeader';
import { RoomDescription } from './room-panel/RoomDescription';
import { CharactersList } from './room-panel/CharactersList';
import { ExitsList } from './room-panel/ExitsList';
import { DirectionsLine } from '@/directions/DirectionsLine';
import { PortalsBlock } from './room-panel/PortalsBlock';
import { TrapsBlock } from './room-panel/TrapsBlock';
import { HolySiteBlock } from './room-panel/HolySiteBlock';
import { ObjectsList } from './room-panel/ObjectsList';
import { NpcGiversBlock } from './room-panel/NpcGiversBlock';
import { RoomEditorPanel } from './room-panel/RoomEditorPanel';
import { ApartmentBlock } from './room-panel/ApartmentBlock';
import { HubTidingsPanel } from './room-panel/HubTidingsPanel';
import { BoardPanel } from '@/boards/components/BoardPanel';
import { useBoardForRoomQuery } from '@/boards/queries';
import { RoomAuraPicker } from './room-panel/RoomAuraPicker';
import { PrimumPanel } from './room-panel/PrimumPanel';
import { PrayDialog } from '@/worship/components/PrayDialog';
import type { PrayerTarget } from '@/worship/types';

/** Resolves the room's LOCATION board and renders it once loaded (#3286). */
function RoomBoardPanel({
  roomProfileId,
  characterId,
}: {
  roomProfileId: number;
  characterId?: number | null;
}) {
  const { data: board } = useBoardForRoomQuery(roomProfileId);
  if (!board) return null;
  return <BoardPanel boardId={board.id} boardName={board.name} characterId={characterId} />;
}

export interface RoomData {
  id: number;
  name: string;
  description: string;
  thumbnail_url: string | null;
  characters: RoomStateObject[];
  objects: RoomStateObject[];
  exits: PlacedRoomObject[];
  decorations?: string[];
  comfort_level?: number;
  is_owner: boolean;
  is_public: boolean;
  hub: HubTidings | null;
  /** Active NPC placements standing in this room (#3044); absent on older fixtures. */
  npc_givers?: NpcGiver[];
  /** #3288 — true when ANY occupant is concealed. Identity-free OOC disclosure. */
  has_unseen_presence?: boolean;
  /** What the viewer senses here and can extract (#5125). */
  primum?: PrimumBlock;
  /** The charge the viewer senses here, as band words (#3771). */
  charge?: ChargeBlock;
  area_id?: number | null;
  directions?: DirectionsBlock | null;
}

interface RoomPanelProps {
  character: string | null;
  accountId?: number | null;
  /** The active puppet's ObjectDB pk, for owner-gated room editing (#1470). */
  characterId?: number | null;
  room: RoomData | null;
  scene: SceneSummary | null;
  onCharacterClick?: (character: RoomStateObject) => void;
  /** True when the scene's room has an active CombatEncounter (#2157). */
  hasActiveEncounter?: boolean;
  /** True when the scene's room has an active Battle (#2157). */
  hasActiveBattle?: boolean;
  /** The viewer's active RosterEntry pk — threads to the hub wanted board (#1826). */
  viewerEntryId?: number | null;
  /** The viewer's active persona pk — the unseen-presence report identity (#3288). */
  viewerPersonaId?: number | null;
  /** The viewer's own portrait for the "you" row (#3856); null shows initials. */
  viewerThumbnailUrl?: string | null;
}

function RoomLocationRecovery({
  character,
  isConnected,
  status,
  error,
  requestRoomState,
  connect,
  send,
}: {
  character: string | null;
  isConnected: boolean;
  status: RoomStateResyncStatus;
  error?: string;
  requestRoomState: (character: string) => void;
  connect: (character: string) => Promise<unknown>;
  send: (character: string, command: string) => void;
}) {
  const locationTitle = character
    ? 'Location not confirmed yet'
    : 'Choose a character to enter the world';
  let retryLabel = 'Reconnect';
  if (status === 'pending') retryLabel = 'Refreshing location…';
  else if (isConnected) retryLabel = 'Refresh location';
  const retryLocation = () => {
    if (!character) return;
    if (isConnected) requestRoomState(character);
    else void connect(character).catch(() => {});
  };
  return (
    <div
      className="flex flex-col gap-3 p-4 text-sm"
      role={status === 'failure' ? 'alert' : 'status'}
    >
      <h3 className="font-semibold">{locationTitle}</h3>
      {character && (
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={retryLocation}
            disabled={status === 'pending'}
          >
            {retryLabel}
          </Button>
          {isConnected && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => send(character, `@ic ${character}`)}
            >
              Re-enter as {character}
            </Button>
          )}
          <Link
            to="/"
            className="inline-flex min-h-9 items-center rounded-md border px-3 text-sm font-medium"
          >
            Return to Hall
          </Link>
        </div>
      )}
      {status !== 'idle' && status !== 'pending' && (
        <p className="text-xs text-muted-foreground" aria-live="polite">
          {status === 'success' && 'Location refreshed.'}
          {status === 'partial' && 'The location may be out of date. Try again.'}
          {status === 'failure' && (error ?? 'Location refresh failed. Try again.')}
        </p>
      )}
    </div>
  );
}

function TenancyAction({
  characterId,
  isOwner,
  buildingId,
  canManage,
  isTenant,
  isPrimaryHome,
  setHomePending,
  onSetHome,
}: {
  characterId: number;
  isOwner: boolean;
  buildingId?: number | null;
  /** Owner or trustee: who the building page answers. */
  canManage?: boolean;
  isTenant?: boolean;
  isPrimaryHome?: boolean;
  setHomePending: boolean;
  onSetHome: () => void;
}) {
  const [builderOpen, setBuilderOpen] = useState(false);
  const manages = (isOwner || canManage) && buildingId != null;
  // A trustee may also live here, so keeps the home button beside the builder's.
  const offersHome = isTenant && !isPrimaryHome && !(isOwner && manages);
  if (!manages && !offersHome) return null;
  return (
    <div className="flex flex-col gap-2 border-b p-2">
      {manages && (
        <>
          <Button
            variant="outline"
            size="sm"
            className="w-full"
            onClick={() => setBuilderOpen(true)}
          >
            Manage Building
          </Button>
          <BuildingBuilderDialog
            buildingId={buildingId}
            characterId={characterId}
            isOwner={isOwner}
            open={builderOpen}
            onOpenChange={setBuilderOpen}
          />
        </>
      )}
      {offersHome && (
        <Button
          variant="outline"
          size="sm"
          className="w-full"
          disabled={setHomePending}
          onClick={onSetHome}
        >
          Set as Home
        </Button>
      )}
    </div>
  );
}

export function RoomPanel({
  character,
  characterId,
  accountId: suppliedAccountId,
  room,
  scene,
  onCharacterClick,
  hasActiveEncounter = false,
  hasActiveBattle = false,
  viewerEntryId = null,
  viewerPersonaId = null,
  viewerThumbnailUrl = null,
}: RoomPanelProps) {
  const { send, reconnect, requestRoomState } = useGameSocket();
  const dispatch = useAppDispatch();
  const storeAccountId = useAppSelector((state) => state.auth.account?.id ?? null);
  const accountId = suppliedAccountId ?? storeAccountId;
  const session = useAppSelector((state) =>
    character ? state.game.sessions[character] : undefined
  );
  const isConnected = session?.isConnected ?? false;
  const roomStateResyncStatus = session?.roomStateResyncStatus ?? 'idle';
  const roomStateResyncError = session?.roomStateResyncError;
  const queryClient = useQueryClient();
  const [editOpen, setEditOpen] = useState(false);

  // Which building this room belongs to + what the viewer may do here
  // (owner → manage; tenant → set home). Booleans and ids only.
  const forRoom = useBuildingForRoomQuery(room?.id, characterId);

  const setHome = useMutation({
    mutationFn: () => dispatchRoomBuilder(characterId!, 'set_primary_home', {}),
    onSuccess: ({ message, success }) => {
      if (success === false) {
        toast.error(message);
        return;
      }
      toast.success(message);
      if (room) {
        queryClient.invalidateQueries({ queryKey: buildingKeys.forRoom(room.id) });
      }
      if (character) {
        send(character, 'look');
      }
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const start = useMutation({
    mutationFn: () => {
      if (!room || !character) throw new Error('No room or character');
      // The server names it after the room. The character's own name must never be sent: she
      // may be wearing a mask (#5778).
      return startScene(room.id);
    },
    onSuccess: (data: SceneSummary) => {
      if (character) {
        dispatch(setSessionScene({ character, scene: data }));
      }
    },
  });

  const end = useMutation({
    mutationFn: () => finishScene(String(scene?.id)),
    onSuccess: () => {
      if (character) {
        dispatch(setSessionScene({ character, scene: null }));
      }
    },
  });

  // The room frame that follows carries the change.
  const setPrivacy = useMutation({
    mutationFn: (privacy: 'public' | 'private') =>
      dispatchCanvasAction(characterId!, 'set_scene_privacy', { privacy }),
    onSuccess: ({ message, success }) => {
      if (success === false) toast.error(message);
    },
    onError: (error: Error) => toast.error(error.message),
  });

  // Takes the tab up again: the saved choice goes before the socket (#5844).
  const takeUp = async (name: string) => {
    const entry = myRosterEntry((each) => each.name === name);
    await (entry ? dispatch(switchTabCharacter(entry, reconnect)) : reconnect(name));
  };

  if (!room || !character) {
    return (
      <RoomLocationRecovery
        character={character}
        isConnected={isConnected}
        status={roomStateResyncStatus}
        error={roomStateResyncError}
        requestRoomState={requestRoomState}
        connect={takeUp}
        send={send}
      />
    );
  }

  // An owner or a tenant: `edit_room` takes both.
  const mayEditRoom =
    characterId != null && (Boolean(room.is_owner) || Boolean(forRoom.data?.is_tenant));

  const handleExit = (exit: RoomStateObject) => {
    send(character, exit.name);
  };

  const prayerTargets: PrayerTarget[] = room.characters.flatMap((other) =>
    other.persona_id != null ? [{ personaId: other.persona_id, name: other.name }] : []
  );

  return (
    <div className="flex flex-col gap-0">
      <RoomHeader
        name={room.name}
        scene={scene}
        onStartScene={() => start.mutate()}
        onEndScene={() => end.mutate()}
        isStartPending={start.isPending}
        isEndPending={end.isPending}
        roomIsPublic={Boolean(room.is_public)}
        onSetPrivacy={(privacy) => setPrivacy.mutate(privacy)}
        isPrivacyPending={setPrivacy.isPending || characterId == null}
        canEdit={mayEditRoom}
        onEditRoom={() => setEditOpen(true)}
        hasActiveEncounter={hasActiveEncounter}
        hasActiveBattle={hasActiveBattle}
        onRefreshRoomState={() => requestRoomState(character)}
        roomStateResyncStatus={roomStateResyncStatus}
        roomStateResyncError={roomStateResyncError}
      />

      {characterId != null && (
        <RoomRituals key={characterId} characterId={characterId} roomId={room.id} />
      )}

      {mayEditRoom && (
        <Dialog open={editOpen} onOpenChange={setEditOpen}>
          <DialogContent {...NO_DESCRIPTION}>
            <DialogHeader>
              <DialogTitle>Edit room</DialogTitle>
            </DialogHeader>
            <RoomEditorPanel
              characterId={characterId}
              initialName={room.name}
              initialDescription={room.description}
              initialIsPublic={Boolean(room.is_public)}
              onSaved={() => {
                setEditOpen(false);
                queryClient.invalidateQueries({ queryKey: buildingKeys.forRoom(room.id) });
                send(character, 'look');
              }}
              onCancel={() => setEditOpen(false)}
            />
          </DialogContent>
        </Dialog>
      )}

      {characterId != null && (
        <TenancyAction
          characterId={characterId}
          isOwner={room.is_owner}
          buildingId={forRoom.data?.building_id}
          canManage={forRoom.data?.can_manage}
          isTenant={forRoom.data?.is_tenant}
          isPrimaryHome={forRoom.data?.is_primary_home_here}
          setHomePending={setHome.isPending}
          onSetHome={() => setHome.mutate()}
        />
      )}

      {characterId != null && forRoom.data && (
        <ApartmentBlock
          characterId={characterId}
          entries={forRoom.data.visitor_entries}
          residentRoom={forRoom.data.resident_room}
          onDone={() => {
            queryClient.invalidateQueries({ queryKey: buildingKeys.forRoom(room.id) });
            send(character, 'look');
          }}
        />
      )}

      {characterId != null && (forRoom.data?.is_tenant || forRoom.data?.is_owner) && (
        <RoomAuraPicker characterId={characterId} roomId={room.id} />
      )}

      {room.description && <RoomDescription description={room.description} />}
      {characterId != null && (
        <div className="border-b px-3 py-2">
          <Button variant="outline" size="sm" onClick={() => send(character, 'search')}>
            Search the room
          </Button>
        </div>
      )}
      {(room.decorations?.length || room.comfort_level != null) && (
        <section className="border-b px-3 py-2" aria-label="Room details">
          {room.decorations && room.decorations.length > 0 && (
            <p className="text-xs text-muted-foreground">
              <LabelParts>{room.decorations}</LabelParts>
            </p>
          )}
          {room.comfort_level != null && (
            <p className="mt-1 text-xs text-muted-foreground">Comfort {room.comfort_level}/10</p>
          )}
        </section>
      )}

      {scene && <HighlightReel sceneId={String(scene.id)} canGm={scene.viewer_can_gm} />}

      {room.primum && (
        <PrimumPanel primum={room.primum} charge={room.charge} characterId={characterId ?? null} />
      )}

      <CharactersList
        characters={room.characters}
        viewer={{ name: character, thumbnailUrl: viewerThumbnailUrl }}
        // `look me` (#3856): what others see when they look at you, as a note
        // in the column. `me` rather than the name, so it can never
        // prefix-match another occupant.
        onViewerClick={() => send(character, 'look me')}
        onCharacterClick={onCharacterClick}
        hasUnseenPresence={Boolean(room.has_unseen_presence)}
        viewerPersonaId={viewerPersonaId}
        viewerInScene={scene?.viewer_entered ?? null}
      />
      <HolySiteBlock characterId={characterId} roomId={room.id} others={prayerTargets} />
      {characterId != null && prayerTargets.length > 0 && (
        <div className="border-b px-3 py-2">
          <PrayDialog
            characterId={characterId}
            others={prayerTargets}
            triggerLabel="Pray for someone"
            forRequired
          />
        </div>
      )}
      <NpcGiversBlock npcGivers={room.npc_givers ?? []} />
      <ObjectsList objects={room.objects} characterId={characterId} accountId={accountId} />
      {room.hub && <HubTidingsPanel hub={room.hub} viewerEntryId={viewerEntryId} />}
      {room.hub?.kind === 'NOTICE_BOARD' && (
        <RoomBoardPanel roomProfileId={room.id} characterId={characterId} />
      )}
      {room.directions && (
        <DirectionsLine directions={room.directions} characterId={characterId ?? null} />
      )}
      <ExitsList
        exits={room.exits}
        onExit={handleExit}
        partition={accountId === null ? '' : `account-${accountId}`}
        actorId={characterId ?? null}
        nextExitId={room.directions?.steps[0]?.exit_id}
      />
      <PortalsBlock characterId={characterId} roomId={room.id} />
      <TrapsBlock characterId={characterId} />
      {room.thumbnail_url && (
        <details className="border-t">
          <summary className="cursor-pointer px-3 py-2 text-xs text-muted-foreground">
            Room art
          </summary>
          <img src={room.thumbnail_url} alt={room.name} className="h-32 w-full object-cover" />
        </details>
      )}
    </div>
  );
}
