import { test, expect, type Page, type TestInfo } from '@playwright/test';

/**
 * Review evidence for #5788 on the production bundle: the refusal of a sign-in, the page of
 * a verification link that is opened a second time, the menus of a player and of a GM, the
 * GM's dashboard, the roster's gender choices, the page after one that failed, and the step
 * that a player still owes after a provider sent them back. Every `/api/**` call is answered
 * by fixtures shaped like the server's answers.
 */
const shoot = (page: Page, info: TestInfo, name: string) =>
  page.screenshot({ path: info.outputPath(name), animations: 'disabled' });

const NONE = { count: 0, next: null, previous: null, results: [] };
const REFUSAL = 'The username, email address or password is wrong.';
const WAITING = {
  story_offers: 0,
  crossover_invites: 0,
  sheet_update_requests: 0,
  claims_to_approve: 0,
  my_claims: 0,
  session_requests: 0,
  total: 0,
};

const DASHBOARD = {
  episodes_ready_to_run: [],
  pending_agm_claims: [],
  assigned_session_requests: [],
  waiting_for_gm: [],
  open_group_requests: [],
  my_tables: [{ id: 1, name: 'The Lantern Table', membership_count: 5 }],
  pending_story_offers: [],
  evidence_summary: {
    level: 'starting',
    stories_running: 1,
    beats_completed_by_risk: {},
    last_active_at: '2026-12-20T00:00:00Z',
  },
  pending_applications: 0,
  open_invites: 0,
};

function account(isGM: boolean) {
  return {
    id: 1,
    username: 'corin',
    display_name: 'Corin',
    email: 'corin@example.com',
    email_verified: true,
    last_login: null,
    can_create_characters: true,
    character_slots: { total: 4, used: 0, activity_total: 1, activity_used: 0, holders: [] },
    is_staff: false,
    is_gm: isGM,
    is_guide: false,
    available_characters: [],
    pending_applications: [],
    selected_entry_id: null,
    selected_entry: null,
  };
}

const STORIES = {
  ...NONE,
  count: 2,
  results: [
    { id: 1, title: 'The Long Night', owner: 'global', participants_count: 12 },
    { id: 2, title: 'The Tanner and the Tide', owner: 'group', participants_count: 4 },
  ],
};

async function answer(page: Page, viewer: 'visitor' | 'player' | 'gm') {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === '/api/user/') {
      return viewer === 'visitor'
        ? route.fulfill({ status: 200, body: '' })
        : route.fulfill({ json: account(viewer === 'gm') });
    }
    if (pathname.endsWith('/auth/login')) {
      return route.fulfill({ status: 400, json: { errors: [{ message: REFUSAL }] } });
    }
    if (pathname.endsWith('/email/verify')) {
      return route.fulfill({ json: { detail: 'Email address is already verified' } });
    }
    if (pathname === '/api/stories/') return route.fulfill({ json: STORIES });
    if (pathname === '/api/social-providers/') return route.fulfill({ json: { providers: [] } });
    if (pathname === '/api/gm/attention/') return route.fulfill({ json: WAITING });
    if (pathname === '/api/gm/dashboard/') return route.fulfill({ json: DASHBOARD });
    if (pathname === '/api/roster/rosters/') {
      return route.fulfill({ json: [{ id: 1, name: 'Available', available_count: 0 }] });
    }
    if (pathname.startsWith('/api/roster/entries/999')) {
      return route.fulfill({ status: 404, json: { detail: 'Not found.' } });
    }
    if (pathname === '/api/roster/mail/unread-count/') return route.fulfill({ json: { count: 0 } });
    const pages = ['/api/roster/entries/', '/api/codex/', '/api/gm/tables/', '/api/scenes/'];
    return route.fulfill({ json: pages.includes(pathname) ? NONE : [] });
  });
}

test('a refused sign-in names both things the box takes', async ({ page }, info) => {
  await answer(page, 'visitor');
  await page.goto('/login?next=/admin/');
  await page.getByPlaceholder('Username or Email').fill('wren@keep');
  await page.getByPlaceholder('Password').fill('mistyped');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await expect(page.getByRole('alert')).toHaveText(REFUSAL);
  await shoot(page, info, '01-refused-sign-in.png');
});

test('a verification link that is opened again', async ({ page }, info) => {
  await answer(page, 'visitor');
  await page.goto('/verify-email/a-key-that-was-used');
  await expect(page.getByRole('heading', { name: 'Email Verified!' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Continue to Login' })).toBeVisible();
  await shoot(page, info, '02-verification-link-again.png');
});

for (const [viewer, menu, other] of [
  ['player', 'Story', null],
  ['gm', 'GMing', 'Story'],
] as const) {
  test(`the tables stand in one menu of a ${viewer}`, async ({ page }, info) => {
    await answer(page, viewer);
    await page.goto('/how-to-start');
    const header = page.locator('header');
    await header.getByRole('button', { name: menu }).hover();
    await expect(header.getByRole('link', { name: 'Tables' })).toHaveAttribute('href', '/tables');
    await page.waitForTimeout(400);
    await shoot(page, info, `03-${viewer}-${menu}-menu.png`);
    if (other) {
      await header.getByRole('button', { name: other }).hover();
      await expect(header.getByRole('link', { name: 'My Stories' })).toBeVisible();
      await expect(header.getByRole('link', { name: 'Tables' })).toHaveCount(0);
      await page.waitForTimeout(400);
      await shoot(page, info, `03-${viewer}-${other}-menu.png`);
    }
  });
}

test('the Story menu opens the list of stories', async ({ page }, info) => {
  await answer(page, 'player');
  await page.goto('/how-to-start');
  const header = page.locator('header');
  await header.getByRole('button', { name: 'Story' }).hover();
  await header.getByRole('link', { name: 'Browse Stories' }).click();
  await expect(page.getByRole('heading', { name: 'Browse Stories' })).toBeVisible();
  await expect(page.getByText('The Long Night')).toBeVisible();
  await page.mouse.move(640, 700);
  await page.waitForTimeout(400);
  await shoot(page, info, '05-browse-stories.png');
});

test('the list of stories asks for a hundred and shows them all', async ({ page }) => {
  await answer(page, 'player');
  const [, group] = STORIES.results;
  const results = Array.from({ length: 30 }, (_, id) => ({ ...group, id, title: `Story ${id}` }));
  await page.route('**/api/stories/**', (route) =>
    route.fulfill({ json: { ...STORIES, count: 30, results } })
  );
  const asked = page.waitForRequest('**/api/stories/**');
  await page.goto('/stories/browse');
  expect(new URL((await asked).url()).search).toBe('?page_size=100');
  await expect(page.getByRole('button', { name: 'Browse', exact: true })).toHaveCount(30);
});

test('a list that holds only a story nobody owns yet', async ({ page }, info) => {
  await answer(page, 'player');
  const results = [{ id: 1, title: 'A Draft', owner: 'unassigned', participants_count: 0 }];
  await page.route('**/api/stories/**', (route) =>
    route.fulfill({ json: { ...STORIES, count: 1, results } })
  );
  await page.goto('/stories/browse');
  await expect(page.getByText('No stories right now.')).toBeVisible();
  await shoot(page, info, '05-no-stories.png');
});

test('the GM Dashboard links to the Story Author', async ({ page }, info) => {
  await answer(page, 'gm');
  await page.goto('/gm/dashboard');
  await expect(page.getByRole('link', { name: 'Story Author' })).toHaveAttribute(
    'href',
    '/stories/author'
  );
  await shoot(page, info, '04-gm-dashboard.png');
});

test('the choices of the gender filter', async ({ page }, info) => {
  await answer(page, 'visitor');
  await page.goto('/roster');
  await page.getByRole('combobox').first().click();
  await expect(page.getByRole('option')).toHaveText(['Any', 'Male', 'Female', 'Non-Binary']);
  await shoot(page, info, '05-gender-choices.png');
});

test('the page after one that failed', async ({ page }, info) => {
  await answer(page, 'player');
  await page.goto('/characters/999');
  await expect(page.getByText('Something went wrong')).toBeVisible({ timeout: 15000 });
  await shoot(page, info, '06-a-page-that-fails.png');
  await page.getByRole('link', { name: 'Roster' }).last().click();
  await expect(page.getByRole('heading', { name: 'Roster' })).toBeVisible();
  await expect(page.getByText('Something went wrong')).toHaveCount(0);
  await shoot(page, info, '07-the-next-page.png');
});

/**
 * What `GET /api/auth/browser/v1/auth/session` answers (401) while a sign-in waits for
 * `step`. Copied from the server's answers in `test_the_session_names_the_step_a_sign_in_waits_for`
 * of `src/integration_tests/test_sign_in_links_journeys.py`.
 */
const sessionWaitingFor = (step: object) => ({
  status: 401,
  data: {
    flows: [
      { id: 'login' },
      { id: 'signup' },
      { id: 'provider_redirect', providers: ['facebook', 'google', 'discord'] },
      { id: 'provider_token', providers: ['facebook', 'google'] },
      step,
    ],
  },
  meta: { is_authenticated: false },
});

/** The session address, answered as waiting; returns how often the page asked it. */
async function sessionWaits(page: Page, step: object): Promise<() => number> {
  let asked = 0;
  await page.route('**/api/auth/browser/v1/auth/session', (route) => {
    asked += 1;
    return route.fulfill({ status: 401, json: sessionWaitingFor(step) });
  });
  return () => asked;
}

test('back from a provider, a player with two-factor sign-in is asked for the code', async ({
  page,
}, info) => {
  await answer(page, 'visitor');
  const asked = await sessionWaits(page, {
    id: 'mfa_authenticate',
    is_pending: true,
    types: ['totp'],
  });
  await page.goto('/auth/callback?next=%2Froster');
  const code = page.getByLabel('Authenticator code or recovery code');
  await expect(code).toBeVisible();
  await expect(page.getByText('Login Failed')).toHaveCount(0);
  expect(asked()).toBeGreaterThan(0);
  await shoot(page, info, '08-back-from-a-provider-code.png');

  // The code is taken: the player is signed in, and the page that was asked for opens.
  const codes: unknown[] = [];
  await page.route('**/api/auth/browser/v1/auth/2fa/authenticate', (route) => {
    codes.push(route.request().postDataJSON());
    return route.fulfill({ json: { status: 200, meta: { is_authenticated: true } } });
  });
  await page.route('**/api/user/', (route) => route.fulfill({ json: account(false) }));
  await code.fill('123456');
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page.getByRole('heading', { name: 'Roster' })).toBeVisible();
  await expect(page).toHaveURL(/\/roster$/);
  expect(codes).toEqual([{ code: '123456' }]);
});

test('back from a provider, a player with an unverified address can send the mail again', async ({
  page,
}, info) => {
  await answer(page, 'visitor');
  const asked = await sessionWaits(page, { id: 'verify_email', is_pending: true });
  await page.goto('/auth/callback');
  await expect(page.getByRole('heading', { name: 'Check Your Email' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Resend Verification Email' })).toBeVisible();
  await expect(page).toHaveURL(/\/register\/verify-email$/);
  await expect(page.getByText('Login Failed')).toHaveCount(0);
  expect(asked()).toBeGreaterThan(0);
  await shoot(page, info, '09-back-from-a-provider-verify.png');
});
