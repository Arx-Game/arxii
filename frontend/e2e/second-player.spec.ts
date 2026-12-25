import { readFileSync } from 'node:fs';

import { test, expect, type Page, type TestInfo } from '@playwright/test';

/**
 * The second player of a roster character (#5766), against a live server (no mocked
 * /api/**). Runs with `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_second_player_spec` writes (the
 * real-test workflow seeds them and writes the ids to the JSON file named by
 * SECOND_PLAYER_SEED): "Perrin Handover", level 3 and 30 years old with 40 XP earned,
 * whom e2e_first_player gave up and e2e_second_player plays now. Level 3 earns two stat
 * points and 30 years earn three maturation points. The spending test runs once against
 * a database: a second run finds the points spent.
 */

const FIRST_PLAYER = 'e2e_first_player';
const SECOND_PLAYER = 'e2e_second_player';
const PASSWORD = 'TestPass123!';
const OWNER_PAGES = ['stat-points', 'maturation', 'xp-ledger'];

interface Seed {
  roster_entry_id: number;
  sheet_id: number;
}

interface Points {
  available_points: number;
  stats: { name: string; value: number }[];
}

const seed = (): Seed =>
  JSON.parse(
    readFileSync(process.env.SECOND_PLAYER_SEED ?? '/tmp/second-player-seed.json', 'utf8')
  ) as Seed;

async function logIn(page: Page, username: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

async function points(page: Page, name: 'stat-points' | 'maturation'): Promise<Points> {
  const res = await page.request.get(`/api/character-sheets/${seed().sheet_id}/${name}/`);
  expect(res.status(), await res.text()).toBe(200);
  return (await res.json()) as Points;
}

/** The part of the Growth page under one subheading ("Stat points", "Maturation"). */
const panel = (page: Page, heading: string) =>
  page
    .locator('.refsheet-stack')
    .filter({ has: page.locator(':scope > *', { hasText: new RegExp(`^${heading}$`) }) });

const shot = (page: Page, info: TestInfo, name: string) =>
  page.screenshot({ path: info.outputPath(name), fullPage: true });

test('the second player spends the points and reads the ledger', async ({ page }, testInfo) => {
  await logIn(page, SECOND_PLAYER);
  await page.goto(`/characters/${seed().roster_entry_id}`);
  await page.getByRole('button', { name: 'Growth', exact: true }).click();
  await expect(page.getByTestId('xp-ledger-card')).toContainText('40 XP', { timeout: 15000 });
  await shot(page, testInfo, 'growth-before.png');

  for (const [heading, name, before] of [
    ['Stat points', 'stat-points', 2],
    ['Maturation', 'maturation', 3],
  ] as const) {
    expect((await points(page, name)).available_points).toBe(before);
    const strength = panel(page, heading).locator('li', { hasText: /strength/i });
    await strength.getByRole('button', { name: '+10' }).click();
    await expect.poll(async () => (await points(page, name)).available_points).toBe(before - 1);
  }
  // 20 at the start, +10 for each of the two points.
  const { stats } = await points(page, 'maturation');
  expect(stats.find((stat) => stat.name.toLowerCase() === 'strength')?.value).toBe(40);
  await expect(panel(page, 'Maturation')).toContainText(/strength \(40/i);
  await shot(page, testInfo, 'growth-after.png');
});

test('the player who left cannot open them', async ({ page }, testInfo) => {
  await logIn(page, FIRST_PLAYER);
  await page.goto(`/characters/${seed().roster_entry_id}`);
  await expect(page.getByText('Perrin Handover').first()).toBeVisible({ timeout: 15000 });
  await expect(page.getByRole('button', { name: 'Growth', exact: true })).toHaveCount(0);
  await shot(page, testInfo, 'the-player-who-left.png');
  for (const name of OWNER_PAGES) {
    const res = await page.request.get(`/api/character-sheets/${seed().sheet_id}/${name}/`);
    expect(res.status(), name).toBe(404);
  }
});
