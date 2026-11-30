/**
 * One of the acting character's conditions (#3771): its chip, "<name> · <stage>", and a
 * Break Free button where the server says one would roll (`can_break_free`). Used by the
 * "Your conditions" panel and the combat turn.
 */
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { useDispatchPlayerAction } from '@/combat/queries';
import { isDispatchFailure, type DispatchResult } from '@/combat/types';
import { extractErrorMessage } from '@/lib/errors';
import { cn } from '@/lib/utils';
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

  function breakFree() {
    dispatch({
      ref: { backend: 'registry', registry_key: 'break_free' },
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
        onAttempted?.();
      })
      .catch((err: unknown) => {
        toast.error(extractErrorMessage(err));
      });
  }

  return (
    <div className="flex items-center gap-2" data-testid={`condition-${condition.id}`}>
      <span
        className={cn(
          'min-w-0 rounded-xl border px-2.5 py-0.5 text-xs font-semibold',
          condition.is_negative
            ? 'border-red-500/50 bg-red-500/10 text-red-700 dark:text-red-300'
            : 'border-emerald-500/50 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
        )}
      >
        {condition.name}
        {condition.stage_name ? ` · ${condition.stage_name}` : ''}
      </span>
      {condition.can_break_free && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="h-7 shrink-0 text-xs"
          disabled={disabled || isPending}
          onClick={breakFree}
          data-testid={`break-free-${condition.id}`}
        >
          Break Free
        </Button>
      )}
    </div>
  );
}
