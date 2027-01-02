/**
 * Rituals React Query hooks
 *
 * Wraps api.ts functions with React Query hooks.
 * ritualKeys factory provides consistent query keys for cache invalidation.
 *
 * Also covers RitualSession hooks (Covenants Slice B, Phase 9).
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useInAPage } from '@/lib/pageReads';
import * as api from './api';
import type {
  AnimaRitualPatchBody,
  AnimaRitualPicksBody,
  RitualSessionAcceptRequest,
  RitualSessionDraftRequest,
} from './api';
import { magicKeys } from '@/magic/queries';
import { useAppSelector } from '@/store/hooks';
import type { PerformRitualRequest, Ritual } from './types';

// ---------------------------------------------------------------------------
// Query key factory
// ---------------------------------------------------------------------------

export const ritualKeys = {
  all: ['rituals'] as const,
  list: () => [...ritualKeys.all, 'list'] as const,
  detail: (id: number) => [...ritualKeys.all, 'detail', id] as const,
};

export const animaRitualKeys = {
  all: ['anima-ritual'] as const,
  // Under the resonance list so every action that changes her resonances re-reads the choices.
  choices: (characterSheetId: number) =>
    [...magicKeys.characterResonanceList(), 'anima-ritual-choices', characterSheetId] as const,
  endorsements: (sceneId: number) => [...animaRitualKeys.all, 'endorsements', sceneId] as const,
};

export const ritualSessionKeys = {
  all: ['ritual-sessions'] as const,
  inbox: () => [...ritualSessionKeys.all, 'inbox'] as const,
  outbox: () => [...ritualSessionKeys.all, 'outbox'] as const,
  detail: (id: number) => [...ritualSessionKeys.all, 'detail', id] as const,
  /** Sessions whose captured origin scene is `sceneId` (#2159) — `RitualProposedChip`. */
  forScene: (sceneId: number) => [...ritualSessionKeys.all, 'for-scene', sceneId] as const,
  forCharacter: (characterId: number) =>
    [...ritualSessionKeys.all, 'for-character', characterId] as const,
};

// ---------------------------------------------------------------------------
// Read hooks
// ---------------------------------------------------------------------------

export function useRituals() {
  return useQuery({
    queryKey: ritualKeys.list(),
    queryFn: () => api.getRituals(),
    // The forms list what the character holds and belongs to, which play changes (#5765).
    refetchOnMount: 'always',
    throwOnError: true,
  });
}

export function useRitual(id: number) {
  return useQuery({
    queryKey: ritualKeys.detail(id),
    queryFn: () => api.getRitual(id),
    enabled: id > 0,
    throwOnError: true,
  });
}

// ---------------------------------------------------------------------------
// Mutation hooks
// ---------------------------------------------------------------------------

export function usePerformRitual() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PerformRitualRequest) => api.performRitual(body),
    onSuccess: () => {
      // Invalidate ritual list in case ritual state changes are reflected there,
      // and the broad 'all' key so any downstream ritual-affected data refreshes.
      qc.invalidateQueries({ queryKey: ritualKeys.list() }).catch(() => {});
      qc.invalidateQueries({ queryKey: ritualKeys.all }).catch(() => {});
    },
  });
}

export function usePatchRitual() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: AnimaRitualPatchBody }) =>
      api.patchRitual(id, body),
    onSuccess: (data: Ritual) => {
      qc.invalidateQueries({ queryKey: ritualKeys.detail(data.id) }).catch(() => {});
      qc.invalidateQueries({ queryKey: ritualKeys.list() }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// Anima ritual picks, attunement and the partner's answer (#5280)
// ---------------------------------------------------------------------------

export function useAnimaRitualChoices(characterSheetId: number, enabled = true) {
  return useQuery({
    queryKey: animaRitualKeys.choices(characterSheetId),
    queryFn: () => api.fetchAnimaRitualChoices(characterSheetId),
    enabled: enabled && characterSheetId > 0,
  });
}

function useRefreshAnimaRitual() {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: animaRitualKeys.all }).catch(() => {});
    // The attunement pays resonance, and the choices live under this key.
    qc.invalidateQueries({ queryKey: magicKeys.characterResonanceList() }).catch(() => {});
    qc.invalidateQueries({ queryKey: ritualKeys.all }).catch(() => {});
    qc.invalidateQueries({ queryKey: ['character-sheets'] }).catch(() => {});
  };
}

export function useDefineAnimaRitual(characterSheetId: number) {
  const refresh = useRefreshAnimaRitual();
  return useMutation({
    mutationFn: (body: api.AnimaRitualDefineBody) => api.defineAnimaRitual(characterSheetId, body),
    onSuccess: refresh,
  });
}

export function useSetUpAnimaRitual(characterSheetId: number) {
  const refresh = useRefreshAnimaRitual();
  return useMutation({
    mutationFn: (body: AnimaRitualPicksBody) => api.setUpAnimaRitual(characterSheetId, body),
    onSuccess: refresh,
  });
}

export function useAttuneAnimaRitual(characterSheetId: number) {
  const refresh = useRefreshAnimaRitual();
  return useMutation({
    mutationFn: (body: AnimaRitualPicksBody) => api.attuneAnimaRitual(characterSheetId, body),
    onSuccess: refresh,
  });
}

/**
 * The rituals in a scene waiting for the requester's answer. Refetches every 5 s, the cadence
 * `ConsentPrompt` uses for its pending requests. Like that prompt it degrades to nothing on a
 * failed fetch instead of throwing into the page's error boundary.
 */
export function useAnimaRitualEndorsements(sceneId: number | null) {
  return useQuery({
    queryKey: animaRitualKeys.endorsements(sceneId ?? 0),
    queryFn: () => api.fetchAnimaRitualEndorsements(sceneId as number),
    enabled: sceneId != null && sceneId > 0,
    refetchInterval: 5_000,
  });
}

export function useAnswerAnimaRitual() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, endorse }: { id: number; endorse: boolean }) =>
      api.answerAnimaRitualEndorsement(id, endorse),
    // Settled, not only success: a refused answer (already answered, scene over) clears the
    // stale row at once instead of leaving it for the next poll.
    onSettled: () => {
      qc.invalidateQueries({ queryKey: animaRitualKeys.all }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// RitualSession read hooks (Covenants Slice B)
// ---------------------------------------------------------------------------

/**
 * Polls every 5 s — inbox is the primary notification surface for pending invitations.
 * Matches the polling cadence used in magic/queries.ts for active-state checks.
 */
export function useRitualSessionInbox() {
  // The header's badge reads this too, and never throws (`lib/pageReads`).
  const inAPage = useInAPage();
  // Inbox is consumed by a header badge rendered on every page, so without
  // an auth guard it polls /api/magic/rituals/sessions/ unconditionally,
  // gets 403 on the login page, and `throwOnError` blows the page up via
  // the error boundary. Skip the poll until the account is loaded.
  const account = useAppSelector((s) => s.auth.account);
  return useQuery({
    queryKey: ritualSessionKeys.inbox(),
    queryFn: () => api.fetchRitualSessionInbox(),
    enabled: !!account,
    staleTime: 5_000,
    refetchInterval: 5_000,
    throwOnError: inAPage,
  });
}

/**
 * Polls every 5 s — outbox lets the initiator watch participant responses in real time.
 */
export function useRitualSessionOutbox() {
  // Same auth guard as the inbox above — see comment there.
  const account = useAppSelector((s) => s.auth.account);
  return useQuery({
    queryKey: ritualSessionKeys.outbox(),
    queryFn: () => api.fetchRitualSessionOutbox(),
    enabled: !!account,
    staleTime: 5_000,
    refetchInterval: 5_000,
    throwOnError: true,
  });
}

export function useRitualSessionDetail(id: number) {
  return useQuery({
    queryKey: ritualSessionKeys.detail(id),
    queryFn: () => api.fetchRitualSessionDetail(id),
    enabled: id > 0,
    // Liveness (2026-07 audit): the detail page promises "polling for live
    // updates" but only the inbox/outbox polled — the initiator's "waiting
    // for participants" panel and disabled Fire button never updated without
    // a manual reload, deadlocking the fire flow. Matches the inbox cadence.
    refetchInterval: (query) => (api.isSessionOver(query.state.error) ? false : 5_000),
    // A 404 is the page's own "performed or called off" line, on a first read too.
    throwOnError: (error, query) => !api.isSessionOver(error) && query.state.data === undefined,
  });
}

/**
 * Backs `RitualProposedChip` (#2159 Task 7) — a passive, widely-mounted info
 * chip (`/game` scene surface + `SceneDetailPage`), so `throwOnError` is
 * deliberately NOT set (mirrors `usePendingAlterations` in
 * `magic/queries.ts`): a fetch failure here must degrade to rendering
 * nothing, not crash the surrounding page through the error boundary.
 */
export function useRitualSessionsForScene(sceneId: number | null) {
  return useQuery({
    queryKey: ritualSessionKeys.forScene(sceneId ?? 0),
    queryFn: () => api.fetchRitualSessionsForScene(sceneId as number),
    enabled: sceneId != null && sceneId > 0,
    // The row is deleted once the ritual is performed, so a read that is not repeated links nowhere.
    refetchInterval: 5_000,
  });
}

/** Backs `RoomRituals`. Like the chip's query above, a failed read shows nothing. */
export function useRitualSessionsForCharacter(characterId: number) {
  return useQuery({
    queryKey: ritualSessionKeys.forCharacter(characterId),
    queryFn: () => api.fetchRitualSessionsForCharacter(characterId),
    refetchInterval: 5_000,
  });
}

// ---------------------------------------------------------------------------
// RitualSession mutation hooks (Covenants Slice B)
// ---------------------------------------------------------------------------

export function useDraftRitualSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RitualSessionDraftRequest) => api.draftRitualSession(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ritualSessionKeys.inbox() }).catch(() => {});
      qc.invalidateQueries({ queryKey: ritualSessionKeys.outbox() }).catch(() => {});
    },
  });
}

export function useAcceptRitualSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: RitualSessionAcceptRequest }) =>
      api.acceptRitualSession(id, body),
    onSuccess: (_data, { id }) => {
      qc.invalidateQueries({ queryKey: ritualSessionKeys.detail(id) }).catch(() => {});
      qc.invalidateQueries({ queryKey: ritualSessionKeys.inbox() }).catch(() => {});
      qc.invalidateQueries({ queryKey: [...ritualSessionKeys.all, 'for-character'] }).catch(
        () => {}
      );
      // At a training site, accepting performs the Durance.
      qc.invalidateQueries({ queryKey: ['durance-status'] }).catch(() => {});
      qc.invalidateQueries({ queryKey: ['account-progression'] }).catch(() => {});
    },
  });
}

export function useDeclineRitualSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.declineRitualSession(id),
    onSuccess: (_data, id) => {
      qc.invalidateQueries({ queryKey: ritualSessionKeys.detail(id) }).catch(() => {});
      qc.invalidateQueries({ queryKey: [...ritualSessionKeys.all, 'for-character'] }).catch(
        () => {}
      );
      qc.invalidateQueries({ queryKey: ritualSessionKeys.inbox() }).catch(() => {});
    },
  });
}

export function useFireRitualSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.fireRitualSession(id),
    onSuccess: (_data, id) => {
      qc.invalidateQueries({ queryKey: ritualSessionKeys.detail(id) }).catch(() => {});
      qc.invalidateQueries({ queryKey: [...ritualSessionKeys.all, 'for-character'] }).catch(
        () => {}
      );
      qc.invalidateQueries({ queryKey: ritualSessionKeys.outbox() }).catch(() => {});
      // Broad covenant invalidation — the fire may have created a covenant or
      // inducted a new member. We don't know which covenant is affected without
      // a result_kind/result_id envelope, so invalidate the full covenants tree.
      qc.invalidateQueries({ queryKey: ['covenants'] }).catch(() => {});
    },
  });
}

export function useCancelRitualSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.cancelRitualSession(id),
    onSuccess: (_data, id) => {
      qc.invalidateQueries({ queryKey: ritualSessionKeys.detail(id) }).catch(() => {});
      qc.invalidateQueries({ queryKey: [...ritualSessionKeys.all, 'for-character'] }).catch(
        () => {}
      );
      qc.invalidateQueries({ queryKey: ritualSessionKeys.outbox() }).catch(() => {});
    },
  });
}
