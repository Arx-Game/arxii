/**
 * React Query hooks for the boards system (#3286).
 */

import { useQuery } from '@tanstack/react-query';

import { useActiveCharacterId } from '@/gm-adjudication/useActiveCharacterId';
import { fetchBoardForOrg, fetchBoardForRoom, fetchBoardPosts } from './api';

/**
 * A board and its posts are read as the character the tab plays (membership, and the name a
 * masked poster shows), so each key carries that character's id last. `posts(boardId)` with
 * no id is the prefix a write invalidates.
 */
export const BOARD_KEYS = {
  forRoom: (roomProfileId: number, characterId: number | null) =>
    ['boards', 'forRoom', roomProfileId, characterId] as const,
  forOrg: (organizationId: number, characterId: number | null) =>
    ['boards', 'forOrg', organizationId, characterId] as const,
  posts: (boardId: number, characterId?: number | null) =>
    ['boards', 'posts', boardId, ...(characterId === undefined ? [] : [characterId])] as const,
};

/** The room's LOCATION board — null when the room carries no Notice Board feature. */
export function useBoardForRoomQuery(roomProfileId?: number | null) {
  const characterId = useActiveCharacterId();
  return useQuery({
    queryKey: BOARD_KEYS.forRoom(roomProfileId ?? 0, characterId),
    queryFn: () => fetchBoardForRoom(roomProfileId as number),
    enabled: roomProfileId != null && roomProfileId > 0,
  });
}

/** The org's board — visible only to active members (server-side gated). */
export function useBoardForOrgQuery(organizationId?: number | null) {
  const characterId = useActiveCharacterId();
  return useQuery({
    queryKey: BOARD_KEYS.forOrg(organizationId ?? 0, characterId),
    queryFn: () => fetchBoardForOrg(organizationId as number),
    enabled: organizationId != null && organizationId > 0,
  });
}

/** Active posts on a board, newest-first (server-side display-capped). */
export function useBoardPostsQuery(boardId?: number | null) {
  const characterId = useActiveCharacterId();
  return useQuery({
    queryKey: BOARD_KEYS.posts(boardId ?? 0, characterId),
    queryFn: () => fetchBoardPosts(boardId as number),
    enabled: boardId != null && boardId > 0,
  });
}
