import { readFileSync } from 'node:fs';

import { test, expect, type Page, type TestInfo } from '@playwright/test';

/**
 * Real-browser evidence for #5203 (Review shows the whole character and says what is left
 * unspent), against a live server (no mocked /api/**), run by
 * `just shot --spec e2e/evidence/review-whole-character-5203.spec.ts` on the `rt_5203`
 * database.
 *
 * Needs the draft `integration_tests.live_seeds.seed_review_whole_character_spec` writes for
 * e2e_test_account; the coordinator writes its result as JSON to the file named by
 * REVIEW_5203_SEED (default /tmp/review-5203-seed.json) before the run.
 *
 * What is expected comes from the issue's "Done when" and the owner's ruling of 2026-12-09
 * (the list names points and picks only), not from what the page prints:
 *
 * - Every stage the player answers is a group, in stage order, named by the stage.
 * - A route with no family reads "Surname" with the tarot card, and nothing reads "Unknown".
 * - Steady Hands (one rank, picked) carries neither "Rank 1" nor "choice"; Kitchen Friends
 *   (rank 2 of 3) reads "Rank 2"; Unschooled (carried) reads "carried".
 * - The seed spends 10 of 30 goal points and 20 skill points, so the list above Submit names
 *   20 goal points and the skill points left, and nothing blank.
 * - After submitting, the restart dialog says it withdraws the application; confirming sends
 *   one DELETE that answers 204.
 */

interface Seed {
  draft_id: number;
  first_name: string;
  one_rank_card: string;
  ranked_card: string;
  carried_card: string;
}

const seed: Seed = JSON.parse(
  readFileSync(process.env.REVIEW_5203_SEED ?? '/tmp/review-5203-seed.json', 'utf8')
);

async function shot(page: Page, info: TestInfo, name: string): Promise<void> {
  await page.screenshot({ path: info.outputPath(name), fullPage: true });
}

async function signIn(page: Page): Promise<void> {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill('e2e_test_account');
  await page.getByPlaceholder('Password').fill('TestPass123!');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

const STAGES = [
  'Origin',
  'Heritage',
  'Lineage',
  'Path',
  'Gift',
  'Attributes & Skills',
  'Appearance',
  'Identity',
  'Final Touches',
];

test('Review shows the whole character, lists what is unspent, and a restart withdraws', async ({
  page,
}, info) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1440, height: 2200 });
  await signIn(page);
  await page.goto('/characters/create');
  await expect(page.getByRole('region', { name: 'Final Touches' })).toBeVisible({
    timeout: 20000,
  });

  // The groups fill from the review payload, which answers after the draft.
  const attributes = page.getByRole('region', { name: 'Attributes & Skills' });
  await expect(attributes.getByText('Strength', { exact: true })).toBeVisible({ timeout: 20000 });

  // 1. Every stage is a group, in order.
  const groups = page.locator('section.review-group');
  await expect(groups).toHaveCount(STAGES.length);
  expect(await groups.evaluateAll((els) => els.map((el) => el.getAttribute('aria-label')))).toEqual(
    STAGES
  );

  // 2. No "Unknown": the Lineage group names the surname and the tarot card.
  const lineage = page.getByRole('region', { name: 'Lineage', exact: true });
  await expect(lineage.getByText('Surname', { exact: true })).toBeVisible();
  await expect(lineage.getByText('Tarot card', { exact: true })).toBeVisible();
  await expect(lineage).toContainText('Review Fool');
  const gift = page.getByRole('region', { name: 'Gift', exact: true });
  await expect(gift).toContainText('Review Gift');
  await expect(gift).toContainText('Technique');
  await expect(gift.getByText('not set', { exact: true })).toHaveCount(0);
  const statNames = await attributes.locator('dt').allTextContents();
  expect(statNames.slice(0, 3)).toEqual(['Strength', 'Agility', 'Stamina']);
  await expect(page.getByText('Unknown', { exact: true })).toHaveCount(0);

  // 3. The cards' tags mark only the exception.
  const cardRow = (name: string) => page.locator('ul.stances li').filter({ hasText: name });
  await expect(cardRow(seed.one_rank_card)).toHaveText(seed.one_rank_card);
  await expect(cardRow(seed.ranked_card)).toHaveText(`${seed.ranked_card}Rank 2`);
  await expect(cardRow(seed.carried_card)).toHaveText(`${seed.carried_card}carried`);

  // 4. One list above Submit.
  const unspent = page.getByRole('list', { name: 'Unspent' });
  await expect(unspent).toContainText('20 goal points');
  await expect(unspent).toContainText('skill points');
  await shot(page, info, '01-review-1440.png');

  // 5. The same page at a phone's width.
  await page.setViewportSize({ width: 390, height: 2200 });
  await shot(page, info, '02-review-390.png');
  await page.setViewportSize({ width: 1440, height: 1200 });

  // 6. Submit: the question names the same unspent things.
  await page.getByRole('button', { name: 'Submit for Review' }).click();
  const question = page.getByRole('dialog');
  await expect(question).toContainText('Left unspent:');
  await expect(question).toContainText('20 goal points');
  await shot(page, info, '03-submit-question.png');
  const submitted = page.waitForResponse(
    (r) => r.url().endsWith(`/drafts/${seed.draft_id}/submit/`) && r.request().method() === 'POST'
  );
  await question.getByRole('button', { name: 'Submit Anyway' }).click();
  expect((await submitted).status()).toBe(201);

  // 7. Restart after submitting: the dialog says it withdraws; confirming deletes the draft.
  await page.getByRole('button', { name: 'Restart character creation' }).click();
  const restart = page.getByRole('dialog');
  await expect(restart).toContainText('This withdraws your application');
  await shot(page, info, '04-restart-dialog.png');
  const deleted = page.waitForResponse(
    (r) => r.url().endsWith(`/drafts/${seed.draft_id}/`) && r.request().method() === 'DELETE'
  );
  await restart.getByRole('button', { name: 'Restart', exact: true }).click();
  expect((await deleted).status()).toBe(204);
});
