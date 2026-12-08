/**
 * GiveItemDialog — modal opened from ItemDetailPanel's Give button (#1909).
 *
 * The `give` action needs a recipient: a co-located character, named by the face
 * shown in the room (`recipient_persona_id`, #5403).
 * There's no generic target-picker in this codebase yet, so this is a
 * minimal select fed by the room-presence data the game rail already has
 * (`state.game.sessions[character].room.characters`), not a reusable
 * framework.
 */

import { useEffect, useState } from 'react';
import { Users } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import type { RoomStateObject } from '@/hooks/types';
import { roomRowKey, roomRowKwarg } from '@/lib/dbref';

interface GiveItemDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Co-located characters (self already excluded by room state). */
  recipients: RoomStateObject[];
  onConfirm: (recipient: Record<string, number>) => void;
}

export function GiveItemDialog({ open, onOpenChange, recipients, onConfirm }: GiveItemDialogProps) {
  const firstKey = recipients[0] ? roomRowKey(recipients[0]) : '';
  const [recipientKey, setRecipientKey] = useState<string>(firstKey);

  useEffect(() => {
    if (open) {
      setRecipientKey(firstKey);
    }
  }, [open, firstKey]);

  const hasNoRecipients = recipients.length === 0;

  function handleConfirm() {
    const chosen = recipients.find((row) => roomRowKey(row) === recipientKey);
    const recipient = chosen ? roomRowKwarg(chosen, 'recipient') : null;
    if (!recipient) return;
    onConfirm(recipient);
    onOpenChange(false);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>Give item</DialogTitle>
          <DialogDescription>Choose who to hand this to.</DialogDescription>
        </DialogHeader>

        {hasNoRecipients ? (
          <div className="flex flex-col items-center justify-center gap-3 px-4 py-8 text-center">
            <Users className="h-8 w-8 text-muted-foreground/50" aria-hidden="true" />
            <p className="text-sm text-muted-foreground">Nobody else is here to give this to.</p>
          </div>
        ) : (
          <Select value={recipientKey} onValueChange={setRecipientKey}>
            <SelectTrigger>
              <SelectValue placeholder="Choose a recipient…" />
            </SelectTrigger>
            <SelectContent>
              {recipients.map((character) => (
                <SelectItem key={roomRowKey(character)} value={roomRowKey(character)}>
                  {character.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}

        <DialogFooter className="mt-2">
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="button" onClick={handleConfirm} disabled={hasNoRecipients}>
            Give
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
