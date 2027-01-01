import { expect, test } from '@playwright/test';

import { AREA, CRADLE, mockCg } from './fixtures/cgLineage';

/**
 * Pictures for #6210: each origin names the species it allows, and the Species filter
 * leaves the origins that allow the one picked. The production build with made-up answers.
 */

const AREAS = [
  { ...AREA, id: 1, name: 'First', species: ['Human', 'Khati'] },
  { ...AREA, id: 2, name: 'Second', species: ['Human'] },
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
