import { expect, test } from '@playwright/test';

import { AREA, CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';

/**
 * Pictures for #6210: each origin names the species it allows, and the Species filter
 * leaves the origins that allow the one picked. Each beginning names its own. The production build with made-up answers.
 */

const HUMAN = { name: 'Human', beginnings: ['Alpha'] };
const KHATI = { name: 'Khati', beginnings: ['Alpha', 'Beta'] };
const AREAS = [
  { ...AREA, id: 1, name: 'First', species: [HUMAN, KHATI] },
  { ...AREA, id: 2, name: 'Second', species: [HUMAN] },
  { ...AREA, id: 3, name: 'Third', species: [] },
];

test('the origins name their species and filter by one', async ({ page }, testInfo) => {
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  draft.current_stage = 1;
  draft.selected_area = null;
  await page.route('**/api/character-creation/starting-areas/', (route) =>
    route.fulfill({ json: AREAS })
  );
  const writes: string[] = [];
  page.on('request', (request) => {
    if (request.method() !== 'GET') writes.push(request.url());
  });
  await page.goto('/characters/create');

  const names = page.getByRole('list', { name: 'Starting realms' }).locator('.entry-name');
  await expect(names).toHaveText(['First', 'Second', 'Third']);
  await expect(page.locator('.entry-profile')).toHaveText(['SpeciesHuman, Khati', 'SpeciesHuman']);
  await page.screenshot({ path: testInfo.outputPath('origins.png') });

  const filter = page.getByLabel('Species', { exact: true });
  await filter.selectOption('Khati');
  await expect(names).toHaveText(['First']);
  await expect(page.locator('.entry-profile')).toHaveText(['BeginningsAlpha, Beta']);
  // A list of one arrives open (#5204).
  await expect(page.locator('details.entry')).toHaveAttribute('open', '');
  await page.screenshot({ path: testInfo.outputPath('filtered.png') });
  await filter.selectOption('');
  await expect(names).toHaveCount(3);
  expect(writes).toEqual([]);
});

test('the chosen origin stays listed under any filter', async ({ page }) => {
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  draft.current_stage = 1;
  draft.selected_area = AREAS[1];
  await page.route('**/api/character-creation/starting-areas/', (route) =>
    route.fulfill({ json: AREAS })
  );
  await page.goto('/characters/create');
  await page.getByLabel('Species', { exact: true }).selectOption('Khati');
  const names = page.getByRole('list', { name: 'Starting realms' }).locator('.entry-name');
  await expect(names).toHaveText(['First', 'Second']);
});

test('each beginning names its species, a subspecies by its parent', async ({ page }, testInfo) => {
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  const base = draft.selected_beginnings as Record<string, unknown>;
  draft.current_stage = 2;
  draft.selected_beginnings = null;
  const species = [
    { id: 1, name: 'Human', parent: null, parent_name: null },
    { id: 2, name: 'Cani', parent: 9, parent_name: 'Khati' },
    { id: 3, name: 'Feli', parent: 9, parent_name: 'Khati' },
  ].map((row) => ({ ...row, description: '', stat_bonuses: {}, codex_entry_id: null }));
  await page.route('**/api/character-creation/species/?*', (route) =>
    route.fulfill({ json: species })
  );
  await page.route('**/api/character-creation/starting-areas/', (route) =>
    route.fulfill({ json: AREAS })
  );
  // Moving between steps saves the step on the draft, which the fixture does not keep.
  await page.route(`**/api/character-creation/drafts/${DRAFT_ID}/`, (route) => {
    if (route.request().method() === 'PATCH')
      Object.assign(draft, route.request().postDataJSON() as Record<string, unknown>);
    return route.fulfill({ json: draft });
  });
  await page.route('**/api/character-creation/beginnings/?*', (route) =>
    route.fulfill({
      json: [
        { ...base, id: 901, name: 'First', allowed_species_ids: [1, 2, 3] },
        { ...base, id: 902, name: 'Second', allowed_species_ids: [3] },
        { ...base, id: 903, name: 'Third', allowed_species_ids: [] },
      ],
    })
  );
  await page.goto('/characters/create');
  const list = page.getByRole('list', { name: 'Beginnings' });
  await expect(list.locator('.entry-profile')).toHaveText(['SpeciesHuman, Khati', 'SpeciesKhati']);
  await page.screenshot({ path: testInfo.outputPath('beginnings.png') });

  // The pick made on Origin is still there on Heritage, where it can be cleared.
  await page.getByRole('button', { name: 'Back: Origin' }).click();
  await page.getByLabel('Species', { exact: true }).selectOption('Khati');
  await page.getByRole('button', { name: 'Next: Heritage' }).click();
  await expect(list.locator('.entry-name')).toHaveText(['First', 'Second']);
  await expect(page.getByLabel('Species', { exact: true })).toHaveValue('Khati');
  await page.screenshot({ path: testInfo.outputPath('beginnings-filtered.png') });
  await page.getByLabel('Species', { exact: true }).selectOption('');
  await expect(list.locator('.entry-name')).toHaveCount(3);
});
