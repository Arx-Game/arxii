import { expect, test } from '@playwright/test';

import { listOf, open } from '../support/sheetHarness';

/**
 * Pictures for #6158, part 1: picking which silk a gown is made from, and adorning
 * it with a ruby. Made-up rows; what the real server answers is shown in
 * `test_what_a_piece_is_made_of_journeys.py`.
 */

const QUALITY = {
  id: 1,
  name: 'Fine',
  color_hex: '#3b82f6',
  numeric_min: 0,
  numeric_max: 99,
  stat_multiplier: '1.00',
  sort_order: 1,
};

const item = (id: number, name: string, extra: object = {}) => ({
  id,
  game_object_id: 100 + id,
  template: {
    id,
    name,
    weight: '1.0',
    size: 1,
    value: 10,
    is_container: false,
    is_stackable: false,
    is_consumable: false,
    is_craftable: true,
    image_url: '',
  },
  quality_tier: QUALITY,
  suggested_value: 10,
  display_name: name,
  display_description: '',
  display_image_url: null,
  is_usable: false,
  contained_in: null,
  quantity: 1,
  charges: 0,
  is_open: false,
  access_policy: 'open',
  is_currency_instrument: false,
  can_steal: false,
  crafted_provenance: null,
  custom_name: '',
  custom_description: '',
  dedicated_to_name: null,
  designer_is_holder: false,
  crafter_name: null,
  designer_name: null,
  facet_workers: [],
  accents: [],
  silhouette: null,
  carries: [],
  can_adorn: false,
  gem_room: 0,
  ...extra,
});

const GOWN = item(1, 'Gown of Night', { gem_room: 1, crafted_provenance: 'Umbra Gown.' });
const RUBY = item(2, 'Ruby', { can_adorn: true });
const LACE = item(3, 'Lace', { can_adorn: true });
const SILK = item(4, 'Silk');

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 960 });
});

test('the crafter picks the silk', async ({ page }, testInfo) => {
  await open(page, '/wardrobe', {
    '/api/items/inventory/': listOf([]),
    '/api/items/equipped-items/': listOf([]),
    '/api/items/crafting/create/recipes/': [{ id: 5, name: 'Gown' }],
    '/api/items/crafting/create/quote/': {
      costs: {
        action_points: 1,
        action_points_have: 10,
        anima: 0,
        anima_have: 10,
        materials: [
          {
            requirement_id: 3,
            material_category_id: 1,
            item_template_id: null,
            name: 'Silks',
            quantity_required: 2,
            have: 5,
            is_optional: false,
            min_quality_name: '',
            choices: [
              { id: 11, name: 'Plain Silk', quantity: 2 },
              { id: 12, name: 'Umbra', quantity: 3 },
            ],
          },
        ],
      },
      affordable: true,
      max_quality_tier: QUALITY,
      minimum_quality_tier: null,
      failure_risk: [],
      station_status: null,
      check_name: 'Tailoring',
    },
  });
  const sent: unknown[] = [];
  await page.route(
    (url) => url.pathname === '/api/items/crafting/create/',
    (route) => {
      sent.push(route.request().postDataJSON());
      return route.fulfill({
        json: { created: true, item_instance_id: 9, quality_tier: 'Fine', consequence_label: null },
      });
    }
  );

  await page.getByRole('button', { name: 'Craft item' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('combobox').first().click();
  await page.getByRole('option', { name: 'Gown' }).click();

  // The plainest that is enough starts ticked, which is what the server would use.
  const plain = dialog.getByRole('checkbox', { name: 'Plain Silk' });
  const umbra = dialog.getByRole('checkbox', { name: 'Umbra' });
  await expect(plain).toBeChecked();
  await expect(umbra).not.toBeChecked();
  await umbra.check();
  await plain.uncheck();
  await umbra.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('pick-the-silk.png'), animations: 'disabled' });

  await dialog.getByRole('button', { name: 'Craft', exact: true }).click();
  await expect.poll(() => sent).toEqual([{ template: 5, materials: [12] }]);
});

test('the gown is adorned with a ruby or lace', async ({ page }, testInfo) => {
  await open(page, '/wardrobe', {
    '/api/items/inventory/': listOf([GOWN, RUBY, LACE, SILK]),
    '/api/items/equipped-items/': listOf([]),
    '/api/items/item-facets/': listOf([]),
    '/api/items/inventory/1/meaning/': { total: 0, lines: [], made_from_cap: 0 },
    '/api/items/inventory/1/keepsake/': {
      keepsake: null,
      counts_now: false,
      status: { used: 0, limit: 1, wait_days: 7 },
      subjects: {},
      trophy_of: [],
      carried_days: 0,
    },
  });
  const sent: unknown[] = [];
  await page.route(
    (url) => url.pathname === '/api/items/inventory/1/set-gem/',
    (route) => {
      sent.push(route.request().postDataJSON());
      return route.fulfill({ json: GOWN });
    }
  );

  await page.getByRole('tab', { name: 'Carried' }).click();
  await page.getByText('Gown of Night').last().click();
  const panel = page.getByRole('dialog');
  await expect(panel.getByText('Umbra Gown.')).toBeVisible();
  await panel.getByRole('button', { name: 'Add Adornment' }).click();

  const dialog = page.getByRole('dialog', { name: 'Select Gems/Adornments for Gown of Night' });
  await dialog.getByRole('checkbox', { name: 'Ruby' }).check();
  await expect(dialog.getByRole('checkbox', { name: 'Lace' })).toBeDisabled();
  await expect(dialog.getByRole('checkbox')).toHaveCount(2);
  await page.screenshot({ path: testInfo.outputPath('set-a-gem.png'), animations: 'disabled' });

  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(dialog).toHaveCount(0);
  expect(sent).toEqual([{ gem: 2 }]);
});
