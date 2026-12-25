import { readFileSync } from 'node:fs';

import { test, expect, type Browser, type Page } from '@playwright/test';

/**
 * Leaving a table (#5764), against a live server (no mocked /api/**). Runs with
 * `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_leave_table_spec` writes (the real-test
 * workflow seeds them after the server starts and writes the ids to the JSON file named by
 * LEAVE_TABLE_SEED): a table another account runs, where e2e_leave_table_account's character
 * has one seat and a third account's character has the other.
 *
 * The expected results are issue #5764's: the page used to send membership 0 and the server
 * refused it, so the button never worked. The request must name the player's own seat, the
 * page must go back to the list, and the player must be off the member list.
 */

const ACCOUNT = 'e2e_leave_table_account';
const PASSWORD = 'TestPass123!';

interface Seed {
  table_id: number;
  table_name: string;
  gm_account: string;
  leaver_name: string;
  leaver_membership_id: number;
  stayer_name: string;
  stayer_membership_id: number;
}

function readSeed(): Seed {
  return JSON.parse(
    readFileSync(process.env.LEAVE_TABLE_SEED ?? '/tmp/leave-table-seed.json', 'utf8')
  ) as Seed;
}

async function logIn(page: Page, username: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

/** Writes one reading into the run's log, which the evidence answer on a PR quotes. */
const seen = (label: string, value: unknown) => {
  console.log(`[seen] ${label}: ${JSON.stringify(value)}`);
};

/** The table's member list as the server gives it to this page's account. */
async function memberIds(page: Page, seed: Seed): Promise<number[]> {
  const res = await page.request.get(
    `/api/gm/table-memberships/?table=${seed.table_id}&active=true`
  );
  expect(res.ok(), await res.text()).toBe(true);
  const { results } = (await res.json()) as { results: { id: number }[] };
  return results.map((row) => row.id).sort((a, b) => a - b);
}

/** A second browser, signed in as the GM who runs the table. */
async function gmPage(browser: Browser, seed: Seed): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await logIn(page, seed.gm_account);
  return page;
}

test('a player presses Leave Table and is off the table', async ({ page, browser }, info) => {
  test.setTimeout(90_000);
  const seed = readSeed();
  const gm = await gmPage(browser, seed);
  const before = await memberIds(gm, seed);
  seen('seats before, read by the GM', before);
  expect(before).toEqual(
    [seed.leaver_membership_id, seed.stayer_membership_id].sort((a, b) => a - b)
  );

  await logIn(page, ACCOUNT);
  await page.goto(`/tables/${seed.table_id}`);
  await expect(page.getByRole('heading', { name: seed.table_name })).toBeVisible();
  await expect(page.getByText('2Members', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Leave Table' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toHaveCSS('opacity', '1');
  await page.screenshot({ path: info.outputPath('leave-table-confirm.png') });

  const answered = page.waitForResponse((res) => res.request().method() === 'DELETE');
  await dialog.getByRole('button', { name: 'Leave Table' }).click();
  const response = await answered;
  const path = new URL(response.url()).pathname;
  seen('the seat the server gave this player', seed.leaver_membership_id);
  seen('request', `${response.request().method()} ${path}`);
  seen('answer', response.status());
  expect(path).toBe(`/api/gm/table-memberships/${seed.leaver_membership_id}/`);
  expect(response.status()).toBe(204);

  await expect(page).toHaveURL(/\/tables\/?$/);
  await expect(page.getByText("You're not a member of any tables.")).toBeVisible();
  await expect(page.getByRole('link', { name: seed.table_name })).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('left-list-of-tables.png') });

  // The table, read again: closed to the player who left, and without them for its GM.
  const again = await page.request.get(`/api/gm/tables/${seed.table_id}/`);
  seen('the table, read again by the player who left', again.status());
  expect(again.status()).toBe(404);
  const after = await memberIds(gm, seed);
  seen('seats after, read by the GM', after);
  expect(after).toEqual([seed.stayer_membership_id]);

  await gm.goto(`/tables/${seed.table_id}`);
  await gm.getByRole('tab', { name: 'Members' }).click();
  const members = gm.getByRole('tabpanel', { name: 'Members' });
  await expect(members.getByText(seed.stayer_name)).toBeVisible();
  await expect(members.getByText(seed.leaver_name)).toHaveCount(0);
  await gm.screenshot({ path: info.outputPath('members-after-leaving.png') });
});
