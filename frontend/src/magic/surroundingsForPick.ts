/**
 * The cast card's surroundings lines for the resonance the player picked to work the cast in
 * (#3771, #5231).
 *
 * The server prices the card for her usual resonance, so its "Your Ember answers the place"
 * line belongs to that one. A cast is worked in one resonance, so picking another swaps that
 * line for the one the picked option carries (`place_match`, from the same server function the
 * cast's ledger reads), or drops it when the picked resonance gets none. Nothing else changes.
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
  const rest = lines.filter((line) => line.kind !== 'match');
  if (!picked.place_match) {
    return rest;
  }
  // The match line sits where the card put it: before any unmet-surroundings line.
  const firstNeeds = rest.findIndex((line) => line.kind === 'needs');
  const at = firstNeeds === -1 ? rest.length : firstNeeds;
  return [...rest.slice(0, at), picked.place_match, ...rest.slice(at)];
}
