/**
 * DuelChallengeControls — duel-specific affordances for the combat rail.
 *
 * Two independent components surfaced by CombatTurnPanel when relevant, plus the
 * shared `registryRef` dispatch helper:
 *
 * 1. DuelYieldControls — the one button of an active duel: Yield, or "End the duel"
 *    while the other duelist is away (#5840). Dispatches registry action 'yield' and
 *    says which of the two it showed. Guards on `isActiveDuel` (caller derives
 *    this from encounter.encounter_type === 'duel' && encounter.status !== 'completed').
 *
 * 2. DuelAcknowledgeRiskBanner — Full-width warning shown when the encounter is
 *    lethal (encounter.is_lethal) and the character has not yet acknowledged risk.
 *    Dispatches registry action 'acknowledge_risk'. Caller derives `showBanner`
 *    from encounter.is_lethal (backend sets this; acknowledgement state is opaque
 *    to the frontend; the backend removes this action from availability once acked).
 *
 * Both components dispatch through useDispatchPlayerAction (the same hook used by
 * YourTurn for combat actions), and both check `isDispatchFailure(result)` before
 * flipping confirmed local state — the dispatch endpoint resolves HTTP 200 with
 * `success: false` for a business-rule rejection (#2423).
 *
 * The Accept/Decline prompt for an incoming pending challenge (formerly
 * DuelChallengeControls here) lives in DuelChallengeNotifier's toast body since
 * #2157 — the standalone in-panel prompt was superseded and was deleted (#2423).
 * `registryRef` is re-exported from here for that caller.
 *
 * Part of #568 — Duels feature, Task 14. Inbox wiring + challenge_id threading: #1180.
 */

import { useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { cn } from '@/lib/utils';
import { combatKeys, useDispatchPlayerAction } from '@/combat/queries';
import { isDispatchFailure } from '@/combat/types';

// ---------------------------------------------------------------------------
// Dispatch helper — registry-backend action with no extra kwargs
// ---------------------------------------------------------------------------

export function registryRef(key: string, kwargs: Record<string, unknown> = {}) {
  return {
    ref: {
      backend: 'registry' as const,
      registry_key: key,
    },
    kwargs,
  };
}

// ---------------------------------------------------------------------------
// DuelYieldControls — Yield button
// ---------------------------------------------------------------------------

export interface DuelYieldControlsProps {
  /** The character performing the action. */
  characterId: number;
  /**
   * True when the character is an active participant in a non-completed duel.
   * Caller derives: encounter.encounter_type === 'duel' && encounter.status !== 'completed'
   * && encounter.is_participant.
   */
  isActiveDuel: boolean;
  /** The encounter, read again after a refused press. */
  encounterId: number;
  /** The server's answer: the other duelist's player is away (#5840). */
  otherDuelistAway: boolean;
}

/**
 * The duel's one button: Yield, or "End the duel" while the other duelist is away.
 *
 * Renders null when `isActiveDuel` is false. After the dispatch succeeds it shows the
 * server's sentence in place of the button (prevents double-fire).
 */
export function DuelYieldControls({
  characterId,
  isActiveDuel,
  encounterId,
  otherDuelistAway,
}: DuelYieldControlsProps) {
  const { mutateAsync, isPending } = useDispatchPlayerAction(characterId);
  const queryClient = useQueryClient();
  const [confirmed, setConfirmed] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // "The duel goes on because … is back." stops being true when they drop out again.
  useEffect(() => {
    if (otherDuelistAway) setError(null);
  }, [otherDuelistAway]);

  if (!isActiveDuel) return null;

  const label = otherDuelistAway ? 'End the duel' : 'Yield Duel';
  const pendingLabel = otherDuelistAway ? 'Ending…' : 'Yielding…';

  async function handleYield() {
    setError(null);
    try {
      // A press on "End the duel" says so: if the other player is back by now, the server
      // refuses it, and nobody loses.
      const result = await mutateAsync(
        registryRef('yield', otherDuelistAway ? { end_without_winner: true } : {})
      );
      if (isDispatchFailure(result)) {
        // Refused, so the fight is not as this page last read it. A success waits for the
        // next regular read, which replaces these controls and the sentence with them.
        void queryClient.invalidateQueries({ queryKey: combatKeys.encounter(encounterId) });
        setError(result.message ?? 'Failed to yield');
        return;
      }
      setConfirmed(result.message ?? 'You have yielded the duel.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to yield');
    }
  }

  return (
    <div className="space-y-2" data-testid="duel-yield-section">
      <p className="section-label">Duel</p>

      {confirmed !== null ? (
        <div
          className="rounded-md border border-muted-foreground/40 bg-muted px-3 py-2 text-center text-sm text-muted-foreground"
          data-testid="duel-yield-confirmed"
        >
          {confirmed}
        </div>
      ) : (
        <button
          type="button"
          disabled={isPending}
          onClick={() => {
            handleYield().catch(() => {});
          }}
          data-testid="duel-yield-btn"
          className={cn(
            'w-full rounded-md border px-4 py-2 text-sm font-semibold transition-colors',
            'disabled:cursor-not-allowed disabled:opacity-50',
            isPending
              ? 'border-border bg-muted text-muted-foreground'
              : 'border-amber-500/60 bg-amber-500/10 text-amber-800 hover:bg-amber-500/20 dark:text-amber-300'
          )}
        >
          {isPending ? pendingLabel : label}
        </button>
      )}

      {error !== null && (
        <p role="alert" className="text-sm text-destructive" data-testid="duel-yield-error">
          {error}
        </p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// DuelAcknowledgeRiskBanner — lethal risk acknowledgement
// ---------------------------------------------------------------------------

export interface DuelAcknowledgeRiskBannerProps {
  /** The character performing the action. */
  characterId: number;
  /**
   * True when the duel is lethal and the character has not yet acknowledged risk.
   * Caller derives from encounter.is_lethal (once acknowledged, the backend removes
   * the acknowledge_risk action from the available actions list — the caller can
   * optionally re-derive from that signal).
   */
  showBanner: boolean;
}

/**
 * Full-width lethal-risk acknowledgement banner shown at the top of the duel rail.
 *
 * Renders null when `showBanner` is false.
 * Dispatches 'acknowledge_risk' on click; hides itself after success.
 */
export function DuelAcknowledgeRiskBanner({
  characterId,
  showBanner,
}: DuelAcknowledgeRiskBannerProps) {
  const { mutateAsync, isPending } = useDispatchPlayerAction(characterId);
  const [acknowledged, setAcknowledged] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!showBanner || acknowledged) return null;

  async function handleAcknowledge() {
    setError(null);
    try {
      const result = await mutateAsync(registryRef('acknowledge_risk'));
      if (isDispatchFailure(result)) {
        setError(result.message ?? 'Failed to acknowledge risk');
        return;
      }
      setAcknowledged(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to acknowledge risk');
    }
  }

  return (
    <div
      className="space-y-2 rounded-md border border-destructive/60 bg-destructive/10 p-3"
      data-testid="duel-acknowledge-risk-banner"
    >
      <p className="section-label text-destructive">Lethal duel</p>
      <p className="text-sm text-foreground">
        This duel can kill. Acknowledge the risk before acting.
      </p>

      <button
        type="button"
        disabled={isPending}
        onClick={() => {
          handleAcknowledge().catch(() => {});
        }}
        data-testid="duel-acknowledge-risk-btn"
        className={cn(
          'w-full rounded-md border px-4 py-2 text-sm font-semibold transition-colors',
          'disabled:cursor-not-allowed disabled:opacity-50',
          isPending
            ? 'border-border bg-muted text-muted-foreground'
            : 'border-destructive bg-destructive/20 text-destructive hover:bg-destructive/30'
        )}
      >
        {isPending ? 'Acknowledging…' : 'Acknowledge the Risk'}
      </button>

      {error !== null && (
        <p role="alert" className="text-sm text-destructive" data-testid="duel-acknowledge-error">
          {error}
        </p>
      )}
    </div>
  );
}
