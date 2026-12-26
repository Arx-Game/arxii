import { readFileSync } from 'node:fs';

import { test, expect, type Page } from '@playwright/test';

import { recordWebSockets, type SocketLog } from './support/socketLog';

/**
 * Helping somebody held for trial, on the wanted board (#5728), against a live server (no
 * mocked /api/**). Runs with `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_wanted_board_spec` writes (the real-test
 * workflow seeds them and writes the names to the JSON file named by WANTED_BOARD_SEED):
 * e2e_wanted_board_account plays Hobb, who stands at a notice board. Ysmay is held for trial
 * there, and nobody has submitted evidence in her case.
 */

const ACCEPTED = 'Your submission reaches the magistrates.';
const REFUSED = 'You have already submitted evidence in this case.';

interface Seed {
  character_name: string;
  held_name: string;
  case_id: number;
}

function readSeed(): Seed {
  return JSON.parse(
    readFileSync(process.env.WANTED_BOARD_SEED ?? '/tmp/wanted-board-seed.json', 'utf8')
  ) as Seed;
}

async function logIn(page: Page) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill('e2e_wanted_board_account');
  await page.getByPlaceholder('Password').fill('TestPass123!');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

let sockets: SocketLog;
test.beforeEach(({ page }) => {
  sockets = recordWebSockets(page);
});
test.afterEach(async () => {
  await sockets.attach(test.info());
});

test('a second submission of real evidence is refused, once, on the wanted board', async ({
  page,
}) => {
  const seed = readSeed();
  await page.setViewportSize({ width: 1440, height: 900 });
  await logIn(page);
  await page.goto('/game');
  await page.getByRole('button', { name: seed.character_name }).first().click({ timeout: 15000 });

  const board = page.getByTestId('wanted-board');
  await expect(board.getByText(seed.held_name, { exact: true })).toBeVisible({ timeout: 15000 });

  const submitEvidence = async () => {
    const answered = page.waitForResponse((r) => r.url().includes('/api/justice/cases/evidence/'));
    await board.getByRole('button', { name: 'Help them' }).click();
    await board.getByRole('button', { name: 'Submit evidence' }).click();
    const response = await answered;
    expect(response.request().postDataJSON()).toEqual({ case: seed.case_id, manufactured: false });
    return response;
  };

  const first = await submitEvidence();
  expect(first.status()).toBe(201);
  expect(await first.json()).toEqual({ status: 'awaiting_trial', evidence_total: 10 });
  await expect(board.getByText(ACCEPTED, { exact: true })).toBeVisible();

  const second = await submitEvidence();
  expect(second.status()).toBe(400);
  await expect(board.getByText(REFUSED, { exact: true })).toBeVisible();
  await expect(page.getByText(REFUSED)).toHaveCount(1);
  await expect(page.getByText(ACCEPTED)).toHaveCount(0);

  await board.scrollIntoViewIfNeeded();
  await page.screenshot({ path: test.info().outputPath('wanted-board-after-refusal.png') });
});
