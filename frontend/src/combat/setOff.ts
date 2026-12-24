/**
 * "Set off" rows (#4154): a volatile object a character can set off, whether by a cast aimed
 * at it or by an action that rolls against it. Both rows read the encounter's
 * `volatile_objects` payload, and both say who setting the object off would catch.
 */

import { actionRoute } from '@/scenes/actionRoute';
import type { PlayerAction } from '@/scenes/actionTypes';
import type { EncounterDetail } from './types';

export type VolatileObject = EncounterDetail['volatile_objects'][number];

/** The meta tag on every "Set off" row. */
export const SET_OFF_META = 'volatile';

/** The label of a "Set off" row. */
export function setOffLabel(objectName: string): string {
  return `Set off ${objectName}`;
}

/** What a failed set-off says when the server gave no reason of its own. */
export function setOffFailureLine(objectName: string): string {
  return `Could not send the set-off for ${objectName}.`;
}

/** The second line of a "Set off" row: the enemies at the object's spot, or that none is. */
export function setOffDetail(positionName: string | null, caughtNames: string[]): string {
  if (positionName === null) return '';
  return caughtNames.length > 0
    ? `catches enemies at ${positionName}: ${caughtNames.join(', ')}`
    : `no enemy at ${positionName}`;
}

/**
 * The one number the combat screen keeps for a volatile target: the object's id, or, for a
 * character the server sends only the face of, that face's id made negative (#5403).
 */
export function volatileKey(objectId?: number | null, personaId?: number | null): number | null {
  if (objectId != null) return objectId;
  return personaId != null ? -personaId : null;
}

/** The dispatch kwarg naming the target `key` stands for; `name` is the kwarg's stem. */
export function volatileTargetKwarg(name: string, key: number): Record<string, number> {
  return key < 0 ? { [`${name}_persona_id`]: -key } : { [`${name}_id`]: key };
}

/** The volatile object with this key in the encounter, if the payload lists one. */
export function volatileObjectByKey(
  encounter: Pick<EncounterDetail, 'volatile_objects'> | null | undefined,
  key: number
): VolatileObject | undefined {
  return (encounter?.volatile_objects ?? []).find((o) => volatileKey(o.id, o.persona_id) === key);
}

/** The key of what a challenge or world-interaction action is aimed at. */
function actionTargetKey(action: PlayerAction): number | null {
  return volatileKey(
    action.target_object_id ?? action.ref.target_object_id,
    action.target_persona_id ?? action.ref.target_persona_id
  );
}

/** An action that sets off a volatile object, with the object it names. */
export interface SetOffAction {
  action: PlayerAction;
  object: VolatileObject;
}

/** Orders volatile objects by name, then id, so rows keep their place between renders. */
export function compareVolatileNames(
  a: { name: string; id: number | null },
  b: { name: string; id: number | null }
): number {
  return a.name.localeCompare(b.name) || (a.id ?? 0) - (b.id ?? 0);
}

/**
 * The actions in `actions` that set off a volatile object: a `world_interaction` action
 * (nobody has declared it yet this round) or a `challenge` action (a participant has, and
 * the attempt minted the challenge), matched to the encounter's volatile objects by the
 * object id each carries.
 */
export function setOffActions(
  actions: PlayerAction[],
  encounter: Pick<EncounterDetail, 'volatile_objects'> | null | undefined
): SetOffAction[] {
  const found: SetOffAction[] = [];
  for (const action of actions) {
    if (action.ref.backend !== 'world_interaction' && action.ref.backend !== 'challenge') continue;
    const key = actionTargetKey(action);
    if (key === null) continue;
    const object = volatileObjectByKey(encounter, key);
    if (object !== undefined) found.push({ action, object });
  }
  return found.sort((a, b) => compareVolatileNames(a.object, b.object));
}

/** Whether an action belongs to the "Set off" rows rather than the combat techniques. */
export function isSetOffBackend(action: PlayerAction): boolean {
  return actionRoute(action) === 'resolve';
}
