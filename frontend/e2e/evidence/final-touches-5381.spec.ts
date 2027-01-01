import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect, type Page, type Route } from '@playwright/test';
import { BEGINNING, CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';

/**
 * Review evidence for #5381, demo screen 1, on the production bundle with every
 * `/api/**` call answered by fixtures shaped like the serializers.
 *
 * Final Touches opens with the personality cards in one grid under three headings, an
 * advantage's price green and a disadvantage's red, then Likes, Struggles and Goals, each
 * entry Private or Public. The cards and the entries are the approved demo's own, so the
 * pictures can be laid beside it. The spec asserts that a rule reaches the page (a colour
 * the browser computed), never that a class name is in the markup.
 */
const here = path.dirname(fileURLToPath(import.meta.url));
const shot = (name: string) =>
  path.join(here, '..', '..', 'test-results', 'final-touches-5381', name);

const card = (offerId: number, name: string, cost: number) => ({
  offer_id: offerId,
  distinction_id: offerId,
  name,
  distinction_name: name,
  distinction_description: `${name}: a line of what the card means, long enough to wrap.`,
  player_line: name,
  chapter: 'personality',
  arrives_as: 'choice',
  opener_label: 'Personality',
  cost_per_rank: cost,
  max_rank: 1,
  is_locked: false,
  lock_reason: '',
  opener_key: '',
  first_look: false,
  held: false,
  effect_line: '',
  group: '',
  asks_figure_name: false,
  effects: [],
});

// The demo's grid, in the order the server sends it: advantages, neutral, disadvantages.
const ADVANTAGES: [string, number][] = [
  ['Alarmingly Ambitious', 5],
  ['Cleans Up Well', 5],
  ['Easygoing', 5],
  ['Extrovert', 5],
  ['Introvert', 5],
  ['Meticulous', 10],
  ['Patient', 5],
  ['Rapacious', 5],
  ['Real Winners Quit', 10],
  ['Secretive', 25],
  ['Somehow Always Spotless', 1],
  ['Tireless', 15],
  ['Voracious', 5],
];
const NEUTRAL: [string, number][] = [
  ['Abstemious', 0],
  ['Hedonistic', 0],
  ['Trusting', 0],
];
const DISADVANTAGES: [string, number][] = [
  ['Anger Issues', -15],
  ['Center of Attention', -10],
  ['Cynical', -5],
  ['Dangerously Overconfident', -15],
  ['High Functioning Addict', -5],
  ['Hubris', -10],
  ['Indolent', -15],
  ['Insufferably Smug', -10],
  ['Meek', -10],
  ['Melodramatic', -15],
  ['Oblivious', -15],
  ['Painfully Naive', -15],
  ['Paranoid', -10],
  ['Shameless', -10],
  ['Shy', -5],
  ['Somehow Always Broke', -50],
  ['Vainglorious', -10],
];
const CARDS = [...ADVANTAGES, ...NEUTRAL, ...DISADVANTAGES].map(([name, cost], i) =>
  card(700 + i, name, cost)
);
const held = (name: string) => {
  const offer = CARDS.find((c) => c.name === name)!;
  return {
    distinction_id: offer.distinction_id,
    distinction_name: name,
    distinction_slug: name.toLowerCase().replace(/ /g, '-'),
    category_slug: 'personality',
    rank: 1,
    cost: offer.cost_per_rank,
    notes: '',
    offer_ids: [offer.offer_id],
    sources: [],
    arrivals: ['choice'],
  };
};

const PRIVATE = {
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
};
const DRAFT_DATA = {
  life_loaded_for: BEGINNING.id,
  first_name: 'Kathryn',
  quirks: [
    {
      kind: 'like',
      name: 'Being admired',
      description: 'A room that turns to look when she enters it.',
      visibility: 'public',
      is_shareable: false,
      public_reach: 'well_known',
      secret_level: null,
    },
    {
      kind: 'struggle',
      name: 'The sight of the poor',
      description: 'She is uncomfortable around poor people and does not hide it well.',
      ...PRIVATE,
      is_shareable: true,
    },
    {
      kind: 'struggle',
      name: 'Cheap cloth and roughing it',
      description: 'Asked to wear poor clothing, she has a tantrum.',
      visibility: 'public',
      is_shareable: false,
      public_reach: 'rumor',
      secret_level: 1,
    },
    {
      kind: 'struggle',
      name: 'Flattery',
      description: 'She finds it hard not to be won over by it.',
      ...PRIVATE,
    },
  ],
  goals: [
    {
      title: "Keep the crown's favorites close",
      description:
        "The queen's circle decides who rises at court. Kathryn means to be useful to each of them before the summer ends, and to know which of them can be turned against the others.",
      points: 10,
      ...PRIVATE,
      is_shareable: true,
    },
    {
      title: 'Outshine her mother',
      description: '',
      points: 5,
      ...PRIVATE,
    },
  ],
};

interface Opened {
  saves: Record<string, unknown>[];
  chapters: string[];
}

/** Opens creation on Final Touches. Records every draft save and every chapter asked for. */
async function openFinalTouches(page: Page, theme: 'light' | 'dark'): Promise<Opened> {
  await page.addInitScript((value) => window.localStorage.setItem('theme', value), theme);
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  const saves: Record<string, unknown>[] = [];
  const chapters: string[] = [];
  draft.draft_data = structuredClone(DRAFT_DATA);
  draft.current_stage = 10;
  Object.assign(draft, {
    final_touches_cards: [],
    final_touches_prompts: [],
    organization_choices: [],
    crime_kinds: [],
    ic_month_names: Array.from({ length: 12 }, (_, i) => `Month ${i + 1}`),
  });
  await page.route('**/api/**', async (route: Route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    const method = route.request().method();
    if (p === `/api/character-creation/drafts/${DRAFT_ID}/offers/`) {
      const chapter = url.searchParams.get('chapter') ?? '';
      chapters.push(chapter);
      await route.fulfill({
        json: { offers: chapter === 'personality' ? CARDS : [], terms: [], glimpse_cards: [] },
      });
    } else if (p === `/api/distinctions/drafts/${DRAFT_ID}/distinctions/` && method === 'GET') {
      await route.fulfill({ json: [held('Melodramatic'), held('Vainglorious')] });
    } else if (p === `/api/character-creation/drafts/${DRAFT_ID}/` && method === 'PATCH') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      saves.push(body);
      Object.assign(
        draft.draft_data as Record<string, unknown>,
        (body.draft_data as Record<string, unknown> | undefined) ?? {}
      );
      if (typeof body.current_stage === 'number') draft.current_stage = body.current_stage;
      await route.fulfill({ json: draft });
    } else {
      await route.fallback();
    }
  });
  await page.goto('/characters/create');
  return { saves, chapters };
}

const colorOf = (page: Page, selector: string) =>
  page
    .locator(selector)
    .first()
    .evaluate((el) => getComputedStyle(el).color);

test.describe('Final Touches: the personality grid, likes, struggles and goals (#5381)', () => {
  for (const theme of ['light', 'dark'] as const) {
    for (const at of [
      { width: 1366, height: 900 },
      { width: 390, height: 844 },
      { width: 2560, height: 1300 },
    ]) {
      test(`${theme} at ${at.width}px: the grid under three headings, then the entries`, async ({
        page,
      }) => {
        await page.setViewportSize(at);
        const { chapters } = await openFinalTouches(page, theme);
        const personality = page.getByRole('heading', { name: 'Personality', exact: true });
        await expect(personality).toBeVisible({ timeout: 15000 });

        // No question, and no chapter the server retired.
        await expect(page.getByLabel('What would you never do?')).toHaveCount(0);
        expect(chapters).toContain('personality');
        expect(chapters).not.toContain('actors_sheet');
        expect(chapters).not.toContain('identity');

        // Three headings in order, every card on the page, none folded away.
        await expect(page.locator('.interview .group-h')).toHaveText([
          'Advantages',
          'Neutral',
          'Disadvantages',
        ]);
        await expect(page.locator('.interview .personality .stance')).toHaveCount(CARDS.length);

        // A rule reaches each price: the two tones are two different colours, and
        // neither is the ink the card's text is printed in.
        const advantage = await colorOf(page, '.interview .stance .price .advantage');
        const disadvantage = await colorOf(page, '.interview .stance .price .disadvantage');
        const ink = await colorOf(page, '.interview .stance .g');
        expect(advantage).not.toBe(disadvantage);
        expect(advantage).not.toBe(ink);
        expect(disadvantage).not.toBe(ink);
        // The legend's two words wear the same two colours.
        expect(await colorOf(page, '.interview .legend .advantage')).toBe(advantage);
        expect(await colorOf(page, '.interview .legend .disadvantage')).toBe(disadvantage);

        // The sections run Personality, Likes, Struggles, Goals.
        const order = await page
          .locator('.interview h2.section-h')
          .evaluateAll((headings) => headings.map((h) => h.firstChild?.textContent?.trim()));
        expect(order.slice(0, 4)).toEqual(['Personality', 'Likes', 'Struggles', 'Goals']);
        await expect(page.getByRole('heading', { name: /^Goals/ })).toContainText(
          '15 / 30 goal points'
        );
        // The goals are one numbered list with one add button: no short term and long
        // term groups (the owner's ruling of 2026-12-06).
        await expect(page.getByLabel('Goal 1')).toHaveValue("Keep the crown's favorites close");
        await expect(page.getByLabel('Goal 2')).toHaveValue('Outshine her mother');
        await expect(page.getByRole('button', { name: 'Add goal' })).toHaveCount(1);
        await expect(page.getByText('Short term goals')).toHaveCount(0);
        await expect(page.getByText('Long term goals')).toHaveCount(0);

        // The page does not scroll sideways.
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth
        );
        expect(overflow).toBeLessThanOrEqual(0);

        await personality.scrollIntoViewIfNeeded();
        await page.screenshot({ path: shot(`grid-${theme}-${at.width}.png`) });
        await page.getByRole('heading', { name: 'Likes', exact: true }).scrollIntoViewIfNeeded();
        await page.screenshot({ path: shot(`entries-${theme}-${at.width}.png`) });
        await page.getByRole('heading', { name: /^Goals/ }).scrollIntoViewIfNeeded();
        await page.screenshot({ path: shot(`goals-${theme}-${at.width}.png`) });
        await page.screenshot({ path: shot(`page-${theme}-${at.width}.png`), fullPage: true });
      });
    }
  }

  test('an entry is written, made a rumor and saved with the stage', async ({ page }) => {
    await page.setViewportSize({ width: 1366, height: 900 });
    const { saves } = await openFinalTouches(page, 'light');
    await expect(page.getByRole('heading', { name: 'Likes', exact: true })).toBeVisible({
      timeout: 15000,
    });

    // The pressed half of Private / Public is filled: its ground is not its sibling's.
    const like = page.getByRole('group', { name: 'Like 1' });
    const ground = (name: string) =>
      like.getByRole('button', { name }).evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(await ground('Public')).not.toBe(await ground('Private'));

    await page.getByRole('button', { name: 'Add like' }).click();
    const added = page.getByRole('group', { name: 'Like 2' });
    await added.getByRole('textbox', { name: 'Name' }).fill('A crowd watching');
    await added.getByRole('textbox', { name: 'Description' }).fill('She is at her best then.');
    await expect(added.getByRole('button', { name: 'Shareable' })).toBeVisible();
    await added.getByRole('button', { name: 'Public' }).click();
    const known = added.getByRole('combobox', { name: 'How widely known' });
    await expect(known.locator('option')).toHaveText([
      'Rumor: Uncommon Knowledge',
      'Rumor: Whispers',
      'Rumor: Carefully Kept',
      'Rumor: Dangerous Secret',
      'Well known',
    ]);
    await known.selectOption({ label: 'Rumor: Whispers' });
    await added.scrollIntoViewIfNeeded();
    await page.screenshot({ path: shot('entry-written-light-1366.png') });

    // The page saves the stage when a field is left and again on Next, so the last save
    // is the one that holds the finished entry.
    await page.getByRole('button', { name: 'Next: Review' }).click();
    const lastSent = () =>
      saves.filter((s) => 'draft_data' in s).at(-1)?.draft_data as
        { quirks?: Record<string, unknown>[] } | undefined;
    await expect
      .poll(() => lastSent()?.quirks?.find((quirk) => quirk.name === 'A crowd watching'))
      .toEqual({
        kind: 'like',
        name: 'A crowd watching',
        description: 'She is at her best then.',
        visibility: 'public',
        is_shareable: false,
        public_reach: 'rumor',
        secret_level: 2,
      });
    expect(lastSent()).not.toHaveProperty('never_do');
    expect(lastSent()?.quirks).toHaveLength(5);
  });
});
