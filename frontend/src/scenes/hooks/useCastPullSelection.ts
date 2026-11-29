/**
 * useCastPullSelection — manages thread-pull selection state for the cast flow.
 *
 * Extracted from ActionPanel.tsx (#895 item 1, 2, 4) so the cluster can be
 * unit-tested in isolation. ActionPanel will adopt this hook in Task 4.
 *
 * Design notes:
 * - Threads are fetched only while ``castOpen`` is true (gated ``useThreads``).
 * - ``buildPullPayload`` returns ``{ error }`` instead of calling ``setPullNotice``
 *   inline so the component owns the side-effect (brief/item 4).
 * - ``reset()`` wipes ``selectedPulls`` and ``pullNotice``; call it after a
 *   successful cast or when the dialog closes.
 */

import { useCallback, useEffect, useState, useMemo } from 'react';
import { useThreads, useCharacterResonances, usePullBurnPreview } from '@/magic/queries';
import type {
  Thread,
  ApplicablePullsRequest,
  BurnPreview,
  CastPowerPreview,
  PullPreviewRequest,
  SafeAmount,
} from '@/magic/types';
import type { CastableTechnique, CastPullRequestBody } from '@/scenes/actionTypes';
import {
  burnPartRequests,
  effectiveBurn,
  heldResonances,
  type BurnPoints,
  type HeldResonance,
} from '@/magic/burn';

// ---------------------------------------------------------------------------
// Public interface
// ---------------------------------------------------------------------------

export interface CastPullSelection {
  selectedPulls: Record<number, 0 | 1 | 2 | 3>;
  showInapplicable: boolean;
  setShowInapplicable: (next: boolean) => void;
  pullNotice: string | null;
  setPullNotice: (msg: string | null) => void;
  pullsContext: ApplicablePullsRequest | null;
  /** Points to burn for strain on this cast, by resonance id (#4736, #5347). */
  burnPoints: BurnPoints;
  setBurnPoint: (resonanceId: number, points: number) => void;
  /** The resonances she holds with something in balance, for the burn rows. */
  heldResonances: HeldResonance[];
  /** Burn numbers from the pull preview; null until a pull is chosen. */
  burnPreview: BurnPreview | null;
  /** The safe amount of the Abyss and the surplus past it; null until a pull is chosen. */
  safeAmount: SafeAmount | null;
  /** The cast's power line by line; null until a pull is chosen. */
  castPower: CastPowerPreview | null;
  /** The chosen pull's tier, for the ceiling line; null with no paid pull. */
  pullTier: 1 | 2 | 3 | null;
  balanceByResonanceId: Record<number, number>;
  /** Thread id → the resonance the player picked to pay it (#5123), for the list to show. */
  payerPicks: Record<number, number>;
  setPayer: (threadId: number, resonanceId: number) => void;
  /** Thread id → the resonance the pull names to pay it, as reported by that thread's payer
   *  list: only while it shows the choice and the payer is not the leading resonance. A
   *  thread left out is paid by its leading resonance. */
  payers: Record<number, number>;
  /** The payer list reports the resonance to name for a thread, or null for none. */
  resolvePayer: (threadId: number, resonanceId: number | null) => void;
  handlePullsChange: (next: Record<number, 0 | 1 | 2 | 3>) => void;
  /** Returns ``{ pull }`` (or ``{}``) on success, or ``{ error }`` when the
   *  threads cache hasn't resolved for the changed thread yet. */
  buildPullPayload: () => { pull?: CastPullRequestBody } | { error: string };
  reset: () => void;
}

export interface UseCastPullSelectionParams {
  selectedTechnique: CastableTechnique | null;
  characterId: number | null;
  castTargetPersonaId: number | null;
  sceneId: string;
  castOpen: boolean;
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

export function useCastPullSelection(params: UseCastPullSelectionParams): CastPullSelection {
  const { selectedTechnique, characterId, castTargetPersonaId, sceneId, castOpen } = params;

  // Pull selection state — thread id → committed tier (0 = unpaid).
  const [selectedPulls, setSelectedPulls] = useState<Record<number, 0 | 1 | 2 | 3>>({});
  const [showInapplicable, setShowInapplicable] = useState(false);
  const [pullNotice, setPullNotice] = useState<string | null>(null);
  const [burnPoints, setBurnPoints] = useState<BurnPoints>({});
  const [payerPicks, setPayerPicks] = useState<Record<number, number>>({});
  const [payers, setPayers] = useState<Record<number, number>>({});

  // A burn is sized against the technique's ceiling; a new technique starts over.
  const selectedTechniqueId = selectedTechnique?.id ?? null;
  useEffect(() => {
    setBurnPoints({});
  }, [selectedTechniqueId]);

  // Threads — fetched only while the cast dialog is open to avoid an
  // unnecessary warm-up fetch and to allow the gating test (brief item 6).
  const { data: threadsData } = useThreads({ enabled: castOpen });
  const threadById = useMemo(() => {
    const map = new Map<number, Thread>();
    for (const thread of threadsData?.results ?? []) {
      map.set(thread.id, thread);
    }
    return map;
  }, [threadsData]);

  // Resonance balances — used by ThreadPullPicker for unaffordable-tier tooltips.
  const { data: resonances } = useCharacterResonances(characterId ?? undefined);
  const balanceByResonanceId = useMemo<Record<number, number>>(() => {
    if (!resonances) return {};
    return Object.fromEntries(resonances.map((cr) => [cr.resonance, cr.balance ?? 0]));
  }, [resonances]);

  const held = useMemo(() => heldResonances(resonances ?? []), [resonances]);

  // Applicability context for the thread-pull picker — only while a technique
  // is selected in the open cast section.
  const pullsContext = useMemo<ApplicablePullsRequest | null>(() => {
    if (!castOpen || !selectedTechnique || characterId === null) return null;
    return {
      character_sheet_id: characterId,
      technique_id: selectedTechnique.id,
      target_persona_id: castTargetPersonaId,
      scene_id: Number(sceneId),
    };
  }, [castOpen, selectedTechnique, characterId, castTargetPersonaId, sceneId]);

  // Burn ceiling: preview the chosen pull against the selected technique.
  const pullGroup = useMemo(() => {
    const paid = Object.entries(selectedPulls).filter(([, tier]) => tier > 0);
    if (paid.length === 0) return null;
    if (paid.some(([id]) => !threadById.has(Number(id)))) return null;
    const threadIds = paid.map(([id]) => Number(id));
    // Only the payers the lists name, for threads that are still pulled.
    const picked = Object.fromEntries(
      threadIds.filter((id) => payers[id] !== undefined).map((id) => [id, payers[id]])
    );
    return {
      tier: paid[0][1] as 1 | 2 | 3,
      threadIds,
      payers: picked,
    };
  }, [selectedPulls, threadById, payers]);
  const pullTier = pullGroup?.tier ?? null;
  const previewRequest = useMemo<PullPreviewRequest | null>(() => {
    if (!castOpen || !selectedTechnique || characterId === null || !pullGroup) return null;
    return {
      character_sheet_id: characterId,
      tier: pullGroup.tier,
      thread_ids: pullGroup.threadIds,
      ...(Object.keys(pullGroup.payers).length > 0 ? { payers: pullGroup.payers } : {}),
      technique_id: selectedTechnique.id,
      burn_parts: burnPartRequests(held, burnPoints),
      ...(castTargetPersonaId !== null
        ? { action_context: { target_persona_id: castTargetPersonaId } }
        : {}),
    };
  }, [castOpen, selectedTechnique, characterId, pullGroup, held, burnPoints, castTargetPersonaId]);
  const { data: burnPreviewData } = usePullBurnPreview(previewRequest);
  const burnPreview = previewRequest ? (burnPreviewData?.burn ?? null) : null;
  const safeAmount = previewRequest ? (burnPreviewData?.safe ?? null) : null;
  const castPower = previewRequest ? (burnPreviewData?.power ?? null) : null;

  /**
   * Constrain pull selection to a single tier — the cast payload's pull declaration is
   * singular, so any newly raised pull reverts every other paid pull at another tier.
   * The threads may mix resonances; each is paid from its own (#5066).
   */
  function handlePullsChange(next: Record<number, 0 | 1 | 2 | 3>): void {
    const changed = Object.entries(next).find(
      ([id, tier]) => (selectedPulls[Number(id)] ?? 0) !== tier && tier > 0
    );
    if (changed) {
      const changedId = Number(changed[0]);
      const changedTier = changed[1];
      let reverted = 0;
      const constrained = { ...next };
      for (const [idStr, tier] of Object.entries(next)) {
        const id = Number(idStr);
        if (id === changedId || tier === 0) continue;
        if (tier !== changedTier) {
          constrained[id] = 0;
          reverted++;
        }
      }
      setPullNotice(reverted > 0 ? 'Pulls in one cast share a single tier.' : null);
      setSelectedPulls(constrained);
      return;
    }
    // Deselects pass through; a conflict notice is stale once no paid pull remains.
    if (!Object.values(next).some((tier) => tier > 0)) {
      setPullNotice(null);
    }
    setSelectedPulls(next);
  }

  /**
   * Build the pull payload for ``castTechnique``.
   *
   * Returns:
   * - ``{ pull: CastPullRequestBody }`` — paid group found and threads resolved.
   * - ``{}`` — no paid pulls selected (valid; cast proceeds without a pull).
   * - ``{ error: string }`` — paid pulls exist but the thread isn't in the cache
   *   yet; the component should surface this and abort the cast.
   *
   * Adapted from ActionPanel.tsx:317-334 — returns ``{ error }`` instead of
   * calling ``setPullNotice`` inline so the component owns that side-effect.
   */
  function buildPullPayload(): { pull?: CastPullRequestBody } | { error: string } {
    const paid = Object.entries(selectedPulls).filter(([, tier]) => tier > 0);
    if (paid.length === 0) return {};
    if (pullGroup === null) {
      return { error: 'Thread data is still loading; try again in a moment.' };
    }
    const pull: CastPullRequestBody = {
      tier: paid[0][1] as 1 | 2 | 3,
      thread_ids: paid.map(([id]) => Number(id)),
    };
    if (Object.keys(pullGroup.payers).length > 0) pull.payers = pullGroup.payers;
    // The ceiling can shrink when the pull changes; never send past it.
    const burnToSend = effectiveBurn(burnPreview, burnPoints);
    if (burnToSend.length > 0) pull.burn = burnToSend;
    return { pull };
  }

  function setPayer(threadId: number, resonanceId: number): void {
    setPayerPicks((prev) => ({ ...prev, [threadId]: resonanceId }));
  }

  // The payer list reports what the pull names; null (or the same value) changes nothing.
  const resolvePayer = useCallback((threadId: number, resonanceId: number | null): void => {
    setPayers((prev) => {
      if (resonanceId === null) {
        if (prev[threadId] === undefined) return prev;
        const { [threadId]: _dropped, ...rest } = prev;
        return rest;
      }
      return prev[threadId] === resonanceId ? prev : { ...prev, [threadId]: resonanceId };
    });
  }, []);

  function reset(): void {
    setSelectedPulls({});
    setPayerPicks({});
    setPayers({});
    setPullNotice(null);
    setBurnPoints({});
  }

  function setBurnPoint(resonanceId: number, points: number): void {
    setBurnPoints((prev) => ({ ...prev, [resonanceId]: points }));
  }

  return {
    selectedPulls,
    showInapplicable,
    setShowInapplicable,
    pullNotice,
    setPullNotice,
    pullsContext,
    burnPoints,
    setBurnPoint,
    heldResonances: held,
    burnPreview,
    safeAmount,
    castPower,
    pullTier,
    balanceByResonanceId,
    payerPicks,
    setPayer,
    payers,
    resolvePayer,
    handlePullsChange,
    buildPullPayload,
    reset,
  };
}
