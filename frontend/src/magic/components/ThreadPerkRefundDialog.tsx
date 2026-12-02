/**
 * ThreadPerkRefundDialog (#4458, demo Screen 3): says how many perk points come back, confirms,
 * and shows the server's refusal line (a scene is running, an upgrade needs this perk, not
 * enough action points). The action point cost line shows only while the cost is above zero.
 * Calls POST thread-perks/<holding_id>/refund/.
 */

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { extractErrorMessage } from '@/lib/errors';
import { pointNoun } from '../perkText';
import { useRefundThreadPerk } from '../queries';
import type { OwnedThreadPerk } from '../types';

interface ThreadPerkRefundDialogProps {
  threadId: number;
  /** The thread's owner: the character who refunds. */
  characterSheetId: number;
  perk: OwnedThreadPerk;
  /** Action points one refund costs; 0 draws no cost line. */
  refundApCost: number;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function ThreadPerkRefundDialog({
  threadId,
  characterSheetId,
  perk,
  refundApCost,
  open,
  onOpenChange,
}: ThreadPerkRefundDialogProps) {
  const refund = useRefundThreadPerk(threadId, characterSheetId);
  const refused = refund.isError;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent {...NO_DESCRIPTION} data-testid="thread-perk-refund-dialog">
        <DialogHeader>
          <DialogTitle>Refund {perk.display_name}</DialogTitle>
        </DialogHeader>

        {refused ? (
          <p className="text-sm text-orange-700 dark:text-orange-400" role="alert">
            {extractErrorMessage(refund.error, 'Failed to refund the perk.')}
          </p>
        ) : (
          <>
            <p className="text-sm tabular-nums" data-testid="thread-perk-refund-points">
              <b>{perk.points_spent}</b> {pointNoun(perk.points_spent, 'perk point')} come back
            </p>
            {refundApCost > 0 && (
              <p className="text-sm tabular-nums" data-testid="thread-perk-refund-cost">
                Costs <b>{refundApCost}</b> action {refundApCost === 1 ? 'point' : 'points'}
              </p>
            )}
          </>
        )}

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            {refused ? 'Close' : 'Cancel'}
          </Button>
          {!refused && (
            <Button
              type="button"
              disabled={refund.isPending}
              onClick={() =>
                refund.mutate(perk.holding_id, { onSuccess: () => onOpenChange(false) })
              }
              data-testid="thread-perk-refund-confirm"
            >
              Refund
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
