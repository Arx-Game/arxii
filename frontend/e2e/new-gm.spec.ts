import { readFileSync } from 'node:fs';

import { test, expect, type Browser, type Page } from '@playwright/test';

/**
 * A new GM's whole path (#5764), against a live server (no mocked /api/**). Runs with
 * `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_new_gm_spec` writes (the real-test workflow
 * seeds them and writes the names to the JSON file named by NEW_GM_SEED): e2e_new_gm, approved
 * as a GM and with no table, and a covenant whose leader asked for a GM. Everything after that
 * is made here, on the screens a person uses.
 */

const PASSWORD = 'TestPass123!';
const SECRET = 'The ferryman works for the regent.';

test.use({ actionTimeout: 15_000 });

interface Seed {
  table_name: string;
  covenant_name: string;
  gm_name: string;
  leader_name: string;
  member_name: string;
  area_name: string;
  room_name: string;
}

function readSeed(): Seed {
  return JSON.parse(
    readFileSync(process.env.NEW_GM_SEED ?? '/tmp/new-gm-seed.json', 'utf8')
  ) as Seed;
}

/** A signed-in page of its own, so the GM, the player and the stranger stay apart. */
async function pageFor(browser: Browser, username: string): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  return page;
}

async function shot(page: Page, name: string) {
  await page.screenshot({ path: test.info().outputPath(`${name}.png`), fullPage: true });
}

/** Pick a character on the home page: claiming and reading a story are done as a character. */
async function pick(page: Page, character: string) {
  await page.goto('/');
  await page.getByRole('button', { name: new RegExp(`^(?!Actions for).*${character}`) }).click();
  await expect(page.getByRole('button', { name: 'Clear Active Character' })).toBeEnabled();
}

/** Tomorrow evening as a datetime-local field takes it. */
function tomorrowEvening(): string {
  const day = new Date(Date.now() + 24 * 60 * 60 * 1000);
  const pad = (part: number) => String(part).padStart(2, '0');
  return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}T20:00`;
}

async function addEpisode(gm: Page, title: string, order: string) {
  await gm.getByRole('button', { name: 'Add Episode', exact: true }).click();
  const dialog = gm.getByRole('dialog');
  await dialog.locator('#episode-title').fill(title);
  await dialog.locator('#episode-order').fill(order);
  await dialog.locator('button[type="submit"]').click();
  await expect(dialog).toHaveCount(0);
  await expect(gm.getByTestId('episode-row-author').filter({ hasText: title })).toBeVisible();
}

test('a new GM opens a table, takes on a story, writes it, starts it and schedules it', async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const seed = readSeed();
  const storyTitle = `${seed.covenant_name}: a story begins`;
  const gm = await pageFor(browser, 'e2e_new_gm');

  await pick(gm, seed.gm_name);

  // Her first table.
  await gm.goto('/tables');
  await gm.getByRole('button', { name: '+ Create Table' }).click();
  await gm.locator('#table-name').fill(seed.table_name);
  await gm.getByRole('button', { name: 'Create Table', exact: true }).click();
  await expect(gm.getByRole('dialog')).toHaveCount(0);
  await expect(gm.getByText(seed.table_name, { exact: true })).toBeVisible();
  await shot(gm, '01-first-table');

  // She takes on the covenant's story.
  await gm.goto('/gm/dashboard');
  const request = gm.getByRole('listitem').filter({ hasText: seed.covenant_name });
  await request.getByRole('button', { name: 'Claim', exact: true }).click();
  await expect(request).toHaveCount(0);
  await shot(gm, '02-story-taken-on');

  // She writes it: a chapter, two episodes, a Secret beat and the way between the episodes.
  await gm.goto('/stories/author');
  await gm.getByTestId('story-sidebar-item').filter({ hasText: storyTitle }).click();
  await gm
    .getByRole('button', { name: /Add Chapter/ })
    .first()
    .click();
  await gm.locator('#chapter-title').fill('The Ferry Road');
  await gm.locator('#chapter-order').fill('1');
  await gm.getByRole('dialog').locator('button[type="submit"]').click();
  await expect(gm.getByRole('dialog')).toHaveCount(0);
  await addEpisode(gm, 'The Empty Ferry', '1');
  await addEpisode(gm, 'The Far Bank', '2');

  const first = gm.getByTestId('episode-row-author').filter({ hasText: 'The Empty Ferry' });
  await first.getByRole('button', { name: 'Beat', exact: true }).click();
  const beatForm = gm.getByRole('dialog');
  await beatForm.locator('#predicate-gm_marked').click();
  await beatForm.locator('#beat-internal-desc').fill(SECRET);
  await beatForm.locator('#visibility-secret').click();
  await beatForm.locator('button[type="submit"]').click();
  await expect(beatForm).toHaveCount(0);

  await first.getByRole('button', { name: 'Branch', exact: true }).click();
  const branchForm = gm.getByRole('dialog');
  await branchForm.getByRole('combobox').first().click();
  await gm.getByRole('option', { name: /The Far Bank/ }).click();
  await branchForm.locator('button[type="submit"]').click();
  await expect(branchForm).toHaveCount(0);

  await first.getByRole('button', { name: /The Empty Ferry #1/ }).click();
  await expect(gm.getByText(SECRET, { exact: true })).toBeVisible();
  await expect(gm.getByText('The Far Bank').first()).toBeVisible();
  await shot(gm, '03-written');

  // She starts it, and there is nothing left to start.
  await gm.getByRole('button', { name: 'Start the story on The Empty Ferry' }).click();
  await expect(gm.getByRole('button', { name: /^Start the story on/ })).toHaveCount(0);
  await shot(gm, '04-started');

  // The session request came by itself, and she schedules it.
  await gm.goto('/stories/gm-queue');
  const session = gm.getByTestId('assigned-session-request-row').filter({ hasText: storyTitle });
  await session.getByRole('button', { name: 'Schedule', exact: true }).click();
  const schedule = gm.getByRole('dialog');
  await schedule.locator('#schedule-time').fill(tomorrowEvening());
  await schedule.locator('#schedule-persona').fill(seed.gm_name);
  await schedule.getByRole('button', { name: seed.gm_name, exact: true }).click();
  await schedule.getByRole('button', { name: new RegExp(seed.area_name) }).click();
  await schedule.getByRole('button', { name: seed.room_name, exact: true }).click();
  await shot(gm, '05-schedule-form');
  await schedule.getByRole('button', { name: 'Schedule Event', exact: true }).click();
  await expect(schedule).toHaveCount(0);
  await expect(session.getByRole('link', { name: 'View event' })).toBeVisible();
  await shot(gm, '06-scheduled');

  // The story's own page loads for her, with the episode it is on.
  const storyId = await storyIdOf(gm, storyTitle);
  await gm.goto(`/stories/${storyId}`);
  await expect(gm.getByRole('heading', { name: storyTitle })).toBeVisible();
  await expect(gm.getByText('The Empty Ferry').first()).toBeVisible();
  await expect(gm.getByText(SECRET, { exact: true })).toBeVisible();
  await shot(gm, '07-story-page-gm');

  // A player of the covenant reads the same page, and nothing of the Secret beat.
  const player = await pageFor(browser, 'e2e_new_gm_member');
  await pick(player, seed.member_name);
  await player.goto(`/stories/${storyId}`);
  await expect(player.getByRole('heading', { name: storyTitle })).toBeVisible();
  await expect(player.getByText('The Empty Ferry').first()).toBeVisible();
  await expect(player.getByText('No beats yet for this episode.')).toBeVisible();
  await expect(player.getByText(/^Scheduled for/)).toBeVisible();
  await expect(player.getByText('This part did not load.')).toHaveCount(0);
  expect(await player.content()).not.toContain(SECRET);
  const beats = await player.request.get('/api/beats/');
  expect(beats.status()).toBe(200);
  expect(await beats.text()).not.toContain(SECRET);
  await shot(player, '08-story-page-player');

  // Somebody with no part in it is given neither the session request nor the Secret beat.
  const stranger = await pageFor(browser, 'e2e_new_gm_stranger');
  const asked = await stranger.request.get('/api/session-requests/');
  expect(asked.status()).toBe(200);
  expect(((await asked.json()) as { count: number }).count).toBe(0);
  const strangerBeats = await stranger.request.get('/api/beats/');
  expect(strangerBeats.status()).toBe(200);
  expect(await strangerBeats.text()).not.toContain(SECRET);
  await stranger.goto(`/stories/${storyId}`);
  await expect(stranger.getByText('No active episode at this time.')).toBeVisible();
  await expect(stranger.getByText(/^Scheduled for/)).toHaveCount(0);
  await shot(stranger, '09-story-page-stranger');
  await stranger.goto('/stories/gm-queue');
  await expect(stranger.getByRole('heading', { name: 'Access Denied' })).toBeVisible();
  await stranger.goto('/tables');
  await expect(stranger.getByRole('button', { name: 'Apply to be a GM' })).toBeVisible();
  await expect(stranger.getByText(seed.table_name)).toHaveCount(0);
  await stranger.goto('/stories/author');
  await stranger.getByTestId('story-sidebar-item').filter({ hasText: storyTitle }).click();
  await stranger.getByRole('button', { name: /The Empty Ferry #1/ }).click();
  await expect(
    stranger.getByText('No beats or transitions.').or(stranger.getByTestId('transition-row'))
  ).toBeVisible();
  await expect(stranger.getByText(SECRET)).toHaveCount(0);
  await expect(stranger.getByRole('button', { name: /^Start the story on/ })).toHaveCount(0);
  await shot(stranger, '10-author-page-stranger');

  // The GM marks the Secret beat.
  await gm.goto('/stories/author');
  await gm.getByTestId('story-sidebar-item').filter({ hasText: storyTitle }).click();
  await gm.getByRole('button', { name: /The Empty Ferry #1/ }).click();
  await gm.getByRole('button', { name: 'Mark', exact: true }).click();
  const markForm = gm.getByRole('dialog');
  await markForm.locator('button[type="submit"]').click();
  await expect(markForm).toHaveCount(0);
  await expect(gm.getByText(SECRET, { exact: true })).toBeVisible();
  await expect(gm.getByRole('button', { name: 'Mark', exact: true })).toHaveCount(0);
  await shot(gm, '11-secret-beat-marked');

  // The player leaves the table by their own seat.
  await player.goto('/tables');
  await player.getByRole('button', { name: 'View', exact: true }).click();
  await player.getByRole('button', { name: 'Leave Table', exact: true }).click();
  await shot(player, '12-leave-table');
  await player
    .getByRole('dialog')
    .getByRole('button', { name: 'Leave Table', exact: true })
    .click();
  await player.waitForURL((url) => url.pathname === '/tables');
  await gm.goto('/tables');
  await gm.getByRole('button', { name: 'View', exact: true }).click();
  await gm.getByRole('tab', { name: 'Members', exact: true }).click();
  await expect(gm.getByText(seed.leader_name).first()).toBeVisible();
  await expect(gm.getByText(seed.member_name)).toHaveCount(0);
  await shot(gm, '13-after-leaving');
});

async function storyIdOf(page: Page, title: string): Promise<number> {
  const response = await page.request.get('/api/stories/?page_size=100');
  const body = (await response.json()) as { results: { id: number; title: string }[] };
  const story = body.results.find((row) => row.title === title);
  expect(story).toBeDefined();
  return story!.id;
}
