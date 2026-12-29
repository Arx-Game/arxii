/**
 * The two windows between a player and a block (ADR-6074), for every place that offers one.
 *
 * The first says what a block is for and offers a mute instead. The second asks for the reason
 * and a tick that the player understands. Nothing here says which other characters are covered.
 */
import { useId, useState } from 'react';
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';

import { useCreateBlock } from './queries';

interface BlockDialogProps {
  personaId: number;
  personaName: string;
  blockerPersonaId: number;
  onClose: () => void;
  onMuteInstead: () => void;
}

export function BlockDialog({
  personaId,
  personaName,
  blockerPersonaId,
  onClose,
  onMuteInstead,
}: BlockDialogProps) {
  const fieldId = useId();
  const [step, setStep] = useState<'warning' | 'reason'>('warning');
  const [reason, setReason] = useState('');
  const [understood, setUnderstood] = useState(false);
  const createBlock = useCreateBlock();

  function submit() {
    createBlock.mutate(
      {
        blocker_persona: blockerPersonaId,
        blocked_persona: personaId,
        reason: reason.trim(),
        account_level: true,
      },
      {
        onSuccess: () => {
          toast.success(`You have blocked ${personaName}.`);
          onClose();
        },
      }
    );
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      {/* A click in here is not a click on the row or pose that opened it. */}
      <DialogContent onClick={(event) => event.stopPropagation()}>
        {step === 'warning' ? (
          <>
            <DialogHeader>
              <DialogTitle>Block {personaName}?</DialogTitle>
              <DialogDescription>
                A block is for harassment and abuse. You and this player will no longer see each
                other in the game.
              </DialogDescription>
            </DialogHeader>
            <ul className="list-disc space-y-1 pl-5 text-sm">
              <li>
                Blocking somebody because you are annoyed with them, or to find out who else they
                play, is itself abuse of this feature.
              </li>
              <li>Staff can read every block and its reason.</li>
              <li>After you lift a block, you cannot block the same character again for a week.</li>
            </ul>
            <p className="text-sm text-muted-foreground">
              To stop seeing what {personaName} writes, mute them instead. You can undo a mute at
              any time.
            </p>
            <DialogFooter>
              <Button variant="outline" onClick={onClose}>
                Cancel
              </Button>
              <Button
                variant="outline"
                onClick={() => {
                  onMuteInstead();
                  onClose();
                }}
              >
                Mute instead
              </Button>
              <Button variant="destructive" onClick={() => setStep('reason')}>
                Continue to block
              </Button>
            </DialogFooter>
          </>
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>Why are you blocking {personaName}?</DialogTitle>
              <DialogDescription>
                Say what they did. Staff can read this, and the other player cannot.
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-2">
              <Label htmlFor={`${fieldId}-reason`}>Reason</Label>
              <Textarea
                id={`${fieldId}-reason`}
                value={reason}
                maxLength={200}
                onChange={(event) => setReason(event.target.value)}
              />
            </div>
            <Label className="flex items-start gap-2 leading-snug">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={understood}
                onChange={(event) => setUnderstood(event.target.checked)}
              />
              I am blocking them because of harassment or abuse, and I understand that misusing a
              block is abuse too.
            </Label>
            {createBlock.error && (
              <p role="alert" className="text-sm text-destructive">
                {createBlock.error.message}
              </p>
            )}
            <DialogFooter>
              <Button variant="outline" onClick={onClose}>
                Cancel
              </Button>
              <Button
                variant="destructive"
                disabled={createBlock.isPending || reason.trim() === '' || !understood}
                onClick={submit}
              >
                Block
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
