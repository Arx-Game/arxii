/**
 * ThreadPerkBuyDialog (#4458, demo Screen 2): the player names a perk and says how it looks.
 *
 * Opened on an available perk it buys the perk (POST thread-perks/buy/); opened on a held perk
 * it edits the player's own name and description (POST thread-perks/<id>/rename/). Either way
 * the staff name, staff description, effect chips and staff guidance sit above her two fields. A refunded
 * perk bought again starts with the text she wrote before (`refunded_custom_*`). A too-long
 * field is a 400 field error shown under its field; a refusal's `detail` shows in the dialog.
 */

import { useState } from 'react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { ApiError, extractErrorMessage } from '@/lib/errors';
import { pointNoun } from '../perkText';
import { useBuyThreadPerk, useRenameThreadPerk } from '../queries';
import { PerkTags } from './PerkChips';
import type { AvailableThreadPerk, OwnedThreadPerk } from '../types';

export type PerkDialogTarget =
  { kind: 'buy'; perk: AvailableThreadPerk } | { kind: 'edit'; perk: OwnedThreadPerk };

interface ThreadPerkBuyDialogProps {
  threadId: number;
  /** The thread's owner: the character who buys or edits. */
  characterSheetId: number;
  target: PerkDialogTarget;
  /** The thread's free perk points, shown beside the cost of a buy. */
  freePoints: number;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

function startingText(target: PerkDialogTarget): { name: string; description: string } {
  if (target.kind === 'edit') {
    return { name: target.perk.custom_name, description: target.perk.custom_description };
  }
  return {
    name: target.perk.refunded_custom_name,
    description: target.perk.refunded_custom_description,
  };
}

/** The first message the server sent for a field, or null. */
function fieldError(error: unknown, field: string): string | null {
  if (!(error instanceof ApiError)) return null;
  return error.fieldErrors?.[field]?.join(' ') ?? null;
}

export function ThreadPerkBuyDialog({
  threadId,
  characterSheetId,
  target,
  freePoints,
  open,
  onOpenChange,
}: ThreadPerkBuyDialogProps) {
  const start = startingText(target);
  const [name, setName] = useState(start.name);
  const [description, setDescription] = useState(start.description);
  const buy = useBuyThreadPerk(threadId, characterSheetId);
  const rename = useRenameThreadPerk(threadId, characterSheetId);

  const buying = target.kind === 'buy';
  const mutation = buying ? buy : rename;
  const error = mutation.error;
  const nameError = fieldError(error, 'custom_name');
  const descriptionError = fieldError(error, 'custom_description');
  const refusal =
    error && !nameError && !descriptionError
      ? extractErrorMessage(error, 'Failed to save the perk.')
      : null;
  const staff = target.perk;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const close = { onSuccess: () => onOpenChange(false) };
    if (target.kind === 'buy') {
      buy.mutate(
        {
          thread: threadId,
          perk: target.perk.perk_id,
          custom_name: name,
          custom_description: description,
        },
        close
      );
    } else {
      rename.mutate(
        {
          holdingId: target.perk.holding_id,
          custom_name: name,
          custom_description: description,
        },
        close
      );
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent {...NO_DESCRIPTION} data-testid="thread-perk-dialog">
        <DialogHeader>
          <DialogTitle>{staff.staff_name}</DialogTitle>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          {staff.staff_description && (
            <p className="text-sm" data-testid="thread-perk-dialog-description">
              {staff.staff_description}
            </p>
          )}

          <PerkTags effects={staff.effects} />

          <div className="space-y-1.5">
            <Label htmlFor="thread-perk-custom-name">Custom name</Label>
            <Input
              id="thread-perk-custom-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              data-testid="thread-perk-name-input"
            />
            {nameError && (
              <p className="text-sm text-destructive" data-testid="thread-perk-name-error">
                {nameError}
              </p>
            )}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="thread-perk-custom-description">Custom description</Label>
            <Textarea
              id="thread-perk-custom-description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              rows={5}
              data-testid="thread-perk-description-input"
            />
            {descriptionError && (
              <p className="text-sm text-destructive" data-testid="thread-perk-description-error">
                {descriptionError}
              </p>
            )}
            {staff.description_guidance && (
              <p className="text-xs text-muted-foreground" data-testid="thread-perk-guidance">
                {staff.description_guidance}
              </p>
            )}
          </div>

          {target.kind === 'buy' && (
            <p className="flex flex-wrap gap-x-5 text-sm tabular-nums">
              <span>
                Costs <b>{target.perk.cost}</b> {pointNoun(target.perk.cost, 'perk point')}
              </span>
              <span>
                <b>{freePoints}</b> {pointNoun(freePoints, 'perk point')} free
              </span>
            </p>
          )}

          {refusal && (
            <p className="text-sm text-destructive" role="alert" data-testid="thread-perk-refusal">
              {refusal}
            </p>
          )}

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={mutation.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending} data-testid="thread-perk-submit">
              {buying ? 'Buy' : 'Save'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
