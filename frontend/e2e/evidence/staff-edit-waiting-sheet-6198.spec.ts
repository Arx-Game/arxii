import { expect, test } from '@playwright/test';

import type { CharacterSheetStaffEdit } from '../../src/character_sheets/api';
import type { WaitingSheetPayload } from '../../src/character-creation/types';
import { makeCharacterSheet } from '../../src/test/utils/characterSheetFixtures';
import { mockRestRoutes } from '../support/gameHarness';

/**
 * #6198: staff reviewing a character's application turn on the sheet's Edit switch on its
 * waiting sheet and change the concept where it stands; the save goes to the draft. Fields
 * a draft does not hold have no edit door, and the row editors, which write to a character,
 * stay off. The API is answered by fixtures.
 */

const STORED: CharacterSheetStaffEdit = {
  rows: {
    stats: {},
    skills: {},
    specializations: {},
    distinctions: [],
    form: {},
    markings: [],
    beginnings: null,
    path: null,
    class_level: null,
    public_being: null,
    secret_being: null,
    has_vitals: false,
    has_gift: false,
    has_aura: false,
    kin_node: null,
    residences: [],
    properties: [],
    reputations: [],
    personas: [],
    titles: [],
    noble_titles: [],
    ties: [],
    covenant_roles: [],
    mentor_bonds: [],
  },
  prose: {
    description: 'Tall, with ink on her fingers.',
    background: 'Raised at the quay.',
    concept: 'A soldier with a drillmaster for a father',
    real_concept: '',
    quote: 'I keep my own counsel.',
    obituary: '',
    glimpse: '',
  },
  name: 'Wren',
  ic_birth_year: null,
  true_height_inches: 70,
  weight_pounds: null,
  vocation: '',
  social_rank: 0,
  build: 1,
  gender: 1,
  pronouns: null,
  species: null,
  heritage: null,
  origin_realm: null,
  family: null,
  tarot_card: null,
  tarot_reversed: false,
};

function waitingSheet(concept: string): WaitingSheetPayload {
  const blank = makeCharacterSheet();
  const sheet = makeCharacterSheet({
    identity: {
      ...blank.identity,
      name: 'Wren',
      fullname: 'Wren Marrow',
      concept,
      quote: 'I keep my own counsel.',
      gender: { id: 1, name: 'Female' },
      species: { id: 2, name: 'Human' },
    },
    appearance: {
      ...blank.appearance,
      height_inches: 70,
      height_band: 'Tall',
      build: { id: 1, name: 'Lean' },
      description: 'Tall, with ink on her fingers.',
    },
  });
  return {
    ...sheet,
    id: null,
    staff_edit: { ...STORED, prose: { ...STORED.prose, concept } },
    awaiting: { status: 'in_review', status_label: 'In Review' },
    purse: { balance: 0 },
    carried: [],
    xp_ledger: { earned: 0, spent: 0, locked: 0 },
    languages: [],
    secrets: [],
  };
}

const BEFORE = 'A soldier with a drillmaster for a father';
const AFTER = 'A lamplighter who reads the dark';

test('staff change the concept on a waiting sheet, and the draft takes it', async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockRestRoutes(page, { staff: true });
  let concept = BEFORE;
  const saved: unknown[] = [];
  await page.route('**/api/character-creation/drafts/12/sheet/', (route) =>
    route.fulfill({ json: waitingSheet(concept) })
  );
  await page.route('**/api/character-creation/drafts/12/staff-edit/', async (route) => {
    const body = route.request().postDataJSON() as { concept?: string };
    saved.push(body);
    concept = body.concept ?? concept;
    await route.fulfill({ json: waitingSheet(concept) });
  });

  await page.goto('/characters/create/sheet?draft=12');
  await expect(page.getByText('Awaiting approval')).toBeVisible();
  await expect(page.getByText(BEFORE)).toBeVisible();

  await page.getByRole('switch', { name: 'Edit' }).click();
  // The draft's fields have an edit door; one a draft does not hold reads as it is.
  await expect(page.getByRole('button', { name: 'Edit Height (inches)' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Edit Vocation' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Edit Kind' })).toHaveCount(0);
  await expect(page.getByTestId('staff-rows-band')).toHaveCount(0);
  await expect(page.getByText('Staff edit: rows')).toHaveCount(0);
  await page.screenshot({ animations: 'disabled', path: info.outputPath('edit-on.png') });

  await page.getByRole('button', { name: 'Edit Concept' }).click();
  await page.getByRole('textbox', { name: 'Concept' }).fill(AFTER);
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByText(AFTER)).toBeVisible();
  expect(saved).toEqual([{ concept: AFTER }]);
  await page.screenshot({ animations: 'disabled', path: info.outputPath('concept-saved.png') });
});
