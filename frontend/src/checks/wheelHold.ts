import { useSyncExternalStore } from 'react';
import { store } from '@/store/store';
import type { CheckLineData, CheckWheelPayload } from './types';

/** How long a narrator row counts as the fresh result of the roll that opened a wheel. */
const FRESH_ROW_MS = 30_000;

const NO_WHEELS: readonly CheckWheelPayload[] = [];

let cachedKey: unknown = null;
let cachedQueue: unknown = null;
let cachedLanded = false;
let cachedPending: readonly CheckWheelPayload[] = NO_WHEELS;

/**
 * The wheels whose result the viewer has not seen yet: the open one until it lands, and
 * every one queued behind it. The same array comes back while the roulette state is
 * unchanged, so a subscriber does not render again for nothing.
 */
function pendingWheels(): readonly CheckWheelPayload[] {
  const { current, queue, landed } = store.getState().roulette;
  if (current === cachedKey && queue === cachedQueue && landed === cachedLanded) {
    return cachedPending;
  }
  cachedKey = current;
  cachedQueue = queue;
  cachedLanded = landed;
  const open = current !== null && !landed ? [current] : [];
  const all = [...open, ...queue];
  cachedPending = all.length === 0 ? NO_WHEELS : all;
  return cachedPending;
}

/** Whether any wheel is still to land for the viewer. */
export function anyWheelPending(): boolean {
  return pendingWheels().length > 0;
}

function usePendingWheels(): readonly CheckWheelPayload[] {
  return useSyncExternalStore(store.subscribe, pendingWheels, pendingWheels);
}

function wheelLandedName(wheel: CheckWheelPayload): string | null {
  const level = wheel.levels.find((entry) => entry.success_level === wheel.landed_level);
  return level ? level.name : null;
}

/**
 * Whether a wheel the viewer has not seen land is the one that shows this roll's result.
 * A wheel that names its feed row (`interaction_id`) is never the wheel of a line on another
 * row, so older lines of the same roller, check and result keep their words.
 */
function isHeldLine(
  line: CheckLineData,
  interactionId: number | undefined,
  wheels: readonly CheckWheelPayload[]
): boolean {
  return wheels.some(
    (wheel) =>
      !(
        wheel.interaction_id != null &&
        interactionId !== undefined &&
        wheel.interaction_id !== interactionId
      ) &&
      wheel.roller_persona_id === line.roller_persona_id &&
      wheel.check_name === line.check_name &&
      wheelLandedName(wheel) === line.success_level_name
  );
}

/** The roll with its result taken off: what it is and how hard, nothing of how it went. */
export function withoutResult(line: CheckLineData): CheckLineData {
  return {
    ...line,
    success_level: null,
    success_level_name: '',
    outcome_label: '',
    can_kill: false,
    is_critical: false,
  };
}

/**
 * A roll's check line as the viewer may read it now. While the wheel that decides the
 * roll is open or queued the line carries no result; once that wheel lands, or is
 * dismissed, the whole line is returned. ``interactionId`` is the feed row the line sits on,
 * when it sits on one.
 */
export function useHeldLine(line: CheckLineData, interactionId?: number): CheckLineData {
  const wheels = usePendingWheels();
  return isHeldLine(line, interactionId, wheels) ? withoutResult(line) : line;
}

/**
 * Whether a surface that names a result without being a check line (a narrator row, a
 * verdict banner) is held: a wheel is still to land and, when `timestamp` is given, the
 * row is fresh enough to be that wheel's own result and not an older one.
 */
export function useResultHeld(timestamp?: string): boolean {
  const wheels = usePendingWheels();
  if (wheels.length === 0) return false;
  if (timestamp === undefined) return true;
  const age = Date.now() - Date.parse(timestamp);
  return Number.isFinite(age) && age < FRESH_ROW_MS;
}
