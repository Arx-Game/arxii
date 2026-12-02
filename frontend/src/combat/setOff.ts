/**
 * "Set off" rows (#4154): a volatile object a character can set off, whether by a cast aimed
 * at it or by an action that rolls against it. Both rows read the encounter's
 * `volatile_objects` payload, and both say who setting the object off would catch.
 */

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

/** The volatile object with this id in the encounter, if the payload lists one. */
export function volatileObjectById(
  encounter: Pick<EncounterDetail, 'volatile_objects'> | null | undefined,
  objectId: number
): VolatileObject | undefined {
  return (encounter?.volatile_objects ?? []).find((o) => o.id === objectId);
}

/** The object a challenge or world-interaction action is aimed at, by whichever field carries it. */
function actionObjectId(action: PlayerAction): number | null {
  return action.target_object_id ?? action.ref.target_object_id ?? null;
}

/** An action that sets off a volatile object, with the object it names. */
export interface SetOffAction {
  action: PlayerAction;
  object: VolatileObject;
}

/** Orders volatile objects by name, then id, so rows keep their place between renders. */
export function compareVolatileNames(
  a: { name: string; id: number },
  b: { name: string; id: number }
): number {
  return a.name.localeCompare(b.name) || a.id - b.id;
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
    const objectId = actionObjectId(action);
    if (objectId === null) continue;
    const object = volatileObjectById(encounter, objectId);
    if (object !== undefined) found.push({ action, object });
  }
  return found.sort((a, b) => compareVolatileNames(a.object, b.object));
}

/** Whether an action belongs to the "Set off" rows rather than the combat techniques. */
export function isSetOffBackend(action: PlayerAction): boolean {
  return action.ref.backend === 'world_interaction' || action.ref.backend === 'challenge';
}
