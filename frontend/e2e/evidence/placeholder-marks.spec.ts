import { test, expect, type Page } from '@playwright/test';

/**
 * Pictures of staff marking unwritten rows as PLACEHOLDER, against a live server
 * (`e2e.backend.config.ts`), so it is listed in `manual-specs.txt`.
 *
 * Needs a superuser named MARKS_ADMIN with the password MARKS_PASSWORD, linked to a
 * contributor, and a database with unwritten gifts (more than 100 shows the cut-off list).
 * It takes every mark off again at the end.
 */

const ADMIN = process.env.MARKS_ADMIN ?? 'marks_admin';
const PASSWORD = process.env.MARKS_PASSWORD ?? 'TestPass123!';
const QUEUE = '/admin/_authoring/?model=magic.Gift';

async function pressWholeTable(page: Page, button: string) {
  await page.goto(QUEUE);
  await page.getByLabel('Every row of magic.Gift').check();
  await page.getByRole('button', { name: button }).click();
  await expect(page.locator('#mark-count')).toContainText('Nothing has been written yet.');
}

test('staff mark every unwritten gift and take the marks off again', async ({ page }, info) => {
  test.setTimeout(60_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/admin/login/');
  // The admin signs in through the site's own login page.
  await page.getByPlaceholder('Username or Email').fill(ADMIN);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await expect(page.getByPlaceholder('Password')).toHaveCount(0);

  await page.goto(QUEUE);
  const bar = page.locator('.queue-marks-bar');
  await bar.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('1-the-queue-with-its-boxes.png') });

  await pressWholeTable(page, 'Mark as PLACEHOLDER');
  await page.screenshot({ path: info.outputPath('2-what-the-press-would-do.png') });

  await page.getByRole('button', { name: /^Change \d+ names?$/ }).click();
  await expect(page.locator('.messagelist')).toContainText('Marked');
  await expect(page.locator('#panel-authoring-queue tbody tr').first()).toContainText(
    'PLACEHOLDER'
  );
  await page.locator('.queue-marks-bar').scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('3-the-queue-afterwards.png') });

  await pressWholeTable(page, 'Take the mark off');
  await page.getByRole('button', { name: /^Change \d+ names?$/ }).click();
  await expect(page.locator('.messagelist')).toContainText('Took the mark off');
  await page.goto('/admin/arxii/gift/?q=PLACEHOLDER');
  await page.screenshot({ path: info.outputPath('4-no-mark-is-left.png') });
});
