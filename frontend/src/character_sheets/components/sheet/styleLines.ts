/**
 * The two profile lines a fighting style shows (#4921): how it attacks and how it defends, in
 * the gear kinds' own labels.
 */

import type { CombatStyleOption } from '@/character_sheets/api';

/** What the two lines read. */
export type StyleProfileFields = Pick<
  CombatStyleOption,
  'weapon_kinds' | 'armor_kinds' | 'hit_stat_name' | 'armor_share_tenths' | 'defense_style_display'
>;

function lower(labels: { label: string }[]): string[] {
  return labels.map((kind) => kind.label.toLowerCase());
}

function capitalized(name: string): string {
  return name.charAt(0).toUpperCase() + name.slice(1);
}

/** "one-handed melee, thrown (hits with Agility)", or undefined with nothing to say. */
export function attacksLine(style: StyleProfileFields): string | undefined {
  const weapons = lower(style.weapon_kinds).join(', ');
  const hits = style.hit_stat_name ? `hits with ${capitalized(style.hit_stat_name)}` : '';
  if (weapons && hits) return `${weapons} (${hits})`;
  return weapons || hits || undefined;
}

/**
 * "evasion (light armor or robe, 30% effective)": the style's share scales what worn armor
 * adds to toughness and soak. With no armor kinds the line still says "armor", so the
 * percentage never reads as the defense style's own.
 */
export function defendsLine(style: StyleProfileFields): string {
  const effective = `${style.armor_share_tenths * 10}% effective`;
  const armor = lower(style.armor_kinds).join(' or ');
  const worn = armor ? `${armor}, ${effective}` : `armor ${effective}`;
  return `${style.defense_style_display.toLowerCase()} (${worn})`;
}
