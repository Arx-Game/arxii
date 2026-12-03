import type { CheckWheelPayload } from '@/checks/types';
import type { AppDispatch } from '@/store/store';
import { enqueueRoulette } from '@/store/rouletteSlice';

type Fields = Record<string, unknown>;

function isFields(value: unknown): value is Fields {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isNullable<T>(value: unknown, test: (item: unknown) => item is T): value is T | null {
  return value === null || test(value);
}

function isString(value: unknown): value is string {
  return typeof value === 'string';
}

function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function isOutcome(value: unknown): boolean {
  return (
    isFields(value) &&
    isNullable(value.label, isString) &&
    typeof value.hidden === 'boolean' &&
    typeof value.can_kill === 'boolean' &&
    isNumber(value.weight) &&
    value.weight >= 0 &&
    isNumber(value.percent)
  );
}

function isLevel(value: unknown): boolean {
  return (
    isFields(value) &&
    isNumber(value.success_level) &&
    isString(value.name) &&
    isNumber(value.weight) &&
    value.weight >= 0 &&
    isNumber(value.percent) &&
    typeof value.can_kill === 'boolean' &&
    Array.isArray(value.outcomes) &&
    value.outcomes.every(isOutcome)
  );
}

function isDiscovery(value: unknown): boolean {
  return isFields(value) && isString(value.name) && isString(value.found_by);
}

/** Whether a `roulette_result` frame has the shape the wheel draws. */
export function isCheckWheelPayload(value: unknown): value is CheckWheelPayload {
  if (!isFields(value)) return false;
  if (!Array.isArray(value.levels) || value.levels.length === 0) return false;
  if (!value.levels.every(isLevel)) return false;
  const levels = value.levels as CheckWheelPayload['levels'];
  if (levels.reduce((sum, level) => sum + level.weight, 0) <= 0) return false;
  const landed = levels.find((level) => level.success_level === value.landed_level);
  if (!landed) return false;
  const index = value.landed_outcome_index;
  if (index !== null && !(Number.isInteger(index) && (index as number) >= 0)) return false;
  if (typeof index === 'number' && index >= landed.outcomes.length) return false;
  return (
    isString(value.title) &&
    isString(value.roller_name) &&
    (value.roll_id === undefined || isNullable(value.roll_id, isString)) &&
    (value.interaction_id === undefined || isNullable(value.interaction_id, isNumber)) &&
    isNullable(value.roller_persona_id, isNumber) &&
    isString(value.check_name) &&
    isNullable(value.difficulty_word, isString) &&
    isNullable(value.rank_gap, isNumber) &&
    isNullable(value.revealed_label, isString) &&
    (value.discovery === null || isDiscovery(value.discovery))
  );
}

/** Queues a wheel for the modal; a frame that is not a wheel is dropped. */
export function handleRoulettePayload(payload: unknown, dispatch: AppDispatch) {
  if (!isCheckWheelPayload(payload)) return;
  dispatch(enqueueRoulette(payload));
}
