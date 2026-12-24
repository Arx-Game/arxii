import { readFileSync } from 'node:fs';

import { test, expect, type Browser, type Page } from '@playwright/test';

/**
 * Two players duel on the website until somebody wins, and again until one flees (#5753),
 * against a live server (no mocked /api/**). Runs with `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_duel_spec` writes for its own two
 * accounts (the real-test workflow writes the ids to the JSON file named by DUEL_SEED): two
 * characters in a yard that has no scene. Each player has their own browser session.
 *
 * The rolls are real. The test checks what every roll shares: a round opens as soon as the
 * last one has resolved, nobody presses anything for it, and the duel ends. How many rounds
 * the last blow or the flight takes is up to the dice, so both have a generous limit.
 */

interface Seed {
  challenger_name: string;
  challenger_character_id: number;
  challenged_name: string;
  challenged_character_id: number;
  challenged_persona_id: number;
}

function readSeed(): Seed {
  return JSON.parse(readFileSync(process.env.DUEL_SEED ?? '/tmp/duel-seed.json', 'utf8')) as Seed;
}

const CHALLENGER_ACCOUNT = 'e2e_duel_challenger';
const CHALLENGED_ACCOUNT = 'e2e_duel_challenged';
const PASSWORD = 'TestPass123!';
const MOST_ROUNDS = 25;

interface Encounter {
  id: number;
  status: string;
  round_number: number;
  outcome: string;
  pace_mode: string;
  duel_winner: { id: number; name: string } | null;
}

async function logIn(page: Page, username: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

/** One player's own browser session, in the world as their character. */
async function enterAs(browser: Browser, username: string, character: string): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  await logIn(page, username);
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${character}"], button[title="Switch to ${character}"], ` +
        `button[title="${character}"], button:has-text("${character}")`
    )
    .first()
    .click({ timeout: 30000 });
  await expect(page.getByText('In world', { exact: true })).toBeVisible({ timeout: 30000 });
  return page;
}

async function challenge(page: Page, seed: Seed) {
  const cookies = await page.context().cookies();
  const response = await page.request.post(
    `/api/actions/characters/${seed.challenger_character_id}/dispatch/`,
    {
      headers: {
        'X-CSRFToken': cookies.find((cookie) => cookie.name === 'csrftoken')?.value ?? '',
      },
      data: {
        ref: { backend: 'registry', registry_key: 'challenge' },
        kwargs: { target: seed.challenged_persona_id },
      },
    }
  );
  expect(response.ok(), await response.text()).toBe(true);
}

/** The newest fight the player may read. */
async function newestFight(page: Page): Promise<Encounter> {
  const list = await page.request.get('/api/combat/');
  const newest = ((await list.json()) as { results: { id: number }[] }).results[0];
  return (await (await page.request.get(`/api/combat/${newest.id}/`)).json()) as Encounter;
}

async function openCombat(page: Page) {
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click({ timeout: 30000 });
  await expect(page.getByTestId('your-turn-section')).toBeVisible({ timeout: 30000 });
}

/** The page shows this round and lets the player choose in it. */
async function seesRound(page: Page, round: number) {
  await expect(page.getByTestId('round-flow-summary')).toContainText(`Round ${round} `, {
    timeout: 20000,
  });
  await expect(page.getByTestId('ready-badge')).toHaveCount(0);
}

async function guard(page: Page) {
  await page.getByTestId('guard-confirm-btn').click();
}

async function acceptInTheToast(page: Page) {
  // The duel inbox is polled every 15 seconds.
  await page.getByTestId('duel-toast-accept-btn').click({ timeout: 40000 });
}

function shotPath(name: string): string {
  return `test-results/duel-${name}.png`;
}

test.describe('a duel goes on to its end (#5753)', () => {
  test('three rounds and a victory, then a second duel that ends when one flees', async ({
    browser,
  }) => {
    test.setTimeout(480_000);
    const seed = readSeed();
    const ansa = await enterAs(browser, CHALLENGER_ACCOUNT, seed.challenger_name);
    const bram = await enterAs(browser, CHALLENGED_ACCOUNT, seed.challenged_name);

    await challenge(ansa, seed);
    await acceptInTheToast(bram);

    // The scene the duel made is announced, so both pages offer the fight with no reload.
    await openCombat(ansa);
    await openCombat(bram);
    const opened = await newestFight(ansa);
    expect(opened).toMatchObject({ status: 'declaring', round_number: 1, pace_mode: 'ready' });
    await ansa.screenshot({ path: shotPath('round-1') });

    for (const round of [1, 2, 3]) {
      await seesRound(ansa, round);
      await seesRound(bram, round);
      await guard(ansa);
      // One of them is ready: the round waits for the other.
      await expect(ansa.getByTestId('ready-badge')).toBeVisible();
      expect((await newestFight(ansa)).round_number).toBe(round);
      await guard(bram);
      await seesRound(ansa, round + 1);
    }
    await ansa.screenshot({ path: shotPath('round-4') });

    // From here Ansa strikes until a blow ends it.
    let fight = await newestFight(ansa);
    while (fight.status !== 'completed' && fight.round_number < MOST_ROUNDS) {
      const round = fight.round_number;
      await seesRound(ansa, round);
      await seesRound(bram, round);
      await ansa.getByTestId('leading-pick').click();
      const target = ansa.getByTestId('combatant-target-picker');
      // The foe is listed first; the same player is offered again among the allies.
      await target
        .getByRole('button', { name: new RegExp(seed.challenged_name) })
        .first()
        .click();
      await ansa.getByTestId('strike-confirm-btn').click();
      await expect(ansa.getByTestId('strike-declared-badge')).toBeVisible();
      await ansa.getByTestId('submit-declarations-btn').click();
      await expect(ansa.getByTestId('ready-badge')).toBeVisible();
      await guard(bram);
      await expect
        .poll(
          async () => {
            fight = await newestFight(ansa);
            return fight.status === 'completed' || fight.round_number > round;
          },
          { timeout: 20000 }
        )
        .toBe(true);
    }
    expect(fight).toMatchObject({ status: 'completed', outcome: 'victory' });
    await expect
      .poll(async () => (await newestFight(ansa)).duel_winner?.name, { timeout: 20000 })
      .toBe(seed.challenger_name);
    await expect(ansa.getByText('Victory', { exact: true }).first()).toBeVisible({
      timeout: 20000,
    });
    await ansa.screenshot({ path: shotPath('won') });

    // The second duel, in the same scene. Bram runs until he gets away.
    const first = fight.id;
    await challenge(ansa, seed);
    await acceptInTheToast(bram);
    await expect
      .poll(async () => (await newestFight(ansa)).id, { timeout: 20000 })
      .toBeGreaterThan(first);
    for (const page of [ansa, bram]) {
      await page.reload();
      await expect(page.getByText('In world', { exact: true })).toBeVisible({ timeout: 30000 });
      await openCombat(page);
    }
    fight = await newestFight(ansa);
    while (fight.status !== 'completed' && fight.round_number < MOST_ROUNDS) {
      const round = fight.round_number;
      await seesRound(ansa, round);
      await seesRound(bram, round);
      await guard(ansa);
      await expect(ansa.getByTestId('ready-badge')).toBeVisible();
      await bram.getByTestId('flee-btn').click();
      await expect
        .poll(
          async () => {
            fight = await newestFight(ansa);
            return fight.status === 'completed' || fight.round_number > round;
          },
          { timeout: 20000 }
        )
        .toBe(true);
    }
    expect(fight).toMatchObject({ status: 'completed', outcome: 'victory' });
    await expect
      .poll(async () => (await newestFight(ansa)).duel_winner?.name, { timeout: 20000 })
      .toBe(seed.challenger_name);
    await expect(ansa.getByText('Victory', { exact: true }).first()).toBeVisible({
      timeout: 20000,
    });
    await ansa.screenshot({ path: shotPath('fled') });
  });
});
