/**
 * The words and numbers a wound row shows (#5436). One place, so the fight picker and the
 * scene treat panel read a wound the same way. A wound never shows the condition it carries:
 * what a wound does stays hidden until someone identifies it.
 */

import type { components } from '@/generated/api';

export type WoundSummary = components['schemas']['WoundSummary'];

/** The name of a wound: "Major wound", or "Round N injuries" for a minor one. */
export function woundName(wound: WoundSummary): string {
  if (wound.kind === 'major') return 'Major wound';
  return wound.created_round === null ? 'Injuries' : `Round ${wound.created_round} injuries`;
}

/** The second line: the round the wound landed in and its size. */
export function woundDetail(wound: WoundSummary): string {
  const size = `Size ${wound.damage_taken}`;
  return wound.created_round === null ? size : `${size} in round ${wound.created_round}`;
}

/** The small label under a wound's amount while a heal can still mend it. */
export const WOUND_AMOUNT_CAPTION = 'can still heal';

/** The figure a wound row leads with: what a heal can still mend, or when it can start. */
export function woundAmount(wound: WoundSummary): string {
  return wound.heals_next_round ? 'Heals next round' : String(wound.healable_left);
}

/**
 * The share of the wound still healable, for the bar: 0 to 100. A wound still filling shows an
 * empty bar, whatever share the server reports for it.
 */
export function woundHealablePercent(wound: WoundSummary): number {
  if (wound.heals_next_round || wound.damage_taken <= 0) return 0;
  const percent = Math.round((wound.healable_left / wound.damage_taken) * 100);
  return Math.min(100, Math.max(0, percent));
}

/** Whether a heal can name the wound now. */
export function isHealable(wound: WoundSummary): boolean {
  return !wound.heals_next_round && wound.healable_left > 0;
}

/**
 * The wound a heal mends when the healer names none: the healable one with the most left to
 * mend, the newest on a tie. This is the server's own rule, so the row shown as picked is
 * the row a bare heal mends.
 */
export function mostHealable(wounds: readonly WoundSummary[]): WoundSummary | null {
  let best: WoundSummary | null = null;
  for (const wound of wounds) {
    if (!isHealable(wound)) continue;
    if (
      best === null ||
      wound.healable_left > best.healable_left ||
      (wound.healable_left === best.healable_left && wound.id > best.id)
    ) {
      best = wound;
    }
  }
  return best;
}

/**
 * The wound shown as picked: the healer's own pick while it can still be named, else the wound
 * the declaration already holds, else the wound a bare heal would mend. Null when no wound can
 * be named.
 */
export function selectedWoundId(
  wounds: readonly WoundSummary[],
  picked: number | null,
  declared: number | null
): number | null {
  for (const id of [picked, declared]) {
    const wound = wounds.find((w) => w.id === id);
    if (wound !== undefined && isHealable(wound)) return wound.id;
  }
  return mostHealable(wounds)?.id ?? null;
}
