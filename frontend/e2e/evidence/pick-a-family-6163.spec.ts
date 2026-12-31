import { test, expect, type Page, type Route } from '@playwright/test';
import { COPY, TAKEN_IN, mockCg, type Family, type Seats } from './fixtures/cgLineage';
import { TEMPLATE } from './fixtures/definer';

/**
 * Pictures for #6163, on the production bundle with every `/api/**` call answered by
 * fixtures shaped like the serializers. Every name here is made up.
 *
 * The Lineage stage opens on "Pick a Family": the realm's lands as cards from its top rung
 * down, each under the land it is sworn to, a house's name and its characters on its card,
 * and the free lands counted. "Join" leads to the house's tree and places; "Customize" takes
 * a free land, or one of a county's unnamed baronies, and opens the house builder at the
 * house's name. A name with words is a link to them; a name without is plain.
 */
const PARAGRAPH =
  "Noble houses may have family members left intentionally undefined in order to allow OCs to apply in as a sibling, cousin, etc. Available slots will show in 'Characters' for a house. Entire noble houses can be created to replace placeholder houses that have been left so far undefined, and will be marked as 'Available'.";

const BORN = {
  ...TAKEN_IN,
  id: 192,
  name: 'Born to a house',
  allows_name_family: false,
  parentage: 'known' as const,
  parentage_note: '',
};
const NOBLE = { id: 2, name: 'Noble', styles_as_house: true };
const house = (id: number, name: string, over: Partial<Family>): Family => ({
  id,
  name,
  kind: NOBLE,
  influence: 0,
  standing: null,
  description: '',
  born_particle: 'ap',
  taken_in_particle: 'ap',
  inherited: { facets: [], features: [], liege_name: '' },
  has_open_seat: false,
  available_characters: 0,
  house_description: '',
  ...over,
});
const ASHBY = house(71, 'Ashby', {
  description: 'Lords of the high moor, first under the Quill crown.',
  house_description:
    'The Ashby have held the moor since the first frost.\n\nTheir hall keeps one fire lit through every winter.',
  has_open_seat: true,
  available_characters: 2,
});
const OLLANDER = house(72, 'Ollander', {});
const VELL = house(73, 'Vell', {
  description: 'PLACEHOLDER: a line to come',
  has_open_seat: true,
  available_characters: 1,
});
const THISTLECOMBE = house(74, 'Thistlecombe', { has_open_seat: true, available_characters: 1 });

const ASHBY_SEATS: Seats = {
  head_name: 'Orrin',
  slots: [
    {
      id: 81,
      name: 'Maren',
      name_locked: true,
      description: '',
      age_min: null,
      age_max: null,
      allowed_genders: [],
      family: ASHBY.id,
      head_relation: 'child',
    },
  ],
  pools: [
    {
      id: 82,
      family: ASHBY.id,
      description: 'A cousin of the moor',
      count_remaining: 1,
      age_min: null,
      age_max: null,
      allowed_genders: [],
      parent_names: [],
    },
  ],
};

const node = (id: number, name: string) => ({
  id,
  family_id: ASHBY.id,
  name,
  full_name: `${name} ap Ashby`,
  short_name: name,
  tier: 'standing',
  is_deceased: false,
  is_appable: false,
  sheet_id: null,
  roster_entry_id: null,
  gender: '',
  age: null,
  description: '',
});
const ASHBY_TREE = {
  family: { ...ASHBY, is_playable: true, origin_realm: null },
  house: null,
  realm_name: 'Quill',
  nodes: [node(91, 'Orrin'), node(92, 'Tamsin'), node(93, 'Maren')],
  parentage: [
    { child_id: 93, parent_id: 91, kind: 'biological', is_true: true, via_secret: false },
    { child_id: 93, parent_id: 92, kind: 'biological', is_true: true, via_secret: false },
  ],
  unions: [{ id: 1, kind: 'Marriage', member_ids: [91, 92], ended: false }],
};

const REALM_ID = 70;
const REALM = {
  id: REALM_ID,
  name: 'Quill',
  formal_name: 'The Quill Empire',
  default_tithe_pct: 10,
  unclaimed_by_tier: {},
};

type Row = Record<string, unknown> & { title_id: number };
function land(title_id: number, name: string, tier: string, over: Partial<Row> = {}): Row {
  return {
    title_id,
    name,
    is_defined: name !== '',
    tier,
    level: 0,
    parent_title_id: null,
    house_id: null,
    house_name: '',
    state: 'Unclaimed',
    is_seat_of: '',
    sworn_to: '',
    sworn_to_house_id: null,
    sworn_to_title_id: null,
    demesne: 0,
    vassals: 0,
    population: 0,
    claimable: false,
    seat_domain_id: null,
    comes_with: '',
    chain_top_id: title_id,
    claimant_name: '',
    family_id: null,
    land_line: '',
    land_text: '',
    ...over,
  };
}
const held = (houseId: number, family: Family) => ({
  house_id: houseId,
  house_name: family.name,
  family_id: family.id,
  state: 'Held',
});
const CORROW = 705;
const BARONY_ONE = 707;
const ROWS = [
  land(700, 'Quill', 'empire', {
    ...held(1, ASHBY),
    land_line: 'An empire of reed and parchment.',
    land_text: 'The Quill Empire runs from the moor to the salt flats.',
  }),
  land(701, 'Fenmark', 'kingdom', { parent_title_id: 700, ...held(2, OLLANDER) }),
  land(702, 'Verdance', 'kingdom', { parent_title_id: 700 }),
  land(703, 'Brightwater', 'duchy', { parent_title_id: 701 }),
  land(704, 'Harrowgate', 'duchy', { parent_title_id: 701, ...held(2, OLLANDER) }),
  land(CORROW, 'Corrow', 'county', {
    parent_title_id: 703,
    claimable: true,
    land_line: 'Reed beds and herons.',
    land_text: 'A wet county of reed beds, herons and long memories.',
  }),
  land(706, 'Dunmere', 'county', { parent_title_id: 703, ...held(3, VELL) }),
  land(BARONY_ONE, '', 'barony', { parent_title_id: CORROW, claimable: true }),
  land(708, '', 'barony', { parent_title_id: CORROW, claimable: true }),
  land(709, 'Sallowmere', 'duchy', { parent_title_id: 702 }),
  land(710, 'Pike', 'county', { parent_title_id: 709, claimable: true }),
];
const CHARTER_FOR = (id: number, name: string, tier: string) => ({
  id,
  name,
  tier,
  realm_name: 'Quill',
  seat_domain_name: '',
  templates: [
    {
      ...TEMPLATE,
      id: 960,
      name: 'Charter of the Quill',
      charter_questions: [],
      features: [],
      default_succession_law: null,
    },
  ],
});
const TITLES = [
  CHARTER_FOR(CORROW, 'Corrow', 'county'),
  CHARTER_FOR(BARONY_ONE, '', 'barony'),
  CHARTER_FOR(708, '', 'barony'),
  CHARTER_FOR(710, 'Pike', 'county'),
];

/** Lineage on a noble draft in the Quill Empire, and the land saves it sends. */
async function openLineage(
  page: Page,
  help: Record<string, unknown> = {}
): Promise<{ errors: string[]; lands: unknown[] }> {
  await page.setViewportSize({ width: 1360, height: 1300 });
  const draft = await mockCg(page, BORN as typeof TAKEN_IN, {
    families: [ASHBY, OLLANDER, VELL, THISTLECOMBE],
    seats: { [ASHBY.id]: ASHBY_SEATS },
  });
  Object.assign(draft, {
    selected_area: { ...draft.selected_area, realm_id: REALM_ID, realm_name: 'Quill' },
    family_path: 'claimed',
    claimed_title: null,
  });
  const answers: Record<string, unknown> = {
    '/api/character-creation/explanations/': { ...COPY, family_overview_intro: PARAGRAPH },
    '/api/character-creation/origin-templates/': [BORN],
    '/api/character-creation/house-titles/': TITLES,
    '/api/almanach/realms/': { count: 1, next: null, previous: null, results: [REALM] },
    [`/api/almanach/realms/${REALM_ID}/ladder/`]: { rows: ROWS, unclaimed_by_tier: {} },
    [`/api/almanach/realms/${REALM_ID}/charter/`]: {
      succession_law: null,
      particle: { born: 'ap', taken_in: 'ap' },
      quiddity_prompt: '',
      capital_name: '',
    },
    [`/api/roster/families/${ASHBY.id}/tree/`]: ASHBY_TREE,
    ...help,
  };
  const lands: unknown[] = [];
  await page.route('**/api/**', async (route: Route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const body = request.method() === 'PATCH' ? request.postDataJSON() : null;
    if (body && 'claimed_title_id' in body) {
      // The server holds the land for the application and answers it on the draft.
      lands.push(body);
      Object.assign(draft, { family: null, claimed_title: body.claimed_title_id });
      await route.fulfill({ json: draft });
    } else if (answers[path] && request.method() === 'GET') {
      await route.fulfill({ json: answers[path] });
    } else {
      await route.fallback();
    }
  });
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/characters/create');
  await expect(page.getByRole('heading', { name: 'Pick a Family' })).toBeVisible();
  return { errors, lands };
}

const card = (page: Page, name: string) =>
  page.locator('.ho-card').filter({ has: page.getByRole('button', { name, exact: true }) });

test('the realm is drawn from its crown down, and a house is joined', async ({
  page,
}, testInfo) => {
  const { errors } = await openLineage(page);

  await expect(page.getByText(PARAGRAPH)).toBeVisible();
  // The empire on top, its kingdoms in columns, each kingdom's duchies under it.
  await expect(page.locator('.ho-top')).toContainText('Quill');
  const fenmark = page.locator('.ho-column').filter({ has: card(page, 'Fenmark') });
  await expect(fenmark).toContainText('Brightwater');
  await expect(fenmark).toContainText('Harrowgate');
  await expect(page.locator('.ho-column').filter({ has: card(page, 'Verdance') })).toContainText(
    'Sallowmere'
  );
  await expect(card(page, 'Quill')).toContainText('House Ashby');
  await expect(card(page, 'Quill')).toContainText('Characters: 2 available');
  // Corrow, its two unnamed baronies, and Pike.
  await expect(card(page, 'Quill')).toContainText('Vassal Houses: 4 available');
  await expect(card(page, 'Brightwater')).toContainText('No house yet');
  // A house with a character and no land on the ladder is listed under the cards.
  await expect(page.getByRole('button', { name: 'Join House Thistlecombe' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('1-pick-a-family.png'), fullPage: true });

  // A house's name with words: its short line on the mouse, its long text on a click.
  const ashby = page.getByRole('button', { name: 'House Ashby', exact: true });
  await ashby.hover();
  await expect(page.locator('.help-hover')).toContainText('Lords of the high moor');
  await page.screenshot({ path: testInfo.outputPath('2-a-name-under-the-mouse.png') });
  await ashby.click();
  const reading = page.locator('.ho-reading');
  await expect(reading).toContainText('The Ashby have held the moor since the first frost.');
  await expect(reading.getByRole('link', { name: 'House page' })).toHaveAttribute(
    'href',
    `/families/${ASHBY.id}`
  );
  // The mouse-over shuts while the house's own text is open below.
  await expect(page.locator('.help-hover')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('3-reading-a-house.png'), fullPage: true });
  // A name whose words are a placeholder is plain.
  await card(page, 'Brightwater').getByRole('button', { name: 'Brightwater' }).click();
  await expect(card(page, 'Dunmere')).toContainText('House Vell');
  await expect(page.getByRole('button', { name: 'House Vell' })).toHaveCount(0);
  // The house's text is shut now, and its mouse-over does not come back with no mouse on it.
  await expect(page.locator('.ho-reading')).toHaveCount(0);
  await page.waitForTimeout(500);
  await expect(page.locator('.help-hover')).toHaveCount(0);

  // Join: the house's family and its places. Two characters: one named, one pool place.
  await card(page, 'Quill').getByRole('button', { name: 'Quill' }).click();
  await page.getByRole('button', { name: 'Join House Ashby' }).click();
  const maren = page.getByRole('button', { name: /^Maren Child of Orrin/ });
  await expect(maren).toBeVisible();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
  await expect(page.getByRole('button', { name: /A cousin of the moor/ })).toBeVisible();
  await expect(page.getByTestId('kin-node').filter({ hasText: 'Tamsin' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Pick a Family', exact: true })).toBeVisible();
  await maren.click();
  await expect(maren).toHaveAttribute('aria-pressed', 'true');
  await page.screenshot({
    path: testInfo.outputPath('4-a-place-in-the-house.png'),
    fullPage: true,
  });

  expect(errors, errors.join('\n')).toEqual([]);
});

test('Customize on a free county opens the builder on that county', async ({ page }, testInfo) => {
  const { errors, lands } = await openLineage(page);

  await card(page, 'Brightwater').getByRole('button', { name: 'Brightwater' }).click();
  await card(page, 'Corrow').getByRole('button', { name: 'Corrow' }).click();
  await expect(card(page, 'Corrow')).toContainText('Available');
  await expect(page.locator('.ho-panel')).toContainText('Quill / Fenmark / Brightwater');
  await expect(page.locator('.ho-reading')).toContainText('long memories');
  await expect(card(page, 'Corrow')).toHaveCSS('box-shadow', /3px$/);
  await page.mouse.move(0, 0);
  await page.screenshot({ path: testInfo.outputPath('5-a-free-county.png'), fullPage: true });

  await page.getByRole('button', { name: 'Customize' }).click();
  await expect(page.locator('#definer-house-name')).toBeVisible();
  await expect(page.locator('.almanach')).toContainText('Corrow');
  // Customize sits under the cards; the builder opens at its top.
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
  expect(lands).toEqual([{ family_id: null, claimed_title_id: CORROW }]);
  await page.screenshot({ path: testInfo.outputPath('6-customize-corrow.png'), fullPage: true });

  // Another application takes Corrow while this one is away. The next load reads a ladder
  // without it, and the page is back at the overview.
  const held = ROWS.filter((row) => row.title_id !== CORROW && row.parent_title_id !== CORROW);
  await page.route(new RegExp(`/api/almanach/realms/${REALM_ID}/ladder/`), (route) =>
    route.fulfill({ json: { rows: held, unclaimed_by_tier: {} } })
  );
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Pick a Family' })).toBeVisible();
  await expect(page.locator('#definer-house-name')).toHaveCount(0);
  await card(page, 'Brightwater').getByRole('button', { name: 'Brightwater' }).click();
  await expect(page.getByRole('button', { name: 'Corrow', exact: true })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('6b-corrow-was-taken.png'), fullPage: true });

  expect(errors, errors.join('\n')).toEqual([]);
});

test("a county's unnamed baronies share one card, and Customize takes one", async ({
  page,
}, testInfo) => {
  const { errors, lands } = await openLineage(page);

  await card(page, 'Brightwater').getByRole('button', { name: 'Brightwater' }).click();
  await card(page, 'Corrow').getByRole('button', { name: 'Corrow' }).click();
  const barony = page.getByRole('button', { name: 'Barony', exact: true });
  await expect(barony).toHaveCount(1);
  await barony.click();
  // The picked card wears the ring; it fades in, so the picture waits for it.
  await expect(page.locator('.ho-card.picked')).toHaveCSS('box-shadow', /3px$/);
  await page.mouse.move(0, 0);
  await page.screenshot({ path: testInfo.outputPath('7-the-barony-card.png'), fullPage: true });

  await page.getByRole('button', { name: 'Customize' }).click();
  await expect(page.locator('#definer-house-name')).toBeVisible();
  expect(lands).toEqual([{ family_id: null, claimed_title_id: BARONY_ONE }]);
  await page.screenshot({ path: testInfo.outputPath('8-customize-a-barony.png'), fullPage: true });

  expect(errors, errors.join('\n')).toEqual([]);
});

test("a help word's mouse-over line does not come back after its entry is closed", async ({
  page,
}, testInfo) => {
  const entry = {
    id: 1,
    name: 'Pick a Family',
    category: 'General',
    aliases: [],
    hover_text: 'The houses of your realm.',
  };
  const { errors } = await openLineage(page, {
    '/api/help/entries/': { count: 1, next: null, previous: null, results: [entry] },
    '/api/help/entries/1/': { ...entry, text: 'Each card is a land and the house that holds it.' },
  });

  const word = page.getByRole('button', { name: 'Pick a Family', exact: true });
  await word.hover();
  await expect(page.locator('.help-hover')).toContainText('The houses of your realm.');
  await word.click();
  await expect(page.locator('.help-card')).toContainText('Each card is a land');
  await expect(page.locator('.help-hover')).toHaveCount(0);
  // The reader stays on the entry a moment, then closes it with the mouse on Close.
  await page.waitForTimeout(800);
  await page.locator('.help-close').click();
  await expect(page.locator('.help-card')).toHaveCount(0);
  await page.waitForTimeout(800);
  await expect(page.locator('.help-hover')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('9-a-help-word-after-close.png') });

  expect(errors, errors.join('\n')).toEqual([]);
});
