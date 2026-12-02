import { Sparkles } from 'lucide-react';
import type { AnimaRecoveryData, TechniqueResultData } from '../actionTypes';

/** Whether a result has a soulfray stage, a mishap or an anima recovery to show. */
export function hasActionResultNotes(
  technique: TechniqueResultData | null | undefined,
  animaRecovery: AnimaRecoveryData | null | undefined
): boolean {
  return Boolean(technique?.soulfray_stage || technique?.mishap_label || animaRecovery);
}

function AnimaRecoveryLine({ data }: { data: AnimaRecoveryData }) {
  return (
    <div
      className="flex items-center gap-2 rounded-md bg-muted px-3 py-2 text-sm"
      data-testid="anima-recovery-panel"
    >
      <Sparkles className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400" />
      <span>
        Recovered {data.recovered} anima
        {data.patron_bonus ? (
          <span data-testid="anima-patron-share">
            {' '}
            (+{data.patron_bonus} from {data.patron_name})
          </span>
        ) : null}
        {data.soulfray_reduced > 0 && (
          <span className="ml-2 text-emerald-700 dark:text-emerald-400">
            · {data.soulfray_reduced} soulfray reduced
          </span>
        )}
        <span className="ml-2 text-muted-foreground">· Pool now {data.new_pool}</span>
      </span>
    </div>
  );
}

/**
 * What a resolved action did to its performer besides the roll: the soulfray stage a cast
 * reached, the mishap it caused and the anima a ritual recovered. The player who acted sees
 * it on the cast result, in the ritual's toast and in an action result. Draws nothing when
 * there is none of the three.
 */
export function ActionResultNotes({
  technique,
  animaRecovery,
}: {
  technique: TechniqueResultData | null | undefined;
  animaRecovery?: AnimaRecoveryData | null;
}) {
  if (!hasActionResultNotes(technique, animaRecovery)) return null;
  return (
    <div className="space-y-1" data-testid="action-result-notes">
      {technique?.soulfray_stage || technique?.mishap_label ? (
        <div className="flex flex-wrap gap-x-3 text-sm">
          {technique.soulfray_stage ? (
            <span className="text-amber-700 dark:text-amber-400">
              Soulfray: {technique.soulfray_stage}
            </span>
          ) : null}
          {technique.mishap_label ? (
            <span className="text-red-700 dark:text-red-400">Mishap: {technique.mishap_label}</span>
          ) : null}
        </div>
      ) : null}
      {animaRecovery ? <AnimaRecoveryLine data={animaRecovery} /> : null}
    </div>
  );
}
