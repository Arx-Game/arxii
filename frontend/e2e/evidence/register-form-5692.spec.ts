import { expect, test, type Page } from '@playwright/test';

/**
 * Review evidence for #5692: the sign-up form in a browser, on the production build. The
 * API is answered here with the bodies the server sends. Each test keeps every lookup and
 * every sign-up the page sent, so it can say how many there were and what they named.
 */
interface Sent {
  lookups: string[];
  signUps: Record<string, unknown>[];
}

type Lookup = 'free' | 'taken' | 'refused';

async function openForm(page: Page, lookup: Lookup): Promise<Sent> {
  const sent: Sent = { lookups: [], signUps: [] };
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/register/availability/') {
      sent.lookups.push(url.search);
      if (lookup === 'refused') {
        await route.fulfill({
          status: 429,
          headers: { 'Retry-After': '60' },
          json: { detail: 'Request was throttled. Expected available in 60 seconds.' },
        });
      } else {
        await route.fulfill({ json: { username: lookup === 'free' } });
      }
    } else if (url.pathname === '/api/auth/browser/v1/auth/signup') {
      sent.signUps.push(route.request().postDataJSON() as Record<string, unknown>);
      await route.fulfill({
        status: 401,
        json: {
          status: 401,
          data: { flows: [{ id: 'verify_email', is_pending: true }] },
          meta: { is_authenticated: false },
        },
      });
    } else if (url.pathname === '/api/user/') {
      await route.fulfill({ status: 200, body: '' });
    } else if (url.pathname === '/api/registration/status/') {
      await route.fulfill({ json: { open: true } });
    } else if (url.pathname === '/api/social-providers/') {
      await route.fulfill({ json: { providers: [] } });
    } else {
      await route.fulfill({ status: 404, json: { detail: 'Not provided by this fixture.' } });
    }
  });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/register');
  await expect(page.getByLabel('Username')).toBeVisible();
  return sent;
}

/** Types into a field the way a person does, one key after another. */
async function typeInto(page: Page, label: string, text: string): Promise<void> {
  await page.getByLabel(label, { exact: true }).pressSequentially(text, { delay: 80 });
}

/** Longer than the form waits after the last key, so a second lookup would have been sent. */
const settle = (page: Page) => page.waitForTimeout(1200);

test('the form asks about a username once, and never about an email address', async ({
  page,
}, testInfo) => {
  const sent = await openForm(page, 'free');
  await typeInto(page, 'Username', 'lanternkeeper');
  expect(sent.lookups, 'nothing is asked while the keys are still going down').toEqual([]);
  await settle(page);
  expect(sent.lookups).toEqual(['?username=lanternkeeper']);

  await typeInto(page, 'Email', 'keeper@example.com');
  await settle(page);
  expect(sent.lookups).toEqual(['?username=lanternkeeper']);
  await expect(page.getByRole('button', { name: 'Register' })).toBeEnabled();
  await page.screenshot({ path: testInfo.outputPath('one-lookup.png') });
});

test('a refused lookup does not stop the sign-up', async ({ page }, testInfo) => {
  const sent = await openForm(page, 'refused');
  await typeInto(page, 'Username', 'lanternkeeper');
  await settle(page);
  expect(sent.lookups).toEqual(['?username=lanternkeeper']);

  await typeInto(page, 'Email', 'keeper@example.com');
  await typeInto(page, 'Password', 'a-long-made-up-one');
  await typeInto(page, 'Confirm Password', 'a-long-made-up-one');
  await expect(page.getByText(/taken|throttled|failed/i)).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('refused-lookup-form.png') });

  await page.getByRole('button', { name: 'Register' }).click();
  await expect(page).toHaveURL(/\/register\/verify-email$/);
  await expect(page.getByRole('heading', { name: 'Check Your Email' })).toBeVisible();
  expect(sent.signUps).toEqual([
    { username: 'lanternkeeper', email: 'keeper@example.com', password: 'a-long-made-up-one' },
  ]);
  await page.screenshot({ path: testInfo.outputPath('refused-lookup-signed-up.png') });
});

test('a taken username is still named on the form, and nothing is sent', async ({
  page,
}, testInfo) => {
  const sent = await openForm(page, 'taken');
  await typeInto(page, 'Username', 'lanternkeeper');
  await expect(page.getByText('Username already taken')).toBeVisible();

  await typeInto(page, 'Email', 'keeper@example.com');
  await typeInto(page, 'Password', 'a-long-made-up-one');
  await typeInto(page, 'Confirm Password', 'a-long-made-up-one');
  await page.getByRole('button', { name: 'Register' }).click();
  await settle(page);
  expect(sent.signUps).toEqual([]);
  await expect(page).toHaveURL(/\/register$/);
  await page.screenshot({ path: testInfo.outputPath('taken-username.png') });
});
