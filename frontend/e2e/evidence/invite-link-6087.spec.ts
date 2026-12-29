import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * #6087: staff make an invite link with no email address, and the sign-up page it opens
 * offers no other site's sign-up while registration is closed. The API is answered by fixtures;
 * `invite-link-live-6087.spec.ts` is the run against a real server.
 */
const TOKEN = 'one-time-token';
const invite = (id: number, more: object) => ({
  id,
  email: '',
  token: TOKEN,
  status: 'pending',
  note: '',
  created_at: '2026-01-01T00:00:00Z',
  expires_at: '2026-01-31T00:00:00Z',
  redeemed_at: null,
  revoked_at: null,
  invited_by: 1,
  invited_by_username: 'warden',
  redeemed_by: null,
  redeemed_by_username: null,
  ...more,
});
const OLDER = [
  invite(2, { note: 'Kit', status: 'redeemed', redeemed_by: 5, redeemed_by_username: 'kit' }),
  invite(1, { email: 'player@example.com' }),
];

for (const colorScheme of ['light', 'dark'] as const) {
  test(`an invite link with no email address, ${colorScheme}`, async ({ page }, info) => {
    await page.emulateMedia({ colorScheme });
    await mockRestRoutes(page, { staff: true });
    let rows = OLDER;
    await page.route('**/api/staff/invites/**', async (route) => {
      if (route.request().method() === 'POST') {
        const made = invite(3, { note: route.request().postDataJSON().note });
        rows = [made, ...OLDER];
        await route.fulfill({ status: 201, json: made });
      } else {
        await route.fulfill({
          json: { count: rows.length, next: null, previous: null, results: rows },
        });
      }
    });
    await page.goto('/staff/invites');
    await page.getByLabel("Who it's for (optional)").fill('Wren');
    await page.getByRole('button', { name: 'Create Invite Link' }).click();
    await expect(page.getByText(`/register?invite=${TOKEN}`)).toBeVisible();
    await expect(page.getByText('Wren', { exact: true })).toBeVisible();
    await page.screenshot({ path: info.outputPath(`invites-${colorScheme}.png`) });
  });

  test(`the sign-up page while closed, ${colorScheme}`, async ({ page }, info) => {
    await page.emulateMedia({ colorScheme });
    await mockRestRoutes(page);
    await page.route('**/api/user/', (route) => route.fulfill({ json: null }));
    await page.route('**/api/registration/status/', (route) =>
      route.fulfill({ json: { open: false } })
    );
    await page.route('**/api/social-providers/', (route) =>
      route.fulfill({ json: { providers: [{ id: 'google', name: 'Google' }] } })
    );
    await page.route('**/auth/signup', (route) =>
      route.fulfill({ status: 403, json: { status: 403 } })
    );
    await page.goto(`/register?invite=${TOKEN}`);
    await page.getByLabel('Username').fill('wren');
    await page.getByLabel('Email').fill('wren@example.com');
    await page.getByLabel('Password', { exact: true }).fill('LanternMeadow!853');
    await page.getByLabel('Confirm Password').fill('LanternMeadow!853');
    await page.getByRole('button', { name: 'Register', exact: true }).click();
    await expect(page.getByText(/An invite works once/)).toBeVisible();
    await expect(page.getByText(/sign up with/i)).toHaveCount(0);
    await page.screenshot({ path: info.outputPath(`register-${colorScheme}.png`), fullPage: true });
  });
}
