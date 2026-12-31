import { expect, test } from '@playwright/test';

import { makeItemInstance, makeOutfit } from '../../src/test/utils/itemFixtures';
import { listOf, open } from '../support/sheetHarness';

/**
 * Pictures for #6160: an outfit's acclaim in the wardrobe, and the question before an edit that
 * makes a new outfit. Made-up rows; what the real server
 * answers is shown in `test_an_outfit_gathers_acclaim_journeys.py`.
 */

const piece = (id: number, name: string) =>
  makeItemInstance({ id, display_name: name, display_description: '' });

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
  slots: [slot(11, 'Umbra Gown', 'torso'), slot(12, 'Jet Collar', 'neck')],
});
const PLAIN = makeOutfit({ id: 2, name: 'Riding Clothes' });

test('an outfit shows its acclaim, and asks before it becomes another outfit', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1200, height: 960 });
  await open(page, '/wardrobe', {
    '/api/items/inventory/': listOf(WORN.slots.map((each) => each.item_instance)),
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

  await expect(page.getByTestId('outfit-standing')).toHaveText(
    'Worn Showcased Acclaim 15 +2 to each accent'
  );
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
