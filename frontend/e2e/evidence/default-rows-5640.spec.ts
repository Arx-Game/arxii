import { test, expect, type Page } from '@playwright/test';

/**
 * Review evidence for #5640, against a live server, run by
 * `just shot --spec e2e/evidence/default-rows-5640.spec.ts` on the `rt_5640` database.
 *
 * Needs a superuser named DEFAULT_ROWS_ADMIN with the password DEFAULT_ROWS_PASSWORD. The
 * presses make rows for good, so a second run needs a database nobody has pressed on.
 */

const ADMIN = process.env.DEFAULT_ROWS_ADMIN ?? 'rows_admin';
const PASSWORD = process.env.DEFAULT_ROWS_PASSWORD ?? 'TestPass123!';
const PAGE = '/admin/_default_rows/';

function group(page: Page, name: string) {
  return page.locator('.module').filter({ has: page.locator(`input[value="${name}"]`) });
}

test('the default rows page, one group and then every group', async ({ page }, info) => {
  test.setTimeout(240_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/admin/login/');
  // The admin signs in through the site's own login page.
  await page.getByPlaceholder('Username or Email').fill(ADMIN);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await expect(page.getByPlaceholder('Password')).toHaveCount(0);

  await page.goto(PAGE);
  await expect(page.locator('input[name=group]:checked')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('1-nothing-ticked.png') });

  const changes = group(page, 'Affinity numbers');
  await changes.locator('summary').click();
  await changes.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('2-old-and-new-values.png') });

  await page.locator('input[name=group][value="Weekly marks"]').check();
  await page.locator('.submit-row input[type=submit]').click();
  await expect(page.locator('.messagelist')).toContainText('Weekly marks 4');
  await expect(page.locator('input[name=group][value="Weekly marks"]')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('3-one-group-made.png') });

  // A group waiting on another cannot be ticked until that one is made, so press until done.
  for (let press = 0; press < 6; press += 1) {
    const boxes = page.locator('input[name=group]:not([disabled])');
    if ((await boxes.count()) === 0) break;
    for (const box of await boxes.all()) await box.check();
    await page.locator('.submit-row input[type=submit]').click();
    await expect(page.locator('.messagelist')).toBeVisible();
    await page.screenshot({ path: info.outputPath(`4-every-group-press-${press + 1}.png`) });
    if (await page.locator('#no-missing-default-rows').count()) break;
  }
  await page.goto(PAGE);
  await page.screenshot({ path: info.outputPath('5-afterwards.png') });
});
