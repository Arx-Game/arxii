/**
 * The rules between a thread list's per-thread tier picks and the one pull a request
 * declares: one tier for the whole pull, and a payer named per thread (#5066, #5123).
 */

import type { PullSelection } from './components/threads/ThreadPullDialog';
import { pulledResonances } from './burn';
import type { Thread } from './types';

/** Thread id → picked tier (0 = unpaid). */
export type TierPicks = Record<number, 0 | 1 | 2 | 3>;

/**
 * The picks after a change to the list: a pull declaration carries a single tier, so a newly
 * raised pull reverts every other paid pull at another tier. `notice` says so, is null when
 * the notice should go, and is undefined when it should stay as it is.
 */
export function keepOneTier(
  previous: TierPicks,
  next: TierPicks
): { picks: TierPicks; notice: string | null | undefined } {
  const changed = Object.entries(next).find(
    ([id, tier]) => (previous[Number(id)] ?? 0) !== tier && tier > 0
  );
  if (!changed) {
    // Deselects pass through; a conflict notice is stale once no paid pull remains.
    const anyPaid = Object.values(next).some((tier) => tier > 0);
    return { picks: next, notice: anyPaid ? undefined : null };
  }
  const changedId = Number(changed[0]);
  const changedTier = changed[1];
  let reverted = 0;
  const picks = { ...next };
  for (const [idStr, tier] of Object.entries(next)) {
    const id = Number(idStr);
    if (id === changedId || tier === 0) continue;
    if (tier !== changedTier) {
      picks[id] = 0;
      reverted++;
    }
  }
  return { picks, notice: reverted > 0 ? 'Pulls in one cast share a single tier.' : null };
}

/** The tier picks a declared pull shows in a thread list. */
export function picksOf(selection: PullSelection | null): TierPicks {
  if (selection === null) return {};
  return Object.fromEntries(selection.thread_ids.map((id) => [id, selection.tier]));
}

/** Looks a pulled thread and its payers' names up, to describe a selection. */
export interface PullLookup {
  threadById: ReadonlyMap<number, Thread>;
  nameOf: (resonanceId: number) => string | undefined;
}

function describePull(
  tier: 1 | 2 | 3,
  threadIds: number[],
  payers: Record<number, number>,
  { threadById, nameOf }: PullLookup
): PullSelection {
  const threads = threadIds.flatMap((id) => threadById.get(id) ?? []);
  return {
    tier,
    thread_ids: threadIds,
    payers,
    resonances: pulledResonances(threads, payers, nameOf),
  };
}

function samePull(a: PullSelection, tier: number, threadIds: number[]): boolean {
  return (
    a.tier === tier &&
    a.thread_ids.length === threadIds.length &&
    threadIds.every((id) => a.thread_ids.includes(id))
  );
}

/**
 * The pull that single-tier picks declare, keeping the payers of the threads still pulled;
 * null with nothing paid. Returns `current` itself when the picks declare the same pull.
 */
export function pullFromPicks(
  current: PullSelection | null,
  picks: TierPicks,
  lookup: PullLookup
): PullSelection | null {
  const paid = Object.entries(picks).filter(([, tier]) => tier > 0);
  if (paid.length === 0) return null;
  const tier = paid[0][1] as 1 | 2 | 3;
  const threadIds = paid.map(([id]) => Number(id));
  if (current !== null && samePull(current, tier, threadIds)) return current;
  const payers = Object.fromEntries(
    Object.entries(current?.payers ?? {}).filter(([id]) => threadIds.includes(Number(id)))
  );
  return describePull(tier, threadIds, payers, lookup);
}

/**
 * The pull with `resonanceId` paying a pulled thread; null, or the thread's leading
 * resonance, names no payer. Returns `current` itself when nothing changes.
 */
export function pullWithPayer(
  current: PullSelection | null,
  threadId: number,
  resonanceId: number | null,
  lookup: PullLookup
): PullSelection | null {
  if (current === null || !current.thread_ids.includes(threadId)) return current;
  const leading = lookup.threadById.get(threadId)?.resonance;
  const named = resonanceId === leading ? null : resonanceId;
  if ((current.payers[threadId] ?? null) === named) return current;
  const { [threadId]: _dropped, ...rest } = current.payers;
  const payers = named === null ? rest : { ...rest, [threadId]: named };
  return describePull(current.tier, current.thread_ids, payers, lookup);
}
