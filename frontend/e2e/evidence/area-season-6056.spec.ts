import { expect, test } from '@playwright/test';

import {
  makeWorldBuilderArea,
  makeWorldBuilderAreaManager,
} from '../../src/test/utils/worldBuilderFixtures';
import { mockRestRoutes } from '../support/gameHarness';

/** Pictures for #6056: an area's Season, in the Atlas's dialog and beside the area's text. */
for (const colorScheme of ['light', 'dark'] as const) {
  test(`an area held in spring, ${colorScheme}`, async ({ page }, info) => {
    let season = '';
    const sent: unknown[] = [];
    await page.emulateMedia({ colorScheme });
    await page.setViewportSize({ width: 1300, height: 900 });
    await mockRestRoutes(page, { staff: true });
    await page.route('**/api/world-builder/**', async (route) => {
      const path = new URL(route.request().url()).pathname;
      const area = makeWorldBuilderArea({
        name: 'Orchard Square',
        effective_climate: 'Cold coast (from North Region)',
        season,
      });
      const manager = makeWorldBuilderAreaManager({ area });
      manager.catalogs.climates = ['Cold coast'];
      manager.catalogs.seasons = ['Spring', 'Summer', 'Autumn', 'Winter'];
      if (path.endsWith('/manager/')) await route.fulfill({ json: manager });
      else if (path.endsWith('/grants/')) {
        await route.fulfill({ json: { is_staff: true, grants: [] } });
      } else if (/(unfiled-rooms|room-search)\/$/.test(path)) await route.fulfill({ json: [] });
      else if (path.endsWith('/areas/')) {
        await route.fulfill({ json: { count: 1, next: null, previous: null, results: [area] } });
      } else await route.fulfill({ status: 404, json: { detail: 'Not found.' } });
    });
    await page.route('**/api/actions/characters/*/dispatch/', async (route) => {
      sent.push(route.request().postDataJSON());
      season = 'Spring';
      await route.fulfill({ json: { success: true, message: 'Orchard Square updated.' } });
    });
    // The Atlas opens where account 1 last was: this area's own page.
    await page.addInitScript(() =>
      localStorage.setItem(
        'world-builder-atlas:1:last-location',
        JSON.stringify({ kind: 'areadoc', id: 1 })
      )
    );
    await page.goto('/staff/world-builder');
    const shot = (name: string) =>
      page.screenshot({
        path: info.outputPath(`${name}-${colorScheme}.png`),
        animations: 'disabled',
      });

    await page.getByTestId('edit-metadata-button').click();
    const dialog = page.getByRole('dialog');
    await dialog.getByText('Season', { exact: true }).locator('..').getByRole('combobox').click();
    await expect(page.getByRole('option')).toHaveCount(5);
    await shot('season-choices');
    await page.getByRole('option', { name: 'Spring' }).click();
    await shot('season-picked');
    await dialog.getByRole('button', { name: 'Save', exact: true }).click();
    await expect(page.getByTestId('area-marginalia')).toContainText('Spring');
    expect(JSON.stringify(sent)).toContain('"season":"Spring"');
    await shot('season-beside-the-area');
  });
}
