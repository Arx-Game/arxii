import { test, expect, type Locator, type Page, type TestInfo } from '@playwright/test';

/**
 * Screens #5525 changed (a story's owner and scope get their own names), against a live server
 * (no mocked /api/**). Run `integration_tests.live_seeds.seed_story_owner_scope_spec()` on the
 * database first, then `just shot --spec e2e/evidence/story-owner-scope-5525.spec.ts --db <db>`.
 *
 * The seed makes the GM `rt_4599_gm` the Lead GM of "The Siege of Holloway Ford" (Group owned,
 * one stake beat and one open GM-marked beat) and an account owner of "The Unclaimed Charter"
 * (no owner yet, City scope). `rt_4599_staff` is staff.
 *
 * Expected, written from the PR body before running:
 *  1. Assign owner dialog (the Unclaimed Charter's author page): the button reads "Assign owner",
 *     the dialog is titled "Assign an owner", its description reads "Pick who runs this story.
 *     This cannot be changed afterwards." and its Owner choices are Character, Group and Global.
 *     The spec picks Group and does not submit, so it can run again.
 *  2. Story admin change list: the column headers include "Owner" and "Scope", Holloway Ford's
 *     row reads Group, and the Unclaimed Charter's row reads Unassigned and City.
 *  3. Mark beat dialog: shows "Danger found in play" with None to Extreme.
 *  4. Stake form: the Scope list holds Personal, Local, City, Regional, Nation and World (no
 *     Family). With Personal picked, the hint reads "The characters and those close to them:
 *     families and friends."
 * The screenshots are the evidence: one named PNG per screen state.
 */

const PASSWORD = 'TestPass123!';
const GM_ACCOUNT = 'rt_4599_gm';
const STAFF_ACCOUNT = 'rt_4599_staff';
const GROUP_STORY = 'The Siege of Holloway Ford';
const UNASSIGNED_STORY = 'The Unclaimed Charter';
const EPISODE_TITLE = 'The Host Arrives';
const STAKE_BEAT = 'Hold the ford at nightfall';
const OPEN_BEAT = "Parley with the raiders' envoy";
const VIEWPORT = { width: 1440, height: 1100 };
const SCOPES = ['Personal', 'Local', 'City', 'Regional', 'Nation', 'World'];
const PERSONAL_HINT = 'The characters and those close to them: families and friends.';

test.use({ viewport: VIEWPORT });

async function signIn(page: Page, username: string): Promise<void> {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

async function storyId(page: Page, title: string): Promise<number> {
  const response = await page.request.get('/api/stories/?page_size=100');
  expect(response.status()).toBe(200);
  const data = (await response.json()) as { results: { id: number; title: string }[] };
  const story = data.results.find((s) => s.title === title);
  expect(story, `${title} is in the GM's story list (was the seed run?)`).toBeTruthy();
  return story!.id;
}

/** The author page for *title*, picked from the sidebar. */
async function openAuthorPage(page: Page, title: string): Promise<void> {
  await signIn(page, GM_ACCOUNT);
  await page.goto(`/stories/author/${await storyId(page, title)}`);
  await page.getByText(title, { exact: true }).first().click({ timeout: 30000 });
}

async function openEpisode(page: Page): Promise<void> {
  await page.getByRole('button', { name: new RegExp(EPISODE_TITLE) }).click({ timeout: 30000 });
}

function beatRow(page: Page, label: string): Locator {
  return page.getByTestId('beat-row-author').filter({ hasText: label });
}

async function shot(testInfo: TestInfo, name: string, target: Page | Locator): Promise<void> {
  if ('goto' in target) {
    await target.screenshot({ path: testInfo.outputPath(name), fullPage: true });
  } else {
    await target.screenshot({ path: testInfo.outputPath(name) });
  }
}

test('assign owner dialog', async ({ page }, testInfo) => {
  await openAuthorPage(page, UNASSIGNED_STORY);
  await page.getByTestId('assign-owner-btn').click({ timeout: 30000 });
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('heading', { name: 'Assign an owner' })).toBeVisible({
    timeout: 30000,
  });
  await expect(dialog).toContainText(
    'Pick who runs this story. This cannot be changed afterwards.'
  );
  await expect(dialog.getByRole('radio')).toHaveCount(3);
  await shot(testInfo, '1a-assign-owner-dialog.png', dialog);

  await dialog.getByTestId('owner-assign-owner-group').click();
  await expect(dialog.locator('#owner-assign-gm-table')).toBeVisible();
  await shot(testInfo, '1b-assign-owner-dialog-group.png', dialog);
});

test('story admin list: owner and scope columns', async ({ page }, testInfo) => {
  await signIn(page, STAFF_ACCOUNT);
  await page.goto('/admin/arxii/story/');
  const table = page.locator('#result_list');
  await expect(table).toBeVisible({ timeout: 30000 });
  const headers = await table.locator('thead th').allTextContents();
  const trimmed = headers.map((h) => h.trim());
  expect(trimmed).toContain('Owner');
  expect(trimmed).toContain('Scope');
  await expect(table.locator('tr', { hasText: GROUP_STORY })).toContainText('Group');
  const charter = table.locator('tr', { hasText: UNASSIGNED_STORY });
  await expect(charter).toContainText('Unassigned');
  await expect(charter).toContainText('City');
  await shot(testInfo, '2-story-admin-owner-and-scope.png', page);
});

test('mark beat dialog: danger found in play', async ({ page }, testInfo) => {
  await openAuthorPage(page, GROUP_STORY);
  await openEpisode(page);
  await beatRow(page, OPEN_BEAT).getByRole('button', { name: 'Mark', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByText('Danger found in play')).toBeVisible({ timeout: 30000 });
  expect(await dialog.locator('#mark-beat-danger option').allTextContents()).toEqual([
    'None',
    'Low',
    'Moderate',
    'High',
    'Extreme',
  ]);
  await shot(testInfo, '3-mark-beat-dialog.png', dialog);
});

test('stake form: scope list and hint', async ({ page }, testInfo) => {
  await openAuthorPage(page, GROUP_STORY);
  await openEpisode(page);
  await beatRow(page, STAKE_BEAT).getByTestId('beat-stakes-toggle').click();
  const panel = page.getByTestId('stakes-panel');
  await expect(panel).toBeVisible({ timeout: 30000 });

  const scope = panel.locator('select[data-testid^="stake-scope-"]').first();
  await expect(scope).toBeVisible({ timeout: 30000 });
  expect(await scope.locator('option').allTextContents()).toEqual(SCOPES);
  await scope.selectOption('personal');
  await expect(panel.getByText(PERSONAL_HINT)).toBeVisible();
  await panel.scrollIntoViewIfNeeded();
  await shot(testInfo, '4a-stake-form-scope-hint.png', panel);

  // A native dropdown is not drawn in a page screenshot, so every row is shown at once.
  await scope.evaluate((select: HTMLSelectElement) => {
    select.size = select.options.length;
  });
  await shot(testInfo, '4b-stake-form-scope-list.png', panel);
});
