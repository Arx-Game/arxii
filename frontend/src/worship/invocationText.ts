/** Text helpers for the Call on favor picker (#4333). */

import type { InvocationBonusRow } from './types';

/** One paying result: its size word, or a plain "a bonus" while no word is authored yet. */
function payingText(row: InvocationBonusRow): string {
  return `${row.outcome_name}: ${row.size ? `${row.size} bonus` : 'a bonus'}`;
}

/**
 * "Critical Success: Large bonus · Success: Minor bonus · Failure and Critical Failure: none".
 * A bonus is a size word, never a number.
 */
export function bonusLine(rows: InvocationBonusRow[]): string {
  const paying = rows.filter((row) => row.has_bonus).map(payingText);
  const none = rows.filter((row) => !row.has_bonus).map((row) => row.outcome_name);
  if (none.length === 0) return paying.join(' · ');
  const noneText = `${none.join(' and ')}: none`;
  return [...paying, noneText].join(' · ');
}
