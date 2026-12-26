/**
 * React Query hooks for the distinctions system.
 *
 * Provides hooks for fetching distinction categories, distinctions,
 * and managing distinctions on character creation drafts.
 */

import { useMutation, useMutationState, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/evennia_replacements/api';
import { picksCost } from '@/character-creation/components/offers/syncHelpers';
import { characterCreationKeys } from '@/character-creation/queries';
import type { CharacterDraft } from '@/character-creation/types';
import type {
  AddDistinctionRequest,
  Distinction,
  DistinctionCategory,
  DistinctionDetail,
  DraftDistinctionEntry,
  SwapDistinctionRequest,
  SwapDistinctionResponse,
  SyncDistinctionEntry,
  SyncDistinctionsResponse,
} from '@/types/distinctions';

const BASE_URL = '/api/distinctions';

// =============================================================================
// Query Keys
// =============================================================================

export const distinctionKeys = {
  all: ['distinctions'] as const,
  categories: () => [...distinctionKeys.all, 'categories'] as const,
  lists: () => [...distinctionKeys.all, 'list'] as const,
  list: (filters: { category?: string; search?: string; draftId?: number }) =>
    [...distinctionKeys.lists(), filters] as const,
  details: () => [...distinctionKeys.all, 'detail'] as const,
  detail: (slug: string) => [...distinctionKeys.details(), slug] as const,
  draftDistinctions: (draftId: number) => [...distinctionKeys.all, 'draft', draftId] as const,
  /** The save of a draft's picks: one key, so every card grid sees a save in flight. */
  sync: (draftId: number) => [...distinctionKeys.all, 'sync', draftId] as const,
};

// =============================================================================
// API Functions
// =============================================================================

async function fetchCategories(): Promise<DistinctionCategory[]> {
  const res = await apiFetch(`${BASE_URL}/categories/`);
  if (!res.ok) {
    throw new Error('Failed to load distinction categories');
  }
  return res.json();
}

interface FetchDistinctionsParams {
  category?: string;
  search?: string;
  draftId?: number;
}

async function fetchDistinctions(params: FetchDistinctionsParams = {}): Promise<Distinction[]> {
  const searchParams = new URLSearchParams();

  if (params.category) {
    searchParams.append('category', params.category);
  }
  if (params.search) {
    searchParams.append('search', params.search);
  }
  if (params.draftId) {
    searchParams.append('draft_id', params.draftId.toString());
  }
  // By default, exclude variant children from the list view
  searchParams.append('exclude_variants', 'true');

  const queryString = searchParams.toString();
  const url = queryString
    ? `${BASE_URL}/distinctions/?${queryString}`
    : `${BASE_URL}/distinctions/`;

  const res = await apiFetch(url);
  if (!res.ok) {
    throw new Error('Failed to load distinctions');
  }
  return res.json();
}

async function fetchDistinctionDetail(slug: string): Promise<DistinctionDetail> {
  const res = await apiFetch(`${BASE_URL}/distinctions/${slug}/`);
  if (!res.ok) {
    throw new Error('Failed to load distinction details');
  }
  return res.json();
}

async function fetchDraftDistinctions(draftId: number): Promise<DraftDistinctionEntry[]> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/distinctions/`);
  if (!res.ok) {
    throw new Error('Failed to load draft distinctions');
  }
  return res.json();
}

async function addDistinctionToDraft(
  draftId: number,
  data: AddDistinctionRequest
): Promise<DraftDistinctionEntry> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/distinctions/`, {
    method: 'POST',
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Failed to add distinction');
  }
  return res.json();
}

async function removeDistinctionFromDraft(draftId: number, distinctionId: number): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/distinctions/${distinctionId}/`, {
    method: 'DELETE',
  });
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Failed to remove distinction');
  }
}

async function swapDistinctionsOnDraft(
  draftId: number,
  data: SwapDistinctionRequest
): Promise<SwapDistinctionResponse> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/distinctions/swap/`, {
    method: 'POST',
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Failed to swap distinctions');
  }
  return res.json();
}

async function syncDistinctionsOnDraft(
  draftId: number,
  entries: SyncDistinctionEntry[]
): Promise<SyncDistinctionsResponse> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/distinctions/sync/`, {
    method: 'PUT',
    body: JSON.stringify({ distinctions: entries }),
  });
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Failed to sync distinctions');
  }
  return res.json();
}

// =============================================================================
// Query Hooks
// =============================================================================

/**
 * Fetch all distinction categories.
 */
export function useDistinctionCategories() {
  return useQuery({
    queryKey: distinctionKeys.categories(),
    queryFn: fetchCategories,
  });
}

/**
 * Fetch distinctions with optional filtering.
 *
 * @param params.category - Filter by category slug
 * @param params.search - Search in name, description, tags, effects
 * @param params.draftId - Include lock status based on draft's existing distinctions
 */
export function useDistinctions(
  params: FetchDistinctionsParams = {},
  options?: { enabled?: boolean }
) {
  return useQuery({
    queryKey: distinctionKeys.list(params),
    queryFn: () => fetchDistinctions(params),
    enabled: options?.enabled ?? true,
  });
}

/**
 * Fetch detailed information for a single distinction.
 *
 * @param slug - The distinction's slug identifier
 */
export function useDistinctionDetail(slug: string | undefined) {
  return useQuery({
    queryKey: distinctionKeys.detail(slug!),
    queryFn: () => fetchDistinctionDetail(slug!),
    enabled: !!slug,
  });
}

/**
 * Fetch distinctions currently on a character creation draft.
 *
 * @param draftId - The draft ID to fetch distinctions for
 */
export function useDraftDistinctions(draftId: number | undefined) {
  return useQuery({
    queryKey: distinctionKeys.draftDistinctions(draftId!),
    queryFn: () => fetchDraftDistinctions(draftId!),
    enabled: !!draftId,
  });
}

// =============================================================================
// Mutation Hooks
// =============================================================================

/**
 * Add a distinction to a character creation draft.
 *
 * Invalidates the draft distinctions query on success.
 */
export function useAddDistinction(draftId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (data: AddDistinctionRequest) => addDistinctionToDraft(draftId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: distinctionKeys.draftDistinctions(draftId),
      });
      // Also invalidate the distinctions list to refresh lock status
      queryClient.invalidateQueries({
        queryKey: distinctionKeys.lists(),
      });
    },
  });
}

/**
 * Remove a distinction from a character creation draft.
 *
 * Invalidates the draft distinctions query on success.
 */
export function useRemoveDistinction(draftId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (distinctionId: number) => removeDistinctionFromDraft(draftId, distinctionId),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: distinctionKeys.draftDistinctions(draftId),
      });
      // Also invalidate the distinctions list to refresh lock status
      queryClient.invalidateQueries({
        queryKey: distinctionKeys.lists(),
      });
    },
  });
}

/**
 * Swap mutually exclusive distinctions on a draft.
 *
 * This atomically removes one distinction and adds another.
 * Invalidates the draft distinctions query on success.
 */
export function useSwapDistinction(draftId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (data: SwapDistinctionRequest) => swapDistinctionsOnDraft(draftId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: distinctionKeys.draftDistinctions(draftId),
      });
      // Also invalidate the distinctions list to refresh lock status
      queryClient.invalidateQueries({
        queryKey: distinctionKeys.lists(),
      });
    },
  });
}

/**
 * Sync all distinctions on a draft at once.
 *
 * This replaces all distinctions with the provided list in a single API call.
 * Use this for bulk updates instead of individual add/remove calls.
 */
/**
 * The picks a save in flight is writing for this draft, or null when none is (#5134).
 *
 * Every card grid on a page reads this: the clicked card shows its pick at once, and
 * no grid computes a new save from the list the one in flight is about to replace
 * (two grids each hold their own mutation, so one grid's `isPending` says nothing to
 * the other).
 */
export function usePendingSync(draftId: number): SyncDistinctionEntry[] | null {
  const pending = useMutationState({
    filters: { mutationKey: distinctionKeys.sync(draftId), status: 'pending' },
    select: (mutation) => mutation.state.variables as SyncDistinctionEntry[],
  });
  return pending.length > 0 ? pending[pending.length - 1] : null;
}

export function useSyncDistinctions(draftId: number) {
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationKey: distinctionKeys.sync(draftId),
    mutationFn: (entries: SyncDistinctionEntry[]) => syncDistinctionsOnDraft(draftId, entries),
    // A read of the list that is out was answered before this save: landing after it, it
    // would put the old list back, and the next pick would let go of this one.
    onMutate: () =>
      queryClient.cancelQueries({ queryKey: distinctionKeys.draftDistinctions(draftId) }),
    onSuccess: (saved) => {
      // The save answers with the draft's whole list (#5134): put it in the cache
      // as it stands. Asking for the same list again made every card wait on a
      // second request before it showed its pick.
      queryClient.setQueryData(distinctionKeys.draftDistinctions(draftId), saved.distinctions);
      // The points move with the list (#5141). The cached draft's totals were added up
      // from its own list, and every entry carries the price the server charged, so the
      // new totals are the old ones re-priced; the draft fetch below then replaces them
      // with the server's own figures. Waiting for that fetch left the purse on the old
      // number for the length of the heaviest request on the page.
      queryClient.setQueryData<CharacterDraft>(characterCreationKeys.draft(), (draft) => {
        if (!draft || draft.id !== draftId) return draft;
        const moved = picksCost(saved.distinctions) - picksCost(draft.draft_data.distinctions);
        return {
          ...draft,
          cg_points_spent: draft.cg_points_spent + moved,
          cg_points_remaining: draft.cg_points_remaining - moved,
          draft_data: { ...draft.draft_data, distinctions: saved.distinctions },
        };
      });
      // Also invalidate the distinctions list to refresh lock status
      queryClient.invalidateQueries({
        queryKey: distinctionKeys.lists(),
      });
      // Invalidate the draft: a card can move the statistics budget (free points)
      queryClient.invalidateQueries({
        queryKey: characterCreationKeys.draft(),
      });
      // Distinction spends move the CG point budget (2026-07 audit): without
      // this, the Review page's "unspent points -> bonus XP" banner and the
      // submit-confirmation numbers stayed stale for up to 5 minutes.
      queryClient.invalidateQueries({
        queryKey: characterCreationKeys.draftCGPoints(draftId),
      });
      // Every chapter's offers can shift after a sync (a taken CHOICE closes
      // its siblings, a state drawback carries/vanishes, #3675): invalidate
      // every chapter's cached offers for this draft with one prefix match.
      queryClient.invalidateQueries({
        queryKey: [...characterCreationKeys.all, 'draft-offers', draftId],
      });
      // A card changed in revisions shows on the waiting sheet at once (#5206).
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.waitingSheet(draftId) });
    },
    // A refused save was built on a list the draft no longer holds (another tab changed it):
    // read it again, or every later pick sends the same list and is refused too.
    onError: () => {
      queryClient.invalidateQueries({ queryKey: distinctionKeys.draftDistinctions(draftId) });
      queryClient.invalidateQueries({
        queryKey: [...characterCreationKeys.all, 'draft-offers', draftId],
      });
    },
  });
  // The picks a save in flight is writing, from this grid or any other on the page.
  const pendingEntries = usePendingSync(draftId);
  return { ...mutation, pendingEntries };
}
