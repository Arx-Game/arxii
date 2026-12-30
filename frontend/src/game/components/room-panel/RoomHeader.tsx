import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { ScenePrivacyBadge } from '@/scenes/components/ScenePrivacyBadge';
import type { SceneSummary } from '@/hooks/types';

interface RoomHeaderProps {
  name: string;
  scene: SceneSummary | null;
  onStartScene: () => void;
  onEndScene: () => void;
  isStartPending: boolean;
  isEndPending: boolean;
  /** A room on the public list, which holds only public scenes (#1287). */
  roomIsPublic: boolean;
  onSetPrivacy: (privacy: 'public' | 'private') => void;
  isPrivacyPending: boolean;
  /** Show the "Edit" affordance — true only when the viewer owns this room (#1470). */
  canEdit?: boolean;
  onEditRoom?: () => void;
  /** True when the scene's room has an active (non-completed) CombatEncounter (#2157). */
  hasActiveEncounter?: boolean;
  /** True when the scene's room has an active (unresolved) Battle (#2157). */
  hasActiveBattle?: boolean;
  onRefreshRoomState?: () => void;
  roomStateResyncStatus?: 'idle' | 'pending' | 'success' | 'partial' | 'failure';
  roomStateResyncError?: string;
}

/** Turns the running scene public or private. Going public asks first: it opens earlier poses. */
function ScenePrivacyControl({
  scene,
  onSetPrivacy,
  isPending,
}: {
  scene: SceneSummary;
  onSetPrivacy: RoomHeaderProps['onSetPrivacy'];
  isPending: boolean;
}) {
  const [confirming, setConfirming] = useState(false);
  const isPrivate = scene.privacy_mode === 'private';
  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="min-h-11 px-2 text-xs text-foreground"
        onClick={() => (isPrivate ? setConfirming(true) : onSetPrivacy('private'))}
        disabled={isPending}
      >
        {isPrivate ? 'Make public' : 'Make private'}
      </Button>
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Make this scene public?</AlertDialogTitle>
            <AlertDialogDescription>
              Anyone can then read the whole scene. Earlier poses are included.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep private</AlertDialogCancel>
            <AlertDialogAction onClick={() => onSetPrivacy('public')}>
              Make public
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

export function RoomHeader({
  name,
  scene,
  onStartScene,
  onEndScene,
  isStartPending,
  isEndPending,
  roomIsPublic,
  onSetPrivacy,
  isPrivacyPending,
  canEdit = false,
  onEditRoom,
  hasActiveEncounter = false,
  hasActiveBattle = false,
  onRefreshRoomState,
  roomStateResyncStatus = 'idle',
  roomStateResyncError,
}: RoomHeaderProps) {
  const canSetPrivacy =
    scene?.viewer_can_gm === true &&
    (scene.privacy_mode === 'private' || (scene.privacy_mode === 'public' && !roomIsPublic));
  return (
    <div className="border-b px-3 py-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">{name}</h3>
        <div className="flex items-center gap-1">
          {onRefreshRoomState && (
            <Button
              variant="ghost"
              size="sm"
              className="min-h-11 px-2 text-xs text-foreground"
              onClick={onRefreshRoomState}
              disabled={roomStateResyncStatus === 'pending'}
              aria-label="Refresh room state"
            >
              {roomStateResyncStatus === 'pending' ? 'Refreshing…' : 'Refresh'}
            </Button>
          )}
          {canEdit && onEditRoom && (
            <Button
              variant="ghost"
              size="sm"
              className="min-h-11 px-2 text-xs text-foreground"
              onClick={onEditRoom}
            >
              Edit
            </Button>
          )}
        </div>
      </div>
      {roomStateResyncStatus !== 'idle' && (
        <p className="mt-1 text-xs text-muted-foreground" role="status" aria-live="polite">
          {roomStateResyncStatus === 'pending' && 'Refreshing…'}
          {roomStateResyncStatus === 'success' && 'Room refreshed.'}
          {roomStateResyncStatus === 'partial' && 'The room may be out of date. Retry.'}
          {roomStateResyncStatus === 'failure' &&
            (roomStateResyncError ?? 'Room refresh failed. Retry.')}
        </p>
      )}
      {scene ? (
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <Link to={`/scenes/${scene.id}`}>
            <Badge variant="secondary" className="text-xs">
              Scene: {scene.name}
            </Badge>
          </Link>
          <ScenePrivacyBadge mode={scene.privacy_mode} />
          {hasActiveEncounter && (
            <Badge variant="destructive" className="text-xs" data-testid="room-header-combat-badge">
              In Combat
            </Badge>
          )}
          {hasActiveBattle && (
            <Link to={`/scenes/${scene.id}/battle`}>
              <Badge
                variant="destructive"
                className="text-xs"
                data-testid="room-header-battle-badge"
              >
                Battle
              </Badge>
            </Link>
          )}
          {scene.has_unseen_observer && (
            <Badge variant="destructive" className="text-xs">
              OOC: an unseen observer is present
            </Badge>
          )}
          {canSetPrivacy && (
            <ScenePrivacyControl
              scene={scene}
              onSetPrivacy={onSetPrivacy}
              isPending={isPrivacyPending}
            />
          )}
          {scene.viewer_can_gm && (
            <Button
              variant="ghost"
              size="sm"
              className="min-h-11 px-2 text-xs text-destructive"
              onClick={onEndScene}
              disabled={isEndPending}
            >
              End
            </Button>
          )}
        </div>
      ) : (
        <Button
          variant="ghost"
          size="sm"
          className="mt-1 min-h-11 px-2 text-xs text-foreground"
          onClick={onStartScene}
          disabled={isStartPending}
        >
          Start Scene
        </Button>
      )}
    </div>
  );
}
