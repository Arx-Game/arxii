import { expect, test, type Page, type Route, type TestInfo } from '@playwright/test';

import type { components } from '../../src/generated/api';
import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { ENTRY_ID, SHEET_ID, open as openSheet } from '../support/sheetHarness';

/**
 * The pages whose words pull request 5926 rewrites, on the production bundle. Every `/api/**`
 * call is answered here with made-up rows, and the game socket is played by the test.
 *
 * Twenty pictures. Where one item has two states (a link that worked and one that did not, the
 * Codex signed in and out, the account page and its recovery codes, the pledge at the shrine
 * and on the sheet) the two are stacked in one picture.
 */

type Schemas = components['schemas'];

const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 390, height: 844 };

const pageOf = <T>(results: T[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

async function picture(page: Page, info: TestInfo, name: string) {
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: info.outputPath(`${name}.png`),
    fullPage: true,
    animations: 'disabled',
  });
}

/** The picture of a phone, and again of a desktop, of the page as it stands. */
async function bothWidths(page: Page, info: TestInfo, name: string) {
  await page.setViewportSize(DESKTOP);
  await picture(page, info, `${name}-1280`);
  await page.setViewportSize(PHONE);
  await picture(page, info, `${name}-390`);
  await page.setViewportSize(DESKTOP);
}

/** The screen as it is now, for a part of a stacked picture. */
async function frame(page: Page, fullPage = true): Promise<Buffer> {
  await page.evaluate(() => document.fonts.ready);
  return page.screenshot({ fullPage, animations: 'disabled' });
}

/** Two states of one item, one above the other, as one picture. */
async function stacked(page: Page, info: TestInfo, name: string, frames: Buffer[]) {
  const sheet = await page.context().newPage();
  await sheet.setViewportSize(DESKTOP);
  const images = frames
    .map((png) => `<img src="data:image/png;base64,${png.toString('base64')}">`)
    .join('');
  await sheet.setContent(
    `<body style="margin:0;background:#888888"><style>img{display:block;width:1280px;margin-bottom:8px}</style>${images}</body>`
  );
  await sheet
    .locator('img')
    .last()
    .evaluate((img: HTMLImageElement) => img.decode());
  await sheet.screenshot({ path: info.outputPath(`${name}.png`), fullPage: true });
  await sheet.close();
}

/** A visitor who is not signed in; a path that is not listed answers 404. */
async function visitor(page: Page, answers: Record<string, unknown> = {}) {
  await page.setViewportSize(DESKTOP);
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === '/api/user/') return route.fulfill({ body: '' });
    if (pathname in answers) return route.fulfill({ json: answers[pathname] });
    return route.fulfill({ status: 404, json: { detail: 'Not provided by this fixture.' } });
  });
}

/** Answers one path, over whatever the harness answers. */
async function answer(page: Page, pathname: string, handler: (route: Route) => unknown) {
  await page.route(
    (url) => url.pathname === pathname,
    async (route) => {
      await handler(route);
    }
  );
}

const PROVIDERS = { '/api/social-providers/': { providers: [] } };

test('01 register', async ({ page, context }, info) => {
  await visitor(page, { '/api/registration/status/': { open: true }, ...PROVIDERS });
  await page.goto('/register');
  await expect(page.getByRole('heading', { name: /^Register for/ })).toBeVisible();
  await expect(page.getByLabel('Confirm Password')).toBeVisible();
  await expect(
    page.getByText('At least 8 characters, not entirely numeric, and not a commonly used password.')
  ).toBeVisible();
  await expect(page.getByText('Any fields that need attention')).toHaveCount(0);
  await bothWidths(page, info, '01-register');

  const closed = await context.newPage();
  await visitor(closed, { '/api/registration/status/': { open: false }, ...PROVIDERS });
  await closed.goto('/register');
  await expect(
    closed.getByText(
      'Registration is invite-only right now. If a staff member sent you a link, use it to sign up. If not, check back later.'
    )
  ).toBeVisible();
});

test('02 the page that waits for the verification email', async ({ page }, info) => {
  await visitor(page, { '/api/auth/browser/v1/auth/email/request': { status: 200 } });
  await page.goto('/register/verify-email');
  await expect(
    page.getByText(
      'We have sent a verification email to your address. Click the link in it to verify your account. Check your spam folder if you do not see it.',
      { exact: true }
    )
  ).toBeVisible();
  await expect(page.getByText("What's next?")).toHaveCount(0);
  await expect(page.getByRole('link', { name: /^Already verified\? Sign in to/ })).toBeVisible();
  await bothWidths(page, info, '02-check-your-email');

  await page.getByPlaceholder('Email address').fill('reader@example.com');
  await page.getByRole('button', { name: 'Resend Verification Email' }).click();
  await expect(page.getByText('✓ Verification email sent again.', { exact: true })).toBeVisible();
});

test('03 a verification link that worked and one that did not', async ({ page }, info) => {
  await visitor(page);
  await answer(page, '/api/auth/browser/v1/auth/email/verify', (route) => {
    const { key } = route.request().postDataJSON() as { key: string };
    return key === 'good'
      ? route.fulfill({ json: { status: 200 } })
      : route.fulfill({ status: 400, json: { status: 400 } });
  });
  await page.goto('/verify-email/good');
  await expect(page.getByRole('heading', { name: 'Email Verified!' })).toBeVisible();
  await expect(page.getByText(/^You can now log in to .+\.$/)).toBeVisible();
  await expect(page.getByRole('link', { name: 'Continue to Login' })).toBeVisible();
  await expect(page.getByText('start playing')).toHaveCount(0);
  const worked = await frame(page);

  await page.goto('/verify-email/old');
  await expect(page.getByRole('heading', { name: 'Verification Failed' })).toBeVisible();
  await expect(page.getByText('Email verification failed', { exact: true })).toBeVisible();
  await expect(page.getByText("We couldn't verify your email address.")).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Resend Verification Email' })).toBeVisible();
  await stacked(page, info, '03-link-worked-and-failed', [worked, await frame(page)]);
});

test('04 an account that is not verified yet', async ({ page }, info) => {
  await page.setViewportSize(DESKTOP);
  await openSheet(page, '/account/unverified', {
    '/api/user/': {
      id: 1,
      username: 'reader',
      display_name: 'Reader',
      email: 'reader@example.com',
      email_verified: false,
      last_login: null,
      can_create_characters: false,
      is_staff: false,
      is_gm: false,
      available_characters: [],
      pending_applications: [],
      selected_entry_id: null,
      selected_entry: null,
    },
    '/api/roster/entries/mine/': [],
  });
  await expect(page.getByRole('heading', { name: 'Email Verification Required' })).toBeVisible();
  await expect(
    page.getByText('Before you can apply for characters, you need to verify your email address.')
  ).toBeVisible();
  await expect(page.getByRole('listitem').filter({ hasText: /roster|lore|scenes/ })).toHaveCount(3);
  await expect(page.getByText('Explore game features')).toHaveCount(0);
  await expect(page.getByText('What requires verification?')).toHaveCount(0);
  await bothWidths(page, info, '04-unverified');
});

test('05 an address that does not exist', async ({ page }, info) => {
  await visitor(page);
  await page.goto('/no-such-page');
  await expect(page.getByRole('heading', { name: 'Page not found', exact: true })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Return home' })).toBeVisible();
  await expect(page.getByText("doesn't exist")).toHaveCount(0);
  await picture(page, info, '05-not-found');
});

test('06 how to start', async ({ page }, info) => {
  await visitor(page);
  await page.goto('/how-to-start');
  await expect(page.getByRole('heading', { name: 'How to Start Playing' })).toBeVisible();
  await expect(
    page.getByText(
      'Create an account and verify your email. There is no other setup. The game runs entirely in your browser.'
    )
  ).toBeVisible();
  await expect(page.getByText('2. Get a character', { exact: true })).toBeVisible();
  await expect(
    page.getByText(
      "Once approved, log in and press Play. You'll arrive in the world with a guided first arc that teaches the game as you play it.",
      { exact: true }
    )
  ).toBeVisible();
  await expect(page.getByText('in three steps')).toHaveCount(0);
  await bothWidths(page, info, '06-how-to-start');
});

test('07a settings', async ({ page }, info) => {
  await page.setViewportSize(DESKTOP);
  const visibility: Schemas['VisibilitySettings'] = { appear_offline: false };
  await openSheet(page, '/profile/settings', {
    '/api/roster/visibility-settings/': visibility,
  });
  await expect(page.getByText('Quiet (hidden) mode')).toBeVisible();
  await expect(
    page.getByText(
      'People in the same room still see you. This applies only to the character you are playing now.'
    )
  ).toBeVisible();
  await expect(page.getByText('Theme Preferences')).toBeVisible();
  await expect(
    page.getByText('Disables realm visual themes, textures, and display fonts.')
  ).toBeVisible();
  await expect(page.getByText('Control how your active character appears to others.')).toHaveCount(
    0
  );
  await expect(page.getByText('Control visual theming across the site.')).toHaveCount(0);
  await picture(page, info, '07a-settings');
});

test('07b the account page and its recovery codes', async ({ page }, info) => {
  await page.setViewportSize(DESKTOP);
  let twoFactor = false;
  const security: Schemas['AccountSecuritySettings'] = { block_telnet_login_with_2fa: false };
  await openSheet(page, '/', {
    '/api/auth/browser/v1/account/email': {
      status: 200,
      data: [{ email: 'reader@example.com', verified: true, primary: true }],
    },
    '/api/auth/browser/v1/account/providers': { status: 200, data: [] },
    '/api/social-providers/': { providers: [] },
    '/api/account/security-settings/': security,
    '/api/auth/browser/v1/account/authenticators/recovery-codes': {
      status: 200,
      data: {
        type: 'recovery_codes',
        unused_codes: ['00000001', '00000002', '00000003', '00000004'],
      },
    },
  });
  await answer(page, '/api/auth/browser/v1/account/authenticators', (route) =>
    route.fulfill({
      json: {
        status: 200,
        data: twoFactor
          ? [
              { type: 'totp' },
              { type: 'recovery_codes', total_code_count: 4, unused_code_count: 4 },
            ]
          : [],
      },
    })
  );
  await page.goto('/profile/account');
  await expect(
    page.getByText(
      'Turning this on does not change telnet sign-in. You can refuse telnet sign-in afterwards.'
    )
  ).toBeVisible();
  await expect(page.getByRole('button', { name: 'Change password' })).toBeVisible();
  await expect(page.getByLabel('Current password')).toBeVisible();
  await expect(page.getByText('Your current password is required to set a new one.')).toHaveCount(
    0
  );
  const account = await frame(page);

  twoFactor = true;
  await page.reload();
  await page.getByRole('button', { name: 'Recovery codes', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await expect(
    dialog.getByText(
      'Each code works once. Keep them somewhere safe. You need them to sign in if you lose your device.'
    )
  ).toBeVisible();
  await expect(dialog.getByText('00000004')).toBeVisible();
  await stacked(page, info, '07b-account-and-recovery-codes', [account, await frame(page, false)]);
});

const CODEX_TREE = [
  {
    id: 1,
    name: 'The World',
    description: 'The lands and the roads between them.',
    subjects: [{ id: 3, name: 'Geography', has_children: false, entry_count: 4 }],
  },
];

test('08 the Codex before an entry is chosen, signed in and signed out', async ({
  page,
  context,
}, info) => {
  const HOLDS =
    'The Codex holds public knowledge. When you are logged into a character, it also shows everything that character can read.';
  await page.setViewportSize(DESKTOP);
  await openSheet(page, '/codex', { '/api/codex/categories/tree/': CODEX_TREE });
  await expect(page.getByRole('heading', { name: 'Welcome to the Codex' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'The World' })).toBeVisible();
  await expect(page.getByText(HOLDS)).toHaveCount(0);
  await expect(page.getByText('Browse the knowledge base')).toHaveCount(0);
  const signedIn = await frame(page);

  const out = await context.newPage();
  await visitor(out, { '/api/codex/categories/tree/': CODEX_TREE });
  await out.goto('/codex');
  await expect(out.getByRole('heading', { name: 'Welcome to the Codex' })).toBeVisible();
  await expect(out.getByText(HOLDS, { exact: true })).toBeVisible();
  await expect(out.getByRole('button', { name: 'The World' })).toBeVisible();
  await expect(out.getByText('Browse using the tree')).toHaveCount(0);
  await stacked(page, info, '08-codex-in-and-out', [signedIn, await frame(out)]);
});

test('09a tidings with none', async ({ page }, info) => {
  await page.setViewportSize(DESKTOP);
  await openSheet(page, '/tidings', { '/api/tidings/feed/': [] });
  await expect(page.getByRole('heading', { name: 'Tidings', exact: true })).toBeVisible();
  await expect(page.getByText('No tidings right now.', { exact: true })).toBeVisible();
  await expect(page.getByText('your circles celebrate')).toHaveCount(0);
  await picture(page, info, '09a-no-tidings');
});

test('09b the list of tables with none', async ({ page }, info) => {
  await page.setViewportSize(DESKTOP);
  await openSheet(page, '/tables', { '/api/gm/tables/': pageOf<Schemas['GMTable']>([]) });
  await expect(page.getByRole('heading', { name: 'Tables', exact: true })).toBeVisible();
  await expect(page.getByText("You're not a member of any tables.")).toBeVisible();
  await expect(page.getByText('No stories at other tables.', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Apply to be a GM' })).toBeVisible();
  await expect(page.getByText('No tables found.')).toHaveCount(0);
  await picture(page, info, '09b-no-tables');
});

test("10 a realm's page", async ({ page }, info) => {
  const realm: Schemas['RealmDetail'] = {
    id: 1,
    name: 'Umbros',
    slug: 'umbros',
    formal_name: 'The Umbral Empire',
    theme: 'umbros',
    first_motto: 'Dare Greatly.',
    threshold_line: 'Speak thy name and testament.',
    sections: [{ sort_order: 1, body: 'A made-up testament.', motto: 'Dare Greatly.' }],
    societies: [
      { id: 5, name: 'The Peerage', description: 'A made-up society.', enforcer_name: '' },
    ],
    starting_area: { id: 6, name: 'Tenebrum', crest_image: null },
  };
  const orgs: Schemas['OrganizationShopWindow'][] = [
    {
      id: 2,
      name: 'House Example',
      description: '',
      words: 'Still here',
      colors: '',
      sigil_description: 'a lamp',
      org_type_name: 'Noble house',
      society_name: 'The Peerage',
      family_id: null,
    },
  ];
  const boards: Schemas['RealmBoards'] = { renown: [], legend: [] };
  await visitor(page, {
    '/api/realms/umbros/': realm,
    '/api/realms/umbros/organizations/': orgs,
    '/api/realms/umbros/notables/': boards,
    '/api/roster/entries/': pageOf([
      {
        id: 4,
        character: { id: 40, name: 'Hobb', galleries: [] },
        profile_picture_url: null,
        tenures: [],
      },
    ]),
  });
  await page.goto('/realms/umbros');
  await expect(page.getByText('New Umbros characters start in Tenebrum.')).toBeVisible();
  for (const name of ['Societies', 'Houses and organizations', 'Names spoken here', 'Characters']) {
    await expect(page.getByRole('heading', { level: 2, name, exact: true })).toBeVisible();
  }
  await expect(page.getByText('No names yet.', { exact: true })).toHaveCount(2);
  await expect(page.getByText('how the realm sees the world')).toHaveCount(0);
  await expect(page.getByText('grouped by kind')).toHaveCount(0);
  await expect(page.getByText("the realm's herald")).toHaveCount(0);
  await expect(page.getByText('on the roster', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('link', { name: /All 1 characters of Umbros/ })).toBeVisible();
  await picture(page, info, '10-realm');
});

test('11 the dialog that freezes a character', async ({ page }, info) => {
  await page.setViewportSize(DESKTOP);
  const entry: Schemas['MyRosterEntry'] = {
    id: 1,
    name: 'Aria Vell',
    character_id: 41,
    profile_picture_url: null,
    primary_persona_id: null,
    active_persona_id: null,
    unread_narrative_count: 0,
    unread_direct: 0,
    has_ambient_unread: false,
    attention_as_of_id: 0,
    lifecycle_state: 'ALIVE',
    roster_type: 'Active',
    character_type: 'PC',
    is_story_npc: false,
    activity_state: 'ACTIVE',
    activity_requirement: 'NONE',
    creation_provenance: 'player',
    thaw_available_at: null,
    session_count: 0,
    room_name: null,
    loan: null,
    npc_notes: null,
    is_crowd_voice: false,
  };
  // The Hall's other bands read a path that is not listed as not there.
  await visitor(page, {
    '/api/roster/entries/mine/': [entry],
    '/api/roster/mail/': pageOf([]),
  });
  await answer(page, '/api/user/', (route) =>
    route.fulfill({
      json: {
        id: 1,
        username: 'reader',
        display_name: 'Reader',
        email: 'reader@example.com',
        email_verified: true,
        last_login: null,
        can_create_characters: true,
        is_staff: false,
        is_gm: false,
        available_characters: [],
        pending_applications: [],
        selected_entry_id: null,
        selected_entry: null,
      },
    })
  );
  await page.goto('/');
  await page.getByRole('button', { name: 'Actions for Aria Vell' }).click();
  await page.getByRole('menuitem', { name: 'Freeze' }).click();
  const dialog = page.getByRole('alertdialog');
  await expect(
    dialog.getByText(
      'Aria Vell keeps everything and stops using a slot. Aria Vell can be thawed after 30 days.',
      { exact: true }
    )
  ).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Freeze' })).toBeVisible();
  await page.screenshot({ path: info.outputPath('11-freeze.png'), animations: 'disabled' });
});

test('12 the panel that imbues a thread', async ({ page }, info) => {
  await page.setViewportSize(DESKTOP);
  const thread: Schemas['Thread'] = {
    id: 5,
    owner: SHEET_ID,
    resonance: 3,
    resonance_name: 'Stillness',
    resonances: [{ resonance_id: 3, resonance_name: 'Stillness', amount: 40, leads: true }],
    target_kind: 'TRAIT',
    target_trait_id: 1,
    target_technique_id: null,
    name: 'Stamina',
    display_name: 'Stamina',
    description: 'A made-up thread.',
    level: 9,
    developed_points: 40,
    level_cap: 20,
    anchor_cap: 10,
    effective_cap: 10,
    retired_at: null,
    created_at: '2026-12-01T12:00:00Z',
    updated_at: '2026-12-01T12:00:00Z',
  };
  const summary: Schemas['ThreadHubSummary'] = {
    balances: [{ resonance_id: 3, balance: 20, lifetime_earned: 60, flavor_text: '' }],
    ready_thread_ids: [],
    near_xp_lock_thread_ids: [],
    blocked_thread_ids: [],
    weaving_eligibility: {},
    weavable_traits: [],
    weavable_techniques: [],
    weavable_relationship_type_ids: [],
  };
  const perks: Schemas['ThreadPerkList'] = {
    points: { earned: 0, spent: 0, free: 0 },
    refund_ap_cost: 1,
    owned: [],
    available: [],
  };
  const pull: Schemas['ThreadPullPreviewResponse'] = {
    resonance_cost: 1,
    anima_cost: 0,
    affordable: true,
    resolved_effects: [],
    capped_intensity: false,
    burn: null,
    safe: null,
    power: null,
    per_thread: [],
  };
  const server = { blockedBy: 'NONE', level: 9, performed: 0 };
  await openSheet(page, '/', {
    '/api/magic/thread-hub-summary/': summary,
    '/api/magic/character-resonances/': [
      { id: 1, character_sheet: SHEET_ID, resonance: 3, resonance_name: 'Stillness', balance: 20 },
    ],
    '/api/magic/thread-perks/': perks,
    '/api/magic/thread-pull-preview/': pull,
    '/api/magic/rituals/': pageOf([{ id: 2, name: 'Rite of Imbuing', is_imbuing: true }]),
    '/api/progression/account/': {
      xp: null,
      kudos: null,
      xp_transactions: [],
      kudos_transactions: [],
      claim_categories: [],
    },
    [`/api/character-sheets/${SHEET_ID}/xp-ledger/`]: {
      earned: 0,
      spent: 0,
      locked: 0,
      transactions: [],
    },
  });
  await answer(page, '/api/magic/threads/5/', (route) =>
    route.fulfill({ json: { ...thread, level: server.level } })
  );
  await answer(page, '/api/magic/rituals/perform/', (route) => {
    server.performed += 1;
    const gained = server.blockedBy === 'ANCHOR_CAP' ? 1 : 0;
    server.level = 9 + gained;
    return route.fulfill({
      json: {
        message: 'The thread takes it.',
        result: {
          resonance_spent: 1,
          developed_points_added: 1,
          levels_gained: gained,
          new_level: server.level,
          new_developed_points: 41,
          blocked_by: server.blockedBy,
        },
      },
    });
  });
  await page.goto('/threads/5');
  await expect(page.getByTestId('thread-stat-anchor')).toHaveText('Trait');
  const panel = page.getByTestId('imbue-panel');
  const imbue = panel.getByTestId('imbue-button');
  const blocked = panel.getByTestId('imbue-blocked-by');

  const imbueWith = async (code: string) => {
    server.blockedBy = code;
    const before = server.performed;
    await imbue.click();
    await expect.poll(() => server.performed).toBe(before + 1);
    await expect(panel.getByTestId('imbue-result')).toBeVisible();
  };

  await imbueWith('NONE');
  await expect(panel.getByTestId('imbue-levels-gained')).toHaveText('Now level 9');
  await expect(blocked).toHaveCount(0);
  for (const [code, sentence] of [
    ['XP_LOCK', 'The next level needs its XP lock paid first.'],
    ['LEVEL_CAP', 'The thread is at your level cap.'],
    ['INSUFFICIENT_BUCKET', 'Not enough developed points for the next level.'],
    ['CROSSING_REQUIREMENT', 'A requirement for the next level is not met.'],
  ]) {
    await imbueWith(code);
    await expect(blocked).toHaveText(sentence);
  }
  // Last: the thread reaches its anchor cap, so the panel keeps the result and no controls.
  await imbueWith('ANCHOR_CAP');
  await expect(blocked).toHaveText('The thread is at its anchor cap.');
  await expect(page.getByTestId('thread-stat-level')).toHaveText('10');
  await expect(imbue).toHaveCount(0);
  await expect(page.getByTestId('preview-costs')).toBeVisible();
  await picture(page, info, '12-imbue-anchor-cap');
});

const ENCOUNTER_ID = 77;

/** A fight in which one character holds a wind-up. */
function fight(downgrades: number) {
  const windUp: Schemas['SustainedAction'] = {
    id: 1,
    participant_id: 4,
    participant_name: 'Hobb',
    kind: 'wind_up',
    subject: 'Falling Star',
    declared_round: 1,
    resolves_round: 3,
    rounds_until_resolution: 2,
    downgrades,
    broken: false,
  };
  return {
    id: ENCOUNTER_ID,
    scene: 1,
    room: null,
    encounter_type: 'open_encounter',
    status: 'declaring',
    outcome: '',
    completed_at: null,
    round_number: 1,
    risk_level: 'moderate',
    stakes_level: 'local',
    pace_mode: 'ready',
    pace_timer_minutes: 10,
    is_paused: false,
    round_started_at: '2026-12-26T12:00:00Z',
    created_at: '2026-12-26T11:50:00Z',
    participants: [],
    opponents: [],
    current_round_actions: [],
    surge_beats: [],
    is_participant: false,
    is_gm: false,
    clashes: [],
    engagement_locks: [],
    marks: [],
    pending_attacks: [],
    companion_orders: [],
    resolution_order: [],
    escalation_curve: null,
    escalation_curve_name: null,
    escalation_start_round: null,
    escalation_tick_narration: null,
    forced_escape: false,
    position_adjacency: [],
    position_nodes: [],
    position_edges: [],
    volatile_objects: [],
    objective: null,
    pending_selections: [],
    sustained_actions: [windUp],
    protection_commitments: [],
    standoff: null,
    gm_standoff: null,
    standoff_summary: null,
    is_lethal: false,
    duel_winner: null,
  };
}

/** `/game` in a scene that holds a fight, with the Combat panel of the sidebar open. */
async function openTheFight(page: Page, downgrades: number) {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockRestRoutes(page, { activeEncounterId: ENCOUNTER_ID });
  const empty = pageOf([]);
  for (const [path, json] of [
    [`combat/${ENCOUNTER_ID}/`, fight(downgrades)],
    [`combat/${ENCOUNTER_ID}/available_combos/`, []],
    ['magic/applicable-pulls/', []],
    ['checks/consequence-outcomes/**', empty],
    [`actions/characters/${CHARACTER.character_id}/available/**`, empty],
    ['items/inventory/**', empty],
    ['magic/character-anima/**', empty],
    ['magic/threads/**', empty],
    ['magic/audere/pending/', empty],
    ['magic/audere-majora/pending/', empty],
  ] as const) {
    await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
  }
  await reachReadySession(page);
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click();
  await expect(page.getByTestId('combat-turn-panel')).toBeVisible();
}

test('13 a wind-up that damage has worn down', async ({ page, context }, info) => {
  await openTheFight(page, 12);
  const line = page.getByTestId('sustained-commitment');
  await expect(line).toHaveText('Hobb holds Falling Star. Rounds left: 2 (weakened by 12 damage).');
  await line.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('13-wind-up.png'), animations: 'disabled' });

  const whole = await context.newPage();
  await openTheFight(whole, 0);
  await expect(whole.getByTestId('sustained-commitment')).toHaveText(
    'Hobb holds Falling Star. Rounds left: 2.'
  );
});

const TERMS: Schemas['ServiceTerms'] = {
  being_id: 8,
  being_name: 'The Lamp',
  rate: { base: 100, chosen_bonus: 0, modifiers: 0, worn_bonus: 0, total: 100 },
  lines: [{ label: 'Deeds it values', amount: '1 favor each' }],
  weekly_deed_cap: 50,
};

const PACT: Schemas['PactOfferSummary'] = {
  being_name: 'The Lamp',
  offer_name: 'A made-up pact',
  offer_text: 'Keep the lamp lit.',
  period_weeks: 2,
  commitments: [{ kind: 'favor_earned', amount: 10, notes: '' }],
  promises: ['Never let a light die.'],
  condition_effects: ['A made-up effect.'],
  stages: [
    { name: 'Bright', threshold: 0, effects: [], is_last: false },
    { name: 'Dim', threshold: 2, effects: [], is_last: true },
  ],
};

const PLEDGE: Schemas['Pledge'] = {
  id: 3,
  being: 8,
  being_name: 'The Lamp',
  name: 'Lamp Keeper',
  description: 'A made-up pledge.',
  favor_target: 20,
  span_weeks: 4,
  closing_rite_name: 'the Rite of Lamps',
  pact_offer: PACT,
};

test('14 a pledge at a shrine, and the pledge on the sheet', async ({ page, context }, info) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockRestRoutes(page);
  const holySite: Schemas['HolySite'] = {
    being_id: 8,
    being_name: 'The Lamp',
    site: 'shrine',
    ap_left: 2,
    ap_cap: 2,
  };
  await answer(page, '/api/worship/beings/holy-site/', (route) =>
    route.fulfill({ json: [holySite] })
  );
  await answer(page, '/api/worship/beings/', (route) =>
    route.fulfill({ json: pageOf([{ id: 8, name: 'The Lamp' }]) })
  );
  await answer(page, '/api/worship/pledges/', (route) => route.fulfill({ json: [PLEDGE] }));
  await answer(page, '/api/worship/beings/8/service-terms/', (route) =>
    route.fulfill({ json: TERMS })
  );
  await reachReadySession(page);
  await page.getByTestId('holy-site-block').getByTestId('pledge-button').click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('radio').click();
  await expect(dialog.getByText('Pledge type', { exact: true })).toBeVisible();
  await expect(dialog.getByText('Favor target', { exact: true })).toBeVisible();
  await expect(dialog.getByText('What earns favor with The Lamp', { exact: true })).toBeVisible();
  await expect(dialog.getByText('(optional, saved as a prayer)', { exact: true })).toBeVisible();
  await expect(dialog.getByText(/staff-authored|system-generated/)).toHaveCount(0);
  const atShrine = await frame(page, false);

  const sheet = await context.newPage();
  await sheet.setViewportSize({ width: 1280, height: 900 });
  const card: Schemas['PledgeCard'] = {
    id: 1,
    character_sheet: SHEET_ID,
    pledge: PLEDGE,
    state: 'ready',
    progress: 20,
    target: 20,
    time_limit: '2027-01-09T12:00:00Z',
    close_attempts: 1,
    retry_available: true,
    favor: 20,
    credits: [],
    terms: TERMS,
    requests: [
      {
        id: 1,
        asked_for: 'A lamp',
        hint: 'Brass',
        quantity: 1,
        given: 0,
        points: 3,
        where: 'shrine',
      },
    ],
  };
  await openSheet(sheet, `/characters/${ENTRY_ID}`, { '/api/worship/pledge-cards/': [card] });
  const pledge = sheet.getByTestId('pledge-card');
  await pledge.getByText('Give items up during the rite').click();
  for (const sentence of [
    "If you give up a requested item at the shrine, its points make that item's sacrifice roll easier, and the roll cannot be a Critical Failure. If you give it up during the pledge's rite, its points make the rite's roll easier instead.",
    'The first closing rite failed. You can try once more before the time runs out.',
    'The pact is signed only if you accept it and the rite ends in Success or better. If you close without accepting, there is no pact, and you can take the pledge again. The pledge gives its reward and answer either way.',
    "What an item means to you eases the rite's roll, and an item the pledge asked for eases it too. Items given up are gone, but their design is kept.",
  ]) {
    await expect(pledge.getByText(sentence, { exact: true })).toBeVisible();
  }
  await expect(pledge.getByText('closing needs a live scene but no shrine.')).toBeVisible();
  for (const tag of ['Favor target', 'What earns favor with The Lamp', 'The Lamp asks for']) {
    await expect(pledge.getByText(tag, { exact: true })).toBeVisible();
  }
  await expect(pledge.getByText(/staff-authored|system-generated|System summary/)).toHaveCount(0);
  await pledge.scrollIntoViewIfNeeded();
  await stacked(page, info, '14-pledge-at-shrine-and-on-sheet', [
    atShrine,
    await pledge.screenshot({ animations: 'disabled' }),
  ]);
});
