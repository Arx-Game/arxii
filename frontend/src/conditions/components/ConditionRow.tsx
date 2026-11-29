/**
 * One of the acting character's conditions (#3771): its chip, "<name> · <stage>", and a
 * Break Free button where the server says one would roll (`can_break_free`). Used by the
 * "Your conditions" panel and the combat turn.
 */
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { useDispatchPlayerAction } from '@/combat/queries';
import { isDispatchFailure } from '@/combat/types';
import { extractErrorMessage } from '@/lib/errors';
import { cn } from '@/lib/utils';
import { ownConditionsKey } from '../queries';
import type { ConditionInstance } from '../api';

interface Props {
  /** The acting character's ObjectDB pk. */
  characterId: number;
  condition: ConditionInstance;
  disabled?: boolean;
  /** Runs after an attempt the server answered, so the caller can re-read its own data. */
  onAttempted?: () => void;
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
        if (result.message) {
          if (isDispatchFailure(result)) toast.error(result.message);
          else toast(result.message);
        }
        queryClient.invalidateQueries({ queryKey: ownConditionsKey(characterId) }).catch(() => {});
        onAttempted?.();
      })
      .catch((err: unknown) => {
        toast.error(extractErrorMessage(err));
      });
  }

  return (
    <div className="flex flex-wrap items-center gap-2" data-testid={`condition-${condition.id}`}>
      <span
        className={cn(
          'rounded-full border px-2.5 py-0.5 text-xs font-semibold',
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
          className="h-7 text-xs"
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
