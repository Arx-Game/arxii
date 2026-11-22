import { describe, expect, it } from 'vitest';
import { surroundingsForPick } from './surroundingsForPick';
import type { CastResonanceOption } from './types';
import type { SurroundingsLine } from '@/scenes/actionTypes';

const line = (kind: string, text: string, amount = 0): SurroundingsLine => ({
  kind,
  text,
  amount,
  anima: 0,
  detail: '',
});

const EMBER_LINE = line('match', 'Your Ember answers the place', 2);
const NEEDS = line('needs', 'Wet air: very heavy penalty here', -5);

const option = (
  id: number,
  name: string,
  is_default: boolean,
  place_match: SurroundingsLine | null
): CastResonanceOption => ({
  resonance_id: id,
  name,
  color_hex: '#888888',
  is_default,
  kindled_strength: null,
  reasons: [],
  stronger: false,
  adds_corruption: false,
  place_match,
});

describe('surroundingsForPick', () => {
  const options = [
    option(3, 'Ember', true, EMBER_LINE),
    option(9, 'Prayer', false, null),
    option(11, 'Gale', false, line('match', 'Your Gale answers the place', 1)),
  ];
  const card = [line('power', 'Around you', 3), EMBER_LINE, NEEDS];

  it('leaves the card alone for her usual resonance or no pick', () => {
    expect(surroundingsForPick(card, options, null)).toBe(card);
    expect(surroundingsForPick(card, options, 3)).toBe(card);
  });

  it('drops the usual resonance line when the pick gets none here', () => {
    expect(surroundingsForPick(card, options, 9)).toEqual([card[0], NEEDS]);
  });

  it("puts the picked resonance's line where the card had the match line", () => {
    const gale = options[2].place_match as SurroundingsLine;
    expect(surroundingsForPick(card, options, 11)).toEqual([card[0], gale, NEEDS]);
  });
});
