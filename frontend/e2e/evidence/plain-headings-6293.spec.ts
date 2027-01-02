import { expect, test, type Page, type TestInfo } from '@playwright/test';

import {
  ENTRY_ID,
  GROWTH_ANSWERS,
  listOf,
  MINE,
  open,
  openSection,
  PERSONA_ID,
  SHEET,
  SHEET_ID,
} from '../support/sheetHarness';

/**
 * Review evidence for #6293, on the production bundle with prepared data: each page whose
 * headings changed. The family, realm and market pages have specs of their own.
 */

const HOUSE_ID = 7;
const MASK_ID = 10;

const FACES = {
  '/api/personas/': listOf([
    { id: PERSONA_ID, name: MINE.name, persona_type: 'primary' },
    { id: MASK_ID, name: 'The Grey Owl', persona_type: 'temporary', is_fake_name: true },
  ]),
  '/api/forms/details-box/kit/worn/': { persona_id: null, persona_name: '' },
};

async function expectHeadings(page: Page, info: TestInfo, picture: string, headings: string[]) {
  for (const heading of headings) {
    await expect(page.getByText(heading, { exact: true }).first()).toBeVisible();
  }
  await page.screenshot({
    path: info.outputPath(`${picture}.png`),
    fullPage: true,
    animations: 'disabled',
  });
}

test('the sheet', async ({ page }, info) => {
  await openSection(page, 'Sheet', {
    [`/api/character-sheets/${SHEET_ID}/`]: {
      ...SHEET,
      identity: { ...SHEET.identity, worship: { id: 1, name: 'The Shepherd' } },
      appearance: { ...SHEET.appearance, description: 'Tall, and slow to smile.' },
      story: { ...SHEET.story, background: 'Raised beside the salt pans.' },
      current_residence: { id: 3, name: 'Salt Row' },
    },
    '/api/species/my-languages/': [{ id: 1, name: 'Arvani', fluency: 3 }],
  });
  await expectHeadings(page, info, 'sheet', [
    'Physical description',
    'Background',
    'Worships',
    'Home',
    'Languages',
  ]);
});

test('the estate', async ({ page }, info) => {
  await openSection(page, 'Estate', {
    [`/api/character-sheets/${SHEET_ID}/`]: {
      ...SHEET,
      domains: [{ id: 1, name: 'Verane Salt Pans', organization: 'House du Verane', where: 'Arx' }],
    },
    [`/api/personas/${PERSONA_ID}/renown/`]: { owned_dwellings: [], tenanted_rooms: [] },
    '/api/estates/wills/': listOf([]),
    '/api/justice/my-case/': null,
  });
  await expectHeadings(page, info, 'estate', ['House holdings', 'Crimes']);
});

test('growth', async ({ page }, info) => {
  await openSection(page, 'Growth', GROWTH_ANSWERS);
  await expectHeadings(page, info, 'growth', ['Updates and history']);
});

test('the persona menu and its window', async ({ page }, info) => {
  await open(page, `/characters/${ENTRY_ID}`, {
    ...FACES,
    '/api/magic/thread-perks/held/': [
      {
        thread_id: 1,
        owned: [{ holding_id: 1, display_name: 'Salt in the voice', shown_persona_ids: [] }],
      },
    ],
  });
  await page.getByRole('banner').getByRole('button', { name: MINE.name }).click();
  await expectHeadings(page, info, 'persona-menu', ['Visible perks…']);
  await page.getByRole('menuitem', { name: 'Visible perks…' }).click();
  await expectHeadings(page, info, 'visible-perks', ['Visible perks', 'Salt in the voice']);
});

test('the guise window', async ({ page }, info) => {
  await open(page, `/characters/${ENTRY_ID}`, {
    ...FACES,
    '/api/roster/entries/mine/': [{ ...MINE, active_persona_id: MASK_ID }],
  });
  await page.getByRole('banner').getByRole('button', { name: 'The Grey Owl' }).click();
  await page.getByRole('menuitem', { name: 'Edit guise sheet…' }).click();
  await expectHeadings(page, info, 'guise-window', ['Appearance']);
});

test('the house page', async ({ page }, info) => {
  await open(page, `/orgs/${HOUSE_ID}`, {
    [`/api/societies/organizations/${HOUSE_ID}/`]: {
      id: HOUSE_ID,
      name: 'House du Verane',
      society_name: 'Peerage',
      org_type_name: 'Noble Family',
      ranks: [],
      house: {
        family_name: 'du Verane',
        family_id: 3,
        house_state: 'standing',
        demesne: 0,
        liege_name: 'The Crown',
        vassal_names: [],
        titles: [],
        domains: [],
        facets: [],
        features: [{ name: 'Black Ledger', slug: 'black-ledger', description: 'Its debts.' }],
        open_crises: [],
        stature: null,
        vacancies: [],
        observances: [
          { ic_month: 1, ic_day: 2, name: 'The Long Vigil', lore: '', when: 'Dreaming 2 (1/2)' },
        ],
      },
    },
    '/api/societies/standing-declarations/': listOf([]),
  });
  await expectHeadings(page, info, 'house', ['House features', 'Days of Remembrance']);
});

test('the house dossier', async ({ page }, info) => {
  await open(page, `/orgs/${HOUSE_ID}/dossier`, {
    [`/api/societies/organizations/${HOUSE_ID}/dossier/`]: {
      name: 'House du Verane',
      org_type_name: 'Noble Family',
      family_name: 'du Verane',
      band_name: '',
      headline: '',
      trend: 'steady',
      perceived_total: null,
      prestige_rank: null,
      realm_rank: null,
      realm_cohort_size: null,
      pacts: [{ kind: 'Alliance', counterpart: 'House Katta', since: null, commitments: [] }],
      betrothals: [],
      open_crises: [],
      recent_shifts: [
        {
          cause: 'A good harvest',
          delta_perceived: 40,
          subject: '',
          occurred_at: '2027-01-01T00:00:00Z',
        },
      ],
      consorts: [],
    },
  });
  await expectHeadings(page, info, 'dossier', ['Pacts and betrothals', 'Recent changes']);
});
