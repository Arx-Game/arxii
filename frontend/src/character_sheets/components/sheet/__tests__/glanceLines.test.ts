import { expect, it } from 'vitest';

import { makeCharacterSheet } from '@/test/utils/characterSheetFixtures';

import { glanceLines } from '../glanceLines';

interface Looks {
  gender?: string;
  height?: string;
  build?: string;
  traits?: Record<string, string>;
}

function looksLine({ gender, height, build, traits = {} }: Looks): string | undefined {
  const sheet = makeCharacterSheet();
  sheet.identity.age = null;
  sheet.identity.gender = gender ? { id: 1, name: gender } : null;
  sheet.appearance.height_band = height ?? null;
  sheet.appearance.build = build ? { id: 1, name: build } : null;
  sheet.appearance.form_traits = Object.entries(traits).map(([trait, plain]) => ({
    trait,
    value: `${plain} (the player's own words)`,
    plain,
    pattern: '',
    colors: [],
    eye: false,
  }));
  return glanceLines(sheet)[0];
}

// Regression for #6286: a tester read "Very Tall. Lean. Platinum Blonde. Light Blue. Fair.
// Pointed." The combinations are ones on live sheets, and #6081's fangs and claws.
it.each<[Looks, string | undefined]>([
  [
    {
      gender: 'Female',
      height: 'Very Tall',
      build: 'Lean',
      traits: {
        'Hair Color': 'Platinum Blonde',
        'Eye Color': 'Light Blue',
        'Skin Tone': 'Fair',
        Ears: 'Pointed',
      },
    },
    'A very tall, lean woman with platinum blonde hair, light blue eyes, fair skin, and pointed ears.',
  ],
  [
    {
      gender: 'Non-Binary',
      height: 'Average',
      build: 'Lean',
      traits: {
        'Hair Color': 'Golden',
        'Hair Style': 'Swept Up',
        'Scale Color': 'Green',
        Fangs: 'Yes',
        Claws: 'No',
        Tail: 'Lizard',
        Horns: 'None',
        'Facial Markings': 'Under-eye Pattern',
      },
    },
    'A lean person of average height with swept-up golden hair, green scales, fangs, a lizard tail, and an under-eye pattern.',
  ],
  [
    {
      gender: 'Male',
      height: 'Average',
      build: 'Average',
      traits: {
        'Hair Color': 'Auburn, deep, with light blonde streaks',
        'Eye Color': 'Deep green (left), pale gray (right)',
        Wings: 'Feather (Black)',
      },
    },
    'A man of average height and build with deep auburn hair streaked with light blonde, one deep green eye and one pale gray eye, and black feather wings.',
  ],
  // The names the sample content gives these traits.
  [
    { traits: { 'Ear Type': 'Pointed', 'Tail Type': 'Long', 'Horn Type': 'Small Curved' } },
    'A person with pointed ears, a long tail, and small curved horns.',
  ],
  [{ height: 'Imposing' }, 'An imposing person.'],
  [{ gender: 'Female' }, undefined],
])('reads the looks as one sentence: %#', (looks, sentence) => {
  expect(looksLine(looks)).toBe(sentence);
});
