import { useCallback, useEffect, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { refreshActionOutcome } from './actionOutcome';
import { createActionRequest } from './actionQueries';
import { AttachedActionSubmissionGuard } from './actionSubmissionGuard';
import type { ActionAttachmentInfo, AttachedActionFields } from './actionTypes';
import { showActionResponse } from './components/showActionResultNotes';

/** One attached action on its way out with a pose, a say, a whisper or table talk. */
interface AttachedActionSend {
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
 * Send the action a player attached to a line.
 *
 * @param initiatorPersonaId the face the action is done as (`actingPersonaId`); the server
 *   refuses a social action without one (#4353).
 */
function sendAttachedAction(
  sceneId: string,
  { action, context, interactionRequestId }: AttachedActionSend,
  initiatorPersonaId: number | null
) {
  return createActionRequest(sceneId, {
    action_key: action.actionKey,
    target_persona_id: action.targetPersonaId,
    technique_id: action.techniqueId,
    initiator_persona: initiatorPersonaId,
    ...context,
    // The server stores the action with this send, so its readers read that the action is
    // being tried until the target answers.
    interaction_request_id: interactionRequestId,
  });
}

/**
 * The action a player attaches to a line: held here until it is sent, and sent once. The game
 * page and the scene page both use this hook, so neither can leave a field out: the scene page
 * once left out the initiator, and the server refused every action attached there (#5759).
 *
 * @param personaId the face the action is done as.
 * @param characterId the character whose sheet and queue are read again after a result.
 */
export function useAttachedAction(
  sceneId: string | undefined,
  personaId: number | null,
  characterId: number | null
) {
  const [actionAttachment, setActionAttachment] = useState<ActionAttachmentInfo | null>(null);
  const queryClient = useQueryClient();
  const guard = useRef(new AttachedActionSubmissionGuard());
  // An action one character attached never goes out with the next one's line.
  useEffect(() => setActionAttachment(null), [characterId]);

  const { mutate } = useMutation({
    mutationFn: (send: AttachedActionSend) => sendAttachedAction(sceneId ?? '', send, personaId),
    onSuccess: (response, { clientRequestId }) => {
      guard.current.succeed(clientRequestId);
      setActionAttachment(null);
      showActionResponse(response);
      refreshActionOutcome(queryClient, sceneId ?? null, characterId);
    },
    onError: (error: Error, { clientRequestId }) => {
      // The attachment stays, so the player can try again.
      guard.current.fail(clientRequestId);
      toast.error(error.message);
    },
  });

  const handleSubmitAction = useCallback(
    (action: ActionAttachmentInfo, clientRequestId?: string, context?: AttachedActionFields) => {
      const correlationId =
        clientRequestId ?? `${action.actionKey}:${action.targetPersonaId ?? ''}`;
      if (!guard.current.start(correlationId)) return;
      mutate({
        action,
        clientRequestId: correlationId,
        context,
        interactionRequestId: clientRequestId,
      });
    },
    [mutate]
  );
  const handleActionAttach = useCallback((action: ActionAttachmentInfo) => {
    setActionAttachment(action);
  }, []);
  const handleActionDetach = useCallback(() => {
    setActionAttachment(null);
  }, []);

  return { actionAttachment, handleSubmitAction, handleActionAttach, handleActionDetach };
}
