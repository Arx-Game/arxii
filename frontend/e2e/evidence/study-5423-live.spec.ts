import { test, expect, type Browser, type Page } from '@playwright/test';

/**
 * #5423 evidence against a live server (no mocked /api/** or socket): Mira casts her sight
 * from the look window's Study menu, the ward on Sable's charm appears as a numbered finding,
 * and studying that line reads the ward.
 *
 * Needs the rows `integration_tests.live_seeds.seed_study_spec` writes into an `rt_`
 * database (seed again before each run). Run with `just shot --db <rt_db> --spec` on this
 * file; it is not part of CI.
 */

const PASSWORD = 'TestPass123!';
const MIRA = { username: 'e2e_study_mira', name: 'Mira Studyspec' };
const SABLE = { username: 'e2e_study_sable', name: 'Sable Studyspec' };
const ROOM = 'The Study Lantern';
const LINE = 'An enchantment on something she wears.';

type Who = typeof MIRA;

async function enterWorld(page: Page, who: Who) {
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
  await expect(page.getByText(ROOM).first()).toBeVisible({ timeout: 15000 });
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

test.use({ viewport: { width: 1280, height: 900 } });

test('a sight cast from the Study menu finds the ward, and studying the line reads it', async ({
  page,
  browser,
}, testInfo) => {
  test.setTimeout(180000);
  await enterWorld(page, MIRA);
  const sable = await newPlayer(browser);
  await enterWorld(sable, SABLE);
  await pose(sable, await characterId(sable, SABLE.name), 'turns the charm at her throat.');

  const unit = page.locator('[data-testid="pose-unit"]').filter({ hasText: SABLE.name });
  await unit
    .getByTestId('pose-actor')
    .getByRole('button', { name: SABLE.name })
    .first()
    .click({ timeout: 20000 });
  await page.getByRole('menu').getByRole('menuitem', { name: 'Look', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: SABLE.name });
  await expect(dialog).toBeVisible({ timeout: 15000 });
  await expect(dialog.getByRole('list', { name: 'Findings' })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('live-1-look-no-sight.png') });

  await dialog.getByRole('button', { name: 'Study', exact: true }).last().click();
  await page.getByRole('menuitem', { name: 'Study with Witchsight' }).click();
  const findings = dialog.getByRole('list', { name: 'Findings' });
  await expect(findings).toContainText(LINE, { timeout: 20000 });
  await page.screenshot({ path: testInfo.outputPath('live-2-sight-cast-finding.png') });

  await findings.getByRole('button', { name: 'Study' }).first().click();
  await expect(dialog).toContainText('is warded against harm.', { timeout: 20000 });
  await page.screenshot({ path: testInfo.outputPath('live-3-finding-studied.png') });
});
