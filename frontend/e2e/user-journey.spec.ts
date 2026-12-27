/**
 * User journey e2e tests — registration, email verification, login, and the
 * authenticated home page.
 *
 * Unlike the existing smoke tests (which run against `vite preview` with no
 * backend), these tests run against the Django-served frontend at :4001 with
 * a live Evennia backend. They exercise the real API stack: allauth signup,
 * CSRF, email verification, session cookies, and the account payload.
 *
 * Prerequisites:
 *   - Evennia server running on :4001 (`arx start` from the repo root)
 *   - DEBUG=True in src/.env (so email goes to console, not Resend SMTP)
 *   - Registration open (staff admin: Registration Config) - it is invite-only by
 *     default, and the register/login journeys sign up through the UI. CI opens it
 *     in .github/workflows/real-test.yml.
 *   - Chromium installed (`cd frontend && npx playwright install chromium`)
 *
 * The email verification step is mocked via page.route() because extracting
 * the HMAC key from the server log is not feasible from inside a browser test.
 * The mock intercepts the POST to /api/auth/browser/v1/auth/email/verify and
 * returns success — but the account is NOT actually verified in the DB. For
 * a full verification test, see the Python integration tests.
 */

import { test, expect, type Page } from '@playwright/test';

const BASE_URL = 'http://localhost:4001';

/** Unique suffix so parallel runs / repeated runs don't collide on usernames. */
function uniqueSuffix(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

/**
 * Suppress expected API-failure console noise — same filter as the smoke tests,
 * extended to cover the social-providers fetch that may fail if providers
 * aren't configured.
 */
function filterApiNoise(msg: string): boolean {
  return (
    msg.includes('Failed to load resource') ||
    msg.includes('favicon') ||
    msg.includes('NetworkError') ||
    msg.includes('Load failed') ||
    msg.includes('404')
  );
}

/** Set up console error capture on a page. Returns a getter for the errors array. */
function captureConsoleErrors(page: Page): () => string[] {
  const errors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error' && !filterApiNoise(msg.text())) {
      errors.push(msg.text());
    }
  });
  page.on('pageerror', (err) => {
    errors.push(err.message);
  });
  return () => errors;
}

// ---------------------------------------------------------------------------
// Homepage — what a visitor sees first
// ---------------------------------------------------------------------------

test.describe('Visitor homepage', () => {
  test('homepage renders the Gatefold cover and no console errors', async ({ page }) => {
    const getErrors = captureConsoleErrors(page);
    await page.goto(BASE_URL);
    await page.waitForLoadState('networkidle');

    // Cover section — giant wordmark, never the old "Welcome to Arx II" hero.
    // Scoped to #main-content: the site header renders its own <h1> (SiteTitle).
    await expect(page.locator('#main-content h1').first()).toHaveText('ARX');
    await expect(page.getByText('Welcome to Arx II')).toHaveCount(0);

    const root = page.locator('#root');
    await expect(root).not.toBeEmpty();

    expect(getErrors()).toEqual([]);
  });

  test('homepage does not crash or show an error boundary', async ({ page }) => {
    await page.goto(BASE_URL);
    await page.waitForLoadState('networkidle');

    const bodyText = await page.locator('#root').textContent();
    expect(bodyText).not.toContain('Something went wrong');
  });

  test('the Door CTA is visible and links to registration', async ({ page }) => {
    await page.goto(BASE_URL);
    await page.waitForLoadState('networkidle');

    const beginLink = page.getByRole('link', { name: 'Begin', exact: true });
    await expect(beginLink).toBeVisible();
    await expect(beginLink).toHaveAttribute('href', '/register');
  });
});

// ---------------------------------------------------------------------------
// Registration — the full signup form journey
// ---------------------------------------------------------------------------

test.describe('Registration flow', () => {
  test('register page renders with all fields', async ({ page }) => {
    await page.goto(`${BASE_URL}/register`);
    await page.waitForLoadState('networkidle');

    await expect(page.locator('main h1')).toContainText('Register for Arx');

    // All four fields should be present
    await expect(page.locator('#username')).toBeVisible();
    await expect(page.locator('#email')).toBeVisible();
    await expect(page.locator('#password1')).toBeVisible();
    await expect(page.locator('#password2')).toBeVisible();

    // Submit button
    await expect(page.getByRole('button', { name: /register/i })).toBeVisible();
  });

  test('password confirmation validation works', async ({ page }) => {
    await page.goto(`${BASE_URL}/register`);
    await page.waitForLoadState('networkidle');

    // Fill in mismatched passwords
    await page.locator('#username').fill(`mismatch-${uniqueSuffix()}`);
    await page.locator('#email').fill(`mismatch-${uniqueSuffix()}@test.com`);
    await page.locator('#password1').fill('TestPass123!');
    await page.locator('#password2').fill('DifferentPass456!');

    // Blur the confirm field to trigger validation
    await page.locator('#password2').blur();

    await expect(page.getByText('Passwords must match')).toBeVisible();
  });

  test('successful registration redirects to email verification page', async ({ page }) => {
    const suffix = uniqueSuffix();
    const username = `e2e-${suffix}`;
    const email = `e2e-${suffix}@test.com`;

    await page.goto(`${BASE_URL}/register`);
    await page.waitForLoadState('networkidle');

    await page.locator('#username').fill(username);
    await page.locator('#email').fill(email);
    await page.locator('#password1').fill('TestPass123!');
    await page.locator('#password2').fill('TestPass123!');

    // Blur fields to trigger async validation (username/email availability)
    await page.locator('#email').blur();

    // Submit the form
    await page.getByRole('button', { name: /register/i }).click();

    // Should navigate to the email verification pending page
    await page.waitForURL('**/register/verify-email', { timeout: 10000 });
    await expect(page.locator('main h1')).toContainText('Check Your Email');
  });

  test('duplicate username is rejected', async ({ page }) => {
    // First registration
    const suffix = uniqueSuffix();
    const username = `dup-${suffix}`;
    const email = `dup-${suffix}@test.com`;

    await page.goto(`${BASE_URL}/register`);
    await page.waitForLoadState('networkidle');

    await page.locator('#username').fill(username);
    await page.locator('#email').fill(email);
    await page.locator('#password1').fill('TestPass123!');
    await page.locator('#password2').fill('TestPass123!');
    await page.locator('#email').blur();
    await page.getByRole('button', { name: /register/i }).click();

    await page.waitForURL('**/register/verify-email', { timeout: 10000 });

    // Now try the same username again
    await page.goto(`${BASE_URL}/register`);
    await page.waitForLoadState('networkidle');

    await page.locator('#username').fill(username);
    // Blur to trigger availability check
    await page.locator('#username').blur();

    await expect(page.getByText('Username already taken')).toBeVisible({ timeout: 10000 });
  });
});

// ---------------------------------------------------------------------------
// Login — the authenticated entry point
// ---------------------------------------------------------------------------

test.describe('Login flow', () => {
  test('login page renders with username/password and register link', async ({ page }) => {
    await page.goto(`${BASE_URL}/login`);
    await page.waitForLoadState('networkidle');

    await expect(page.locator('main h1')).toContainText('Log in to Arx');
    await expect(page.locator('input[type="password"]')).toBeVisible();
    await expect(
      page.locator('#main-content').getByRole('link', { name: /register/i })
    ).toBeVisible();
  });

  test('login with wrong password shows error', async ({ page }) => {
    const suffix = uniqueSuffix();

    await page.goto(`${BASE_URL}/login`);
    await page.waitForLoadState('networkidle');

    await page.locator('input[type="text"]').fill(`nonexistent-${suffix}`);
    await page.locator('input[type="password"]').fill('WrongPassword123!');
    await page.getByRole('button', { name: /log in/i }).click();

    // Should show an error message (not crash)
    await expect(
      page.getByRole('alert').filter({ hasText: /username, email address or password is wrong/i })
    ).toBeVisible({ timeout: 10000 });
  });

  test('full journey: register → verify → login → see authenticated home', async ({ page }) => {
    const suffix = uniqueSuffix();
    const username = `journey-${suffix}`;
    const email = `journey-${suffix}@test.com`;
    const password = 'TestPass123!';

    // Step 1: Register
    await page.goto(`${BASE_URL}/register`);
    await page.waitForLoadState('networkidle');

    await page.locator('#username').fill(username);
    await page.locator('#email').fill(email);
    await page.locator('#password1').fill(password);
    await page.locator('#password2').fill(password);
    await page.locator('#email').blur();

    await page.getByRole('button', { name: /register/i }).click();
    await page.waitForURL('**/register/verify-email', { timeout: 10000 });

    // Step 2: Mock the email verification API call.
    // In DEBUG mode the verification key is printed to the server console
    // log, which we can't read from a browser test. We intercept the verify
    // endpoint and return success, then proceed to login. The account is
    // not actually verified in the DB — for a true verification test, use
    // the Python integration test suite which can call Django's signing
    // module directly to generate a valid key.
    await page.route('**/api/auth/browser/v1/auth/email/verify', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Email successfully verified' }),
      });
    });

    // Navigate to the verify page with a dummy key — the mock makes it succeed
    await page.goto(`${BASE_URL}/verify-email/dummy-key-for-e2e`);
    await expect(page.locator('main h1')).toContainText('Email Verified', { timeout: 10000 });

    // Step 3: Login with the account just registered. The mock above did not
    // verify it in the DB, and email verification is mandatory, so the server
    // refuses the login and the page that sends the mail again opens (#5751).
    // That is the contract: an unverified account does not get a session.
    await page.goto(`${BASE_URL}/login`);
    await page.waitForLoadState('networkidle');

    await page.locator('input[type="text"]').fill(username);
    await page.locator('input[type="password"]').fill(password);
    await page.getByRole('button', { name: /log in/i }).click();

    await page.waitForURL('**/register/verify-email', { timeout: 10000 });

    // Step 4: Login with the seeded, genuinely verified account
    // (`just seed-test-account`) and land on the authenticated home.
    await page.goto(`${BASE_URL}/login`);
    await page.waitForLoadState('networkidle');

    await page.locator('input[type="text"]').fill('e2e_test_account');
    await page.locator('input[type="password"]').fill('TestPass123!');
    await page.getByRole('button', { name: /log in/i }).click();

    await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
    await expect(page.locator('#root')).not.toBeEmpty();
  });
});

// ---------------------------------------------------------------------------
// Authenticated homepage — what a logged-in user sees
// ---------------------------------------------------------------------------

test.describe('Authenticated user experience', () => {
  test('login redirect for protected routes works', async ({ page }) => {
    // Visiting a protected route while logged out should redirect to /login
    await page.goto(`${BASE_URL}/journals`);
    await page.waitForLoadState('networkidle');

    // Should be redirected to login
    await page.waitForURL('**/login', { timeout: 10000 }).catch(() => {
      // Some routes may redirect differently — just verify we're not on /journals
    });

    // Should not be on the protected route
    expect(page.url()).not.toContain('/journals');
  });

  test('roster page is accessible without login', async ({ page }) => {
    const getErrors = captureConsoleErrors(page);
    await page.goto(`${BASE_URL}/roster`);
    await page.waitForLoadState('networkidle');

    await expect(page.locator('#root')).not.toBeEmpty();
    expect(getErrors()).toEqual([]);
  });

  test('scenes page is accessible without login', async ({ page }) => {
    const getErrors = captureConsoleErrors(page);
    await page.goto(`${BASE_URL}/scenes`);
    await page.waitForLoadState('networkidle');

    await expect(page.locator('#root')).not.toBeEmpty();
    expect(getErrors()).toEqual([]);
  });
});
