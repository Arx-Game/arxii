import { expect, test, type Page } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5690: what a player sees on the will, the trial, the tale and the
 * sheet when the server says a character is not theirs. The production build, with the API
 * answered here by the bodies the server sends (`test_only_your_own_character_journeys.py`, and
 * `e2e/own-character-refusals.spec.ts` against a live server).
 *
 * The page only offers a player their own characters. A refusal is what a tab left open
 * meets once the character has another player, so each test opens the page first and has
 * the server refuse after that. It then compares the words on the page before and after.
 */
const ENTRY_ID = CHARACTER.id;
const SHEET_ID = CHARACTER.character_id;
const PERSONA_ID = CHARACTER.primary_persona_id;
const WILL_ID = 8;
const NOT_THERE = `Invalid pk "${WILL_ID}" - object does not exist.`;
const EMPTY = { count: 0, next: null, previous: null, results: [] };

const ACCOUNT = {
  id: 1,
  username: 'test-player',
  display_name: 'Test player',
  email: '',
  email_verified: true,
  last_login: null,
  can_create_characters: false,
  is_staff: false,
  is_gm: false,
  available_characters: [],
  pending_applications: [],
  selected_entry_id: ENTRY_ID,
  selected_entry: CHARACTER,
};

const ENTRY = {
  id: ENTRY_ID,
  character: { id: SHEET_ID, name: CHARACTER.name, galleries: [] },
  profile_picture: null,
  tenures: [],
  can_apply: false,
  fullname: CHARACTER.name,
  quote: '',
  description: '',
  creation_provenance: 'player',
  creation_provenance_display: 'Player-created',
  created_for_table_name: null,
};

/** The sheet as the server sends it to the character's own player, with little on it. */
const SHEET = {
  id: SHEET_ID,
  can_edit: true,
  identity: {
    name: CHARACTER.name,
    fullname: CHARACTER.name,
    concept: 'Keeper of the lamps',
    quote: '',
    age: 24,
    birthday: null,
    chronological_age: null,
    biological_age: 24,
    withered_years: 0,
    gender: null,
    pronouns: { subject: 'they', object: 'them', possessive: 'their' },
    species: null,
    heritage: null,
    beginnings: [],
    family: null,
    tarot_card: null,
    origin: null,
    path: null,
    worship: null,
    worship_sincere: null,
    mood: [],
    vacancy: null,
  },
  appearance: {
    height_inches: null,
    height_band: null,
    build: null,
    description: '',
    form_traits: [],
    striking_features: [],
    unknown_lines: [],
  },
  staff_edit: null,
  stats: {},
  buffed_stats: {},
  bonuses: [],
  secrets: [],
  skills: [],
  path: null,
  distinctions: [],
  magic: null,
  story: { background: '', origin_story_state: 'not_started', origin_slots: [] },
  goals: [],
  known_for: [],
  standing: { memberships: [], reputations: [] },
  covenants: [],
  actor_sheet: { enemy_public_line: '', enemy: null, introductions: [] },
  personas: [{ id: PERSONA_ID, name: CHARACTER.name, thumbnail: null }],
  theming: { aura: null },
  profile_picture: null,
  viewer_is_friend: true,
  current_residence: null,
  looks: [],
  plate_ink: 'ember',
  worn: [],
  mentors: [],
  domains: [],
  keyring: [],
  ties: [],
  quirks: [],
  beats: [],
  natural_weapons: [],
  combat_style: null,
  ties_ap_this_week: 0,
};

const WILL = {
  id: WILL_ID,
  character_sheet: SHEET_ID,
  testament_text: 'All to the crows.',
  updated_at: '2026-12-24T05:00:00Z',
  bequests: [],
  executors: [],
  is_frozen: false,
};

const MY_CASE = {
  id: 12,
  area_name: 'Lower Harbor',
  society_name: 'The Harbor Watch',
  opened_at: '2026-12-24T05:00:00Z',
  evidence_total: 4,
  release_threshold: 20,
  failed_outs: 0,
  sentence_kind: '',
  sentence_amount: 0,
  sentence_ends_at: null,
  terminal_due_at: null,
};

const RENOWN = {
  persona_id: PERSONA_ID,
  persona_name: CHARACTER.name,
  prestige: { dwellings: 0, items: 0, orgs: 0, deeds: 0, fashion: 0, total: 0 },
  fame: {
    points: 0,
    tier: 'normal',
    tier_label: 'Normal',
    tier_multiplier: 1,
    next_tier: 'talked_about',
    next_tier_threshold: 100,
  },
  reputation: [],
  recent_deeds: [],
  owned_dwellings: [],
  tenanted_rooms: [],
};

const GET: Record<string, unknown> = {
  '/api/user/': ACCOUNT,
  '/api/roster/entries/mine/': [CHARACTER],
  [`/api/roster/entries/${ENTRY_ID}/`]: ENTRY,
  [`/api/character-sheets/${SHEET_ID}/`]: SHEET,
  [`/api/character-sheets/${SHEET_ID}/xp-ledger/`]: { earned: 120, spent: 40, locked: 0 },
  [`/api/character-sheets/${SHEET_ID}/stat-points/`]: {
    available_points: 0,
    stat_cap: null,
    level: 1,
    stats: [],
  },
  [`/api/character-sheets/${SHEET_ID}/maturation/`]: {
    available_points: 0,
    stat_cap: null,
    matured_years: 20,
    next_milestone_year: 24,
    stats: [],
  },
  [`/api/roster/kin/tree/${SHEET_ID}/`]: { family: null, nodes: [], parentage: [], unions: [] },
  '/api/estates/wills/': { ...EMPTY, count: 1, results: [WILL] },
  '/api/justice/my-case/': { case: MY_CASE },
  [`/api/personas/${PERSONA_ID}/renown/`]: RENOWN,
  [`/api/personas/${PERSONA_ID}/spreadable-deeds/`]: {
    results: [{ id: 5, title: 'The Lamps of Harbor Row', base_value: 50, created_at: '' }],
  },
  '/api/personas/spread-specializations/': { results: [] },
  '/api/scenes/1/activity/': { band: 'Busy' },
  '/api/roster/mail/unread-count/': { count: 0 },
};
/** Reads the page makes that answer with an empty page of rows. */
const EMPTY_PAGES = [
  '/api/estates/settlements/',
  '/api/items/inventory/',
  '/api/items/outfits/',
  '/api/justice/heat/',
  '/api/estates/claims/',
  '/api/interactions/',
  '/api/narrative/my-messages/',
  '/api/relationships/types/',
  '/api/relationships/relationships/',
  '/api/journals/entries/',
];

interface Write {
  path: string;
  body: Record<string, unknown> | null;
}

type Answers = Record<string, { status: number; json?: unknown }>;

/** Answers the page, and gives back the writes it sends. `answers` holds the reply to each. */
async function serve(page: Page, answers: Answers): Promise<Write[]> {
  const writes: Write[] = [];
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (request.method() !== 'GET') {
      writes.push({ path, body: request.postDataJSON() as Write['body'] });
    }
    const answer = answers[path];
    if (answer) return route.fulfill(answer);
    if (request.method() !== 'GET') {
      return route.fulfill({ status: 500, json: { detail: `No answer written for ${path}` } });
    }
    if (path in GET) return route.fulfill({ json: GET[path] });
    if (path === '/api/personas/') {
      // The event picker's search and the renown card both read this list.
      const name = url.searchParams.has('search') ? 'Hobb' : CHARACTER.name;
      const row = { id: name === 'Hobb' ? 50 : PERSONA_ID, name, persona_type: 'primary' };
      return route.fulfill({ json: { ...EMPTY, count: 1, results: [row] } });
    }
    if (EMPTY_PAGES.includes(path)) return route.fulfill({ json: EMPTY });
    if (path.startsWith('/api/vitals/') || path === '/api/forms/details-box/kit/worn/') {
      return route.fulfill({ status: 404, json: { detail: 'Not found.' } });
    }
    return route.fallback();
  });
  return writes;
}

const sections = (page: Page) =>
  page.getByRole('navigation', { name: 'Character sheet sections' }).getByRole('button');

async function openSheet(page: Page): Promise<void> {
  await page.setViewportSize({ width: 1280, height: 1100 });
  await page.goto(`/characters/${ENTRY_ID}`);
  await expect(sections(page).filter({ hasText: 'Ties' })).toBeVisible();
}

/** The section with the will and the trial, once both have loaded. */
async function openEstate(page: Page): Promise<void> {
  await openSheet(page);
  await sections(page).filter({ hasText: 'Estate' }).click();
  await expect(page.getByTestId('my-case-card')).toBeVisible();
  await expect(page.getByPlaceholder('The testament read aloud')).toBeVisible();
}

/** The words on the page, a line at a time. */
const words = async (page: Page) =>
  (await page.locator('body').innerText())
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);

/** The lines in `after` that `before` does not hold, and the other way round. */
function difference(before: string[], after: string[]) {
  const without = (lines: string[], other: string[]) => {
    const left = [...other];
    return lines.filter((line) => {
      const at = left.indexOf(line);
      if (at >= 0) left.splice(at, 1);
      return at < 0;
    });
  };
  return { added: without(after, before), gone: without(before, after) };
}

// The play page's own fixtures answer whatever `serve` leaves over.
test.beforeEach(({ page }) => mockRestRoutes(page));

test('a will: a refused bequest adds the refusal and nothing else', async ({ page }, testInfo) => {
  const writes = await serve(page, {
    '/api/estates/bequests/': { status: 400, json: { will: [NOT_THERE] } },
  });
  await openEstate(page);
  await expect(page.getByPlaceholder('The testament read aloud')).toHaveValue(WILL.testament_text);
  const recipient = page.getByPlaceholder('Search characters…').first();
  await recipient.fill('Hobb');
  await page.getByRole('button', { name: 'Hobb', exact: true }).first().click();
  const before = await words(page);
  await page.screenshot({ path: testInfo.outputPath('will-1-before.png') });

  await page.getByRole('button', { name: 'Add bequest' }).click();
  await expect(page.getByText('object does not exist')).toBeVisible();
  const after = await words(page);
  console.log('will:', JSON.stringify(difference(before, after)));
  expect(difference(before, after)).toEqual({
    added: [JSON.stringify({ will: [NOT_THERE] })],
    gone: [],
  });
  expect(writes).toHaveLength(1);
  await page.screenshot({ path: testInfo.outputPath('will-2-refused.png') });
});

test('a will: a refused executor changes no word on the page', async ({ page }, testInfo) => {
  const writes = await serve(page, {
    '/api/estates/executors/': { status: 400, json: { will: [NOT_THERE] } },
  });
  await openEstate(page);
  await expect(page.getByPlaceholder('The testament read aloud')).toHaveValue(WILL.testament_text);
  const before = await words(page);
  await page.getByPlaceholder('Search characters…').last().fill('Hobb');
  await page.getByRole('button', { name: 'Hobb', exact: true }).last().click();
  await expect.poll(() => writes.length).toBe(1);
  await page.waitForTimeout(500);
  const after = await words(page);
  console.log('executor:', JSON.stringify(difference(before, after)));
  expect(difference(before, after)).toEqual({ added: [], gone: [] });
  await page.screenshot({ path: testInfo.outputPath('will-3-executor-refused.png') });
});

test('a will: a refused first will changes no word on the page', async ({ page }, testInfo) => {
  const refusal = `Invalid pk "${SHEET_ID}" - object does not exist.`;
  const answers: Answers = { '/api/estates/wills/': { status: 200, json: EMPTY } };
  const writes = await serve(page, answers);
  await openEstate(page);
  await expect(page.getByText('No will written.')).toBeVisible();
  const before = await words(page);
  answers['/api/estates/wills/'] = { status: 400, json: { character_sheet: [refusal] } };
  await page.getByPlaceholder('The testament read aloud').fill('All to the ravens.');
  await page.getByRole('button', { name: 'Write will' }).click();
  await expect.poll(() => writes.length).toBe(1);
  await page.waitForTimeout(500);
  const after = await words(page);
  console.log('first will:', JSON.stringify(difference(before, after)));
  expect(difference(before, after)).toEqual({ added: [], gone: [] });
  await page.screenshot({ path: testInfo.outputPath('will-4-first-will-refused.png') });
});

test('a trial: the page names the case and nobody else, and shows the verdict', async ({
  page,
}, testInfo) => {
  const writes = await serve(page, {
    '/api/justice/cases/trial/': {
      status: 200,
      json: { verdict: 'lesser', sentence_kind: 'fine', sentence_amount: 2000 },
    },
  });
  await openEstate(page);
  const before = await words(page);
  await page.getByRole('button', { name: 'Stand trial now' }).click();
  await expect(page.getByTestId('trial-verdict')).toBeVisible();
  const after = await words(page);
  console.log('trial:', JSON.stringify(difference(before, after)));
  expect(difference(before, after)).toEqual({
    added: ['Verdict: lesser: fine (2000)'],
    gone: ['Stand trial now'],
  });
  expect(writes).toEqual([{ path: '/api/justice/cases/trial/', body: { case: MY_CASE.id } }]);
  await page.getByTestId('my-case-card').scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('trial.png') });
});

test('the sheet: a tab left open reads none of the owner pages', async ({ page }, testInfo) => {
  const answers: Answers = {};
  await serve(page, answers);
  const growth = sections(page).filter({ hasText: 'Growth' });
  await openSheet(page);
  await growth.click();
  await expect(page.getByText('Stat points', { exact: true })).toBeVisible();
  await expect(page.getByText('Maturation', { exact: true })).toBeVisible();
  await expect(page.getByText('120 XP')).toBeVisible();
  const before = await words(page);
  await page.screenshot({ path: testInfo.outputPath('sheet-1-current-player.png') });

  await openSheet(page);
  for (const part of ['xp-ledger', 'stat-points', 'maturation']) {
    answers[`/api/character-sheets/${SHEET_ID}/${part}/`] = {
      status: 404,
      json: { detail: 'Not found.' },
    };
  }
  await growth.click();
  await expect(page.getByText('The XP ledger could not be read.')).toBeVisible();
  const after = await words(page);
  console.log('sheet:', JSON.stringify(difference(before, after)));
  expect(difference(before, after).added).toEqual(['The XP ledger could not be read.']);
  await expect(page.getByText('Stat points', { exact: true })).toHaveCount(0);
  await expect(page.getByText('Maturation', { exact: true })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('sheet-2-tab-left-open.png') });
});

test('the sheet: a former player who opens it is offered no owner page', async ({
  page,
}, testInfo) => {
  await serve(page, {
    '/api/roster/entries/mine/': { status: 200, json: [] },
    [`/api/character-sheets/${SHEET_ID}/`]: { status: 200, json: { ...SHEET, can_edit: false } },
  });
  await openSheet(page);
  await expect(sections(page)).toHaveText([
    'Sheet',
    'Physical',
    'Ties',
    'Distinctions',
    'Magic',
    'Gallery',
  ]);
  await expect(page.getByText(/could not|not found/i)).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('sheet-3-former-player.png') });
});

test('a tale: a refused telling adds the refusal and nothing else', async ({ page }, testInfo) => {
  const writes = await serve(page, {
    [`/api/personas/${PERSONA_ID}/spread/`]: {
      status: 403,
      json: { detail: 'You are not a participant in that scene.' },
    },
  });
  await page.setViewportSize({ width: 1280, height: 1100 });
  await reachReadySession(page);
  // Moves to the sheet inside the page, so the tab stays in the scene.
  await page.evaluate((path) => {
    window.history.pushState({}, '', path);
    window.dispatchEvent(new PopStateEvent('popstate'));
  }, `/characters/${ENTRY_ID}`);
  await sections(page).filter({ hasText: 'Ties' }).click();
  await page.getByRole('button', { name: 'Spread a Tale' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Tale to spread').click();
  await page.getByRole('option', { name: 'The Lamps of Harbor Row' }).click();
  await dialog.getByLabel('How you tell it').fill('She lit every lamp on the row.');
  const before = await words(page);

  await dialog.getByRole('button', { name: 'Tell the tale' }).click();
  await expect(dialog.getByText('You are not a participant in that scene.')).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Tell the tale' })).toBeEnabled();
  const after = await words(page);
  console.log('tale:', JSON.stringify(difference(before, after)));
  expect(difference(before, after)).toEqual({
    added: ['You are not a participant in that scene.'],
    gone: [],
  });
  const told = writes.filter((write) => write.path.endsWith('/spread/'));
  expect(told).toHaveLength(1);
  expect(told[0].body).not.toHaveProperty('requester_account_id');
  await page.screenshot({ path: testInfo.outputPath('tale-refused.png') });
});
