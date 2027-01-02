import { expect, test } from '@playwright/test';

import {
  makeWorldBuilderArea,
  makeWorldBuilderAreaManager,
} from '../../src/test/utils/worldBuilderFixtures';
import { mockRestRoutes } from '../support/gameHarness';

/** Pictures for #6267: an area's Time of day in the Atlas, and the Hall where it is always night. */
for (const colorScheme of ['light', 'dark'] as const) {
  test(`an area held at night, ${colorScheme}`, async ({ page }, info) => {
    let phase = '';
    const sent: unknown[] = [];
    await page.emulateMedia({ colorScheme });
    await page.setViewportSize({ width: 1300, height: 900 });
    await mockRestRoutes(page, { staff: true });
    await page.route('**/api/world-builder/**', async (route) => {
      const path = new URL(route.request().url()).pathname;
      const area = makeWorldBuilderArea({
        name: 'Old Gate',
        effective_climate: 'Cold coast (from North Region)',
        phase,
      });
      const manager = makeWorldBuilderAreaManager({ area });
      manager.catalogs.climates = ['Cold coast'];
      manager.catalogs.phases = ['Dawn', 'Day', 'Dusk', 'Night'];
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
      phase = 'Night';
      await route.fulfill({ json: { success: true, message: 'Old Gate updated.' } });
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
    await dialog
      .getByText('Time of day', { exact: true })
      .locator('..')
      .getByRole('combobox')
      .click();
    await expect(page.getByRole('option')).toHaveCount(5);
    await shot('time-of-day-choices');
    await page.getByRole('option', { name: 'Night' }).click();
    await shot('time-of-day-picked');
    await dialog.getByRole('button', { name: 'Save', exact: true }).click();
    await expect(page.getByTestId('area-marginalia')).toContainText('Night');
    expect(JSON.stringify(sent)).toContain('"phase":"Night"');
    await shot('time-of-day-beside-the-area');

    // In the Hall at noon, the plate says the time of day where the character stands.
    await page.route('**/api/clock/', (route) =>
      route.fulfill({
        json: {
          date_display: 'the 14th of the Month of Enduring, Year 1010',
          hour: 12,
          minute: 0,
          phase: 'day',
          season: 'summer',
          paused: false,
        },
      })
    );
    await page.route('**/api/weather/conditions/**', (route) =>
      route.fulfill({
        json: {
          ic_time: '1010-07-14T12:00:00Z',
          phase: 'night',
          season: 'summer',
          moon_phase: 'full',
          weather_type: 'Clear',
          emit_text: null,
        },
      })
    );
    await page.goto('/');
    await expect(page.getByText('Summer, Night')).toBeVisible();
    await page.getByText('Summer, Night').scrollIntoViewIfNeeded();
    await shot('hall-at-noon');
  });
}
