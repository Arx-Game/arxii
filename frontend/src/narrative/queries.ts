/**
 * Narrative React Query hooks
 */

import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query';
import {
  acknowledgeDelivery,
  broadcastGemit,
  getCategoryMutes,
  getGemits,
  getMyMessages,
  getStoryMutes,
  muteCategory,
  muteStory,
  unmuteCategory,
  unmuteStory,
} from './api';
import { useActiveCharacterId } from '@/gm-adjudication/useActiveCharacterId';
import { useAppSelector } from '@/store/hooks';
import type {
  BroadcastGemitBody,
  GemitListParams,
  MyMessagesQueryParams,
  UserCategoryMuteCreateBody,
  UserStoryMuteCreateBody,
} from './types';

export const narrativeKeys = {
  all: ['narrative'] as const,
  myMessages: (characterId: number | null, filters?: MyMessagesQueryParams) =>
    [...narrativeKeys.all, 'my-messages', characterId, filters] as const,
  messageList: (characterId: number, filters: MyMessagesQueryParams) =>
    [...narrativeKeys.all, 'message-list', characterId, filters] as const,
  gemits: (params?: GemitListParams) => [...narrativeKeys.all, 'gemits', params] as const,
  storyMutes: () => [...narrativeKeys.all, 'story-mutes'] as const,
  categoryMutes: () => [...narrativeKeys.all, 'category-mutes'] as const,
};

// Alias for the gemit list root, invalidated when a gemit arrives on the game socket.
export const gemitKeys = {
  all: ['narrative', 'gemits'] as const,
};

/** The first page of one character's story messages; idle while there is no character. */
export function useMyMessages(characterId: number | null, filters?: MyMessagesQueryParams) {
  // The badge that consumes this hook is rendered unconditionally in the
  // global Header, so without an auth guard the query fires on the login
  // page itself, gets 403, and `throwOnError: true` blows the page up via
  // the error boundary. Guard on the cached account so unauthenticated
  // page loads stay quiet.
  const account = useAppSelector((s) => s.auth.account);
  return useQuery({
    queryKey: narrativeKeys.myMessages(characterId, filters),
    queryFn: () => getMyMessages(characterId as number, filters),
    enabled: !!account && characterId !== null,
    throwOnError: true,
  });
}

/**
 * One character's story messages, a page added below the last on each "Load more". A
 * refetch walks the pages again from the first, so a page that has emptied (its last unread
 * message was acknowledged) is not asked for.
 */
export function useMessageList(characterId: number, filters: MyMessagesQueryParams) {
  return useInfiniteQuery({
    queryKey: narrativeKeys.messageList(characterId, filters),
    queryFn: ({ pageParam }) => getMyMessages(characterId, { ...filters, page: pageParam }),
    initialPageParam: 1,
    getNextPageParam: (lastPage, pages) => (lastPage.next ? pages.length + 1 : undefined),
    throwOnError: true,
  });
}

export function useAcknowledgeDelivery() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: acknowledgeDelivery,
    onSuccess: () => refreshStoryMessages(queryClient),
  });
}

/** The story messages, their number in the header, and each character's number in the Hall. */
export function refreshStoryMessages(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: narrativeKeys.all }).catch(() => {});
  queryClient.invalidateQueries({ queryKey: ['my-roster-entries'] }).catch(() => {});
}

/** The number of unread story messages of the character that is played. */
export function useUnreadNarrativeCount() {
  const { data } = useMyMessages(useActiveCharacterId(), { acknowledged: false });
  return data?.count ?? 0;
}

// ---------------------------------------------------------------------------
// Gemit hooks (Wave 8)
// ---------------------------------------------------------------------------

export function useGemits(params?: GemitListParams) {
  return useQuery({
    queryKey: narrativeKeys.gemits(params),
    queryFn: () => getGemits(params),
    throwOnError: true,
  });
}

export function useBroadcastGemit() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: BroadcastGemitBody) => broadcastGemit(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: gemitKeys.all }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// UserStoryMute hooks (Wave 9)
// ---------------------------------------------------------------------------

export function useStoryMutes() {
  return useQuery({
    queryKey: narrativeKeys.storyMutes(),
    queryFn: getStoryMutes,
    throwOnError: true,
  });
}

export function useMuteStory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: UserStoryMuteCreateBody) => muteStory(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: narrativeKeys.storyMutes() }).catch(() => {});
    },
  });
}

export function useUnmuteStory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (muteId: number) => unmuteStory(muteId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: narrativeKeys.storyMutes() }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// UserCategoryMute hooks (#1522) — squelch a whole category (e.g. WEATHER echo)
// ---------------------------------------------------------------------------

export function useCategoryMutes() {
  return useQuery({
    queryKey: narrativeKeys.categoryMutes(),
    queryFn: getCategoryMutes,
    throwOnError: true,
  });
}

export function useMuteCategory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: UserCategoryMuteCreateBody) => muteCategory(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: narrativeKeys.categoryMutes() }).catch(() => {});
    },
  });
}

export function useUnmuteCategory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (muteId: number) => unmuteCategory(muteId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: narrativeKeys.categoryMutes() }).catch(() => {});
    },
  });
}
