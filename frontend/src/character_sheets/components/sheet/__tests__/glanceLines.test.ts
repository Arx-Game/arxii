import { expect, it } from 'vitest';

import type { CharacterSheetPayload } from '@/character_sheets/api';

import { glanceLines } from '../glanceLines';

// Regression for #6081: fangs and claws read "Fin. Yes. Yes. Lizard."
it('names a trait that is only there or not there', () => {
  const trait = (name: string, value: string) => ({
    trait: name,
    value,
    pattern: '',
    colors: [],
    eye: false,
  });
  const sheet = {
    identity: { species: null, beginnings: [], family: null, age: null },
    appearance: {
      height_band: 'Tall',
      build: null,
      form_traits: [
        trait('Ears', 'Fin'),
        trait('Fangs', 'Yes'),
        trait('Claws', 'Yes'),
        trait('Horns', 'No'),
        trait('Tail', 'Lizard'),
      ],
    },
  } as unknown as CharacterSheetPayload;

  expect(glanceLines(sheet)).toEqual(['Tall. Fin. Fangs. Claws. Lizard.']);
});
