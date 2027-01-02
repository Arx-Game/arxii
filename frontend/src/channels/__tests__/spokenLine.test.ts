import { describe, expect, it } from 'vitest';
import { afterSpeaker } from '../spokenLine';

describe('afterSpeaker', () => {
  it.each([
    ['hi', 'Ariel: hi'],
    [':waves.', 'Ariel waves.'],
    [": 's lantern is out.", "Ariel's lantern is out."],
    [':)', 'Ariel: :)'],
    [':P ok', 'Ariel: :P ok'],
    [":'(", "Ariel: :'("],
  ])('reads %s as %s', (body, line) => {
    expect(`Ariel${afterSpeaker(body)}`).toBe(line);
  });
});
