import { toast } from 'sonner';
import { toastAfterWheel } from '@/checks/toastAfterWheel';
import type { ActionResultData } from '../actionTypes';
import { ActionResultNotes } from './ActionResultNotes';
import { hasActionResultNotes } from './hasActionResultNotes';

/**
 * Tells the player who acted what the action did to them besides the roll: the soulfray
 * stage, the mishap and the anima a ritual recovered. Shows nothing when there is none, and
 * waits for a spinning wheel to land.
 */
export function showActionResultNotes(result: ActionResultData | undefined): void {
  if (!result || !hasActionResultNotes(result.technique_result, result.anima_recovery)) return;
  toastAfterWheel(() =>
    toast.success(
      <ActionResultNotes
        technique={result.technique_result}
        animaRecovery={result.anima_recovery}
      />
    )
  );
}
