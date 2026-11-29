/**
 * RallyDialog (#3771): pick which of another character's visible conditions to Rally them
 * against. The list is the persona menu's own `rally` item; the Rally takes the social action.
 * An item that lists no condition is sent without this dialog (`useRally`).
 */
import { useState } from 'react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import type { PersonaMenuItemData } from '@/game/persona-menu/personaMenuApi';
import { cn } from '@/lib/utils';
import { useRally } from './useRally';

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The acting character's ObjectDB pk; null until the roster names one. */
  characterId: number | null;
  targetPersonaId: number;
  targetPersonaName: string;
  conditions: PersonaMenuItemData['conditions'];
}

export function RallyDialog({
  open,
  onOpenChange,
  characterId,
  targetPersonaId,
  targetPersonaName,
  conditions,
}: Props) {
  const { rally, isPending } = useRally(characterId, targetPersonaId);
  const [pickedId, setPickedId] = useState<number | null>(null);
  // A pick the list no longer holds falls back to the first condition.
  const chosen = conditions.find((c) => c.id === pickedId) ?? conditions[0];

  function confirm() {
    if (chosen === undefined) return;
    rally(chosen.id)
      .then(() => onOpenChange(false))
      // `useRally` has already shown the error; the dialog stays open.
      .catch(() => {});
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Rally {targetPersonaName}</DialogTitle>
          <DialogDescription>Social action</DialogDescription>
        </DialogHeader>
        <div role="radiogroup" aria-label={`Rally ${targetPersonaName}`} className="space-y-1.5">
          {conditions.map((condition) => {
            const selected = condition.id === chosen?.id;
            return (
              <button
                key={condition.id}
                type="button"
                role="radio"
                aria-checked={selected}
                onClick={() => setPickedId(condition.id)}
                data-testid={`rally-condition-${condition.id}`}
                className={cn(
                  'w-full rounded-md border px-3 py-2 text-left text-sm',
                  selected ? 'border-primary ring-1 ring-inset ring-primary' : 'border-border'
                )}
              >
                {condition.name}
                {condition.stage_name ? ` · ${condition.stage_name}` : ''}
              </button>
            );
          })}
        </div>
        <DialogFooter>
          <Button
            onClick={confirm}
            disabled={isPending || chosen === undefined || characterId === null}
            data-testid="rally-dialog-confirm"
          >
            Rally
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
