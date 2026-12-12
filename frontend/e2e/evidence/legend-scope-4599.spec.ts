import { test, expect, type Locator, type Page, type TestInfo } from '@playwright/test';

/**
 * Screens #4599 changed (Legend priced by danger, reach and stage), against a live server (no
 * mocked /api/**): `just shot --spec e2e/evidence/legend-scope-4599.spec.ts --db rt_4599`, after
 * `integration_tests.live_seeds.seed_legend_scope_spec()` has run on that database.
 *
 * The seed makes the GM `rt_4599_gm` (rank GM: stories up to Regional, danger up to High) the Lead
 * GM of "The Siege of Holloway Ford", with three GM-marked beats in one episode: "Hold the ford at
 * nightfall" (a Dire stake at Local scope), "Parley with the raiders' envoy" (still open) and
 * "Defend the mill" (already marked a Success with High danger declared afterwards).
 *
 * Expected, written from the spec and the approved demo before running:
 *  1. Stake form (the author page, the beat's Stakes panel): the stake's Scope list holds the seven
 *     reaches, Personal to World, in that order, and every row is drawn open (the list's size is
 *     raised for the screenshot, because a native dropdown is not part of a page screenshot).
 *     Regional is picked and the hint under it reads "A province or a great house's holdings,
 *     many cities and towns."
 *  2. Mark beat dialog: titled for the beat, with the "Danger declared afterwards (optional)" choice
 *     (None to Extreme, None picked) and the hint "Use this only for danger nobody wrote down
 *     ahead. It raises what the beat pays, up to the highest danger a GM may write down ahead at
 *     their level." Choosing Extreme and pressing Mark is refused under the field with "A GM's
 *     level does not permit danger above high. Danger up to high is allowed." and the dialog stays
 *     open; the beat stays unmarked, so the spec can run again on the same database.
 *  3. Story log (the story's page): the finished beat's "Show internal notes" opens a box that
 *     reads "Danger declared afterwards: High".
 * The screenshots are the evidence: one named PNG per screen state.
 */

const PASSWORD = 'TestPass123!';
const GM_ACCOUNT = 'rt_4599_gm';
const STORY_TITLE = 'The Siege of Holloway Ford';
const EPISODE_TITLE = 'The Host Arrives';
const STAKE_BEAT = 'Hold the ford at nightfall';
const OPEN_BEAT = "Parley with the raiders' envoy";
const VIEWPORT = { width: 1440, height: 1100 };
const REACHES = ['Personal', 'Family', 'Local', 'City', 'Regional', 'Nation', 'World'];
const REGIONAL_HINT = "A province or a great house's holdings, many cities and towns.";
const DANGER_REFUSAL =
  "A GM's level does not permit danger above high. Danger up to high is allowed.";

test.use({ viewport: VIEWPORT });

async function signedInAsGm(page: Page): Promise<void> {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(GM_ACCOUNT);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

async function storyId(page: Page): Promise<number> {
  const response = await page.request.get('/api/stories/?page_size=100');
  expect(response.status()).toBe(200);
  const data = (await response.json()) as { results: { id: number; title: string }[] };
  const story = data.results.find((s) => s.title === STORY_TITLE);
  expect(story, `${STORY_TITLE} is in the GM's story list (was the seed run?)`).toBeTruthy();
  return story!.id;
}

/** The author page for the seeded story, with its episode opened. */
async function openAuthorPage(page: Page): Promise<void> {
  await signedInAsGm(page);
  await page.goto(`/stories/author/${await storyId(page)}`);
  // The author page opens with nothing selected; the story is picked from the sidebar.
  await page.getByText(STORY_TITLE, { exact: true }).first().click({ timeout: 30000 });
  await page.getByRole('button', { name: new RegExp(EPISODE_TITLE) }).click({ timeout: 30000 });
}

function beatRow(page: Page, label: string): Locator {
  return page.getByTestId('beat-row-author').filter({ hasText: label });
}

async function shot(testInfo: TestInfo, name: string, target: Page | Locator): Promise<void> {
  await target.screenshot({ path: testInfo.outputPath(name) });
}

test('stake form: the Scope list', async ({ page }, testInfo) => {
  await openAuthorPage(page);
  const row = beatRow(page, STAKE_BEAT);
  await row.getByTestId('beat-stakes-toggle').click();
  const panel = page.getByTestId('stakes-panel');
  await expect(panel).toBeVisible({ timeout: 30000 });

  const scope = panel.locator('select[data-testid^="stake-scope-"]').first();
  await expect(scope).toBeVisible({ timeout: 30000 });
  const options = await scope.locator('option').allTextContents();
  expect(options).toEqual(REACHES);
  await scope.selectOption('regional');
  await expect(panel.getByText(REGIONAL_HINT)).toBeVisible();
  // A native dropdown is not drawn in a page screenshot, so every row is shown at once.
  await scope.evaluate((select: HTMLSelectElement) => {
    select.size = select.options.length;
  });
  await panel.scrollIntoViewIfNeeded();
  await shot(testInfo, '1-stake-form-scope-list.png', panel);
});

test('mark beat dialog: danger declared afterwards', async ({ page }, testInfo) => {
  await openAuthorPage(page);
  await beatRow(page, OPEN_BEAT).getByRole('button', { name: 'Mark', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByText('Danger declared afterwards')).toBeVisible({ timeout: 30000 });
  await expect(dialog.getByText('Use this only for danger nobody wrote down ahead.')).toBeVisible();
  const danger = dialog.locator('#mark-beat-danger');
  expect(await danger.locator('option').allTextContents()).toEqual([
    'None',
    'Low',
    'Moderate',
    'High',
    'Extreme',
  ]);
  await shot(testInfo, '2a-mark-beat-dialog.png', dialog);

  // Above the GM's level: refused under the field, and the dialog stays open.
  await danger.selectOption('extreme');
  await dialog.getByRole('button', { name: 'Mark Beat', exact: true }).click();
  await expect(dialog.getByText(DANGER_REFUSAL)).toBeVisible({ timeout: 30000 });
  await shot(testInfo, '2b-mark-beat-dialog-refused.png', dialog);
});

test('story log: danger declared afterwards', async ({ page }, testInfo) => {
  await signedInAsGm(page);
  await page.goto(`/stories/${await storyId(page)}`);
  await expect(page.getByRole('heading', { name: 'Story Log' })).toBeVisible({ timeout: 30000 });
  await page.getByRole('button', { name: 'Show internal notes' }).first().click();
  const note = page.getByText('Danger declared afterwards:');
  await expect(note).toBeVisible();
  await expect(note.locator('..')).toContainText('High');
  const log = page
    .locator('section')
    .filter({ has: page.getByRole('heading', { name: 'Story Log' }) });
  await log.scrollIntoViewIfNeeded();
  await shot(testInfo, '3-story-log-danger-declared.png', log);
});
