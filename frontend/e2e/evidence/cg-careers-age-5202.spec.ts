import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect, type Page, type Route } from '@playwright/test';
import { BEGINNING, CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';

/**
 * Review evidence for #5202, on the production bundle with every `/api/**` call answered
 * by fixtures shaped like the serializers.
 *
 * Careers set a character's minimum age: the Life So Far column names it and it rises
 * with each career point; a full block moves a point to a pressed career in one press;
 * the rank marks are 24px to press; Appearance starts the age at the minimum; Review
 * names unspent career points.
 */
const here = path.dirname(fileURLToPath(import.meta.url));
const shot = (name: string) => path.join(here, '..', '..', 'test-results', 'cg-careers-5202', name);

const BEAT = {
  beat_id: 7,
  name: 'Past Careers',
  prompt: 'What did you do before now?',
  life_stage: 'adulthood',
  selection: 'any',
  taken: false,
  unknown: false,
  line: '',
  answer_offer_ids: [701, 702, 703],
  allowance: 3,
  allowance_is_points: true,
};

const offer = (offerId: number, distinctionId: number, name: string, maxRank: number) => ({
  offer_id: offerId,
  distinction_id: distinctionId,
  name,
  distinction_name: name,
  distinction_description: `Years spent as a ${name.toLowerCase()}.`,
  player_line: `Years spent as a ${name.toLowerCase()}.`,
  chapter: 'backgrounds',
  arrives_as: 'choice',
  opener_label: '',
  cost_per_rank: 0,
  max_rank: maxRank,
  is_locked: false,
  lock_reason: '',
  opener_key: `beat:${BEAT.beat_id}`,
  first_look: true,
  held: false,
  effect_line: '',
  group: '',
  asks_figure_name: false,
  effects: [],
});
const OFFERS = [
  offer(701, 71, 'Sailor', 4),
  offer(702, 72, 'Soldier', 4),
  offer(703, 73, 'Scholar', 4),
];

/** The youngest age for a number of career points, as the server computes it. */
const minimumFor = (points: number) => (points <= 1 ? 18 : 19 + (points - 1) * 5);

type Row = { id: number; rank: number; offer_id: number };

async function openLineage(page: Page, start: Row[]) {
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  draft.draft_data = { life_loaded_for: BEGINNING.id };
  let held: Row[] = start;
  const saves: Row[][] = [];
  const entries = () =>
    held.map((row) => {
      const picked = OFFERS.find((o) => o.offer_id === row.offer_id)!;
      return {
        distinction_id: row.id,
        distinction_name: picked.name,
        distinction_slug: picked.name.toLowerCase(),
        category_slug: 'background',
        rank: row.rank,
        cost: 0,
        notes: '',
        offer_ids: [row.offer_id],
        sources: [BEAT.name],
        arrivals: ['choice'],
      };
    });
  const setMinimum = () => {
    draft.age_min = minimumFor(held.reduce((sum, row) => sum + row.rank, 0));
  };
  setMinimum();
  await page.route('**/api/**', async (route: Route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    const method = route.request().method();
    if (p === `/api/character-creation/drafts/${DRAFT_ID}/beats/`) {
      await route.fulfill({ json: [BEAT] });
    } else if (p === `/api/character-creation/drafts/${DRAFT_ID}/offers/`) {
      const chapter = url.searchParams.get('chapter');
      await route.fulfill({ json: { offers: chapter === 'backgrounds' ? OFFERS : [], terms: [] } });
    } else if (p === `/api/character-creation/drafts/${DRAFT_ID}/` && method === 'GET') {
      await route.fulfill({ json: draft });
    } else if (p === `/api/distinctions/drafts/${DRAFT_ID}/distinctions/` && method === 'GET') {
      await route.fulfill({ json: entries() });
    } else if (p === `/api/distinctions/drafts/${DRAFT_ID}/distinctions/sync/`) {
      const body = route.request().postDataJSON() as { distinctions: Row[] };
      saves.push(body.distinctions);
      held = body.distinctions;
      setMinimum();
      await route.fulfill({ json: { distinctions: entries(), stat_adjustments: [] } });
    } else {
      await route.fallback();
    }
  });
  await page.goto('/characters/create');
  await expect(page.getByRole('group', { name: 'Sailor', exact: true })).toBeVisible({
    timeout: 15000,
  });
  return { saves };
}

const rail = (page: Page) => page.locator('section.ledger');
/** A card's own press target, not its rank marks ("Sailor, rank 2"). */
const card = (page: Page, name: string) =>
  page.getByRole('button', { name: new RegExp(`^${name}(?!, rank)`) });

test('the column names the minimum age, and it rises with each career point', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1200 });
  await openLineage(page, []);
  await expect(rail(page)).toContainText('Minimum age 18');

  // The whole card takes rank one.
  await card(page, 'Sailor').click();
  await expect(rail(page)).toContainText('Minimum age 18');
  // The second rank mark makes two points: 24.
  const sailor = page.getByRole('group', { name: 'Sailor', exact: true });
  const second = sailor.getByRole('button', { name: 'Sailor, rank 2' });
  const box = await second.boundingBox();
  expect(box!.width).toBeGreaterThanOrEqual(24);
  expect(box!.height).toBeGreaterThanOrEqual(24);
  await second.click();
  await expect(rail(page)).toContainText('Minimum age 24');
  await page.waitForTimeout(500);
  await page.screenshot({ path: shot('1-two-points-minimum-24.png'), fullPage: true });
});

test('with every point spent, pressing another career moves a point to it', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1200 });
  const { saves } = await openLineage(page, [
    { id: 71, rank: 2, offer_id: 701 },
    { id: 72, rank: 1, offer_id: 702 },
  ]);
  await expect(rail(page)).toContainText('Minimum age 29');
  await page.screenshot({ path: shot('2-full-block-before.png'), fullPage: true });

  await card(page, 'Scholar').click();
  // Soldier, the lowest at rank 1, gives up its point; Scholar takes rank 1.
  await expect.poll(() => saves.length).toBe(1);
  expect(saves[0]).toEqual([
    { id: 71, rank: 2, offer_id: 701 },
    { id: 73, rank: 1, offer_id: 703 },
  ]);
  await page.waitForTimeout(500);
  await page.screenshot({ path: shot('3-full-block-after-one-press.png'), fullPage: true });
});

test('at phone width the rank marks sit under the card', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 1400 });
  await openLineage(page, [{ id: 71, rank: 2, offer_id: 701 }]);
  const sailor = page.getByRole('group', { name: 'Sailor', exact: true });
  await sailor.scrollIntoViewIfNeeded();
  await sailor.screenshot({ path: shot('4-phone-sailor-card.png') });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test('Appearance starts the age at the minimum the careers set', async ({ page }) => {
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  const patches: Record<string, unknown>[] = [];
  Object.assign(draft, {
    current_stage: 8,
    age: null,
    age_min: 29,
    draft_data: { first_name: 'Maren' },
    height_bands: [],
    ic_month_names: Array.from({ length: 12 }, (_, i) => `Month ${i + 1}`),
  });
  await page.route('**/api/**', async (route: Route) => {
    const p = new URL(route.request().url()).pathname;
    const method = route.request().method();
    if (p === `/api/character-creation/drafts/${DRAFT_ID}/` && method === 'GET') {
      await route.fulfill({ json: draft });
    } else if (p === `/api/character-creation/drafts/${DRAFT_ID}/` && method === 'PATCH') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      patches.push(body);
      Object.assign(draft, body);
      await route.fulfill({ json: draft });
    } else {
      await route.fallback();
    }
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/characters/create');
  const age = page.locator('input[type="number"][min="29"]');
  await expect(age).toBeVisible({ timeout: 15000 });
  await expect(age).toHaveValue('29');
  await expect.poll(() => patches.some((b) => b.age === 29)).toBe(true);
  // Twenty-three is under the minimum: it comes back as 29.
  await age.fill('23');
  await age.blur();
  await expect(age).toHaveValue('29');
  await page.screenshot({ path: shot('5-appearance-age-29.png'), fullPage: true });
});

test('Review names unspent career points', async ({ page }) => {
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  const completion: Record<number, boolean> = {};
  for (let s = 1; s <= 11; s += 1) completion[s] = true;
  Object.assign(draft, {
    current_stage: 11,
    age: 34,
    career_points_unspent: 2,
    cg_points_remaining: 0,
    stage_completion: completion,
    draft_data: { first_name: 'Maren' },
  });
  await page.route('**/api/**', async (route: Route) => {
    const p = new URL(route.request().url()).pathname;
    if (p === `/api/character-creation/drafts/${DRAFT_ID}/` && route.request().method() === 'GET') {
      await route.fulfill({ json: draft });
    } else if (p === `/api/character-creation/drafts/${DRAFT_ID}/application/`) {
      // No application yet: the draft is still being built, so Review offers Submit.
      await route.fulfill({ status: 404, json: { detail: 'Not found.' } });
    } else {
      await route.fallback();
    }
  });
  await page.setViewportSize({ width: 1440, height: 1200 });
  await page.goto('/characters/create');
  await expect(page.getByText('2 career points unspent.')).toBeVisible({ timeout: 15000 });
  await page.screenshot({ path: shot('6-review-ledger.png'), fullPage: true });
  await page.getByRole('button', { name: 'Submit for Review' }).click();
  const dialog = page.getByRole('dialog');
  // The fixture's 100 CG points are unspent too, so the dialog names both.
  await expect(dialog).toContainText('Unspent Points');
  await expect(dialog).toContainText('2 unspent career points');
  await dialog.screenshot({ path: shot('7-review-dialog.png') });
});
