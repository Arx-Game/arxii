import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect, type Page, type Route } from '@playwright/test';
import { CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';

/**
 * Review evidence for #5315, on the production bundle with every `/api/**` call answered
 * by fixtures shaped like the serializers.
 *
 * The draft API now says which height bands the draft may pick (`height_bands`): the
 * selectable ones, plus one more band for each point of a held card's taller height band
 * bonus. The Appearance stage lists exactly those for a player. Without the card the list
 * is Average and Tall; with Giant's Blood ("+1 height band") it is Average, Tall and
 * Towering, and Towering can be the band the draft holds.
 */
const here = path.dirname(fileURLToPath(import.meta.url));
const shot = (name: string) =>
  path.join(here, '..', '..', 'test-results', 'cg-height-bands-5315', name);

const band = (id: number, name: string, min: number, max: number, selectable: boolean) => ({
  id,
  name: name.toLowerCase(),
  display_name: name,
  min_inches: min,
  max_inches: max,
  is_cg_selectable: selectable,
  cg_hint: selectable ? '' : 'Opened by Giant’s Blood.',
});
const AVERAGE = band(1, 'Average', 60, 71, true);
const TALL = band(2, 'Tall', 72, 77, true);
const TOWERING = band(3, 'Towering', 78, 84, false);

async function openAppearance(page: Page, withCard: boolean): Promise<void> {
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  Object.assign(draft, {
    current_stage: 8,
    draft_data: { first_name: 'Maren' },
    height_bands: withCard ? [AVERAGE, TALL, TOWERING] : [AVERAGE, TALL],
    height_band: withCard ? TOWERING : null,
    height_inches: withCard ? 80 : null,
    striking_features: [],
    striking_qualities: [],
    ic_month_names: Array.from({ length: 12 }, (_, i) => `Month ${i + 1}`),
  });
  await page.route('**/api/**', async (route: Route) => {
    const p = new URL(route.request().url()).pathname;
    if (p === '/api/forms/height-bands/') {
      // The plain list a player is served; the stage must not read it for a player.
      await route.fulfill({ json: [AVERAGE, TALL] });
    } else if (
      p === `/api/character-creation/drafts/${DRAFT_ID}/` &&
      route.request().method() === 'GET'
    ) {
      await route.fulfill({ json: draft });
    } else {
      await route.fallback();
    }
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/characters/create');
  await expect(page.locator('select#height-band')).toBeVisible();
}

/** The height row, its select drawn open as a list (for the picture only: a closed
 *  dropdown hides its options). */
async function heightRow(page: Page) {
  await page
    .locator('select#height-band')
    .evaluate((el) => ((el as HTMLSelectElement).size = el.querySelectorAll('option').length));
  return page.locator('.field-row', { has: page.locator('select#height-band') });
}

const optionNames = (page: Page) =>
  page.locator('select#height-band option:not([disabled])').allTextContents();

test('without the card the bands are Average and Tall', async ({ page }) => {
  await openAppearance(page, false);
  expect(await optionNames(page)).toEqual(['Average', 'Tall']);
  await (await heightRow(page)).screenshot({ path: shot('without-card.png') });
});

test('Giant’s Blood opens Towering, and the draft can hold it', async ({ page }) => {
  await openAppearance(page, true);
  expect(await optionNames(page)).toEqual(['Average', 'Tall', 'Towering']);
  await expect(page.locator('select#height-band')).toHaveValue(String(TOWERING.id));
  await expect(page.getByText('Opened by Giant’s Blood.').first()).toBeVisible();
  await (await heightRow(page)).screenshot({ path: shot('with-card.png') });
  await page.screenshot({ path: shot('with-card-page.png'), fullPage: false });
});
