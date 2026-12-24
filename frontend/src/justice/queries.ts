/**
 * Justice React Query hooks (#1765).
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';

import { reactToWindow } from '@/scenes/queries';
import {
  fetchMyCase,
  fetchPersonaHeat,
  fetchWantedList,
  getPendingWitnessWindows,
  postBribe,
  postEvidence,
  postLieLow,
  postPardon,
  postTrial,
} from './api';

export type { PaginatedPendingReactionWindowList, PendingReactionWindow } from './api';

/**
 * The viewer's own warrant rows — where their active persona is wanted.
 * Names the character in the request: see `fetchPersonaHeat`.
 */
export function usePersonaHeat(characterSheetId: number | null) {
  return useQuery({
    queryKey: ['justice', 'heat', characterSheetId],
    queryFn: () => fetchPersonaHeat(characterSheetId as number),
    enabled: characterSheetId !== null,
  });
}

/**
 * The area's wanted board. The server reads the acting character from the request's
 * character this tab plays; `viewerEntryId` only splits the cache per character.
 */
export function useWantedList(areaId: number | null, viewerEntryId?: number | null) {
  return useQuery({
    queryKey: ['justice', 'wanted', areaId, viewerEntryId ?? null],
    queryFn: () => fetchWantedList(areaId as number),
    enabled: areaId != null,
  });
}

/**
 * The viewer's own awaiting-trial case, if any (#2378). Disabled without a character;
 * `viewerEntryId` splits the cache per character and is not sent.
 */
export function useMyCase(viewerEntryId: number | null) {
  return useQuery({
    queryKey: ['justice', 'my-case', viewerEntryId],
    queryFn: () => fetchMyCase(),
    enabled: viewerEntryId !== null,
  });
}

export function useSubmitEvidenceMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ caseId, manufactured }: { caseId: number; manufactured: boolean }) =>
      postEvidence(caseId, manufactured),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['justice'] }).catch(() => {});
    },
    onError: (error: Error) => {
      toast.error(error.message);
    },
  });
}

export function useInitiateTrialMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ caseId }: { caseId: number }) => postTrial(caseId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['justice'] }).catch(() => {});
    },
  });
}

export function usePardonMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ areaId, targetPersonaId }: { areaId: number; targetPersonaId: number }) =>
      postPardon(areaId, targetPersonaId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['justice'] }).catch(() => {});
    },
  });
}

export function useLieLowMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ areaId, end }: { areaId: number; end?: boolean }) =>
      postLieLow(areaId, end ?? false),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['justice'] }).catch(() => {});
    },
  });
}

export function useBribeMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ areaId }: { areaId: number }) => postBribe(areaId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['justice'] }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// Witness reaction windows (#2987)
// ---------------------------------------------------------------------------

const pendingWitnessWindowsKey = ['justice', 'reaction-windows', 'pending', 'witness'] as const;

/**
 * Pending witness reaction windows for the active persona. Mounted only inside
 * the active scene view (a witness window can only open there), so the 5 s
 * poll runs only where it matters.
 * throwOnError deliberately NOT set: same rationale as
 * usePendingEntryFlourishOffers (@/magic/queries) - this backs an
 * overlay/strip that must degrade to rendering nothing on fetch errors.
 */
export function usePendingWitnessWindows(enabled: boolean = true) {
  return useQuery({
    queryKey: pendingWitnessWindowsKey,
    queryFn: () => getPendingWitnessWindows(),
    refetchInterval: 5_000,
    enabled,
  });
}

/**
 * React to a pending window with one of its choice slugs, via the shared
 * reactToWindow transport (POST /api/reaction-windows/{id}/react/).
 * On success invalidates the pending inbox so the answered window clears.
 */
export function useReactToWindow() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      windowId,
      personaId,
      choice,
    }: {
      windowId: number;
      personaId: number;
      choice: string;
    }) => reactToWindow(windowId, { persona_id: personaId, choice }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: pendingWitnessWindowsKey }).catch(() => {});
    },
  });
}
