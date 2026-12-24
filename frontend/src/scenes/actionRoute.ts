import type { PlayerAction } from './actionTypes';

/**
 * How an action leaves the page (#5777). The action panel, the persona menu and the composer's
 * list all read this, so none of them offers what the server would refuse from it:
 *
 * - `turn`: a fight's technique or clash. Only the turn panel can declare one.
 * - `resolve`: a challenge approach, or a capability used on an object. It asks nobody and
 *   resolves through the dispatch endpoint.
 * - `ask`: anything else, sent as a scene action request to the person it is aimed at.
 */
export type ActionRoute = 'turn' | 'resolve' | 'ask';

export function actionRoute(action: PlayerAction): ActionRoute {
  switch (action.ref.backend) {
    case 'combat':
      return 'turn';
    case 'challenge':
    case 'world_interaction':
      return 'resolve';
    default:
      return 'ask';
  }
}

/** Whether an action goes out as a request to somebody, who is picked first. */
export function asksSomeone(action: PlayerAction): boolean {
  return actionRoute(action) === 'ask' && action.target_spec !== null;
}

/**
 * A key that tells an action from every other in one list: all that its ref names, so one
 * capability used on two objects gives two keys.
 */
export function actionListKey({ ref }: PlayerAction): string {
  return [
    ref.backend,
    ref.challenge_instance_id,
    ref.approach_id,
    ref.technique_id,
    ref.registry_key,
    ref.clash_id,
    ref.clash_action_slot,
    ref.position_id,
    ref.blueprint_id,
    ref.feature_id,
    ref.application_id,
    ref.target_object_id,
    ref.target_persona_id,
  ]
    .map((part) => part ?? '')
    .join('-');
}
