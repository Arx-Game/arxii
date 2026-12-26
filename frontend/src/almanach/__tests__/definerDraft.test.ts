import { act, renderHook } from '@testing-library/react';
import { vi } from 'vitest';

import type { HouseTemplateOption } from '@/character-creation/api';
import { toClaimPayload, useDefinerDraft, type DefinerDraft } from '../definer/definerDraft';

const AXES = ['mercy', 'method', 'status', 'change', 'allegiance', 'power'];
/** A charter that asks question 1 and lets every principle run from -5 to 5. */
const template = {
  id: 3,
  charter_questions: [{ id: 1, name: 'Quiddity', sets_patron: false, options: [] }],
  ...Object.fromEntries(
    AXES.flatMap((axis) => [
      [`${axis}_min`, -5],
      [`${axis}_max`, 5],
    ])
  ),
} as unknown as HouseTemplateOption;

function baseDraft(): DefinerDraft {
  return {
    realm_id: 1,
    title_id: 12,
    template_id: 3,
    house_name: 'Candela',
    words: 'The Debt Is Kept',
    colors: 'oxblood and slate',
    sigil_description: 'A coiled serpent in gold.',
    backstory: 'The house as it has always been.',
    facet_picks: { 1: [5] },
    principles: { mercy: 1, method: -2, status: 0, change: 0, allegiance: 3, power: 0 },
    founder_relation: 'child',
    founder_is_heir: true,
    kin: [
      {
        key: 'k1',
        name: 'Estuosa',
        relation: 'head',
        gender_id: null,
        age: null,
        is_deceased: false,
        born_into_id: null,
        born_into_name: '',
        is_household: false,
      },
      {
        key: 'k2',
        name: 'Dario',
        relation: 'father',
        gender_id: 2,
        age: 44,
        is_deceased: false,
        born_into_id: 9,
        born_into_name: 'Solano',
        is_household: false,
      },
    ],
    lands: {
      12: {
        title_id: 12,
        land_name: '',
        description: 'Terraces above the bay.',
        hall_name: '',
        land_shape_names: ['Coast'],
      },
    },
    estate_name: 'Casa Candela',
    estate_description: 'A quiet townhouse above the harbor.',
    observances: [{ ic_month: 10, ic_day: 18, name: 'Founding Night', lore: 'The first fire.' }],
  };
}

test('toClaimPayload maps kin, lands, and the estate to the nested claim shape exactly', () => {
  const payload = toClaimPayload(baseDraft(), template);

  expect(payload).toEqual({
    title: 12,
    template: 3,
    house_name: 'Candela',
    backstory: 'The house as it has always been.',
    words: 'The Debt Is Kept',
    colors: 'oxblood and slate',
    sigil_description: 'A coiled serpent in gold.',
    facets: [{ definition: 1, options: [5] }],
    patron_being_id: null,
    mercy: 1,
    method: -2,
    status: 0,
    change: 0,
    allegiance: 3,
    power: 0,
    founder_relation: 'child',
    founder_is_heir: true,
    kin: [
      {
        name: 'Estuosa',
        relation: 'head',
        gender: null,
        age: null,
        is_deceased: false,
        born_into: null,
        basis: '',
        is_household: false,
      },
      {
        name: 'Dario',
        relation: 'father',
        gender: 2,
        age: 44,
        is_deceased: false,
        born_into: 9,
        basis: '',
        is_household: false,
      },
    ],
    lands: [
      {
        title: 12,
        land_name: '',
        description: 'Terraces above the bay.',
        hall_name: '',
        land_shapes: ['Coast'],
      },
    ],
    estate: { name: 'Casa Candela', description: 'A quiet townhouse above the harbor.' },
    observances: [{ ic_month: 10, ic_day: 18, name: 'Founding Night', lore: 'The first fire.' }],
  });
});

test('what was written for another seat’s charter is not filed (#5773)', () => {
  const strict = { ...template, allegiance_max: 1, power_min: 2 };
  const draft = { ...baseDraft(), facet_picks: { 1: [5], 8: [40] } };
  const payload = toClaimPayload(draft, strict);
  expect(payload.facets).toEqual([{ definition: 1, options: [5] }]);
  // The slider shows a principle inside the charter's range, and that is what goes up.
  expect(payload.allegiance).toBe(1);
  expect(payload.power).toBe(2);
});

test('useDefinerDraft starts empty and renders even when localStorage throws', () => {
  vi.spyOn(window.localStorage, 'getItem').mockImplementation(() => {
    throw new Error('storage blocked');
  });
  vi.spyOn(window.localStorage, 'setItem').mockImplementation(() => {
    throw new Error('storage blocked');
  });

  const { result } = renderHook(() => useDefinerDraft(42));
  expect(result.current.draft.house_name).toBe('');
  expect(result.current.draft.kin).toEqual([]);

  act(() => {
    result.current.set('house_name', 'Candela');
  });
  expect(result.current.draft.house_name).toBe('Candela');

  act(() => {
    result.current.addKin({
      name: 'Estuosa',
      relation: 'head',
      gender_id: null,
      age: null,
      is_deceased: false,
      born_into_id: null,
      born_into_name: '',
      is_household: false,
    });
  });
  expect(result.current.draft.kin).toHaveLength(1);

  vi.restoreAllMocks();
});

describe('a draft saved before the rename (#4982)', () => {
  it('is read back from the same storage key', () => {
    localStorage.clear();
    // The key and the JSON the pre-rename build wrote: the rename changed neither.
    localStorage.setItem('almanach-founder-41', JSON.stringify(baseDraft()));
    const { result } = renderHook(() => useDefinerDraft(41));
    expect(result.current.draft.house_name).toBe('Candela');
    expect(result.current.draft.founder_relation).toBe('child');
    expect(result.current.draft.kin.map((k) => k.name)).toEqual(baseDraft().kin.map((k) => k.name));
  });
});

describe('useDefinerDraft composes writes made in one handler', () => {
  it('keeps every field when set is called three times back to back', () => {
    localStorage.clear();
    const { result } = renderHook(() => useDefinerDraft(77));
    act(() => {
      result.current.set('title_id', 12);
      result.current.set('realm_id', 3);
      result.current.set('template_id', 950);
    });
    expect(result.current.draft.title_id).toBe(12);
    expect(result.current.draft.realm_id).toBe(3);
    expect(result.current.draft.template_id).toBe(950);
    const stored = JSON.parse(localStorage.getItem('almanach-founder-77') ?? '{}') as DefinerDraft;
    expect(stored.title_id).toBe(12);
    expect(stored.realm_id).toBe(3);
    expect(stored.template_id).toBe(950);
  });
});

test('a pick on the patron question goes up as the god it is, never among the options (#5110)', () => {
  const patronQuestion = {
    id: 2,
    name: 'Umbral Patron Deity',
    prompt: 'Whom does the house stand behind?',
    min_picks: 1,
    max_picks: 1,
    sets_patron: true,
    options: [],
  };
  const umbral = {
    ...template,
    charter_questions: [...template.charter_questions, patronQuestion],
  };
  const draft = { ...baseDraft(), facet_picks: { 1: [5], 2: [31] } };

  const payload = toClaimPayload(draft, umbral);

  expect(payload.facets).toEqual([{ definition: 1, options: [5] }]);
  expect(payload.patron_being_id).toBe(31);
  // the question left unanswered sends no god
  expect(
    toClaimPayload({ ...baseDraft(), facet_picks: { 1: [5] } }, umbral).patron_being_id
  ).toBeNull();
});
