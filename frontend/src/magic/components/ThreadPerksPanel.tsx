/**
 * ThreadPerksPanel (#4458, demo Screen 1): one thread's perk points, the perks it holds and
 * the perks it is offered, on ThreadDetailPage.
 *
 * Wire contract: GET /api/magic/thread-perks/?thread=<id> (ThreadPerkViewSet, one object, not
 * paginated). The server already left out every perk above the thread's level, for a resonance
 * the thread has none of, or behind a requirement the player has not met, so nothing here
 * hints that more exists. Buy and Edit open ThreadPerkBuyDialog, Refund opens
 * ThreadPerkRefundDialog; both re-read this list through the mutation hooks.
 */

import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import { extractErrorMessage } from '@/lib/errors';
import { useThreadPerks } from '../queries';
import type { AvailableThreadPerk, OwnedThreadPerk, PerkTag } from '../types';
import { ThreadPerkBuyDialog, type PerkDialogTarget } from './ThreadPerkBuyDialog';
import { ThreadPerkRefundDialog } from './ThreadPerkRefundDialog';

interface ThreadPerksPanelProps {
  threadId: number;
  /** The thread's owner: the character whose perks these are. */
  characterSheetId: number;
}

function pointsLabel(points: number): string {
  return `${points} ${points === 1 ? 'point' : 'points'}`;
}

/** A resonance or an affinity as a chip. */
export function PerkTagChip({ tag }: { tag: PerkTag }) {
  return (
    <span
      className="rounded-full border border-violet-500/60 px-2 py-0.5 text-xs text-violet-700 dark:text-violet-300"
      data-testid="perk-tag-chip"
    >
      {tag.name}
    </span>
  );
}

function PerkTags({
  resonance,
  affinity,
}: {
  resonance: PerkTag | null;
  affinity: PerkTag | null;
}) {
  if (!resonance && !affinity) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {resonance && <PerkTagChip tag={resonance} />}
      {affinity && <PerkTagChip tag={affinity} />}
    </div>
  );
}

function OwnedRow({
  perk,
  onEdit,
  onRefund,
}: {
  perk: OwnedThreadPerk;
  onEdit: () => void;
  onRefund: () => void;
}) {
  return (
    <div
      className={cn(
        'space-y-1.5 rounded-md border bg-muted/30 p-3',
        !perk.active && 'border-dashed opacity-80'
      )}
      data-testid={`thread-perk-owned-${perk.holding_id}`}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-semibold" data-testid="thread-perk-owned-title">
          {perk.custom_name || perk.staff_name}
        </span>
        <span
          className={cn(
            'rounded border px-1.5 py-0.5 text-[11px] font-bold uppercase tracking-wide',
            perk.active
              ? 'border-emerald-600 text-emerald-700 dark:text-emerald-400'
              : 'border-orange-600 text-orange-700 dark:text-orange-400'
          )}
        >
          {perk.active ? 'Active' : 'Inactive'}
        </span>
      </div>
      <p className="text-xs text-muted-foreground" data-testid="thread-perk-staff-name">
        {perk.staff_name} · {pointsLabel(perk.points_spent)}
      </p>
      {perk.staff_description && (
        <p className="text-sm" data-testid="thread-perk-staff-description">
          {perk.staff_description}
        </p>
      )}
      {perk.custom_name && (
        <p className="text-sm" data-testid="thread-perk-custom-name">
          <span className="text-muted-foreground">Custom name</span> {perk.custom_name}
        </p>
      )}
      {perk.custom_description && (
        <p className="whitespace-pre-line text-sm" data-testid="thread-perk-custom-description">
          <span className="text-muted-foreground">Custom description</span>{' '}
          {perk.custom_description}
        </p>
      )}
      <PerkTags resonance={perk.resonance} affinity={perk.affinity} />
      {!perk.active && perk.inactive_reason && (
        <p
          className="text-sm text-orange-700 dark:text-orange-400"
          data-testid="thread-perk-inactive-reason"
        >
          {perk.inactive_reason}
        </p>
      )}
      <div className="flex flex-wrap gap-2 pt-1">
        <Button type="button" size="sm" variant="outline" onClick={onEdit}>
          Edit name and look
        </Button>
        <Button type="button" size="sm" variant="outline" onClick={onRefund}>
          Refund
        </Button>
      </div>
    </div>
  );
}

/** The resonance the perk needs points of: its own, else the affinity's. */
function needName(perk: AvailableThreadPerk): string {
  return perk.resonance?.name ?? perk.affinity?.name ?? '';
}

function AvailableRow({ perk, onBuy }: { perk: AvailableThreadPerk; onBuy: () => void }) {
  const resonanceShort = perk.resonance_points_needed > perk.resonance_points_have;
  const pointsShort = perk.points_short > 0;
  // Every blocker the row can name is shown as a line and offers no button. A perk that
  // cannot be bought for a reason the list does not carry (a facet the Motif lacks, a vow
  // that is not the primary one) keeps its button, and the server's refusal says why.
  const namedBlocker = resonanceShort || pointsShort || !perk.requires_held;
  const offerBuy = perk.can_buy || !namedBlocker;
  return (
    <div
      className="space-y-1.5 rounded-md border bg-muted/30 p-3"
      data-testid={`thread-perk-available-${perk.perk_id}`}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-semibold">{perk.staff_name}</span>
        <span className="whitespace-nowrap font-mono text-xs text-amber-700 dark:text-amber-300">
          {pointsLabel(perk.cost)}
        </span>
      </div>
      {perk.requires_name && (
        <p className="text-xs text-muted-foreground" data-testid="thread-perk-requires">
          Requires {perk.requires_name}
        </p>
      )}
      {perk.staff_description && <p className="text-sm">{perk.staff_description}</p>}
      <PerkTags resonance={perk.resonance} affinity={perk.affinity} />
      {resonanceShort && (
        <p className="text-sm text-orange-700 dark:text-orange-400" data-testid="thread-perk-need">
          This perk needs {perk.resonance_points_needed} points of {needName(perk)}. This thread has{' '}
          {perk.resonance_points_have} points.
        </p>
      )}
      {pointsShort && (
        <p className="text-sm text-orange-700 dark:text-orange-400" data-testid="thread-perk-short">
          {perk.points_short} perk points short.
        </p>
      )}
      {offerBuy && (
        <div className="pt-1">
          <Button type="button" size="sm" onClick={onBuy}>
            Buy
          </Button>
        </div>
      )}
    </div>
  );
}

export function ThreadPerksPanel({ threadId, characterSheetId }: ThreadPerksPanelProps) {
  const { data, isLoading, isError, error } = useThreadPerks(threadId, characterSheetId);
  const [dialog, setDialog] = useState<PerkDialogTarget | null>(null);
  const [refunding, setRefunding] = useState<OwnedThreadPerk | null>(null);

  if (isLoading) return <Skeleton className="h-24 w-full rounded-lg" />;
  if (isError || !data) {
    return (
      <p className="text-sm text-destructive" role="alert" data-testid="thread-perks-error">
        {extractErrorMessage(error, 'Failed to load thread perks.')}
      </p>
    );
  }

  const { points, owned, available } = data;
  return (
    <section className="space-y-3 rounded-lg border bg-card p-4" data-testid="thread-perks-panel">
      <h2 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Perks</h2>
      <p
        className="flex flex-wrap gap-x-5 gap-y-1 text-sm tabular-nums"
        data-testid="thread-perk-points"
      >
        <span>
          <b className="text-base">{points.earned}</b> perk points earned
        </span>
        <span>
          <b className="text-base">{points.spent}</b> perk points spent
        </span>
        <span>
          <b className="text-base">{points.free}</b> perk points free
        </span>
      </p>

      {owned.length > 0 && (
        <div className="space-y-2" data-testid="thread-perks-owned">
          <h3 className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
            Owned
          </h3>
          {owned.map((perk) => (
            <OwnedRow
              key={perk.holding_id}
              perk={perk}
              onEdit={() => setDialog({ kind: 'edit', perk })}
              onRefund={() => setRefunding(perk)}
            />
          ))}
        </div>
      )}

      {available.length > 0 && (
        <div className="space-y-2" data-testid="thread-perks-available">
          <h3 className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
            Available
          </h3>
          {available.map((perk) => (
            <AvailableRow
              key={perk.perk_id}
              perk={perk}
              onBuy={() => setDialog({ kind: 'buy', perk })}
            />
          ))}
        </div>
      )}

      {dialog && (
        <ThreadPerkBuyDialog
          threadId={threadId}
          characterSheetId={characterSheetId}
          target={dialog}
          freePoints={points.free}
          open
          onOpenChange={(open) => {
            if (!open) setDialog(null);
          }}
        />
      )}
      {refunding && (
        <ThreadPerkRefundDialog
          threadId={threadId}
          characterSheetId={characterSheetId}
          perk={refunding}
          open
          onOpenChange={(open) => {
            if (!open) setRefunding(null);
          }}
        />
      )}
    </section>
  );
}
