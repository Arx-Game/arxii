/**
 * The set-up of an action attached to a pose in the composer (#5381): its effort, its thread
 * pull and what it is for.
 *
 * It holds the same `useActionSetUp` the action panel's set-up card holds and draws the
 * same `ActionSetUpFields`, so an attached action goes out with exactly what that card
 * sends, the thread pull included. The composer mounts it only while an action on someone
 * is attached, keyed by the action and its target, so the set-up starts over for each one
 * and a composer with nothing attached reads no threads at all.
 *
 * The fields are handed to `children` to place (the composer puts them in its Context
 * menu, which unmounts its body while closed; the picks live here, so closing it keeps
 * them). The composer asks for what to send through the ref.
 */

import { forwardRef, useImperativeHandle, type ReactNode } from 'react';
import type { ActionAttachmentInfo } from '../actionTypes';
import {
  useActionSetUp,
  type ActionSetUpFields as SetUpRequestFields,
} from '../hooks/useActionSetUp';
import { ActionSetUpFields } from './ActionSetUpFields';

export interface AttachedActionSetUpHandle {
  /** What the attached action's request carries, or `{ error }` when the pull cannot go yet. */
  requestFields: () => SetUpRequestFields | { error: string };
}

interface AttachedActionSetUpProps {
  attachment: ActionAttachmentInfo;
  /** The acting character, whose threads the pull offers. */
  characterId: number | null;
  sceneId: string;
  /** Places the set-up's fields, and whatever else belongs beside them. */
  children: (fields: ReactNode) => ReactNode;
}

export const AttachedActionSetUp = forwardRef<AttachedActionSetUpHandle, AttachedActionSetUpProps>(
  function AttachedActionSetUp({ attachment, characterId, sceneId, children }, ref) {
    const showAim = attachment.takesAim === true;
    const setUp = useActionSetUp({
      characterId,
      sceneId,
      targetPersonaId: attachment.targetPersonaId ?? null,
      takesPull: attachment.takesPull === true,
      active: true,
    });
    useImperativeHandle(ref, () => ({
      requestFields: () => setUp.requestFields({ withAim: showAim }),
    }));
    return (
      <>
        {children(<ActionSetUpFields setUp={setUp} characterId={characterId} showAim={showAim} />)}
      </>
    );
  }
);
