/**
 * The picture of an aura as the server sends it (#5642), and what the client reads off it. A
 * look aura sight read, the character sheet and the owner's own aura all carry the same shape.
 */

import type { components } from '@/generated/api';
import type { AuraColorInput } from '@/magic/auraSwirl';

export type AuraPicture = components['schemas']['AuraPicture'];
export type AuraColor = components['schemas']['AuraColor'];

/** The picture's colours for drawing: each one's share, and how strongly it glows. */
export function swirlColors(picture: AuraPicture): AuraColorInput[] {
  return picture.colors.map((color) => ({
    hex: color.color_hex,
    share: color.percent,
    glow: picture.strengths > 0 ? color.strength / picture.strengths : 0,
  }));
}

/** "Soulfray: Sundering 4/5.", or blank without Soulfray. */
export function soulfrayLine(picture: AuraPicture): string {
  if (picture.soulfray_stage === 0) return '';
  const place = `${picture.soulfray_stage}/${picture.soulfray_stages}`;
  return `Soulfray: ${picture.soulfray_name} ${place}.`;
}
