import { expect, test, type Page } from '@playwright/test';

/**
 * Review evidence for #6002, against a live server, run by hand with
 * `just shot --db rt_6002 --spec e2e/evidence/atlas-city-map-live-6002.spec.ts`.
 *
 * Needs a staff account `atlas_admin` with a character, a made-up city whose "West Side" area
 * is WEST_ID, and a house (HOUSE_ID) that owns its "Old Town" ward. It adds rooms, so each run
 * wants a fresh city.
 */
const HOUSE = process.env.HOUSE_ID ?? '1';
const WEST = Number(process.env.WEST_ID ?? '1');

async function login(page: Page) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill('atlas_admin');
  await page.getByPlaceholder('Password').fill('TestPass123!');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15_000 });
}

async function openAtlas(page: Page, id: number) {
  const me = (await (await page.request.get('/api/user/')).json()) as { id: number };
  await page.evaluate(
    ([account, area]) =>
      localStorage.setItem(
        `world-builder-atlas:${account}:last-location`,
        JSON.stringify({ kind: 'area', id: area })
      ),
    [me.id, id]
  );
  await page.goto('/staff/world-builder');
  await expect(page.getByTestId('city-map')).toBeVisible();
}

test('staff build a city on one map', async ({ page }, info) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.setViewportSize({ width: 1500, height: 1050 });
  await login(page);
  await openAtlas(page, WEST);
  const shot = (name: string) =>
    page.screenshot({ path: info.outputPath(`${name}.png`), animations: 'disabled' });
  const room = (name: string) => page.getByRole('button', { name, exact: true }).first();
  await shot('1-a-neighborhood');

  // Across the border: from the next neighborhood's room into the open square.
  await page.getByRole('button', { name: 'Whole city' }).click();
  await shot('2-whole-city');
  await page.getByLabel('Go to').selectOption({ label: 'West Side (Old Town)' });

  await room('Tanner Street').click();
  await shot('3-picked-room');
  await page.getByTestId('add-north').click();
  await page.getByLabel('Name').fill('Bell Court');
  await shot('4-name-it');
  await page.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(room('Bell Court, not open to players')).toHaveAttribute('aria-pressed', 'true');

  // One street of the Mill row gets a room slipped in; the map makes space.
  await room('Rope Street').click();
  await page.getByTestId('insert-east').click();
  await page.getByLabel('Name').fill('Narrow Gate');
  await page.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(room('Narrow Gate')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('street-square').first()).toBeAttached();
  await shot('5-slipped-in');

  // A building, then its own map.
  await page.getByRole('button', { name: 'Add a building here' }).click();
  await page.getByLabel('Name').fill('Old Mill');
  await page.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(
    page.getByTestId('city-room-panel').getByText('Old Mill', { exact: true })
  ).toBeVisible();
  await shot('6-a-building');

  // Colors: by hand, then back.
  await page.getByLabel('Color of West Side').fill('#2f6f4f');
  await page.getByRole('button', { name: 'Use this color' }).click();
  await expect(page.getByRole('button', { name: 'Back to its own shade' })).toBeVisible();
  await page.goto(`/staff/almanach/houses/${HOUSE}`);
  await page.getByLabel('main color', { exact: true }).fill('#7a1f35');
  await page.getByLabel('second color', { exact: true }).fill('#c09020');
  await shot('7-house-colors');
  await page.getByRole('button', { name: 'Save', exact: true }).first().click();
  await page.waitForTimeout(800);
  await openAtlas(page, WEST);
  await page.getByRole('button', { name: 'Whole city' }).click();
  await shot('8-house-shades');
  await page.getByRole('button', { name: 'Upper level' }).click();
  await shot('9-upper-level');

  await page.setViewportSize({ width: 420, height: 900 });
  await openAtlas(page, WEST);
  await shot('10-narrow');
  expect(errors).toEqual([]);
});
