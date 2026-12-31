import { useState, useCallback, useMemo } from 'react';
import { useSceneInteractions } from '../hooks/useSceneInteractions';
import { useRoomPeople } from '../hooks/useRoomPeople';
import { threadNameFor, useThreading } from '../hooks/useThreading';
import { threadToComposerMode } from '../hooks/threadToComposerMode';
import { ThreadSidebar } from './ThreadSidebar';
import { ThreadFilterModal } from './ThreadFilterModal';
import { SceneMessages } from './SceneMessages';
import type { PoseUnitAvatarClickPersona } from './PoseUnit';
import type { ComposerMode } from '@/game/components/CommandInput';
import type { ActionAttachmentInfo } from '../actionTypes';
import type { Interaction } from '../types';
import { useViewerPersonaIds } from '@/checks/useViewerPersonaIds';
import { usePlayPreferences } from '@/game/playPreferences';
import { visibleRolls } from '@/game/feedRows';
import { useStickToBottom } from '@/game/hooks/useStickToBottom';
import { cn } from '@/lib/utils';
import { useAccount } from '@/store/hooks';

interface SceneInteractionPanelProps {
  sceneId: string;
  roomName: string;
  onComposerModeChange?: (mode: ComposerMode) => void;
  onAddTarget?: (personaName: string) => void;
  onAttachAction?: (action: ActionAttachmentInfo) => void;
  /** When true, shows the GM dramatic-moment tagging control on each pose (#1139). */
  canGm?: boolean;
  /** Avatar identity-click affordance passthrough to SceneMessages/PoseUnit (#2156). */
  onAvatarClick?: (persona: PoseUnitAvatarClickPersona) => void;
  /** Ask for new poses on a timer: a running scene whose page has no live connection. */
  poll?: boolean;
  /** Keep the newest pose in view, right above the composer. A finished scene opens at its start. */
  running?: boolean;
}

/** The feed loads newest first; a scene reads from its first pose down. */
function oldestFirst(a: Interaction, b: Interaction): number {
  return Date.parse(a.timestamp) - Date.parse(b.timestamp) || a.id - b.id;
}

export function SceneInteractionPanel({
  sceneId,
  roomName,
  onComposerModeChange,
  onAddTarget,
  onAttachAction,
  canGm,
  onAvatarClick,
  poll = false,
  running = false,
}: SceneInteractionPanelProps) {
  const {
    allInteractions: loadedInteractions,
    hasNextPage,
    fetchNextPage,
  } = useSceneInteractions(sceneId, null, poll);
  const { containerRef, contentRef } = useStickToBottom(running);
  const account = useAccount();
  const { preferences } = usePlayPreferences(account?.id);
  const viewerPersonaIds = useViewerPersonaIds();
  const allInteractions = useMemo(
    () =>
      [...visibleRolls(loadedInteractions, preferences.showOthersRolls, viewerPersonaIds)].sort(
        oldestFirst
      ),
    [loadedInteractions, preferences.showOthersRolls, viewerPersonaIds]
  );
  const people = useRoomPeople();
  const {
    threads: unnamedThreads,
    filteredInteractions,
    selectedThreadKey,
    enabledThreadKeys,
    toggleThreadVisibility,
    showAll,
    getHiddenPersonaIds,
    togglePersonaHidden,
  } = useThreading(allInteractions, roomName, { people });
  // Named for the player, as the box and the game page's rail name them (#5759).
  const threads = useMemo(
    () => unnamedThreads.map((t) => ({ ...t, label: threadNameFor(t, viewerPersonaIds) })),
    [unnamedThreads, viewerPersonaIds]
  );
  const [filterThreadKey, setFilterThreadKey] = useState<string | null>(null);

  // Destructured callbacks from useThreading are already stable (useCallback internally),
  // so this useCallback has stable deps and won't re-create unnecessarily. (Fix #4)
  const handleThreadClick = useCallback(
    (key: string) => {
      toggleThreadVisibility(key);
      if (onComposerModeChange) {
        const thread = threads.find((t) => t.key === key);
        if (thread) {
          onComposerModeChange(threadToComposerMode(thread, roomName, viewerPersonaIds));
        }
      }
    },
    [toggleThreadVisibility, threads, roomName, viewerPersonaIds, onComposerModeChange]
  );

  const handleShowAll = useCallback(() => {
    showAll();
    onComposerModeChange?.({
      command: 'pose',
      targets: [],
      label: `Pose in ${roomName}`,
    });
  }, [showAll, roomName, onComposerModeChange]);

  const filterThread = filterThreadKey ? threads.find((t) => t.key === filterThreadKey) : undefined;

  return (
    <div className="flex min-h-0 flex-1">
      {/* Thread Sidebar */}
      <ThreadSidebar
        threads={threads}
        selectedThreadKey={selectedThreadKey}
        enabledThreadKeys={enabledThreadKeys}
        isUnfiltered={enabledThreadKeys.size === 0}
        onThreadClick={handleThreadClick}
        onShowAll={handleShowAll}
        onOpenFilter={setFilterThreadKey}
      />

      {/* Scene Feed */}
      <div
        ref={containerRef}
        className={cn('min-w-0 flex-1 overflow-y-auto', running && 'max-h-[60vh]')}
      >
        <div ref={contentRef}>
          {hasNextPage && (
            <button onClick={() => fetchNextPage()} className="mb-4 px-4">
              Load earlier poses
            </button>
          )}
          <SceneMessages
            sceneId={sceneId}
            filteredInteractions={filteredInteractions}
            onAddTarget={onAddTarget}
            onAttachAction={onAttachAction}
            canGm={canGm}
            onAvatarClick={onAvatarClick}
          />
        </div>
      </div>

      {/* Filter Modal */}
      {filterThread && filterThreadKey && (
        <ThreadFilterModal
          open={!!filterThreadKey}
          onClose={() => setFilterThreadKey(null)}
          thread={filterThread}
          hiddenPersonaIds={getHiddenPersonaIds(filterThreadKey)}
          onTogglePersona={(id) => togglePersonaHidden(filterThreadKey, id)}
        />
      )}
    </div>
  );
}
