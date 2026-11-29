/**
 * RallyDialog (#3771): pick which of another character's visible conditions to Rally them
 * against. The list is the persona menu's own `rally` item; the Rally takes the social action.
 */
import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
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
import { useDispatchPlayerAction } from '@/combat/queries';
import { refreshPlaceState } from '@/conditions/queries';
import { isDispatchFailure } from '@/combat/types';
import type { PersonaMenuItemData } from '@/game/persona-menu/personaMenuApi';
import { extractErrorMessage } from '@/lib/errors';
import { cn } from '@/lib/utils';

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
  const queryClient = useQueryClient();
  const { mutateAsync: dispatch, isPending } = useDispatchPlayerAction(characterId ?? 0);
  const [pickedId, setPickedId] = useState<number | null>(null);
  // A pick the list no longer holds falls back to the first condition.
  const chosen = conditions.find((c) => c.id === pickedId) ?? conditions[0];

  function rally() {
    if (chosen === undefined) return;
    dispatch({
      ref: { backend: 'registry', registry_key: 'rally' },
      kwargs: { target: targetPersonaId, condition_id: chosen.id },
    })
      .then((result) => {
        if (result.message) {
          if (isDispatchFailure(result)) toast.error(result.message);
          else toast.success(result.message);
        }
        // The target's stage, and so this menu's list, may have changed.
        queryClient.invalidateQueries({ queryKey: ['persona-menu'] }).catch(() => {});
        refreshPlaceState(queryClient);
        onOpenChange(false);
      })
      .catch((err: unknown) => {
        toast.error(extractErrorMessage(err));
      });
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
            onClick={rally}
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
