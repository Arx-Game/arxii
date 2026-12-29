import { expect, test } from '@playwright/test';

import { CRADLE, TAKEN_IN, mockCg, type Upbringing } from './fixtures/cgLineage';

/**
 * Regression for #6083: a commoner family is one click and a name, against made-up rows. The
 * optional parents stay folded until the player opens them.
 */
test('a commoner family is one click and a name', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockCg(page, {
    ...TAKEN_IN,
    parentage: 'known',
    parentage_note: '',
    allows_claim_family: false,
    allows_no_family: true,
    slots: [],
  } as unknown as Upbringing);
  await page.goto('/characters/create');

  await page.getByRole('radio', { name: 'A new commoner family' }).click();
  await page.getByLabel('Family name').fill('Loremipsum');
  await page.getByLabel('Family name').blur();
  await expect(page.getByText('Members carry the name Loremipsum')).toBeVisible();
  await expect(page.getByLabel('Line parent fate')).toBeHidden();
  await page.screenshot({ path: info.outputPath('01-name.png') });

  await page.getByText('Parents (optional)').click();
  await expect(page.getByLabel('Line parent fate')).toBeVisible();
  await page.screenshot({ path: info.outputPath('02-parents.png') });
});

test('no known parents: only the card for a surname', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockCg(page, CRADLE);
  await page.goto('/characters/create');
  await expect(page.getByText('Naming Ritual')).toBeVisible();
  await expect(page.getByText('Parents (optional)')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('03-no-family.png') });
});
