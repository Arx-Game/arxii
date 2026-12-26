import { readFileSync } from 'node:fs';

import { test, expect, type Page, type TestInfo } from '@playwright/test';

/**
 * Pictures of what #5746 changed in creation, against a live server (no mocked /api/**), run by
 * `just shot --spec e2e/evidence/new-player-road-5746.spec.ts` on an `rt_` database, never by CI.
 *
 * Needs two seeds from `integration_tests.live_seeds`, written as one JSON object to the file
 * named by ROAD_5746_SEED: `review` from `seed_review_whole_character_spec` for
 * e2e_test_account, and `strength` from `seed_strength_spec` for e2e_strength_account, whose
 * staff account reviews the application.
 *
 * What is expected comes from the issue: staff read the tradition, gift and stats before they
 * decide; the player reads what staff asked for; a side with no resonance picked says so and
 * keeps the player on the stage.
 */

const seed: {
  review: { first_name: string };
  strength: { staff_username: string; staff_password: string };
} = JSON.parse(readFileSync(process.env.ROAD_5746_SEED ?? '/tmp/road-5746-seed.json', 'utf8'));

const REQUEST = '[PLACEHOLDER] change the eye color';

async function shot(page: Page, info: TestInfo, name: string): Promise<void> {
  await page.screenshot({ path: info.outputPath(name), fullPage: true });
}

async function signIn(page: Page, account: string, password: string): Promise<void> {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(account);
  await page.getByPlaceholder('Password').fill(password);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

test('staff read the whole character, and the player reads what they asked for', async ({
  page,
  browser,
}, info) => {
  test.setTimeout(120_000);
  await signIn(page, 'e2e_test_account', 'TestPass123!');
  await page.goto('/characters/create');
  await page.getByRole('button', { name: 'Submit for Review' }).click({ timeout: 20000 });
  const sent = page.waitForResponse((r) => r.url().endsWith('/submit/'));
  await page.getByRole('dialog').getByRole('button', { name: 'Submit Anyway' }).click();
  expect((await sent).status()).toBe(201);

  const staff = await browser.newPage({ viewport: { width: 1200, height: 900 } });
  await signIn(staff, seed.strength.staff_username, seed.strength.staff_password);
  await staff.goto('/staff/applications');
  await staff
    .getByRole('link', { name: new RegExp(`^${seed.review.first_name}`) })
    .first()
    .click();
  await staff.getByRole('button', { name: 'Claim for Review' }).click();
  await expect(staff.getByRole('button', { name: 'Approve', exact: true })).toBeVisible();
  await expect(staff.getByText('Review Gift').first()).toBeVisible();
  await expect(staff.getByText(/Strength \d/).first()).toBeVisible();
  await shot(staff, info, '01-staff-review.png');
  await staff.getByPlaceholder('Add a comment with your action...').fill(REQUEST);
  const returned = staff.waitForResponse((r) => r.url().includes('/request-revisions/'));
  await staff.getByRole('button', { name: 'Request Revisions' }).click();
  expect((await returned).ok()).toBe(true);
  await staff.close();

  await page.reload();
  const words = page.getByText(REQUEST).first();
  await expect(words).toBeVisible({ timeout: 20000 });
  await words.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('02-player-reads-the-comment.png') });
});

test('a side with no resonance picked says so and holds the player', async ({ page }, info) => {
  await signIn(page, 'e2e_strength_account', 'TestPass123!');
  await page.goto('/characters/create');
  const step = page.locator('.strength-step');
  await expect(step).toBeVisible({ timeout: 20000 });
  await step.getByRole('button', { name: 'Fera' }).first().click();
  await step.getByRole('button', { name: 'Helping them', exact: true }).click();
  const line = step.getByText('Pick a resonance for helping them.', { exact: true });
  await expect(line).toBeVisible();
  const stage = page.url();
  await page
    .getByRole('link', { name: /Appearance/ })
    .first()
    .click();
  await expect(line).toBeFocused();
  expect(page.url()).toBe(stage);
  await step.screenshot({ path: info.outputPath('03-side-still-unpicked.png') });
});
