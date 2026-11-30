/**
 * The cast card's surroundings lines for the resonance the player picked to work the cast in
 * (#3771, #5231).
 *
 * The server writes the card for her usual resonance, so its warnings about a place that tests
 * that resonance's affinity belong to that one. Picking another drops the lines found in the
 * usual option's `place_hints` and shows the picked option's. Nothing else changes.
 */
import type { CastResonanceOption } from './types';
import type { SurroundingsLine } from '@/scenes/actionTypes';

export function surroundingsForPick(
  lines: SurroundingsLine[],
  options: CastResonanceOption[],
  pickedId: number | null
): SurroundingsLine[] {
  const picked = pickedId === null ? undefined : options.find((o) => o.resonance_id === pickedId);
  if (picked === undefined || picked.is_default) {
    return lines;
  }
  const usualHints = new Set(options.find((o) => o.is_default)?.place_hints ?? []);
  const isUsualHint = (line: SurroundingsLine) => line.kind === 'hint' && usualHints.has(line.text);
  const rest = lines.filter((line) => !isUsualHint(line));
  const pickedHints: SurroundingsLine[] = picked.place_hints.map((text) => ({
    kind: 'hint',
    text,
    amount: 0,
    anima: 0,
    detail: '',
    stage: picked.place_hint_stage,
  }));
  // The picked lines sit where the usual ones were, else at the end, where the card puts them.
  const firstUsual = lines.findIndex(isUsualHint);
  const at = firstUsual === -1 ? rest.length : firstUsual;
  return [...rest.slice(0, at), ...pickedHints, ...rest.slice(at)];
}
