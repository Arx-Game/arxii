/**
 * One of the acting character's conditions (#3771): its chip, "<name> · <stage>", and a
 * Break Free button where the server says one would roll (`can_break_free`). Used by the
 * "Conditions" panel and the combat turn.
 *
 * A feeling she carries (#5614, `is_feeling`) reads "<name> · Depth 2/3" and then her
 * reason, and a condition she may calm herself of (`can_calm`) has a Calm button.
 *
 * The chip opens the condition box (#5560): the condition's long description, its stage
 * and its meter. The row holds the dialog itself, because the combat rail's deep-link host
 * is not mounted outside a fight.
 */
import { LabelParts } from '@/components/LabelParts';
import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { ConditionDetailModal } from '@/combat/modals/ConditionDetailModal';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { useDispatchPlayerAction } from '@/combat/queries';
import { isDispatchFailure, type DispatchResult } from '@/combat/types';
import { extractErrorMessage } from '@/lib/errors';
import { cn } from '@/lib/utils';
import { useRefreshFeeling } from '@/magic/queries';
import { refreshPlaceState } from '../queries';
import type { ConditionInstance } from '../api';
import { PlaceResultHeader } from './PlaceResultHeader';

interface Props {
  /** The acting character's ObjectDB pk. */
  characterId: number;
  condition: ConditionInstance;
  disabled?: boolean;
  /** Runs after an attempt the server answered, so the caller can re-read its own data. */
  onAttempted?: () => void;
}

/** The result name and lines a Break Free against a place answers with; null for others. */
function placeResult(data: DispatchResult['data']): { name: string; lines: string[] } | null {
  const name = data?.result_name;
  const lines = data?.lines;
  if (typeof name !== 'string' || !Array.isArray(lines)) return null;
  return { name, lines: lines.map(String) };
}

export function ConditionRow({ characterId, condition, disabled = false, onAttempted }: Props) {
  const queryClient = useQueryClient();
  const { mutateAsync: dispatch, isPending } = useDispatchPlayerAction(characterId);
  const [detailOpen, setDetailOpen] = useState(false);
  // A character's sheet shares her key, so this re-reads her words, kindled panel and Mood row.
  const refreshFeeling = useRefreshFeeling(characterId);
  const detail = condition.is_feeling
    ? `Depth ${condition.severity}/${condition.max_stacks}`
    : condition.stage_name;

  /** Roll against the condition: Break Free, or Calm on herself. */
  function attempt(registryKey: 'break_free' | 'calm_self') {
    dispatch({
      ref: { backend: 'registry', registry_key: registryKey },
      kwargs: { condition_name: condition.condition_name },
    })
      .then((result) => {
        const show = isDispatchFailure(result) ? toast.error : toast;
        const place = placeResult(result.data);
        if (place) {
          show(<PlaceResultHeader title="Break Free" result={place.name} />, {
            description: place.lines.map((line) => <p key={line}>{line}</p>),
          });
        } else if (result.message) {
          show(result.message);
        }
        refreshPlaceState(queryClient);
        if (condition.is_feeling) refreshFeeling();
        onAttempted?.();
      })
      .catch((err: unknown) => {
        toast.error(extractErrorMessage(err));
      });
  }

  return (
    <div className="flex items-center gap-2" data-testid={`condition-${condition.id}`}>
      <button
        type="button"
        className={cn(
          'min-w-0 rounded-xl border px-2.5 py-0.5 text-left text-xs font-semibold',
          'hover:underline focus-visible:outline focus-visible:outline-2',
          condition.is_negative
            ? 'border-red-500/50 bg-red-500/10 text-red-700 dark:text-red-300'
            : 'border-emerald-500/50 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
        )}
        onClick={() => setDetailOpen(true)}
        data-testid={`condition-detail-${condition.id}`}
      >
        <LabelParts>
          {condition.name}
          {detail}
        </LabelParts>
      </button>
      {condition.feeling_reason && (
        <span
          className="min-w-0 text-xs text-muted-foreground"
          data-testid={`feeling-reason-${condition.id}`}
        >
          {condition.feeling_reason}
        </span>
      )}
      <Dialog open={detailOpen} onOpenChange={setDetailOpen}>
        <DialogContent className="max-w-md" data-testid={`condition-box-${condition.id}`}>
          {detailOpen && <ConditionDetailModal id={condition.id} />}
        </DialogContent>
      </Dialog>
      {condition.can_break_free && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="h-7 shrink-0 text-xs"
          disabled={disabled || isPending}
          onClick={() => attempt('break_free')}
          data-testid={`break-free-${condition.id}`}
        >
          Break Free
        </Button>
      )}
      {condition.can_calm && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="h-7 shrink-0 text-xs"
          disabled={disabled || isPending}
          onClick={() => attempt('calm_self')}
          data-testid={`calm-${condition.id}`}
        >
          Calm
        </Button>
      )}
    </div>
  );
}
