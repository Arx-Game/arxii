import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect, type Locator, type Page, type Route } from '@playwright/test';
import {
  CHARACTER,
  executeActionFrames,
  mockRestRoutes,
  reachReadySession,
} from '../support/gameHarness';

/**
 * Review evidence for #5381, demo screens 4 and 5, and the Rest, Sleep and Wake controls,
 * on the production bundle with every `/api/**` call answered by fixtures shaped like the
 * serializers.
 *
 * Screen 4: Kathryn's own sheet. Likes, struggles and one numbered list of goals, each
 * entry with who can see it; "Taking the bait" opened on its record of uses (the scene,
 * the roll and its result, the goal the same roll named, the player's note) and its
 * journal; a hidden struggle folded under it. Screen 5: the same sheet as another player
 * reads it, which is the "Known for" list the server sends and nothing else. The entries
 * are the approved demo's own, so the pictures can be laid beside it.
 *
 * The spec asserts that a rule reaches the page (a colour, a border or a face the browser
 * computed), never that a class name is in the markup, and that what the page sends is
 * what the server takes. Run it with an output folder of its own, so the pictures of the
 * other review specs are not cleared:
 * `pnpm exec playwright test e2e/evidence/sheet-5381.spec.ts --output <a scratch folder>`.
 */
const here = path.dirname(fileURLToPath(import.meta.url));
const shot = (name: string) => path.join(here, '..', '..', 'test-results', 'sheet-5381', name);

const ENTRY_ID = 1;
const SHEET_ID = 20;

const PRIVATE = {
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
};
const WELL_KNOWN = {
  visibility: 'public',
  is_shareable: false,
  public_reach: 'well_known',
  secret_level: null,
};
const RUMOR = { visibility: 'public', is_shareable: false, public_reach: 'rumor', secret_level: 1 };
const STAMPS = { created_at: '2026-11-01T00:00:00Z', updated_at: '2026-11-01T00:00:00Z' };

// `QuirkSerializer` rows: the demo's own entries.
const QUIRKS = [
  {
    id: 11,
    kind: 'like',
    name: 'Risking herself',
    description: 'An absolute daredevil who loves going all out.',
    status: 'active',
    ...WELL_KNOWN,
    ...STAMPS,
  },
  {
    id: 12,
    kind: 'like',
    name: 'A crowd watching',
    description: 'She is at her best with an audience.',
    status: 'active',
    ...WELL_KNOWN,
    ...STAMPS,
  },
  {
    id: 13,
    kind: 'struggle',
    name: 'Taking the bait',
    description: 'Challenge her and she will rise to it, whatever it costs.',
    status: 'active',
    ...RUMOR,
    ...STAMPS,
  },
  {
    id: 14,
    kind: 'struggle',
    name: 'Being told to wait',
    description: '',
    status: 'hidden',
    ...PRIVATE,
    ...STAMPS,
  },
];

// `CharacterGoalSerializer` rows inside `goals_payload`.
const GOALS = {
  goals: [
    {
      id: 3,
      title: 'Win the summer tourney',
      description:
        'The lists open at midsummer. She means to ride in them, and to be the name the court carries home.',
      ordinal: 1,
      points: 10,
      status: 'active',
      ...PRIVATE,
      completed_at: null,
      updated_at: '2026-11-01T00:00:00Z',
    },
    {
      id: 4,
      title: 'Pay the debt',
      description: '',
      ordinal: 2,
      points: 6,
      status: 'completed',
      ...PRIVATE,
      completed_at: '2026-11-20T00:00:00Z',
      updated_at: '2026-11-20T00:00:00Z',
    },
  ],
  points_used: 10,
  points_total: 30,
  points_remaining: 20,
  point_limit: 30,
};

// `TaggedCheckSerializer` rows: the three uses the demo lists under "Taking the bait".
const usedOn = (over: Record<string, unknown>) => ({
  goal: null,
  goal_title: null,
  quirk: 13,
  quirk_name: 'Taking the bait',
  quirk_kind: 'struggle',
  interaction: 500,
  scene_id: 8,
  scene_name: 'The Gilded Hart',
  check_name: 'Intimidation',
  outcome_name: 'Failure',
  success_level: -1,
  goal_bonus: 0,
  reverie_spent: false,
  note: '',
  ...over,
});
const RECORD = [
  usedOn({
    id: 91,
    goal: 3,
    goal_title: 'Win the summer tourney',
    goal_bonus: 10,
    note: 'Called a coward by a man twice her size. Accepted the duel before he finished the sentence.',
    created_at: '2026-11-26T20:00:00Z',
  }),
  usedOn({
    id: 92,
    interaction: 480,
    scene_id: 7,
    scene_name: 'A wager at the docks',
    check_name: 'Composure',
    outcome_name: 'Success',
    success_level: 1,
    note: 'Walked away from a bet. Hated it.',
    created_at: '2026-11-19T20:00:00Z',
  }),
  usedOn({
    id: 93,
    interaction: 460,
    scene_id: 6,
    scene_name: 'Training yard',
    check_name: null,
    outcome_name: null,
    success_level: null,
    created_at: '2026-11-12T20:00:00Z',
  }),
];

// One `QuirkJournalSerializer` row: a like or a struggle is written about as a goal is.
const JOURNAL = [
  {
    id: 300,
    quirk: 13,
    quirk_name: 'Taking the bait',
    quirk_kind: 'struggle',
    title: 'After the Gilded Hart',
    content:
      'He knew exactly what he was doing and so did she. She took the duel anyway, and would again.',
    is_public: false,
    xp_awarded: 1,
    created_at: '2026-11-27T09:00:00Z',
  },
];

// One `GoalJournalSerializer` row, for the goal opened on its record and its journal.
const GOAL_JOURNAL = [
  {
    id: 301,
    goal: 3,
    goal_title: 'Win the summer tourney',
    title: 'Entering the lists',
    content: 'The herald took her name for the second day. She is in.',
    is_public: false,
    xp_awarded: 1,
    created_at: '2026-11-28T09:00:00Z',
  },
];

// `KnownForEntry` rows: what the server sends another player. The rumor is not among them.
const KNOWN_FOR = [
  {
    entry_kind: 'like',
    id: 11,
    name: 'Risking herself',
    description: 'An absolute daredevil who loves going all out.',
    public_reach: 'well_known',
  },
  {
    entry_kind: 'like',
    id: 12,
    name: 'A crowd watching',
    description: 'She is at her best with an audience.',
    public_reach: 'well_known',
  },
];

const MINE = {
  id: ENTRY_ID,
  name: 'Kathryn mar Katta',
  character_id: SHEET_ID,
  profile_picture_url: null,
  primary_persona_id: 9,
  active_persona_id: 9,
  unread_narrative_count: 0,
  lifecycle_state: 'ALIVE',
  roster_type: 'Active',
  character_type: 'PC',
};

const ENTRY = {
  id: ENTRY_ID,
  character: { id: SHEET_ID, name: 'Kathryn mar Katta', galleries: [] },
  profile_picture: null,
  tenures: [],
  can_apply: false,
  fullname: 'Kathryn mar Katta',
  quote: '',
  description: '',
  creation_provenance: 'player',
  creation_provenance_display: 'Player-created',
  created_for_table_name: null,
};

/** A `CharacterSheetPayload` as the owner gets it (every entry) or as another player does. */
function sheetPayload(owner: boolean) {
  return {
    id: SHEET_ID,
    can_edit: owner,
    staff_edit: null,
    identity: {
      name: 'Kathryn mar Katta',
      fullname: 'Kathryn mar Katta',
      concept: 'PLACEHOLDER concept line.',
      quote: '',
      age: 24,
      birthday: null,
      chronological_age: null,
      biological_age: null,
      withered_years: null,
      gender: { id: 1, name: 'Woman' },
      pronouns: { subject: 'she', object: 'her', possessive: 'hers' },
      species: { id: 2, name: 'Human' },
      heritage: null,
      beginnings: [{ id: 5, name: 'Nobility' }],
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
      height_band: 'Tall',
      build: null,
      description: '',
      form_traits: [],
      striking_features: [],
      unknown_lines: [],
    },
    stats: {},
    buffed_stats: {},
    bonuses: [],
    skills: [],
    path: null,
    distinctions: [],
    magic: null,
    story: { background: '', origin_story_state: 'NOT_STARTED', origin_slots: [] },
    actor_sheet: { enemy_public_line: '', enemy: null, introductions: [] },
    goals: owner
      ? GOALS.goals.map(({ completed_at: _completed, updated_at: _updated, ...goal }) => goal)
      : [],
    quirks: owner
      ? QUIRKS.map(({ created_at: _created, updated_at: _updated, ...row }) => row)
      : [],
    known_for: owner ? [] : KNOWN_FOR,
    beats: [],
    personas: [],
    theming: {},
    profile_picture: null,
    viewer_is_friend: false,
    current_residence: null,
    looks: [],
    plate_ink: 'ember',
    worn: [],
    natural_weapons: [],
    combat_style: null,
    mentors: [],
    domains: [],
    keyring: [],
    standing: { memberships: [], reputations: [] },
    covenants: [],
    ties: [],
    ties_ap_this_week: owner ? 0 : null,
    secrets: [],
  };
}

interface Sent {
  method: string;
  path: string;
  /** The character the address names, `?character_sheet=` (#5593). */
  character: string | null;
  body: unknown;
}

const PAGE = (results: unknown[], count = results.length) => ({
  count,
  next: null,
  previous: null,
  results,
});

/** Opens the sheet as its own player or as another, and records every write. */
async function openSheet(
  page: Page,
  options: { owner: boolean; theme: 'light' | 'dark'; width: number }
): Promise<Sent[]> {
  const writes: Sent[] = [];
  const quirks = structuredClone(QUIRKS);
  const record = structuredClone(RECORD);
  await page.addInitScript((value) => window.localStorage.setItem('theme', value), options.theme);
  await page.setViewportSize({ width: options.width, height: 900 });
  await page.route('**/api/**', async (route: Route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    const method = route.request().method();
    const character = url.searchParams.get('character_sheet');
    const body: unknown = method === 'GET' ? undefined : route.request().postDataJSON();
    if (method !== 'GET') writes.push({ method, path: p, character, body });

    if (p === '/api/user/') {
      return route.fulfill({
        json: {
          id: 1,
          username: 'walk-e2e',
          display_name: 'Walk E2E',
          email: '',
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
      });
    }
    if (p === '/api/roster/entries/mine/') {
      return route.fulfill({ json: options.owner ? [MINE] : [] });
    }
    if (p === `/api/roster/entries/${ENTRY_ID}/`) return route.fulfill({ json: ENTRY });
    if (p === `/api/character-sheets/${SHEET_ID}/`) {
      return route.fulfill({ json: sheetPayload(options.owner) });
    }
    // The owner's own endpoints; another player's page must never ask for them.
    if (p === '/api/quirks/my-quirks/') return route.fulfill({ json: { quirks } });
    const quirkPath = /^\/api\/quirks\/my-quirks\/(\d+)\/$/.exec(p);
    if (quirkPath && method === 'PATCH') {
      const row = quirks.find((candidate) => candidate.id === Number(quirkPath[1]));
      Object.assign(row ?? {}, body);
      return route.fulfill({ json: row });
    }
    if (p === '/api/goals/my-goals/') return route.fulfill({ json: GOALS });
    if (p === '/api/quirks/tagged-checks/') {
      const quirk = url.searchParams.get('quirk');
      // The one use that named the goal Win the summer tourney.
      if (url.searchParams.get('goal') === '3') return route.fulfill({ json: PAGE([record[0]]) });
      if (quirk === '13') return route.fulfill({ json: PAGE(record) });
      // The hidden struggle's four uses: the row reads the count alone.
      if (quirk === '14') return route.fulfill({ json: PAGE([], 4) });
      return route.fulfill({ json: PAGE([]) });
    }
    const usePath = /^\/api\/quirks\/tagged-checks\/(\d+)\/$/.exec(p);
    if (usePath && method === 'PATCH') {
      const row = record.find((candidate) => candidate.id === Number(usePath[1]));
      Object.assign(row ?? {}, body);
      return route.fulfill({ json: row });
    }
    if (p === '/api/quirks/journals/') {
      return route.fulfill({
        json: PAGE(url.searchParams.get('quirk') === '13' ? JOURNAL : []),
      });
    }
    if (p === '/api/goals/journals/') {
      return route.fulfill({ json: url.searchParams.get('goal') === '3' ? GOAL_JOURNAL : [] });
    }
    if (
      p === '/api/personas/' ||
      p === '/api/journals/entries/' ||
      p === '/api/narrative/my-messages/'
    ) {
      return route.fulfill({ json: PAGE([]) });
    }
    if (p === '/api/roster/mail/unread-count/') return route.fulfill({ json: { count: 0 } });
    if (p.startsWith('/api/vitals/')) {
      return route.fulfill({ status: 404, json: { detail: 'Not provided by this fixture.' } });
    }
    if (method === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ status: 404, json: { detail: 'Not provided by this fixture.' } });
  });
  await page.goto(`/characters/${ENTRY_ID}`);
  return writes;
}

const styleOf = (locator: Locator, property: string) =>
  locator.first().evaluate((el, name) => getComputedStyle(el).getPropertyValue(name), property);

/**
 * The contrast (WCAG) of `ink`'s text colour against the ground `ground` paints, each read
 * as the browser computed it and drawn to a pixel, so a colour written as `color-mix()` is
 * measured as it is shown. Returns both colours as `rgb` and the ratio.
 */
async function contrastOf(ink: Locator, ground: Locator) {
  const computed = async (locator: Locator, property: string) =>
    locator.first().evaluate((el, name) => getComputedStyle(el).getPropertyValue(name), property);
  const inkCss = await computed(ink, 'color');
  const groundCss = await computed(ground, 'background-color');
  return ink.page().evaluate(
    ([inkValue, groundValue]) => {
      const pixel = (css: string): [number, number, number] => {
        const canvas = document.createElement('canvas');
        canvas.width = 1;
        canvas.height = 1;
        const context = canvas.getContext('2d')!;
        context.fillStyle = '#123456';
        context.fillStyle = css;
        if (context.fillStyle === '#123456') throw new Error(`Unreadable colour: ${css}`);
        context.fillRect(0, 0, 1, 1);
        const data = context.getImageData(0, 0, 1, 1).data;
        return [data[0], data[1], data[2]];
      };
      const luminance = ([r, g, b]: [number, number, number]) => {
        const lin = (v: number) => {
          const c = v / 255;
          return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        };
        return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
      };
      const inkRgb = pixel(inkValue);
      const groundRgb = pixel(groundValue);
      const [light, dark] = [luminance(inkRgb), luminance(groundRgb)].sort((a, b) => b - a);
      return {
        ink: `rgb(${inkRgb.join(', ')})`,
        ground: `rgb(${groundRgb.join(', ')})`,
        ratio: (light + 0.05) / (dark + 0.05),
      };
    },
    [inkCss, groundCss]
  );
}

async function expectNoSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth
  );
  expect(overflow).toBeLessThanOrEqual(0);
}

test.describe("Likes, struggles and goals on the player's own sheet (#5381)", () => {
  for (const at of [
    { theme: 'light', width: 1366 },
    { theme: 'dark', width: 1366 },
    { theme: 'light', width: 390 },
  ] as const) {
    test(`${at.theme} at ${at.width}px: an entry opened on its record and its journal`, async ({
      page,
    }) => {
      const errors: string[] = [];
      page.on('pageerror', (error) => errors.push(error.message));
      const writes = await openSheet(page, { owner: true, ...at });

      const own = page.getByRole('region', { name: 'Private sheet' });
      const likes = own.getByRole('region', { name: 'Likes' });
      const struggles = own.getByRole('region', { name: 'Struggles' });
      const goals = own.getByRole('region', { name: 'Goals' });
      await expect(likes.getByRole('button', { name: 'Risking herself' })).toBeVisible({
        timeout: 15000,
      });
      // The owner's sheet has no "Known for" list: it lists every entry itself.
      await expect(page.getByRole('region', { name: 'Known for' })).toHaveCount(0);

      // One numbered goal list with the points active goals use out of the total; the
      // completed goal is listed apart and is not counted.
      await expect(goals.getByTestId('goal-points')).toHaveText('10 / 30');
      await expect(goals.getByRole('button', { name: '1. Win the summer tourney' })).toBeVisible();
      await expect(goals.getByRole('listitem', { name: 'Pay the debt' })).toContainText(
        'Completed'
      );

      // The hidden struggle is folded to its name and its uses, last in its section.
      const hidden = struggles.getByRole('group', { name: 'Being told to wait' });
      await expect(hidden).toContainText('Hidden. 4 uses.');
      await expect(hidden.getByRole('button', { name: 'Show' })).toBeVisible();

      // Open the struggle on its record: the scene it hangs on, the roll and its result,
      // the goal the same roll named, and the player's note under each use.
      const bait = struggles.getByRole('group', { name: 'Taking the bait' });
      await bait.getByRole('button', { name: 'Taking the bait' }).click();
      const uses = bait.getByRole('list', { name: 'Record' }).getByRole('listitem');
      await expect(uses).toHaveCount(3);
      await expect(uses.nth(0).getByRole('link', { name: 'The Gilded Hart' })).toHaveAttribute(
        'href',
        '/scenes/8'
      );
      await expect(uses.nth(0)).toContainText(
        'Intimidation: Failure with the goal Win the summer tourney'
      );
      await expect(uses.nth(1)).toContainText('Composure: Success');
      await expect(uses.nth(2)).toContainText('Training yard no roll');
      await expect(uses.nth(2)).toContainText('No note written.');
      // Its journal, and the door that writes in it.
      await expect(bait.getByRole('list', { name: 'Journal' })).toContainText(
        'After the Gilded Hart'
      );
      await expect(bait.getByRole('button', { name: 'Write an entry' })).toBeVisible();
      // What may be done with it: with a record on it, never Delete.
      await expect(bait.getByRole('button', { name: 'Edit', exact: true })).toBeVisible();
      await expect(bait.getByRole('button', { name: 'Hide' })).toBeVisible();
      await expect(bait.getByRole('button', { name: 'Make inactive' })).toBeVisible();
      await expect(bait.getByRole('button', { name: 'Delete' })).toHaveCount(0);

      // Rules reach the page. The pressed half of Private / Public is filled: its ground
      // is not its sibling's, and its ink is not the ink of the unpressed half.
      const pressed = bait.getByRole('button', { name: 'Public' });
      const unpressed = bait.getByRole('button', { name: 'Private' });
      expect(await styleOf(pressed, 'background-color')).not.toBe(
        await styleOf(unpressed, 'background-color')
      );
      expect(await styleOf(pressed, 'color')).not.toBe(await styleOf(unpressed, 'color'));
      // The two halves are one joined control inside a hairline frame.
      expect(
        await styleOf(bait.getByRole('group', { name: 'Visibility' }), 'border-top-width')
      ).toBe('1px');
      // An entry stands under a hairline, and a use under a dotted one.
      expect(await styleOf(bait, 'border-top-width')).toBe('1px');
      expect(await styleOf(uses, 'border-top-style')).toBe('dotted');
      expect(await styleOf(uses, 'display')).toBe('grid');
      // The day of a use is in the instrument face, not the reading face of its note.
      expect(await styleOf(uses.nth(0).locator('time'), 'font-family')).not.toBe(
        await styleOf(uses.nth(0).locator('p'), 'font-family')
      );
      // A hidden entry and an unwritten note are in the quiet italic.
      expect(await styleOf(hidden.getByText('Being told to wait'), 'font-style')).toBe('italic');
      expect(await styleOf(uses.nth(2).getByText('No note written.'), 'font-style')).toBe('italic');
      // A quiet door is text on a hairline, not a boxed button.
      const door = bait.getByRole('button', { name: 'Hide' });
      expect(await styleOf(door, 'border-bottom-width')).toBe('1px');
      expect(await styleOf(door, 'border-top-width')).toBe('0px');
      // The word on the door reads on the private sheet's ground: at least 4.5:1 in both
      // themes, measured from the colours the browser computed.
      const contrast = await contrastOf(door, own);
      test.info().annotations.push({
        type: 'door contrast',
        description: `${contrast.ink} on ${contrast.ground} is ${contrast.ratio.toFixed(2)}:1`,
      });
      expect(contrast.ratio).toBeGreaterThanOrEqual(4.5);
      await expectNoSidewaysScroll(page);

      await own.scrollIntoViewIfNeeded();
      await bait.scrollIntoViewIfNeeded();
      await page.screenshot({ path: shot(`own-entry-open-${at.theme}-${at.width}.png`) });
      await own.screenshot({ path: shot(`own-sheet-${at.theme}-${at.width}.png`) });
      await page.screenshot({
        path: shot(`own-page-${at.theme}-${at.width}.png`),
        fullPage: true,
      });

      // The player writes a note on the use that has none, and makes a like a rumor: each
      // goes to the character's own endpoint, named in the address.
      await uses.nth(2).getByRole('button', { name: 'Add a note' }).click();
      await uses.nth(2).getByRole('textbox', { name: 'Note' }).fill('Kept her temper. Barely.');
      await uses.nth(2).getByRole('button', { name: 'Save' }).click();
      await expect(uses.nth(2)).toContainText('Kept her temper. Barely.');
      await likes
        .getByRole('group', { name: 'Risking herself' })
        .getByRole('combobox', { name: 'How widely known' })
        .selectOption({ label: 'Rumor: Whispers' });
      await expect.poll(() => writes.length).toBe(2);
      expect(writes).toEqual([
        {
          method: 'PATCH',
          path: '/api/quirks/tagged-checks/93/',
          character: String(SHEET_ID),
          body: { note: 'Kept her temper. Barely.' },
        },
        {
          method: 'PATCH',
          path: '/api/quirks/my-quirks/11/',
          character: String(SHEET_ID),
          body: {
            visibility: 'public',
            is_shareable: false,
            public_reach: 'rumor',
            secret_level: 2,
          },
        },
      ]);
      expect(errors).toEqual([]);
    });
  }
});

test.describe('A goal opened, and an entry with no record about to be deleted (#5381)', () => {
  for (const at of [
    { theme: 'light', width: 1366 },
    { theme: 'dark', width: 1366 },
    { theme: 'light', width: 390 },
  ] as const) {
    test(`${at.theme} at ${at.width}px: a goal opened on its record and its journal`, async ({
      page,
    }) => {
      const writes = await openSheet(page, { owner: true, ...at });

      const own = page.getByRole('region', { name: 'Private sheet' });
      const goal = own
        .getByRole('region', { name: 'Goals' })
        .getByRole('listitem', { name: 'Win the summer tourney' });
      await goal
        .getByRole('button', { name: '1. Win the summer tourney' })
        .click({ timeout: 15000 });

      // The one use that named the goal, and the journal the goal has.
      const uses = goal.getByRole('list', { name: 'Record' }).getByRole('listitem');
      await expect(uses).toHaveCount(1);
      await expect(uses.first().getByRole('link', { name: 'The Gilded Hart' })).toBeVisible();
      await expect(goal.getByRole('list', { name: 'Journal' })).toContainText('Entering the lists');
      await expect(goal.getByRole('button', { name: 'Write an entry' })).toBeVisible();
      // With a record on it a goal is retired, never deleted.
      await expect(goal.getByRole('button', { name: 'Edit', exact: true })).toBeVisible();
      await expect(goal.getByRole('button', { name: 'Complete' })).toBeVisible();
      await expect(goal.getByRole('button', { name: 'Retire' })).toBeEnabled();
      await expect(goal.getByRole('button', { name: 'Delete' })).toHaveCount(0);
      // A rule reaches the page: the opened goal stands under a hairline.
      expect(await styleOf(goal, 'border-top-width')).toBe('1px');
      await expectNoSidewaysScroll(page);
      expect(writes).toEqual([]);

      await goal.scrollIntoViewIfNeeded();
      await page.screenshot({ path: shot(`own-goal-open-${at.theme}-${at.width}.png`) });
    });
  }

  for (const at of [
    { theme: 'light', width: 1366 },
    { theme: 'light', width: 390 },
  ] as const) {
    test(`${at.theme} at ${at.width}px: the delete confirmation of an entry with no record`, async ({
      page,
    }) => {
      const writes = await openSheet(page, { owner: true, ...at });

      const own = page.getByRole('region', { name: 'Private sheet' });
      const bare = own
        .getByRole('region', { name: 'Likes' })
        .getByRole('group', { name: 'A crowd watching' });
      await bare.getByRole('button', { name: 'A crowd watching' }).click({ timeout: 15000 });
      await expect(bare.getByRole('list', { name: 'Record' })).toHaveCount(0);

      // Nothing recorded and nothing written, so the server would delete it: the door asks
      // first, and a No leaves it as it was.
      await bare.getByRole('button', { name: 'Delete' }).click();
      const asking = bare.getByRole('group', { name: 'Delete' });
      await expect(asking).toContainText('Delete?');
      await expect(asking.getByRole('button', { name: 'Yes' })).toBeVisible();
      await expect(asking.getByRole('button', { name: 'No' })).toBeVisible();
      // A rule reaches the question: it is in the destructive ink, not the quiet door's.
      expect(await styleOf(asking, 'color')).not.toBe(
        await styleOf(bare.getByRole('button', { name: 'Hide' }), 'color')
      );
      expect(writes).toEqual([]);
      await expectNoSidewaysScroll(page);
      await bare.scrollIntoViewIfNeeded();
      await page.screenshot({ path: shot(`own-delete-confirm-${at.theme}-${at.width}.png`) });

      await asking.getByRole('button', { name: 'No' }).click();
      await expect(bare.getByRole('button', { name: 'Delete' })).toBeVisible();
      expect(writes).toEqual([]);
    });
  }
});

test.describe('The same sheet as another player reads it (#5381)', () => {
  for (const at of [
    { theme: 'light', width: 1366 },
    { theme: 'light', width: 390 },
    { theme: 'dark', width: 1366 },
  ] as const) {
    const { theme, width } = at;
    test(`${theme} at ${width}px: the Known for list, and nothing to work on`, async ({ page }) => {
      const asked: string[] = [];
      page.on('request', (request) => asked.push(new URL(request.url()).pathname));
      const writes = await openSheet(page, { owner: false, theme, width });

      const known = page.getByRole('region', { name: 'Known for' });
      await expect(known).toBeVisible({ timeout: 15000 });
      const rows = known.getByRole('listitem');
      // The server's list in the server's order; the rumor she has not learned is absent.
      await expect(rows).toHaveText([
        'Risking herselfWell knownAn absolute daredevil who loves going all out.',
        'A crowd watchingWell knownShe is at her best with an audience.',
      ]);
      await expect(page.getByText('Taking the bait')).toHaveCount(0);
      // No control, no private sheet, and none of the owner's endpoints asked.
      await expect(known.getByRole('button')).toHaveCount(0);
      await expect(known.getByRole('combobox')).toHaveCount(0);
      await expect(page.getByRole('region', { name: 'Private sheet' })).toHaveCount(0);
      expect(asked.filter((p) => p.startsWith('/api/quirks/'))).toEqual([]);
      expect(asked.filter((p) => p.startsWith('/api/goals/'))).toEqual([]);
      expect(writes).toEqual([]);

      // Rules reach the page: an entry stands under a hairline, how it is known is in
      // the instrument face and a quieter ink than the name, and the words under the name
      // are quieter than the name too.
      const first = rows.first();
      const name = first.getByText('Risking herself');
      const reach = first.getByText('Well known');
      expect(await styleOf(first, 'border-top-width')).toBe('1px');
      expect(await styleOf(reach, 'font-family')).not.toBe(await styleOf(name, 'font-family'));
      expect(await styleOf(reach, 'color')).not.toBe(await styleOf(name, 'color'));
      expect(await styleOf(first.locator('p'), 'color')).not.toBe(await styleOf(name, 'color'));
      expect(await styleOf(name, 'font-weight')).toBe('500');
      // The list keeps a reading measure on a wide screen.
      if (width === 1366) {
        const box = await known.boundingBox();
        expect(box?.width ?? 0).toBeLessThanOrEqual(44 * 16 + 1);
      }
      await expectNoSidewaysScroll(page);

      await known.scrollIntoViewIfNeeded();
      await known.screenshot({ path: shot(`known-for-${theme}-${width}.png`) });
      await page.screenshot({ path: shot(`known-for-page-${theme}-${width}.png`), fullPage: true });
    });
  }
});

test.describe('Rest, Sleep and Wake on the status panel (#5381)', () => {
  test("light at 1366px: Rest prints the server's cost, and the server's line is shown", async ({
    page,
  }) => {
    await page.addInitScript(() => window.localStorage.setItem('theme', 'light'));
    await mockRestRoutes(page);
    await page.route('**/api/**', async (route: Route) => {
      const p = new URL(route.request().url()).pathname;
      if (p === `/api/vitals/${CHARACTER.character_id}/`) {
        // `CharacterVitalsSerializer`, with a cost unlike the default so a number typed
        // into the page would show.
        await route.fulfill({
          json: {
            health: 80,
            max_health: 100,
            health_percentage: 0.8,
            wound_description: 'Bruised.',
            status: 'alive',
            fatigue: {
              physical: { current: 2, capacity: 10, percentage: 20, zone: 'fresh' },
              social: { current: 6, capacity: 10, percentage: 60, zone: 'tired' },
              mental: { current: 4, capacity: 10, percentage: 40, zone: 'strained' },
            },
            rest_ap_cost: 40,
            held_breath: [],
          },
        });
      } else if (p === `/api/action-points/${CHARACTER.character_id}/`) {
        await route.fulfill({ json: { current: 60, effective_maximum: 200, banked: 0 } });
      } else if (p === `/api/currency/purse/${CHARACTER.character_id}/`) {
        await route.fulfill({ json: { balance: 347 } });
      } else {
        await route.fallback();
      }
    });
    await page.setViewportSize({ width: 1366, height: 900 });
    const connections = await reachReadySession(page);

    await page.getByRole('button', { name: 'Status', exact: true }).click();
    const panel = page.getByTestId('status-panel');
    const fatigue = panel.getByRole('region', { name: 'Fatigue' });
    await expect(fatigue.getByRole('button', { name: 'Rest 40 AP' })).toBeVisible();
    await expect(fatigue.getByRole('button', { name: 'Sleep' })).toBeVisible();
    await expect(fatigue.getByRole('button', { name: 'Wake' })).toBeVisible();
    await expect(panel.getByText('10 AP')).toHaveCount(0);

    // Rest goes out for this tab's character over its socket, and the server's refusal is
    // shown as it wrote it.
    await fatigue.getByRole('button', { name: 'Rest 40 AP' }).click();
    await expect.poll(() => executeActionFrames(connections[0], 'rest').length).toBe(1);
    connections[0].route.send(
      JSON.stringify([
        'action_result',
        [],
        { success: false, message: 'You can only rest at home.', data: null },
      ])
    );
    const refusal = fatigue.getByRole('alert');
    await expect(refusal).toHaveText('You can only rest at home.');
    const refusalInk = await styleOf(refusal, 'color');
    await panel.screenshot({ path: shot('vitals-controls-refused-light-1366.png') });

    // Sleep, and the line for an outcome that is not a refusal.
    await fatigue.getByRole('button', { name: 'Sleep' }).click();
    await expect.poll(() => executeActionFrames(connections[0], 'sleep').length).toBe(1);
    connections[0].route.send(
      JSON.stringify([
        'action_result',
        [],
        { success: true, message: 'You drift into sleep...', data: null },
      ])
    );
    const line = fatigue.getByRole('status');
    await expect(line).toHaveText('You drift into sleep...');
    // A rule reaches each line: a refusal is not printed in the ink of an ordinary line.
    const cost = fatigue.getByRole('button', { name: 'Rest 40 AP' }).locator('span');
    expect(await styleOf(line, 'color')).toBe(await styleOf(cost, 'color'));
    expect(await styleOf(line, 'color')).not.toBe(refusalInk);
    await panel.screenshot({ path: shot('vitals-controls-light-1366.png') });
    await page.screenshot({ path: shot('vitals-page-light-1366.png') });
  });
});
