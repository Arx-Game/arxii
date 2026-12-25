import { toast } from 'sonner';
import { toastAfterWheel } from '@/checks/toastAfterWheel';
import { toastDispositionMessage } from '../actionQueries';
import type { ActionRequestResponse, ActionResultData } from '../actionTypes';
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

/**
 * Everything the player who sent an action reads at once: the change in an NPC's regard and
 * what the action did to them. Every control that sends one calls this, so the result reads
 * the same whichever control it was (#5777).
 */
export function showActionResponse(response: ActionRequestResponse): void {
  toastDispositionMessage(response);
  showActionResultNotes(response.result);
}
