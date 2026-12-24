import { readFileSync } from 'node:fs';

import { test, expect, type Page } from '@playwright/test';

/**
 * The Hooks tab of a GM's table (#5693), against a live server (no mocked /api/**). Runs with
 * `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_table_hooks_spec` writes (the real-test
 * workflow seeds them and writes the ids to the JSON file named by TABLE_HOOKS_SEED): a table
 * e2e_table_gm runs, and two members with one hook each. Calista's player sent the table a
 * request, which is their agreement. Wat's player has done nothing.
 */

const NOT_AGREED =
  "This character's player has not agreed to play at this table yet. The hooks open when the " +
  "player offers you the character's story, claims your invite to the character, or sends " +
  'this table a request.';

interface Seed {
  table_id: number;
  agreed_name: string;
  agreed_hook: string;
  closed_sheet_id: number;
  closed_name: string;
  closed_hook: string;
}

function readSeed(): Seed {
  return JSON.parse(
    readFileSync(process.env.TABLE_HOOKS_SEED ?? '/tmp/table-hooks-seed.json', 'utf8')
  ) as Seed;
}

async function logIn(page: Page) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill('e2e_table_gm');
  await page.getByPlaceholder('Password').fill('TestPass123!');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

test('a GM reads the hooks of a player who agreed, and why the others are closed', async ({
  page,
}) => {
  const seed = readSeed();
  await page.setViewportSize({ width: 1280, height: 900 });
  await logIn(page);
  await page.goto(`/tables/${seed.table_id}`);
  await page.getByRole('tab', { name: 'Hooks', exact: true }).click();

  const agreed = page.getByRole('region', { name: seed.agreed_name, exact: true });
  await expect(agreed.getByText(seed.agreed_hook, { exact: true })).toBeVisible({ timeout: 15000 });
  await expect(agreed.getByText(NOT_AGREED)).toHaveCount(0);

  const closed = page.getByRole('region', { name: seed.closed_name, exact: true });
  await expect(closed.getByText(NOT_AGREED, { exact: true })).toBeVisible();
  await expect(closed.getByRole('button')).toHaveCount(0);
  expect(await page.content()).not.toContain(seed.closed_hook);

  // The page never received it: the server refuses the hooks themselves.
  const refused = await page.request.get(
    `/api/gm/tables/${seed.table_id}/players/${seed.closed_sheet_id}/hooks/`
  );
  expect(refused.status()).toBe(403);
  expect(await refused.text()).not.toContain(seed.closed_hook);

  await page.screenshot({ path: test.info().outputPath('table-hooks.png'), fullPage: true });
});
