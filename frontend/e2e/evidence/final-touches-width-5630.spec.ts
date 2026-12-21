import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect, type Page, type Route } from '@playwright/test';
import { BEGINNING, COPY, CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';

/**
 * Review evidence for #5630, on the production bundle with every `/api/**` call answered
 * by fixtures shaped like the serializers.
 *
 * Final Touches showed its personality cards three across in a 38rem reading column, so a
 * card was some 12rem wide in any window and its description wrapped to a strip. With
 * cards to show, the page now takes the whole room as the Lineage stage does: the cards
 * follow the page's width, and the parts under the grid keep their reading width.
 *
 * Every number here is measured from the boxes the browser laid out, never read from a
 * class name. The card texts are made up for the picture; they are as long as a real
 * card's, which is what showed the squeeze on production.
 */
const here = path.dirname(fileURLToPath(import.meta.url));
const shot = (name: string) =>
  path.join(here, '..', '..', 'test-results', 'final-touches-width-5630', name);

const REM = 16;
/** A card no narrower than this reads as a card. It was about 12rem before #5630. */
const CARD_MIN_REM = 15;
/** The reading width every part but the grid keeps. */
const MEASURE_REM = 38;

const card = (offerId: number, name: string, cost: number) => ({
  offer_id: offerId,
  distinction_id: offerId,
  name,
  distinction_name: name,
  distinction_description:
    `${name}: a first sentence of what the card means for the character who holds it, ` +
    'as long as a real card writes. Then a second sentence, so the card has the height ' +
    'a real one has.',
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

// In the order the server sends them: advantages, neutral, disadvantages.
const PRICED: [string, number][] = [
  ['Alarmingly Ambitious', 5],
  ['Cleans Up Well', 5],
  ['Easygoing', 5],
  ['Extrovert', 5],
  ['Introvert', 5],
  ['Meticulous', 10],
  ['Patient', 5],
  ['Real Winners Quit', 10],
  ['Secretive', 25],
  ['Somehow Always Spotless', 1],
  ['Tireless', 15],
  ['Abstemious', 0],
  ['Hedonistic', 0],
  ['Trusting', 0],
  ['Center of Attention', -10],
  ['Cynical', -5],
  ['Dangerously Overconfident', -15],
  ['High Functioning Addict', -5],
  ['Hubris', -10],
  ['Insufferably Smug', -10],
  ['Melodramatic', -15],
  ['Painfully Naive', -15],
  ['Somehow Always Broke', -50],
  ['Terminally Impatient', -5],
];
const CARDS = PRICED.map(([name, cost], i) => card(900 + i, name, cost));

const DRAFT_DATA = {
  life_loaded_for: BEGINNING.id,
  first_name: 'Kathryn',
  quirks: [
    {
      kind: 'like',
      name: 'Being admired',
      description: 'A room that turns to look when she enters it.',
      visibility: 'private',
      is_shareable: false,
      public_reach: '',
      secret_level: null,
    },
  ],
  goals: [
    {
      title: 'Outshine her mother',
      description: '',
      points: 5,
      visibility: 'private',
      is_shareable: false,
      public_reach: '',
      secret_level: null,
    },
  ],
};

/** A made-up intro long enough to fill a line at any width. */
const INTRO =
  'A made-up intro for the picture: who the character is when nobody is asking them for ' +
  'anything, what they reach for and what they cannot stand, in enough words that the ' +
  'paragraph runs past one line at the reading width and would run right across a wide page.';

/** Opens creation on Final Touches, with the cards above or with none. */
async function openFinalTouches(page: Page, cards: unknown[]): Promise<void> {
  await page.addInitScript(() => window.localStorage.setItem('theme', 'light'));
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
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
    if (p === '/api/character-creation/explanations/') {
      // The page's copy with an intro, so the intro's box can be measured.
      await route.fulfill({ json: { ...COPY, finaltouches_intro: INTRO } });
    } else if (p === `/api/character-creation/drafts/${DRAFT_ID}/offers/`) {
      const chapter = url.searchParams.get('chapter') ?? '';
      await route.fulfill({
        json: { offers: chapter === 'personality' ? cards : [], terms: [], glimpse_cards: [] },
      });
    } else if (p === `/api/distinctions/drafts/${DRAFT_ID}/distinctions/` && method === 'GET') {
      await route.fulfill({ json: [] });
    } else if (p === `/api/character-creation/drafts/${DRAFT_ID}/` && method === 'PATCH') {
      await route.fulfill({ json: draft });
    } else {
      await route.fallback();
    }
  });
  await page.goto('/characters/create');
}

interface Measured {
  /** The narrowest card, in rem. */
  narrowest: number;
  /** How many cards stand side by side in the first group. */
  across: number;
  /** The width of the Likes heading's box, in rem: a part under the grid. */
  likes: number;
  /** How far the page scrolls sideways, in px. */
  overflow: number;
}

async function measure(page: Page): Promise<Measured> {
  return page.evaluate((rem) => {
    const cards = Array.from(document.querySelectorAll('.interview .personality .stance'));
    const widths = cards.map((el) => el.getBoundingClientRect().width);
    const firstGrid = document.querySelector('.interview .personality .stances.grid');
    const firstRow = Array.from(firstGrid?.querySelectorAll('.stance') ?? []).map(
      (el) => el.getBoundingClientRect().top
    );
    const across = firstRow.filter((top) => Math.abs(top - firstRow[0]) < 2).length;
    const likes = Array.from(document.querySelectorAll('.interview h2.section-h')).find((h) =>
      h.textContent?.trim().startsWith('Likes')
    );
    return {
      narrowest: Math.min(...widths) / rem,
      across,
      likes: (likes?.getBoundingClientRect().width ?? 0) / rem,
      overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    };
  }, REM);
}

interface Part {
  /** What the part is: a heading's words, else its tag and class. */
  name: string;
  /** Its width, in rem. */
  width: number;
  /** How far its left edge is from the leaf's left edge, in px. */
  left: number;
}

/** Every direct child of the leaf but the grid's block, with its box. */
async function parts(page: Page): Promise<Part[]> {
  return page.evaluate((rem) => {
    const main = document.querySelector('.interview .chapter > .chapter-main') as HTMLElement;
    const edge = main.getBoundingClientRect().left;
    return (
      Array.from(main.children)
        .filter((el) => !el.classList.contains('personality-spread'))
        .map((el) => ({ el, box: el.getBoundingClientRect() }))
        // The screen-reader line and an empty slot have no box to measure.
        .filter(({ box }) => box.width > 1 && box.height > 1)
        .map(({ el, box }) => ({
          name: /^H[12]$/.test(el.tagName)
            ? (el.textContent ?? '').trim().slice(0, 24)
            : `${el.tagName.toLowerCase()}.${el.className}`.slice(0, 40),
          width: Math.round((box.width / rem) * 100) / 100,
          left: Math.round(box.left - edge),
        }))
    );
  }, REM);
}

test.describe('Final Touches: the personality cards use the page (#5630)', () => {
  for (const width of [1366, 1920]) {
    test(`at ${width}px every part but the grid keeps its reading width at the left edge`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 1000 });
      await openFinalTouches(page, CARDS);
      await expect(page.locator('.interview .personality .stance')).toHaveCount(CARDS.length, {
        timeout: 15000,
      });
      await expect(page.getByText(INTRO)).toBeVisible();
      const measured = await parts(page);
      for (const part of measured) console.log(`PART ${width}px ${JSON.stringify(part)}`);

      // The intro, the sections under the grid and the background are all there.
      const names = measured.map((part) => part.name);
      expect(names).toContain('div.leaf-body');
      for (const heading of ['Likes', 'Struggles', 'Goals', 'Background']) {
        expect(names.some((name) => name.startsWith(heading))).toBe(true);
      }
      for (const part of measured) {
        expect(part.width, part.name).toBeLessThanOrEqual(MEASURE_REM + 0.1);
        expect(part.left, part.name).toBe(0);
      }
      // The grid's block is the one part that takes the room.
      const spread = await page
        .locator('.interview .personality-spread')
        .evaluate((el) => el.getBoundingClientRect().width);
      expect(spread / REM).toBeGreaterThan(MEASURE_REM);
    });
  }

  test('without the reading-width rule the page still renders and does not scroll sideways', async ({
    page,
  }) => {
    // The rule is written with `:has()`. A browser that lacks it drops the rule, so
    // this removes the rule from the loaded sheets and reads what is left.
    await page.setViewportSize({ width: 1920, height: 1080 });
    await openFinalTouches(page, CARDS);
    await expect(page.locator('.interview .personality .stance')).toHaveCount(CARDS.length, {
      timeout: 15000,
    });
    const removed = await page.evaluate(() => {
      let count = 0;
      const strip = (rules: CSSRuleList, owner: CSSStyleSheet | CSSGroupingRule) => {
        for (let i = rules.length - 1; i >= 0; i -= 1) {
          const rule = rules[i];
          if (
            rule instanceof CSSStyleRule &&
            rule.selectorText.includes(':has(> .personality-spread)')
          ) {
            owner.deleteRule(i);
            count += 1;
          } else if (rule instanceof CSSGroupingRule) {
            strip(rule.cssRules, rule);
          }
        }
      };
      for (const sheet of Array.from(document.styleSheets)) {
        try {
          strip(sheet.cssRules, sheet);
        } catch {
          // A sheet from another origin (the web fonts) cannot be read, and holds no rule of ours.
        }
      }
      return count;
    });
    expect(removed).toBe(1);
    const m = await measure(page);
    console.log(`WITHOUT THE RULE 1920px ${JSON.stringify(m)}`);
    await expect(page.locator('.interview .personality .stance')).toHaveCount(CARDS.length);
    await expect(page.getByRole('heading', { name: 'Likes', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Add like' })).toBeVisible();
    // The cards are as wide as with the rule, the parts under them take the room, and
    // nothing runs off the side.
    expect(m.narrowest).toBeGreaterThanOrEqual(CARD_MIN_REM);
    expect(m.likes).toBeGreaterThan(MEASURE_REM);
    expect(m.overflow).toBeLessThanOrEqual(0);
    await page.screenshot({ path: shot('without-the-rule-1920.png'), fullPage: true });
  });

  const seen: Record<number, Measured> = {};

  for (const at of [
    { width: 390, height: 844 },
    { width: 1024, height: 800 },
    { width: 1366, height: 900 },
    { width: 1920, height: 1080 },
  ]) {
    test(`at ${at.width}px a card is wide enough to read`, async ({ page }) => {
      await page.setViewportSize(at);
      await openFinalTouches(page, CARDS);
      const personality = page.getByRole('heading', { name: 'Personality', exact: true });
      await expect(personality).toBeVisible({ timeout: 15000 });
      await expect(page.locator('.interview .personality .stance')).toHaveCount(CARDS.length);

      const m = await measure(page);
      seen[at.width] = m;
      console.log(`MEASURED ${at.width}px ${JSON.stringify(m)}`);

      await personality.scrollIntoViewIfNeeded();
      await page.screenshot({ path: shot(`grid-${at.width}.png`) });
      await page.screenshot({ path: shot(`page-${at.width}.png`), fullPage: true });

      // The card is never the 12rem strip it was.
      expect(m.narrowest).toBeGreaterThanOrEqual(CARD_MIN_REM);
      // The parts under the grid keep their reading width.
      expect(m.likes).toBeLessThanOrEqual(MEASURE_REM + 0.1);
      // The page does not scroll sideways.
      expect(m.overflow).toBeLessThanOrEqual(0);
      // A phone shows one card across.
      if (at.width === 390) expect(m.across).toBe(1);
    });
  }

  test('a wider window shows more cards across', async ({ page }) => {
    const across: number[] = [];
    for (const width of [1024, 1366, 1920, 2560]) {
      await page.setViewportSize({ width, height: 1000 });
      await openFinalTouches(page, CARDS);
      await expect(page.locator('.interview .personality .stance')).toHaveCount(CARDS.length, {
        timeout: 15000,
      });
      across.push((await measure(page)).across);
    }
    console.log(`ACROSS 1024,1366,1920,2560 = ${across.join(',')}`);
    // Never fewer as the window widens, and more at the widest than at the narrowest.
    for (let i = 1; i < across.length; i += 1) {
      expect(across[i]).toBeGreaterThanOrEqual(across[i - 1]);
    }
    expect(across[across.length - 1]).toBeGreaterThan(across[0]);
  });

  test('with no card placed the stage is the centred reading column it was', async ({ page }) => {
    await page.setViewportSize({ width: 1920, height: 1080 });
    await openFinalTouches(page, []);
    const likes = page.getByRole('heading', { name: 'Likes', exact: true });
    await expect(likes).toBeVisible({ timeout: 15000 });
    await expect(page.getByRole('heading', { name: 'Personality', exact: true })).toHaveCount(0);
    const main = await page.locator('.interview .chapter > .chapter-main').evaluate((el) => {
      const box = el.getBoundingClientRect();
      const parent = (el.parentElement as HTMLElement).getBoundingClientRect();
      return { width: box.width, left: box.left - parent.left };
    });
    expect(main.width / REM).toBeLessThanOrEqual(MEASURE_REM + 0.1);
    // Centred in its track: it does not start at the track's left edge.
    expect(main.left).toBeGreaterThan(REM);
    await page.screenshot({ path: shot('no-cards-1920.png') });
  });
});
