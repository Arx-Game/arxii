import { expect, test } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { listOf, MINE, open } from '../support/sheetHarness';

/** Pictures for #6110, against made-up rows. Regression for #6110. */

test('01 a refused report gives its reason in red that can be read', async ({ page }, info) => {
  await page.emulateMedia({ colorScheme: 'dark' });
  await open(page, '/report-player');
  await page.route('**/api/player-submissions/player-reports/', (route) =>
    route.fulfill({
      status: 400,
      json: { reported_persona_name: ["No persona or character named 'Bea' found."] },
    })
  );
  await page.getByLabel('Reported character').fill('Bea');
  await page.getByLabel('What happened?').fill('Lorem ipsum.');
  await page.getByRole('button', { name: 'Submit Report' }).click();
  const reason = page.getByText("No persona or character named 'Bea' found.", { exact: true });
  await expect(reason).toHaveCSS('color', 'rgb(244, 113, 113)');
  await page.screenshot({ path: info.outputPath('01-refused-report.png') });
});

test('02 a sent letter says so and empties the form', async ({ page }, info) => {
  await open(page, '/profile/mail', {
    '/api/roster/tenures/': listOf([{ id: 5, display_name: 'Bea' }]),
    '/api/roster/tenures/mine/': [{ id: 6, display_name: MINE.name }],
    '/api/roster/mail/': listOf([]),
  });
  await expect(page.getByText('No mail yet.')).toBeVisible();
  await page.getByPlaceholder('Search character').fill('Be');
  await page.getByRole('button', { name: 'Bea' }).click();
  await page.getByRole('combobox').click();
  await page.getByRole('option', { name: MINE.name }).click();
  await page.getByPlaceholder('Subject').fill('Lorem');
  await page.getByPlaceholder(/^Message/).fill('Lorem ipsum.');
  await page.getByRole('button', { name: 'Send' }).click();
  await expect(page.getByText('Letter sent.')).toBeVisible();
  await expect(page.getByPlaceholder('Search character')).toHaveValue('');
  await page.screenshot({ path: info.outputPath('02-letter-sent.png') });
});

test('03 claiming a random scene target brings the total up to date', async ({ page }, info) => {
  const target = {
    id: 1,
    target_persona_name: 'Bea',
    slot_number: 1,
    claimed: false,
    claimed_at: null,
    first_time: true,
    rerolled: false,
  };
  await open(page, '/');
  let earned = 10;
  await page.route('**/api/progression/account/', (route) =>
    route.fulfill({
      json: {
        xp: { total_earned: earned, total_spent: 0, current_available: earned },
        kudos: { total_earned: 0, total_claimed: 0, current_available: 0 },
        xp_transactions: [],
        kudos_transactions: [],
        claim_categories: [],
      },
    })
  );
  await page.route('**/api/progression/random-scenes/**', (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: [target] });
    earned = 25;
    return route.fulfill({ json: { ...target, claimed: true } });
  });
  await page.goto('/xp-kudos');
  await page.getByRole('button', { name: 'Claim', exact: true }).click();
  await expect(page.getByText('25', { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: info.outputPath('03-claimed.png') });
});

test('04 the Codex button in the game opens the Codex', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockRestRoutes(page);
  await reachReadySession(page);
  await page.getByRole('button', { name: 'Codex', exact: true }).click();
  const link = page.getByRole('link', { name: 'Open the Codex' });
  await expect(link).toHaveAttribute('href', '/codex');
  await expect(link).toHaveAttribute('target', '_blank');
  await page.screenshot({ path: info.outputPath('04-codex.png') });
});
