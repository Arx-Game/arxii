import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect, type Page, type Route } from '@playwright/test';
import { CRADLE, DRAFT_ID, TAKEN_IN, mockCg } from './fixtures/cgLineage';
import { CLAIMABLE_TITLES, buildDraft } from './fixtures/definer';
import { CHARTER, REALM, REALM_ID, buildLadderRows } from './fixtures/inferna';

/**
 * Pictures for #5773, on the production bundle with every `/api/**` call answered by
 * fixtures shaped like the serializers.
 *
 * A character that waits for staff shows its stages and takes no input; an age that no
 * longer fits is named on the stage list; the door that submits again names the unfinished
 * stage; a withdrawn or denied character names no date; and the Review page and the staff page
 * print the server's reason. Both reasons are the server's own words, as the journey
 * `test_an_answer_that_comes_too_late_is_refused_with_its_reason` reads them.
 * A starting area with no realm lets the player choose the realm of their house.
 */
const here = path.dirname(fileURLToPath(import.meta.url));
const shot = (name: string) =>
  path.join(here, '..', '..', 'test-results', 'cg-answers-fit-5773', name);

const LINEAGE = 3;
const GIFT = 6;
const APPEARANCE = 8;
const REVIEW = 11;
const TOO_LATE_TO_UNSUBMIT = 'You can only un-submit an application while it is submitted.';
const TOO_LATE_TO_APPROVE = 'Can only approve applications that are in In Review status.';

const application = (status: string) => ({
  id: 1,
  draft: DRAFT_ID,
  draft_name: 'Maren',
  player_name: 'lineage-e2e',
  status,
  submitted_at: '2026-12-24T12:00:00Z',
  reviewer: null,
  reviewer_name: null,
  reviewed_at: null,
  submission_notes: '',
  // The server still sends a date after a withdrawal or a denial. The page no longer prints it.
  expires_at: ['withdrawn', 'denied'].includes(status) ? '2027-01-07T12:00:00Z' : null,
  comments: [],
});

interface Opened {
  stage: number;
  status: string | null;
  unfinished?: Record<number, string>;
}

/** Opens creation on a stage of a draft whose application stands at `status`. */
async function openStage(page: Page, { stage, status, unfinished = {} }: Opened) {
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  const completion: Record<number, boolean> = {};
  for (let s = 1; s <= REVIEW; s += 1) completion[s] = s !== REVIEW && !(s in unfinished);
  Object.assign(draft, {
    current_stage: stage,
    draft_data: { first_name: 'Maren', tarot_card_name: 'The Star', stats: {} },
    surname: 'Stella',
    age: 40,
    age_min: 18,
    age_max: 20,
    birthday_month: 6,
    birthday_day: 12,
    stage_completion: completion,
    stage_errors: Object.fromEntries(Object.entries(unfinished).map(([s, e]) => [s, [e]])),
    visited_stages: Array.from({ length: REVIEW }, (_, i) => i + 1),
    optional_stages: [9, 10],
    height_bands: [],
    colorings: [],
    ic_month_names: Array.from({ length: 12 }, (_, i) => `Month ${i + 1}`),
    final_touches_cards: [],
    final_touches_prompts: [],
    organization_choices: [],
    crime_kinds: [],
  });
  const saves: Record<string, unknown>[] = [];
  await page.route('**/api/character-creation/drafts/**', async (route: Route) => {
    const request = route.request();
    if (new URL(request.url()).pathname.endsWith('/application/') && status) {
      await route.fulfill({ json: application(status) });
      return;
    }
    if (request.method() !== 'GET') saves.push(request.postDataJSON() as Record<string, unknown>);
    await route.fallback();
  });
  // Left unanswered, as Review reads both with nothing in them.
  await page.route(/\/(review|skill-budget)\/$/, async (route: Route) => {
    await route.fulfill({ status: 404, json: { detail: 'Not found.' } });
  });
  await page.goto('/characters/create');
  await expect(page.locator('.toc-list')).toBeVisible();
  return saves;
}

for (const { status, words } of [
  { status: 'submitted', words: 'Submitted for review. To edit, un-submit on Review.' },
  {
    status: 'in_review',
    words: 'Staff are reviewing this character. You can edit it if they send it back.',
  },
]) {
  test(`a character ${status} is read-only and says why`, async ({ page }) => {
    const saves = await openStage(page, { stage: LINEAGE, status });
    await expect(page.getByText(words)).toBeVisible();
    await expect(page.getByRole('button', { name: /^Next:/ })).toBeEnabled();
    await expect(page.locator('fieldset.contents button:enabled')).toHaveCount(0);
    expect(saves).toEqual([]);
    await page.screenshot({ path: shot(`read-only-${status}.png`) });
  });
}

test('Appearance takes no input either while the character waits', async ({ page }) => {
  const saves = await openStage(page, { stage: APPEARANCE, status: 'submitted' });
  await expect(page.locator('#age')).toBeDisabled();
  await expect(
    page.locator('fieldset.contents').locator('button, input, select, textarea').first()
  ).toBeVisible();
  await expect(
    page.locator('fieldset.contents :is(button, input, select, textarea):enabled')
  ).toHaveCount(0);
  expect(saves).toEqual([]);
  await page.screenshot({ path: shot('read-only-appearance.png') });
});

test('an age that no longer fits is named with the range', async ({ page }) => {
  await openStage(page, {
    stage: APPEARANCE,
    status: null,
    unfinished: { [APPEARANCE]: 'Age must be between 18 and 20 years' },
  });
  await expect(page.getByText('- Age must be between 18 and 20 years')).toBeVisible();
  await expect(page.locator('#age')).toHaveValue('40');
  await page.screenshot({ path: shot('age-out-of-range.png') });
});

test('the door that submits again names the unfinished stage', async ({ page }) => {
  await openStage(page, {
    stage: REVIEW,
    status: 'revisions_requested',
    unfinished: { [GIFT]: 'Select a tradition' },
  });
  const door = page.getByRole('button', { name: 'Resubmit for review' });
  await expect(door).toHaveAttribute('aria-disabled', 'true');
  await door.scrollIntoViewIfNeeded();
  await expect(page.locator('#door-reason')).toContainText('Finish this stage before submitting');
  await page.screenshot({ path: shot('resubmit-door.png') });
});

for (const status of ['withdrawn', 'denied']) {
  test(`a character ${status} names no date`, async ({ page }) => {
    await openStage(page, { stage: REVIEW, status });
    const line = page.getByText(`Maren ${status}.`, { exact: true });
    await line.scrollIntoViewIfNeeded();
    await expect(page.getByText(/expires|2027/i)).toHaveCount(0);
    await page.screenshot({ path: shot(`${status}.png`) });
  });
}

test('the Review page says why the server refused', async ({ page }) => {
  // Staff claimed the character a moment ago, and this page still shows it as submitted.
  await openStage(page, { stage: REVIEW, status: 'submitted' });
  await page.route('**/api/character-creation/drafts/*/unsubmit/', async (route: Route) => {
    await route.fulfill({ status: 400, json: { detail: TOO_LATE_TO_UNSUBMIT } });
  });
  await page.getByRole('button', { name: 'Un-submit to edit' }).click();
  const reason = page.getByRole('alert').filter({ hasText: TOO_LATE_TO_UNSUBMIT });
  await reason.scrollIntoViewIfNeeded();
  await expect(reason).toBeVisible();
  await expect(page.getByText('Something went wrong')).toHaveCount(0);
  await page.screenshot({ path: shot('review-refusal.png') });
});

test('staff read why an approval was refused', async ({ page }) => {
  await mockCg(page, CRADLE);
  await page.route('**/api/user/', async (route: Route) => {
    await route.fulfill({
      json: {
        id: 2,
        username: 'warden',
        display_name: 'Warden',
        email: '',
        email_verified: true,
        last_login: null,
        can_create_characters: true,
        is_staff: true,
        is_gm: false,
        available_characters: [],
        pending_applications: [],
        selected_entry_id: null,
        selected_entry: null,
      },
    });
  });
  await page.route('**/api/character-creation/applications/1/**', async (route: Route) => {
    if (route.request().method() === 'POST') {
      await route.fulfill({ status: 400, json: { detail: TOO_LATE_TO_APPROVE } });
      return;
    }
    await route.fulfill({
      json: {
        ...application('in_review'),
        draft_summary: {
          id: DRAFT_ID,
          first_name: 'Maren',
          description: '',
          background: '',
          species: 'Human',
          area: 'Arx City',
          beginnings: 'Highborn',
          family: 'Thornwood',
          gender: 'Female',
          age: 20,
          stage_completion: {},
          path: 'Path of Steel',
          tradition: 'The Old Way',
          gift: 'Gift of Embers',
          techniques: ['Kindle'],
          stats: { strength: 3 },
          skills: [],
          cards: [],
        },
      },
    });
  });
  await page.goto('/staff/applications/1');
  await page.getByRole('button', { name: 'Approve', exact: true }).click();
  await expect(page.getByRole('alert')).toHaveText(TOO_LATE_TO_APPROVE);
  await page.screenshot({ path: shot('staff-refusal.png') });
});

test('a starting area with no realm lets the player choose the realm', async ({ page }) => {
  const upbringing = { ...TAKEN_IN, allows_name_family: false, claimable_kind_ids: [] };
  const draft = await mockCg(page, upbringing);
  Object.assign(draft, {
    selected_area: { ...buildDraft().selected_area, realm_id: null },
    family_path: 'claimed',
  });
  const answers: Record<string, unknown> = {
    '/api/character-creation/drafts/': [draft],
    '/api/character-creation/origin-templates/': [upbringing],
    '/api/character-creation/house-titles/': CLAIMABLE_TITLES,
    '/api/almanach/realms/': {
      count: 2,
      next: null,
      previous: null,
      results: [{ ...REALM, id: 41, name: 'Umbros' }, REALM],
    },
    '/api/almanach/realms/41/ladder/': { rows: [], unclaimed_by_tier: {} },
    '/api/almanach/realms/41/charter/': CHARTER,
    [`/api/almanach/realms/${REALM_ID}/ladder/`]: {
      rows: buildLadderRows(false),
      unclaimed_by_tier: REALM.unclaimed_by_tier,
    },
    [`/api/almanach/realms/${REALM_ID}/charter/`]: CHARTER,
  };
  await page.route('**/api/**', async (route: Route) => {
    const answer = answers[new URL(route.request().url()).pathname];
    if (answer && route.request().method() === 'GET') await route.fulfill({ json: answer });
    else await route.fallback();
  });
  await page.goto('/characters/create');
  await page.getByRole('button', { name: 'Change realm' }).click();
  await page.getByRole('listbox', { name: 'Realms' }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: shot('realm-choice.png') });
  await page.getByRole('button', { name: 'Inferna', exact: true }).click();
  // The chosen realm's lands, on the houses overview (#6163).
  await expect(page.getByRole('button', { name: 'Fervor', exact: true })).toBeVisible();
  await page.screenshot({ path: shot('realm-chosen.png') });
});
