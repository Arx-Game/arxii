import { test, expect, type Browser, type Page } from '@playwright/test';

/**
 * An Abyssal place in the web client, against a live server (no mocked /api/**) (#3771).
 *
 * Needs the rows `integration_tests.live_seeds.seed_charged_rooms_spec` writes into an `rt_`
 * database: Sefa (mostly Primal, holds Dread) in the Cloister Yard beside the Drowned
 * Reliquary (Dread charged to 60, the Heavy step), Orrin already inside it, and a scene
 * running there. The seed forces results through difficulty: every roll Sefa makes against
 * the place fails without worsening her stage, and Orrin's Rally lands. Seed again before
 * each run. Runs with `--config e2e.backend.config.ts`; it is not part of CI.
 *
 * The expected lines are the approved demo's.
 */

const PASSWORD = 'TestPass123!';
const SEFA = { username: 'e2e_charged_sefa', name: 'Sefa Marrow' };
const ORRIN = { username: 'e2e_charged_orrin', name: 'Orrin Vell' };
const ROOM = 'The Drowned Reliquary';
const YARD = 'The Cloister Yard';
const SCENE = 'Vigil at the Reliquary';
const TECHNIQUE = 'Briar Snare';

const WARNING = 'Primal casting is dangerous in this place.';
const STILL_FORTIFIED = 'You are still Fortified against this place.';
const KINDLED_REASON = 'This place is charged with the Abyss';
const CARD_DANGEROUS = 'This place is dangerous to Primal casting.';
const CARD_FORTIFIED = 'You are Fortified: this place does not test this cast.';
const UNCHANGED = 'Your stage does not change.';
const WEAKENS = 'The place weakens this cast.';
const RESIST_FAILURE = 'Resist: Failure';
const FATIGUE = 'Mental fatigue +3.';
const BREAK_FREE_SPENT = 'You cannot try Break Free again yet.';
const RALLY_SENT = `Your Rally succeeds. ${SEFA.name} is Fortified against this place for the rest of the scene.`;
const RALLY_READ = `${ORRIN.name} rallies you. You are Fortified against this place for the rest of the scene.`;

type Who = typeof SEFA;

async function enterWorld(page: Page, who: Who, room: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(who.username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${who.name}"], button[title="Switch to ${who.name}"], ` +
        `button[title="${who.name}"], button:has-text("${who.name}")`
    )
    .first()
    .click({ timeout: 30000 });
  await expect(page.getByText('In world', { exact: true })).toBeVisible({ timeout: 30000 });
  await expect(page.getByText(room).first()).toBeVisible({ timeout: 15000 });
}

async function walk(page: Page, exit: string) {
  await page.getByRole('button', { name: exit, exact: true }).click();
}

async function sceneId(page: Page): Promise<number> {
  const res = await page.request.get(`/api/scenes/?search=${encodeURIComponent(SCENE)}`);
  expect(res.ok()).toBe(true);
  const body = (await res.json()) as { results?: { id: number; name: string }[] };
  const scene = (body.results ?? []).find((row) => row.name === SCENE);
  expect(scene, `${SCENE} is running`).toBeTruthy();
  return scene!.id;
}

/**
 * Open the scene's cast list in a second tab and pick the technique, so its card is showing.
 * Loading the scene page in the game tab would close its connection, which takes the
 * character out of the room.
 */
async function openCastCard(game: Page, id: number): Promise<Page> {
  const tab = await game.context().newPage();
  await tab.goto(`/scenes/${id}`);
  await tab.locator('button:has(svg.lucide-swords)').click();
  await tab.getByRole('button', { name: 'Cast', exact: true }).click();
  await tab
    .locator('#cast-section')
    .getByRole('button', { name: new RegExp(TECHNIQUE) })
    .first()
    .click();
  return tab;
}

async function characterId(page: Page, name: string): Promise<number> {
  const res = await page.request.get('/api/roster/entries/mine/');
  expect(res.ok()).toBe(true);
  const body = (await res.json()) as unknown;
  const rows = (Array.isArray(body) ? body : (body as { results: unknown[] }).results) as {
    name: string;
    character_id: number;
  }[];
  return rows.find((row) => row.name === name)!.character_id;
}

/** A pose, so the poser's name is in the feed for another player to open. */
async function pose(page: Page, id: number, text: string) {
  const cookies = await page.context().cookies();
  const token = cookies.find((cookie) => cookie.name === 'csrftoken')?.value ?? '';
  const res = await page.request.post(`/api/actions/characters/${id}/dispatch/`, {
    headers: { 'X-CSRFToken': token },
    data: { ref: { backend: 'registry', registry_key: 'pose' }, kwargs: { text } },
  });
  expect(res.ok(), await res.text()).toBe(true);
}

async function newPlayer(browser: Browser): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  return context.newPage();
}

test.describe.configure({ mode: 'serial' });
test.use({ viewport: { width: 1280, height: 900 } });

test.describe('an Abyssal place', () => {
  test('arriving warns her, lists the condition and shows the place kindling Dread', async ({
    page,
  }) => {
    await enterWorld(page, SEFA, YARD);
    await expect(page.getByTestId('own-conditions-panel')).toHaveCount(0);

    await walk(page, 'reliquary');

    await expect(page.getByText(WARNING).first()).toBeVisible({ timeout: 15000 });
    const conditions = page.getByTestId('own-conditions-panel');
    await expect(conditions).toContainText('Pulled Instincts · Uneasy', { timeout: 15000 });
    await expect(conditions.getByRole('button', { name: 'Break Free' })).toBeVisible();
    await expect(page.getByTestId('charge-row')).toContainText('Dread: Heavy');
    const resonances = page.getByTestId('kindled-resonances-panel');
    await expect(resonances).toContainText('Kindled, strong', { timeout: 15000 });
    await expect(resonances).toContainText(KINDLED_REASON);
    await page.screenshot({ path: test.info().outputPath('01-arrival.png'), fullPage: true });
  });

  test('the cast card warns her and the cast says how the resist went', async ({ page }) => {
    await enterWorld(page, SEFA, ROOM);
    const scene = await openCastCard(page, await sceneId(page));

    await expect(scene.getByTestId('surroundings-lines').last()).toContainText(CARD_DANGEROUS, {
      timeout: 15000,
    });
    await scene.screenshot({ path: test.info().outputPath('02-cast-card.png'), fullPage: true });
    await scene.getByRole('button', { name: new RegExp(`^Cast ${TECHNIQUE}`) }).click();

    const lines = scene.getByTestId('cast-place-lines');
    await expect(lines).toContainText(UNCHANGED, { timeout: 20000 });
    await expect(lines).toContainText(TECHNIQUE);
    await expect(lines).toContainText(RESIST_FAILURE);
    await expect(lines).toContainText(WEAKENS);
    await expect(lines).toContainText(FATIGUE);
    await scene.screenshot({ path: test.info().outputPath('03-cast-result.png'), fullPage: true });
  });

  test('Break Free answers once, then makes her wait', async ({ page }) => {
    await enterWorld(page, SEFA, ROOM);
    const button = page
      .getByTestId('own-conditions-panel')
      .getByRole('button', { name: 'Break Free' });

    await button.click();
    // The answer is headed by what she did and how the roll went.
    const answer = page.locator('[data-sonner-toast]').filter({ hasText: UNCHANGED }).last();
    await expect(answer).toBeVisible({ timeout: 15000 });
    await expect(answer).toContainText('Break Free');
    await expect(answer.getByText('Failure', { exact: true })).toBeVisible();
    await button.click();
    await expect(page.getByText(BREAK_FREE_SPENT).first()).toBeVisible({ timeout: 15000 });
    await page.screenshot({ path: test.info().outputPath('04-break-free.png'), fullPage: true });

    await pose(page, await characterId(page, SEFA.name), 'steadies herself against the wall.');
  });

  test('Orrin rallies her from her name, and Fortified stays when she leaves and returns', async ({
    page,
    browser,
  }) => {
    await enterWorld(page, SEFA, ROOM);
    const orrin = await newPlayer(browser);
    await enterWorld(orrin, ORRIN, ROOM);

    const posed = orrin.locator('[data-testid="pose-unit"]').filter({ hasText: SEFA.name });
    await posed
      .last()
      .getByTestId('pose-actor')
      .getByRole('button', { name: SEFA.name })
      .click({ timeout: 20000 });
    await orrin.getByRole('menu').getByRole('menuitem', { name: 'Rally', exact: true }).click();
    const dialog = orrin.getByRole('dialog', { name: `Rally ${SEFA.name}` });
    await expect(dialog).toContainText('Social action');
    await dialog.getByRole('radio', { name: 'Pulled Instincts · Uneasy' }).click();
    await orrin.screenshot({ path: test.info().outputPath('05-rally-dialog.png') });
    await dialog.getByTestId('rally-dialog-confirm').click();

    await expect(orrin.getByText(RALLY_SENT).first()).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(RALLY_READ).first()).toBeVisible({ timeout: 15000 });

    await walk(page, 'yard');
    await expect(page.getByTestId('own-conditions-panel')).toHaveCount(0, { timeout: 15000 });
    await walk(page, 'reliquary');

    await expect(page.getByText(STILL_FORTIFIED).first()).toBeVisible({ timeout: 15000 });
    const conditions = page.getByTestId('own-conditions-panel');
    await expect(conditions).toContainText('Fortified Instincts', { timeout: 15000 });
    await expect(conditions.getByRole('button', { name: 'Break Free' })).toHaveCount(0);
    await page.screenshot({ path: test.info().outputPath('06-fortified.png'), fullPage: true });

    const scene = await openCastCard(page, await sceneId(page));
    await expect(scene.getByTestId('surroundings-lines').last()).toContainText(CARD_FORTIFIED, {
      timeout: 15000,
    });
    await orrin.context().close();
  });
});
