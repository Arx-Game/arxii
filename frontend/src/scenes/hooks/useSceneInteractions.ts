import { skipToken, useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { useEffect, useMemo, useRef } from 'react';
import { createSelector } from '@reduxjs/toolkit';
import { fetchInteractions } from '../queries';
import { confirmedReadsKey, poseReceiptKey, sceneFeedQueryKey } from '../sceneFeedCache';
import type { Interaction } from '../types';
import { useAppSelector } from '@/store/hooks';
import type { InteractionWsMetadata, InteractionWsPayload } from '@/hooks/types';
import { bodyTextOf, getNarrativeBody, hasLostBody } from '@/game/narrativeRetention';
import type { RootState } from '@/store/store';

export const FEED_POLL_MS = 15_000;

/** Convert a WebSocket interaction payload to the full Interaction shape for display. */
export function wsPayloadToInteraction(
  payload: InteractionWsPayload | InteractionWsMetadata
): Interaction {
  return {
    id: payload.id,
    persona: payload.persona,
    content: bodyTextOf({
      id: payload.id,
      timestamp: payload.timestamp,
      scene_id: payload.scene_id,
      content: 'content' in payload ? payload.content : undefined,
    }),
    // The rendered sentence (#3858) travels with the row; metadata rows resolve
    // it from the bounded body cache and older payloads fall back to content.
    line: ('line' in payload ? payload.line : undefined) ?? getNarrativeBody(payload)?.line,
    check_lines: payload.check_lines ?? [],
    mode: payload.mode,
    visibility: payload.visibility ?? 'default',
    timestamp: payload.timestamp,
    scene: payload.scene_id,
    reactions: payload.reactions ?? [],
    reaction_windows: payload.reaction_windows,
    dramatic_moment_tags: payload.dramatic_moment_tags,
    availability: payload.availability,
    is_favorited: false,
    is_muted: payload.is_muted,
    place: payload.place_id,
    place_name: payload.place_name,
    receiver_persona_ids: payload.receiver_persona_ids ?? [],
    target_persona_ids: payload.target_persona_ids ?? [],
    thread_id: payload.thread_id ?? null,
    root_thread_id: payload.root_thread_id ?? null,
    reply_to: payload.reply_to ?? null,
    narrates: payload.narrates ?? null,
    // The generated link narrows `mode` to the enum; the feed type keeps it a string.
    action_links: (payload.action_links ?? []) as Interaction['action_links'],
    attributed_companion:
      payload.attributed_companion_id != null
        ? { id: payload.attributed_companion_id, name: payload.attributed_companion_name ?? '' }
        : null,
    // The room-wide endorsement fields ride the frame (#4508); an older frame falls back
    // to empty. The viewer's own (`my_*`, `entry_endorsed_by_me`) are never broadcast.
    pose_kind: payload.pose_kind ?? 'standard',
    endorsee_sheet_id: payload.endorsee_sheet_id ?? null,
    endorsable_resonances: payload.endorsable_resonances ?? [],
    pose_endorsers: payload.pose_endorsers ?? [],
    act_marks: payload.act_marks ?? [],
    pending_picks: payload.pending_picks ?? [],
    my_pose_endorsement: null,
    entry_endorsers: payload.entry_endorsers ?? [],
    entry_endorsed_by_me: false,
  };
}

/**
 * The feed rows the viewer reads: every REST row, then the live frames for poses the REST
 * pages do not hold yet. A row the REST feed holds always wins over a live frame for the same
 * pose, because a frame never carries what is per-viewer (`pending_picks`, a mark's `can_undo`,
 * `my_pose_endorsement`): a later frame must not overwrite what a refetch brought (#5327). The
 * interaction-changed notice refetches the row into the REST cache, which is what ends a live
 * frame's reign.
 *
 * REST pages are newest-first and live rows arrive chronologically; this order is not display
 * order. Display order comes from the reader's timestamp sort (game/feedRows.ts).
 */
export function mergeFeedWithLive(
  rest: Interaction[],
  live: (InteractionWsPayload | InteractionWsMetadata)[],
  confirmed?: ReadonlySet<string>
): Interaction[] {
  const seen = new Set<string>();
  function firstCopy(row: Pick<Interaction, 'id' | 'timestamp'>) {
    const key = poseReceiptKey(row);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  }
  return [
    ...rest.filter(firstCopy),
    ...live
      .filter((frame) => !hasLostBody(frame) && firstCopy(frame))
      .map((frame) => {
        const row = wsPayloadToInteraction(frame);
        if (confirmed?.has(poseReceiptKey(row))) row.is_unread = false;
        return row;
      }),
  ];
}

/**
 * The live frames the feed cannot show yet: a stored scene's row whose text this tab let go and
 * the REST pages do not hold. They are left out until the REST history brings them back (#5482),
 * so the reader never shows a line without its text.
 */
export function framesToReload(
  rest: Interaction[],
  live: (InteractionWsPayload | InteractionWsMetadata)[]
): number[] {
  const restIds = new Set(rest.map((row) => row.id));
  return live.filter((frame) => !restIds.has(frame.id) && hasLostBody(frame)).map((f) => f.id);
}

/**
 * Backfills a scene's interactions via REST (paginated, cursor-based) and
 * merges in any newer ones that have arrived over the WebSocket while the
 * page was open. `sceneId` is optional so composition roots like `GamePage`
 * (#2156) — which may render with no active scene — can call this hook
 * unconditionally (satisfying the rules of hooks) without triggering a
 * REST fetch or matching the WS selector against every session.
 */
export function useSceneInteractions(
  sceneId: string | undefined,
  viewerKey?: string | null,
  /** Read the feed again on a timer, for a page that has no live connection. */
  poll = false
) {
  const activeCharacter = useAppSelector((state) => state.game.active);
  const accountId = useAppSelector((state) => state.auth.account?.id ?? null);
  const queryViewerKey = viewerKey === null ? undefined : (viewerKey ?? activeCharacter);

  // Memoized selector: only recomputes when the sceneInteractions array reference changes,
  // not on every Redux state change (Fix #2)
  const selectSceneInteractions = useMemo(
    () =>
      createSelector(
        (state: RootState) => state.game.sessions[activeCharacter ?? '']?.sceneInteractions,
        (interactions) =>
          sceneId === undefined
            ? []
            : (interactions ?? []).filter(
                (ws) => ws.scene_id !== null && ws.scene_id.toString() === sceneId
              )
      ),
    [activeCharacter, sceneId]
  );
  const wsInteractions = useAppSelector(selectSceneInteractions);

  const interactionsQuery = useInfiniteQuery<{
    results: Interaction[];
    next?: string;
  }>({
    queryKey: sceneFeedQueryKey({
      sceneId: sceneId ?? 'none',
      accountId,
      viewerKey: queryViewerKey,
    }),
    queryFn: ({ pageParam }) =>
      fetchInteractions(sceneId as string, pageParam as string | undefined),
    getNextPageParam: (lastPage) => {
      if (!lastPage.next) return undefined;
      try {
        const url = new URL(lastPage.next);
        return url.searchParams.get('cursor') ?? undefined;
      } catch {
        return undefined;
      }
    },
    initialPageParam: undefined as string | undefined,
    maxPages: 12,
    enabled: sceneId !== undefined,
    refetchInterval: poll ? FEED_POLL_MS : false,
  });

  const restInteractions = useMemo(
    () =>
      interactionsQuery.data?.pages.flatMap(
        (page) => (page as { results: Interaction[] }).results
      ) ?? [],
    [interactionsQuery.data?.pages]
  );

  // A live frame can outlast the paginated feed window that held its receipt.
  const { data: confirmed } = useQuery<Set<string>>({
    queryKey: confirmedReadsKey(accountId),
    queryFn: skipToken,
  });
  const allInteractions = useMemo(
    () => mergeFeedWithLive(restInteractions, wsInteractions, confirmed),
    [restInteractions, wsInteractions, confirmed]
  );

  // A row whose text left the cache comes back from the scene's REST history: read the pages
  // again once per set of such rows (#5482). Older ones page in through "Load earlier history".
  const reloadKey = framesToReload(restInteractions, wsInteractions).join(',');
  const { refetch, isFetching } = interactionsQuery;
  const reloadedFor = useRef('');
  useEffect(() => {
    if (!reloadKey || isFetching || reloadedFor.current === reloadKey) return;
    reloadedFor.current = reloadKey;
    void refetch();
  }, [reloadKey, isFetching, refetch]);

  return {
    allInteractions,
    hasNextPage: interactionsQuery.hasNextPage,
    fetchNextPage: interactionsQuery.fetchNextPage,
  };
}
