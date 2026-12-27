import { test, expect } from '@playwright/test';

/**
 * Review evidence for #5866, against a live server, run by
 * `just shot --spec e2e/evidence/grid-paste-5866.spec.ts` on the `rt_5866` database.
 *
 * Needs a superuser named GRID_ADMIN with the password GRID_PASSWORD. Every name in the
 * table is made up. Each run pastes a city of its own, so it can run twice.
 */

const ADMIN = process.env.GRID_ADMIN ?? 'grid_admin';
const PASSWORD = process.env.GRID_PASSWORD ?? 'TestPass123!';
const CITY = `harbor-${Date.now()}`;
const TABLE = [
  `area | ${CITY} | Harbor City | Barony`,
  `area | ${CITY}-1 | Old Town | Ward | ${CITY} | 0 | 0`,
  `room | ${CITY}-1/lane | Lantern Lane | 0 | 0 | 0 | | yes | [PLACEHOLDER] A lane.`,
  `room | ${CITY}-1/yard | Cooper Yard | 0 | 1 | 0 | | yes | [PLACEHOLDER] A yard.`,
  `exit | ${CITY}-1/lane | north | ${CITY}-1/yard`,
].join('\n');

test('a grid is checked, refused for one bad row, then made', async ({ page }, info) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.goto('/admin/login/');
  // The admin signs in through the site's own login page.
  await page.getByPlaceholder('Username or Email').fill(ADMIN);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await expect(page.getByPlaceholder('Password')).toHaveCount(0);

  await page.goto('/admin/_import/');
  await page.getByRole('link', { name: 'Grid', exact: true }).click();
  await page.locator('#id_text').fill(`${TABLE}\nexit | ${CITY}-1/lane | up | ${CITY}-1/attic`);
  await page.locator('input[value=check]').click();
  await expect(page.getByText('unknown room')).toBeVisible();
  await expect(page.locator('input[value=create]')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('1-one-bad-row.png'), fullPage: true });

  await page.locator('#id_text').fill(TABLE);
  await page.getByLabel('Open the new rooms to players now').check();
  await page.locator('input[value=check]').click();
  await expect(page.getByText('5 to create')).toBeVisible();
  await expect(page.getByLabel('Open the new rooms to players now')).toBeChecked();
  await page.screenshot({ path: info.outputPath('2-ready-to-create.png'), fullPage: true });

  await page.locator('input[value=create]').click();
  await expect(page.locator('.messagelist')).toContainText(
    'Created 2 area(s), 2 room(s) as open to players, and 1 pair(s) of exits.'
  );
  await page.screenshot({ path: info.outputPath('3-created.png') });
});
