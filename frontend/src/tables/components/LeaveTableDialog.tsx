/**
 * LeaveTableDialog — player confirms leaving the table.
 *
 * Mirror of RemoveFromTableDialog but framed from the player's perspective.
 * Personal stories at this table are auto-detached on leave.
 *
 * `memberships` are the viewer's own at this table, from the server. A player with
 * two characters here says which one leaves.
 */

import { useState } from 'react';
import { toast } from 'sonner';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { extractErrorMessage } from '@/lib/errors';
import { useLeaveTable } from '../queries';
import type { GMTable } from '../types';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface LeaveTableDialogProps {
  tableId: number;
  tableName: string;
  memberships: NonNullable<GMTable['viewer_memberships']>;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onLeft: () => void;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function LeaveTableDialog({
  tableId,
  tableName,
  memberships,
  open,
  onOpenChange,
  onLeft,
}: LeaveTableDialogProps) {
  const [error, setError] = useState<string | null>(null);
  const [chosenId, setChosenId] = useState<number | null>(null);
  const membershipId = memberships.length === 1 ? memberships[0].id : chosenId;
  const leaveMutation = useLeaveTable();

  function handleConfirm() {
    if (membershipId === null) return;
    setError(null);
    leaveMutation.mutate(
      { membershipId, tableId },
      {
        onSuccess: () => {
          toast.success(`You have left ${tableName}`);
          onOpenChange(false);
          onLeft();
        },
        onError: (err: unknown) => {
          setError(extractErrorMessage(err, 'Failed to leave table. Please try again.'));
        },
      }
    );
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Leave Table</DialogTitle>
          <DialogDescription>
            Leave <strong>{tableName}</strong>?
          </DialogDescription>
        </DialogHeader>

        <p className="text-sm text-muted-foreground">
          Your personal stories at this table will be detached and enter &ldquo;seeking GM&rdquo;
          state. Story history is preserved.
        </p>

        {memberships.length > 1 && (
          <div className="space-y-1">
            <Label htmlFor="leave-as">Who leaves</Label>
            <select
              id="leave-as"
              className="w-full rounded-md border bg-background px-3 py-2 text-sm"
              value={chosenId ?? ''}
              onChange={(e) => setChosenId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">Choose a character</option>
              {memberships.map((membership) => (
                <option key={membership.id} value={membership.id}>
                  {membership.persona_name}
                </option>
              ))}
            </select>
          </div>
        )}

        {error && <p className="text-sm text-destructive">{error}</p>}

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={handleConfirm}
            disabled={leaveMutation.isPending || membershipId === null}
          >
            {leaveMutation.isPending ? 'Leaving…' : 'Leave Table'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
