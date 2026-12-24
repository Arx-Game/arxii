import { createActionRequest } from './actionQueries';
import type { ActionAttachmentInfo, AttachedActionFields } from './actionTypes';

/** One attached action on its way out with a pose, a say, a whisper or table talk. */
export interface AttachedActionSend {
  action: ActionAttachmentInfo;
  /** What the page's retry guard knows this send by. */
  clientRequestId: string;
  /**
   * What the roll is about, the reverie spent on it, and the action's set-up: effort,
   * thread pull and aim (#5381).
   */
  context?: AttachedActionFields;
  /** The send the action goes with (#5381); absent for a line that went as raw text. */
  interactionRequestId?: string;
}

/**
 * Send the action a player attached to a line. The game page and the scene page both send it
 * through here, so neither can leave a field out: the scene page once left out the initiator,
 * and the server refused every action attached there (#5759).
 *
 * @param initiatorPersonaId the face the action is done as (`actingPersonaId`); the server
 *   refuses a social action without one (#4353).
 */
export function sendAttachedAction(
  sceneId: string,
  { action, context, interactionRequestId }: AttachedActionSend,
  initiatorPersonaId: number | null
) {
  return createActionRequest(sceneId, {
    action_key: action.actionKey,
    target_persona_id: action.targetPersonaId,
    technique_id: action.techniqueId,
    initiator_persona: initiatorPersonaId ?? undefined,
    ...context,
    // The server stores the action with this send, so its readers read that the action is
    // being tried until the target answers.
    interaction_request_id: interactionRequestId,
  });
}
