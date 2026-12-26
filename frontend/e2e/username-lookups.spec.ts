import { expect, test, type Page } from '@playwright/test';

/**
 * The sign-up form and the limit on account lookups (#5692), against a live server (no mocked
 * /api/**). Runs with `--config e2e.backend.config.ts`. It needs open registration and the
 * seeded account `e2e_test_account`, which the real-test workflow makes for every live spec.
 *
 * The server allows one caller address 10 lookups a minute, and the last test spends them. The
 * file's name puts it after `user-journey.spec.ts`, which needs a lookup to be answered. A
 * second run needs a minute's wait.
 */
const LOOKUP = '/api/register/availability/';
const SIGN_UP = '/api/auth/browser/v1/auth/signup';
const PASSWORD = 'a-long-made-up-one';
/** The confirmed address of the seeded account `e2e_test_account`. */
const USED_ADDRESS = 'e2e_test@example.com';
const unique = Date.now().toString(36);

/** Keeps the status of every lookup and sign-up the page sends, in order, and prints it. */
function watch(page: Page): string[] {
  const seen: string[] = [];
  page.on('response', (response) => {
    const url = new URL(response.url());
    if (url.pathname !== LOOKUP && url.pathname !== SIGN_UP) return;
    const line = `${response.request().method()} ${url.pathname}${url.search} ${response.status()}`;
    seen.push(line);
    console.log(line);
  });
  return seen;
}

/** Types into a field the way a person does, one key after another. */
async function typeInto(page: Page, label: string, text: string): Promise<void> {
  await page.getByLabel(label, { exact: true }).pressSequentially(text, { delay: 80 });
}

async function typeTheRest(page: Page, email: string): Promise<void> {
  await typeInto(page, 'Email', email);
  await typeInto(page, 'Password', PASSWORD);
  await typeInto(page, 'Confirm Password', PASSWORD);
}

/** Longer than the form waits after the last key, so a second lookup would have been sent. */
const settle = (page: Page) => page.waitForTimeout(1200);

test.describe.configure({ mode: 'serial' });
test.use({ viewport: { width: 1280, height: 800 } });

test('the form asks about a username once, and never about an email address', async ({ page }) => {
  const seen = watch(page);
  await page.goto('/register');
  const name = `keeper${unique}`;
  await typeInto(page, 'Username', name);
  expect(seen, 'nothing is asked while the keys are still going down').toEqual([]);
  await expect.poll(() => seen).toEqual([`GET ${LOOKUP}?username=${name} 200`]);
  await typeTheRest(page, `${name}@example.com`);
  await settle(page);
  expect(seen).toHaveLength(1);
  await page.screenshot({ path: test.info().outputPath('one-lookup.png') });
});

test('a taken username is named on the form, and no sign-up is sent', async ({ page }) => {
  const seen = watch(page);
  await page.goto('/register');
  await typeInto(page, 'Username', 'e2e_test_account');
  await expect(page.getByText('Username already taken')).toBeVisible();
  await typeTheRest(page, `taken${unique}@example.com`);
  await page.getByRole('button', { name: 'Register' }).click();
  await settle(page);
  expect(seen).toEqual([`GET ${LOOKUP}?username=e2e_test_account 200`]);
  await page.screenshot({ path: test.info().outputPath('taken-username.png') });
});

test('an address already in use gets the same form and the same page as a new one', async ({
  page,
}) => {
  const seen = watch(page);
  await page.goto('/register');
  const name = `owner${unique}`;
  await typeInto(page, 'Username', name);
  await expect.poll(() => seen).toEqual([`GET ${LOOKUP}?username=${name} 200`]);
  await typeTheRest(page, USED_ADDRESS);
  await settle(page);
  expect(seen).toHaveLength(1);
  await expect(page.getByText(/taken|in use|already registered/i)).toHaveCount(0);
  console.log(
    'the form with a used address:',
    JSON.stringify(await page.locator('form').innerText())
  );
  await page.screenshot({ path: test.info().outputPath('used-address-form.png') });

  await page.getByRole('button', { name: 'Register' }).click();
  await expect(page).toHaveURL(/\/register\/verify-email$/);
  await expect(page.getByRole('heading', { name: 'Check Your Email' })).toBeVisible();
  expect(seen.at(-1)).toBe(`POST ${SIGN_UP} 401`);
  console.log('the page after it:', JSON.stringify(await page.locator('main').innerText()));
  await page.screenshot({ path: test.info().outputPath('used-address-signed-up.png') });
});

test('a sign-up goes through while the server refuses lookups', async ({ page }) => {
  const statuses: number[] = [];
  while (!statuses.includes(429) && statuses.length < 12) {
    const asked = await page.request.get(`${LOOKUP}?username=spent${statuses.length}`);
    statuses.push(asked.status());
  }
  console.log('lookups sent to spend the limit:', statuses.join(' '));
  expect(statuses.at(-1)).toBe(429);

  const seen = watch(page);
  await page.goto('/register');
  const name = `lantern${unique}`;
  await typeInto(page, 'Username', name);
  await expect.poll(() => seen).toEqual([`GET ${LOOKUP}?username=${name} 429`]);
  await typeTheRest(page, `${name}@example.com`);
  await expect(page.getByText(/taken|throttled|failed/i)).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath('refused-lookup-form.png') });

  await page.getByRole('button', { name: 'Register' }).click();
  await expect(page).toHaveURL(/\/register\/verify-email$/);
  await expect(page.getByRole('heading', { name: 'Check Your Email' })).toBeVisible();
  // 401 is how the server says the account is made and its email address is not confirmed yet.
  expect(seen.at(-1)).toBe(`POST ${SIGN_UP} 401`);
  await page.screenshot({ path: test.info().outputPath('refused-lookup-signed-up.png') });
});
