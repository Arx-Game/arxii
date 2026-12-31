import { expect, test } from '@playwright/test';

import { makeItemInstance, makeOutfit } from '../../src/test/utils/itemFixtures';
import { listOf, open } from '../support/sheetHarness';

/**
 * Pictures for #6160: the wardrobe's three tabs, what an outfit's card tells, and the question before an edit that
 * makes a new outfit. Made-up rows; what the real server
 * answers is shown in `test_an_outfit_gathers_acclaim_journeys.py`.
 */

const accent = (target: number, adjective: string, level: number, adverb: string) => ({
  target,
  name: adjective,
  adjective,
  level,
  adverb,
});

const piece = (id: number, name: string) =>
  makeItemInstance({
    id,
    display_name: name,
    display_description: '',
    accents: [
      accent(1, 'menacing', id, id === 11 ? 'slightly' : 'quite'),
      ...(id === 11 ? [accent(2, 'alluring', 1, 'slightly')] : []),
    ],
  });

const slot = (id: number, name: string, region: 'torso' | 'neck') => ({
  id,
  outfit: 1,
  item_instance: piece(id, name),
  body_region: region,
  equipment_layer: 'base' as const,
});

const WORN = makeOutfit({
  id: 1,
  name: 'Funeral Best',
  acclaim: 15,
  accent_bonus: 2,
  is_worn: true,
  is_showcased: true,
  // Shown with a third piece that is gone since, so neither of these two can go.
  shown_pieces: [11, 12],
  shown_count: 3,
  last_showcased: 'Ending 12 (12/12/1000)',
  symbols: ['Raven', 'Rose'],
  threads: [{ id: 3, name: "Night's Wing", level: 12 }],
  slots: [slot(11, 'Umbra Gown', 'torso'), slot(12, 'Jet Collar', 'neck')],
});
const PLAIN = makeOutfit({ id: 2, name: 'Riding Clothes' });

test('an outfit shows its acclaim, and asks before it becomes another outfit', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1200, height: 960 });
  await open(page, '/wardrobe', {
    '/api/items/inventory/': listOf([
      ...WORN.slots.map((each) => each.item_instance),
      makeItemInstance({ id: 13, display_name: 'Riding Boots', display_description: '' }),
      makeItemInstance({ id: 14, display_name: 'Coin Pouch', display_description: '' }),
    ]),
    '/api/items/equipped-items/': listOf(
      WORN.slots.map(({ id, item_instance, body_region, equipment_layer }) => ({
        id,
        character: 20,
        item_instance: item_instance.id,
        body_region,
        equipment_layer,
      }))
    ),
    '/api/items/outfits/': listOf([WORN, PLAIN]),
  });
  const removed: string[] = [];
  await page.route('**/api/items/outfit-slots/*/', (route) => {
    removed.push(route.request().method());
    return route.fulfill({ status: 204 });
  });

  // Each item is on one tab only.
  await expect(page.getByText('Umbra Gown')).toBeVisible();
  await expect(page.getByText('Riding Boots')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('worn.png'), animations: 'disabled' });
  await page.getByRole('tab', { name: 'Carried' }).click();
  await expect(page.getByText('Riding Boots')).toBeVisible();
  await expect(page.getByText('Umbra Gown')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('carried.png'), animations: 'disabled' });

  await page.getByRole('tab', { name: 'Outfits' }).click();
  await expect(page.getByTestId('outfit-standing')).toHaveText(
    'Worn Showcased Acclaim 15 +2 to each accent Last showcased Ending 12 (12/12/1000)'
  );
  await expect(page.getByText('quite menacing')).toBeVisible();
  await expect(page.getByText('slightly menacing')).toHaveCount(0);
  await expect(page.getByText("Night's Wing 12")).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('acclaim.png'), animations: 'disabled' });

  await page.getByRole('button', { name: 'More options' }).last().click();
  await expect(page.getByRole('menuitem', { name: 'Showcase', exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('menu.png'), animations: 'disabled' });
  await page.keyboard.press('Escape');

  await page.getByRole('button', { name: 'Edit', exact: true }).first().click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('button', { name: 'Remove Umbra Gown' }).click();
  const question = dialog.getByRole('alert');
  await expect(question).toContainText(
    'This changes more than half of Funeral Best, so it will be saved as a new outfit.'
  );
  expect(removed).toEqual([]);
  await question.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('new-outfit.png'), animations: 'disabled' });

  await question.getByRole('button', { name: 'Save as new outfit' }).click();
  await expect.poll(() => removed).toEqual(['DELETE']);
  await expect(question).toHaveCount(0);
});
