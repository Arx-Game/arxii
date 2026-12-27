/**
 * Pure helpers over the viewer's PlayerActions for the combat panel (#4608).
 */

import type { PlayerAction } from '@/scenes/actionTypes';

/**
 * The registry actions that move the viewer during a round (#4663): a step, a take-off,
 * a landing, a pass roll into held ground, and a stunt
 * (#4675, panel-only: the battle map ignores it for map clicks).
 */
export const MOVE_REGISTRY_KEYS: ReadonlySet<string> = new Set([
  'move_to_position',
  'take_flight',
  'land',
  'pass_held_ground',
  'perform_stunt',
]);

/** A registry action that moves the viewer (see MOVE_REGISTRY_KEYS). */
export function isMoveAction(a: PlayerAction): boolean {
  return (
    a.is_movement === true ||
    (a.ref.backend === 'registry' &&
      a.ref.registry_key != null &&
      MOVE_REGISTRY_KEYS.has(a.ref.registry_key))
  );
}

/**
 * The action each `GMAdjudicationPanel` tab stands on. The server lists it only when its
 * prerequisites accept the character.
 */
export const GM_TOOL_ACTION_KEYS = {
  check: 'gm_invoke_check',
  callforcheck: 'call_for_check',
  award: 'gm_award_progression',
  condition: 'gm_apply_condition',
  situation: 'set_situation',
  dramaticbeat: 'gm_trigger_dramatic_beat',
  summon: 'summon_player',
  grantitem: 'grant_item',
  stage: 'stage_prop',
  traps: 'list_room_traps',
  runbeat: 'run_beat',
} as const;

/**
 * GM entries that need choices made in a form of their own: the map's, `StagingPanel`'s, and
 * `GMAdjudicationPanel`'s tabs.
 */
const OWN_FORM_KEYS: ReadonlySet<string> = new Set([
  'gm_attach_feature',
  'create_battle',
  'stage_battle_map',
  'spawn_battle_units',
  'enlist_battle_participant',
  ...Object.values(GM_TOOL_ACTION_KEYS),
]);

/**
 * A registry entry the generic action lists (the scene ActionPanel, the composer's
 * ActionAttachment) must not show (#4675): a move, stunt, pass or GM placement names
 * its place or feature in its ref, which a generic button drops, and an entry of
 * OWN_FORM_KEYS is always refused without its form. They live on the map, the combat
 * panels and the battle page.
 */
export function isMapOnlyAction(a: PlayerAction): boolean {
  return (
    a.ref.backend === 'registry' &&
    (a.ref.position_id != null ||
      a.ref.feature_id != null ||
      (a.ref.registry_key != null && OWN_FORM_KEYS.has(a.ref.registry_key)))
  );
}

const HOPS_LINE = /^\d+ hops? left this round\.$/;

/**
 * The viewer's hops left this round, as the server words it on the moves it offers
 * ("1 hop left this round."), or null outside a declaring round or when moves are refused.
 * Any offered move may carry it; a held place's note or a pass's approach does not (#4663).
 */
export function hopsLeftLine(actions: PlayerAction[]): string | null {
  const line = actions.find(
    (a) => isMoveAction(a) && a.prerequisite_met && HOPS_LINE.test(a.description)
  );
  return line ? line.description : null;
}

/** Techniques a waiting strike can hold: combat casts reaching the same or the next position. */
export function waitingStrikeTechniques(actions: PlayerAction[]): PlayerAction[] {
  return actions.filter(
    (a) =>
      a.ref.backend === 'combat' &&
      a.ref.technique_id != null &&
      !a.enchants_strike &&
      (a.reach === 'same' || a.reach === 'adjacent')
  );
}
