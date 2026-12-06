/**
 * useActionSetUp — what a scene action on a target is set up with before it rolls (#5381):
 * how hard the initiator pushes, the thread pull, and what the action is for.
 *
 * One hook for both places an action on someone is set up: the action panel's set-up card
 * and the composer, where the action is attached to a pose. Both send exactly what
 * `requestFields()` returns, so an action attached in the composer carries the same effort,
 * pull and aim the card's does.
 *
 * The thread pull is the cast's own selection (`useCastPullSelection` with `social`), asked
 * about the action's target; a scene action charges no Gift thread and burns nothing.
 */

import { useState } from 'react';
import { TREAT_CONDITION_ACTION_KEY } from '../actionQueries';
import type { CastPullRequestBody, PlayerAction } from '../actionTypes';
import { useCastPullSelection, type CastPullSelection } from './useCastPullSelection';

export const EFFORT_OPTIONS = [
  { label: 'Very Low', value: 'very_low' },
  { label: 'Low', value: 'low' },
  { label: 'Medium', value: 'medium' },
  { label: 'High', value: 'high' },
  { label: 'Extreme', value: 'extreme' },
] as const;

export const DEFAULT_EFFORT = 'medium';

/** The longest aim the server keeps (`ACTION_AIM_MAX_LENGTH`). */
export const AIM_MAX_LENGTH = 120;

/**
 * Whether the server charges a thread pull declared on this action (#1919): only an action
 * resolved through its template's check does. A treatment has its own resolver and an
 * action with no template rolls no template check, so neither is offered a pull.
 */
export function takesThreadPull(action: PlayerAction): boolean {
  return action.action_template !== null && action.ref.registry_key !== TREAT_CONDITION_ACTION_KEY;
}

/**
 * Whether the action can say what it is for (#5381). The aim is the tail of the sentence
 * the server writes from the action's template ("... is trying to seduce Ser Aldric into
 * leaving with her."), so only an action with a template has one to finish.
 */
export function takesAim(action: PlayerAction): boolean {
  return action.action_template !== null;
}

/** What an action's set-up adds to its request. */
export interface ActionSetUpFields {
  effort_level?: string;
  aim?: string;
  pull?: CastPullRequestBody;
}

export interface UseActionSetUpParams {
  characterId: number | null;
  sceneId: string;
  /** The action's first target, which the thread pull is asked about; null with none chosen. */
  targetPersonaId: number | null;
  /** Whether this action is offered a thread pull (`takesThreadPull`). */
  takesPull: boolean;
  /** Whether the set-up is on screen; the pull's threads are read only while it is. */
  active: boolean;
}

export interface ActionSetUp {
  effortLevel: string;
  setEffortLevel: (value: string) => void;
  aim: string;
  setAim: (value: string) => void;
  /** The thread pull selection, shown by `ActionSetUpFields`. */
  pull: CastPullSelection;
  takesPull: boolean;
  /**
   * The fields the request carries, or `{ error }` when the pull cannot be sent yet. The
   * effort is left out at its default and the aim when blank. `withAim: false` leaves the
   * aim out for an action that takes none.
   */
  requestFields: (options?: { withAim?: boolean }) => ActionSetUpFields | { error: string };
  /** Clear the pull and the aim once the action is sent or dropped. The effort is kept. */
  reset: () => void;
}

export function useActionSetUp(params: UseActionSetUpParams): ActionSetUp {
  const { characterId, sceneId, targetPersonaId, takesPull, active } = params;
  const [effortLevel, setEffortLevel] = useState<string>(DEFAULT_EFFORT);
  const [aim, setAim] = useState('');
  const pull = useCastPullSelection({
    selectedTechnique: null,
    characterId,
    castTargetPersonaId: targetPersonaId,
    sceneId,
    castOpen: active && takesPull,
    social: true,
  });

  function requestFields(
    options: { withAim?: boolean } = {}
  ): ActionSetUpFields | { error: string } {
    const pullPayload = takesPull ? pull.buildPullPayload() : {};
    if ('error' in pullPayload) {
      pull.setPullNotice(pullPayload.error);
      return pullPayload;
    }
    const trimmedAim = aim.trim();
    return {
      ...(effortLevel !== DEFAULT_EFFORT ? { effort_level: effortLevel } : {}),
      ...(options.withAim !== false && trimmedAim ? { aim: trimmedAim } : {}),
      ...pullPayload,
    };
  }

  function reset(): void {
    pull.reset();
    setAim('');
  }

  return { effortLevel, setEffortLevel, aim, setAim, pull, takesPull, requestFields, reset };
}
