import { test, expect, type Page } from '@playwright/test';

/**
 * A room's charge, against a live server (no mocked /api/**) (#3771).
 *
 * Needs the rows `integration_tests.live_seeds.seed_charged_rooms_spec` writes for three
 * accounts, one character each, standing in the Cloister Yard beside the Ashen Chapel (Dread
 * charged to 100): Maren (Celestial-led, strong aura, holds Dread), Isolde (Celestial-led,
 * weaker aura) and Tobias (Primal-led, with a strict scene round open in the chapel). Runs with
 * `--config e2e.backend.config.ts`.
 *
 * Each step walks through the real exit and reads what the page and the server kept: the
 * line in the game log, the conditions endpoint, and the room panel's "You sense" block.
 */

const LINES = {
  heavy: 'The chapel bears down on you like a hand on the neck.',
  light: 'A chill follows you in.',
  primal: 'The place is working on you. Staying will change you.',
};

const PEOPLE = {
  maren: { username: 'e2e_charged_maren', name: 'Maren Ashgrave' },
  isolde: { username: 'e2e_charged_isolde', name: 'Isolde Vane' },
  tobias: { username: 'e2e_charged_tobias', name: 'Tobias Reed' },
};

async function enterWorld(page: Page, who: keyof typeof PEOPLE) {
  const { username, name } = PEOPLE[who];
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill('TestPass123!');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${name}"], button[title="Switch to ${name}"], ` +
        `button[title="${name}"], button:has-text("${name}")`
    )
    .first()
    .click({ timeout: 30000 });
  await expect(page.getByText('In world', { exact: true })).toBeVisible({ timeout: 30000 });
  await expect(page.getByText('The Cloister Yard').first()).toBeVisible({ timeout: 15000 });
}

/** The conditions endpoint reads the acting character from `X-Character-ID`. */
async function carried(page: Page, id: number): Promise<string[]> {
  const res = await page.request.get('/api/conditions/character/', {
    headers: { 'X-Character-ID': String(id) },
  });
  expect(res.ok()).toBe(true);
  const body = (await res.json()) as unknown;
  const rows = (Array.isArray(body) ? body : ((body as { results?: unknown[] }).results ?? [])) as {
    name?: string;
    condition_name?: string;
    template?: { name?: string };
  }[];
  return rows.map((row) => row.name ?? row.condition_name ?? row.template?.name ?? '');
}

async function characterId(page: Page, name: string): Promise<number> {
  const res = await page.request.get('/api/roster/entries/mine/');
  const body = (await res.json()) as unknown;
  const rows = (Array.isArray(body) ? body : (body as { results: unknown[] }).results) as {
    name: string;
    character_id: number;
  }[];
  return rows.find((row) => row.name === name)!.character_id;
}

async function csrfToken(page: Page): Promise<string> {
  const cookies = await page.context().cookies();
  return cookies.find((cookie) => cookie.name === 'csrftoken')?.value ?? '';
}

async function walk(page: Page, exit: string) {
  await page.getByRole('button', { name: exit, exact: true }).click();
}

test.describe.configure({ mode: 'serial' });
test.use({ viewport: { width: 1280, height: 900 } });

test.describe('walking into the Ashen Chapel', () => {
  test('a strong Celestial who holds Dread reads the heavy line, the band, and carries the hindrance', async ({
    page,
  }) => {
    await enterWorld(page, 'maren');
    const id = await characterId(page, PEOPLE.maren.name);
    await expect(page.getByTestId('charge-row')).toHaveCount(0);

    await walk(page, 'chapel');

    await expect(page.getByText(LINES.heavy).first()).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(LINES.light)).toHaveCount(0);
    await expect.poll(() => carried(page, id)).toContain('Crushed by the Place');
    const panel = page.getByTestId('primum-panel');
    await expect(panel).toContainText('You sense');
    await expect(page.getByTestId('charge-row')).toContainText('Dread: Overwhelming');
    await expect(panel).not.toContainText(/100/);
    await page.screenshot({ path: test.info().outputPath('01-maren-chapel.png'), fullPage: true });

    await walk(page, 'yard');
    await expect.poll(() => carried(page, id)).not.toContain('Crushed by the Place');
    await expect(page.getByTestId('charge-row')).toHaveCount(0);
  });

  test('a weaker Celestial reads the lighter line and no charge', async ({ page }) => {
    await enterWorld(page, 'isolde');
    const id = await characterId(page, PEOPLE.isolde.name);

    await walk(page, 'chapel');

    await expect(page.getByText(LINES.light).first()).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(LINES.heavy)).toHaveCount(0);
    await expect.poll(() => carried(page, id)).toContain('Chilled by the Place');
    await expect(page.getByTestId('charge-row')).toHaveCount(0);
    await expect(page.getByText('Dread', { exact: false })).toHaveCount(0);
    await page.screenshot({
      path: test.info().outputPath('02-isolde-chapel.png'),
      fullPage: true,
    });
  });

  test('a Primal visitor is told the place works on her, and corruption comes only with a round she takes part in', async ({
    page,
  }) => {
    await enterWorld(page, 'tobias');
    const id = await characterId(page, PEOPLE.tobias.name);

    await walk(page, 'chapel');

    await expect(page.getByText(LINES.primal).first()).toBeVisible({ timeout: 15000 });
    await expect.poll(() => carried(page, id)).toContain('Worked on by the Place');
    await expect(page.getByTestId('charge-row')).toHaveCount(0);

    const dispatch = async (key: string) => {
      const res = await page.request.post(`/api/actions/characters/${id}/dispatch/`, {
        headers: { 'X-CSRFToken': await csrfToken(page) },
        data: { ref: { backend: 'registry', registry_key: key }, kwargs: {} },
      });
      expect(res.ok(), await res.text()).toBe(true);
    };
    await dispatch('pass_round');
    await dispatch('force_resolve_round');

    // Corruption made him a holder of Dread, so the panel now shows him the band.
    await expect(page.getByTestId('charge-row')).toContainText('Dread: Overwhelming', {
      timeout: 15000,
    });
    await page.screenshot({
      path: test.info().outputPath('03-tobias-after-round.png'),
      fullPage: true,
    });
  });
});
