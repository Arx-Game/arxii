import { readFileSync } from 'node:fs';

import {
  test,
  expect,
  type Browser,
  type Locator,
  type Page,
  type TestInfo,
} from '@playwright/test';

/**
 * Review evidence for #5347 (burning the Abyss), against a live server (no mocked /api/**), run
 * by `just shot --spec e2e/evidence/abyss-burn-5347.spec.ts` on the `rt_5347` database.
 *
 * Needs the rows `integration_tests.live_seeds.seed_abyss_burn_spec` writes (the coordinator
 * writes its result to the JSON file named by ABYSS_BURN_SEED, default /tmp/abyss-burn-seed.json),
 * and the seed run again before every run of this spec: a cast spends the caster's balances and
 * moves her thread, and an answered nudge is gone, and the seed puts each back. The tests run in
 * the order written (workers=1): the second one casts, so the first must read the panel before it.
 *
 * The cast: e2e_test_account plays Ysmay Cinderwell, 70 percent Primal and 30 percent Abyssal, in
 * a running scene with no fight (a scene with no encounter pays the surplus). Her thread holds 8
 * Devotion (Primal, leading) and 2 Cruelty (Abyssal); she holds 14 Devotion and 9 Cruelty. Her
 * technique channels 20 intensity at control 22: a burn's ceiling is half the intensity, 10, and
 * spare control is 2. Devotion is kindled at the third strength.
 *
 * Expected values come from the approved demo and the issue's rules, not from running the code:
 *
 * - The pull costs 1 Devotion, so 13 are left to burn; Cruelty stays at 9.
 * - Burning 3 Devotion and 3 Cruelty reaches 6. The thread is 2 of 10 Abyssal, so the Abyss's
 *   share is floor(20 percent of 6) = 1; with the 2 spare control, safe is 3 and nothing is past
 *   it, so no warning shows.
 * - Burning 3 Devotion and 7 Cruelty reaches 10, the ceiling: floor(20 percent of 10) = 2 plus 2
 *   is 4 safe, and 7 - 4 = 3 are past safe. One warning box says so with no number, and the
 *   power preview has a burn line for each resonance named for the points
 *   reached.
 * - "It's always additive": the same ten points burned as Devotion alone are worth less, so the
 *   preview's total is greater than the "Primal alone" figure under it, and the lines add up to
 *   the total.
 * - The cast result says the Abyss went past the safe margin ("You pushed the Abyss past the
 *   safe margin. You roll to contain it.") and the sentences for what the surplus did, which the cast response carries.
 * - A Compulsion that wants a resonance worked in names that resonance on its card, says each
 *   cast with a pulled thread needs the resist check, and offers
 *   Break Free with its check and difficulty. It carries no "If you declare nothing, you attack"
 *   note: that one belongs to a Compulsion that wants an attack.
 * - A nudge a vow perk offered waits for its patient: the line says what the technique did, which
 *   perk offers what, and that declining keeps the heal. Accepting or declining answers it.
 * - A friend in danger kindles the resonances of the thread tied to her (third strength), a
 *   covenant in bad shape kindles the resonance of the covenant thread (second), and a resonance
 *   on neither is not kindled.
 *
 * One named PNG per frame of the approved demo (.demos/issue-5347-burning-the-abyss.html), in the
 * demo's order, each written to the test's own output folder, which `just shot` lists when the run
 * ends. The tests are independent: one failing does not hide the others.
 *
 * Left out, and why:
 * - Screen 1's edge line: it needs a target the caster picks in a second popover; the edge is
 *   covered by the journeys in test_affinity_edges_journeys.py. Its "Kindled Cruelty, 20 percent
 *   of the thread" line is left out too: only the cast's own resonance is kindled here.
 * - Screen 2's other results (the clean and the large surplus) and its containment roll's outcome
 *   line: the seed sets no Soulfray resilience check, and every strain result reaches the whole
 *   burn, so one cast is the one frame. The surplus row spreads into the thread alone; the
 *   aura, scar and corruption rows are covered by test_adding_the_abyss_journeys.py.
 * - Screen 3's cast frame (a failed resist forcing Cruelty into a cast): the dice decide it. The
 *   card that promises it is the frame.
 * - Screen 4's heal preview (the wound's edge): it needs a wound and a heal cast at it; the edge
 *   is covered by test_corrupting_and_redemptive_heals_journeys.py. The patient's prompt, the
 *   half the player answers, is the frame.
 * - Screen 6 and the admin forms: rows and staff pages, not screens of the web app.
 *
 * The containment panel the cast result is drawn from (`ContainmentPanel` in ActionResult.tsx)
 * is only reached through `ActionResult` called with a structured `result`, and the scene feed
 * calls it with the line's text alone. The second test asserts it on the page after the cast;
 * if it fails there, the sentences reached the response and never the player's screen.
 */

const ACCOUNT = 'e2e_test_account';
const PASSWORD = 'TestPass123!';
const VIEWPORT = { width: 1440, height: 900 };
const PUSHED = 'You pushed the Abyss past the safe margin. You roll to contain it.';

interface Seed {
  player_password: string;
  scene_id: number;
  scene_name: string;
  caster_name: string;
  caster_id: number;
  technique_name: string;
  thread_id: number;
  devotion_id: number;
  devotion_name: string;
  cruelty_id: number;
  cruelty_name: string;
  devotion_balance: number;
  cruelty_balance: number;
  compelled_username: string;
  compelled_name: string;
  compelled_encounter_id: number;
  compelled_condition_name: string;
  compelled_resonance_name: string;
  compelled_check_name: string;
  patient_username: string;
  patient_name: string;
  patient_id: number;
  patient_scene_id: number;
  nudge_accept_id: number;
  nudge_accept_name: string;
  nudge_accept_healer: string;
  nudge_accept_technique: string;
  nudge_accept_vow: string;
  nudge_decline_id: number;
  nudge_decline_name: string;
  nudge_decline_healer: string;
  nudge_decline_technique: string;
  nudge_decline_vow: string;
  kindled_username: string;
  kindled_name: string;
  kindled_scene_id: number;
  tie_resonance_name: string;
  covenant_resonance_name: string;
  untouched_resonance_name: string;
}

function readSeed(): Seed {
  return JSON.parse(
    readFileSync(process.env.ABYSS_BURN_SEED ?? '/tmp/abyss-burn-seed.json', 'utf8')
  ) as Seed;
}

async function logIn(page: Page, username: string, password: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(password);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

/** A fresh browser context signed in as one account, so each account reads on its own. */
async function signedInPage(browser: Browser, username: string, password: string): Promise<Page> {
  const context = await browser.newContext({ viewport: VIEWPORT });
  const page = await context.newPage();
  await logIn(page, username, password);
  return page;
}

/** One PNG of `target` (the page when none is given), named for the demo screen it matches. */
async function shot(testInfo: TestInfo, name: string, target: Page | Locator) {
  await target.screenshot({ path: testInfo.outputPath(name) });
}

/** A toast (a line the player reads once) holding `text`. */
function toastWith(page: Page, text: string | RegExp): Locator {
  return page.locator('[data-sonner-toast]').filter({ hasText: text });
}

/** The play page, entered as the account's only character (`name`). */
async function enterGame(page: Page, name: string) {
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${name}"], button[title="Switch to ${name}"], ` +
        `button[title="${name}"], button:has-text("${name}")`
    )
    .first()
    .click({ timeout: 30000 });
}

/** The scene's cast panel, open on the seed's technique; returns the cast list. */
async function openCast(page: Page, seed: Seed): Promise<Locator> {
  await page.goto(`/scenes/${seed.scene_id}`);
  await page.locator('button:has(svg.lucide-swords)').click();
  await page.getByRole('button', { name: 'Cast', exact: true }).click();
  const list = page.locator('#cast-section');
  await list
    .getByRole('button', { name: new RegExp(seed.technique_name) })
    .first()
    .click();
  return list;
}

/** Pull the caster's thread at tier 1: the Strain area with its burn rows then appears. */
async function pullThread(page: Page, seed: Seed) {
  await page.getByTestId(`tier-btn-${seed.thread_id}-1`).click();
  await expect(page.getByTestId('pull-burn')).toBeVisible({ timeout: 30000 });
}

function burnInput(page: Page, resonanceId: number): Locator {
  return page.getByTestId(`pull-burn-input-${resonanceId}`);
}

/** Set the points burned of each resonance, in order, and wait for each value to hold. */
async function setBurn(page: Page, seed: Seed, devotion: number, cruelty: number) {
  await burnInput(page, seed.devotion_id).fill(String(devotion));
  await expect(burnInput(page, seed.devotion_id)).toHaveValue(String(devotion));
  await burnInput(page, seed.cruelty_id).fill(String(cruelty));
  await expect(burnInput(page, seed.cruelty_id)).toHaveValue(String(cruelty));
}

/** The numbers in the power preview's lines, signed as the page prints them, and its total. */
async function powerNumbers(power: Locator): Promise<{ lines: number[]; total: number }> {
  const lines = await power
    .locator('[data-testid^="cast-power-line-"] span.font-mono')
    .allInnerTexts();
  const total = await power.getByTestId('cast-power-total').locator('span.font-mono').innerText();
  return { lines: lines.map((text) => Number(text.replace('+', ''))), total: Number(total) };
}

test.use({ viewport: VIEWPORT });

test.describe('A mage adds the Abyss to a cast (#5347)', () => {
  test('screen 1: the scene cast panel stokes Devotion and Cruelty with the safe amount and the power line by line', async ({
    browser,
  }, testInfo) => {
    test.setTimeout(120_000);
    const seed = readSeed();
    const page = await signedInPage(browser, ACCOUNT, PASSWORD);
    const list = await openCast(page, seed);
    await pullThread(page, seed);

    // One row for each resonance she holds, with its affinity and what is left to burn. The
    // pull costs 1 Devotion, so 13 of the 14 are left; Cruelty is untouched.
    const devotionRow = page.getByTestId(`pull-burn-row-${seed.devotion_id}`);
    const crueltyRow = page.getByTestId(`pull-burn-row-${seed.cruelty_id}`);
    await expect(devotionRow.getByTestId(`pull-burn-label-${seed.devotion_id}`)).toContainText(
      `${seed.devotion_name} (Primal)`
    );
    await expect(crueltyRow.getByTestId(`pull-burn-label-${seed.cruelty_id}`)).toContainText(
      `${seed.cruelty_name} (Abyssal)`
    );
    await expect(page.getByTestId(`pull-burn-balance-${seed.devotion_id}`)).toHaveText(
      `of ${seed.devotion_balance - 1} in balance`
    );
    await expect(page.getByTestId(`pull-burn-balance-${seed.cruelty_id}`)).toHaveText(
      `of ${seed.cruelty_balance} in balance`
    );

    // 3 Devotion and 3 Cruelty reach 6: safe is floor(20 percent of 6) + 2 = 3, none past it.
    await setBurn(page, seed, 3, 3);
    await expect(page.getByTestId(`pull-burn-safe-tick-${seed.cruelty_id}`)).toHaveText('safe 3', {
      timeout: 20000,
    });
    await expect(page.getByTestId('safe-abyss')).toHaveCount(0);
    await expect(page.getByTestId('safe-abyss-surplus')).toHaveCount(0);

    // 3 Devotion and 7 Cruelty reach 10, the ceiling: safe is floor(20 percent of 10) + 2 = 4.
    await setBurn(page, seed, 3, 7);
    await expect(page.getByTestId('pull-burn-ceiling')).toHaveText(/^10 of 10 /, {
      timeout: 20000,
    });
    await expect(page.getByTestId(`pull-burn-safe-tick-${seed.cruelty_id}`)).toHaveText('safe 4', {
      timeout: 20000,
    });
    await expect(page.getByText('Safe Abyss for this cast')).toHaveCount(0);
    await expect(page.getByTestId('safe-abyss-parts')).toHaveCount(0);
    // 7 - 4 = 3 are past safe: one box says so, and no separate corruption box shows.
    const surplus = page.getByTestId('safe-abyss-surplus');
    await expect(surplus).toContainText('Past the safe margin.');
    await expect(surplus).toContainText('This can cause mishaps and corruption.');
    await expect(page.getByTestId('pull-burn-corruption')).toHaveCount(0);
    await expect(page.getByTestId('pull-burn-check')).toContainText(
      'A strain roll decides how much of what you stoke takes hold.'
    );

    // The power preview: the pull, the kindled Devotion (free), a burn line per resonance and
    // the technique's own line, which add up to the total.
    const power = page.getByTestId('cast-power');
    await expect(power.getByTestId('cast-power-line-technique')).toContainText(seed.technique_name);
    // The seeded pull gives a bonus to the roll, not power, so the power lines carry no pull line.
    const kindled = power.getByTestId('cast-power-line-kindled');
    await expect(kindled).toContainText(`Kindled ${seed.devotion_name}`);
    await expect(kindled).toContainText('+6');
    await expect(power.getByTestId('cast-power-line-burn')).toHaveCount(2);
    await expect(power).toContainText(`Stoked ${seed.devotion_name}`);
    await expect(power).toContainText(`Stoked ${seed.cruelty_name}`);
    await expect(power).not.toContainText('Stoke:');
    await expect(power.getByTestId('cast-power-alone')).toHaveCount(0);
    const { lines, total } = await powerNumbers(power);
    expect(
      lines.reduce((sum, value) => sum + value, 0),
      'the lines add up to the total'
    ).toBe(total);
    await power.scrollIntoViewIfNeeded();
    await shot(testInfo, '01a-cast-panel-burn-safe-abyss-and-power-preview.png', list);
    await shot(testInfo, '01b-cast-panel-page.png', page);
  });

  test('screen 2: the cast is made and its result names the surplus and what landed from it', async ({
    browser,
  }, testInfo) => {
    test.setTimeout(120_000);
    const seed = readSeed();
    const page = await signedInPage(browser, ACCOUNT, PASSWORD);
    await openCast(page, seed);
    await pullThread(page, seed);
    await setBurn(page, seed, 3, 7);
    await expect(page.getByTestId('safe-abyss-surplus')).toContainText('Past the safe margin.', {
      timeout: 20000,
    });

    const cast = page.waitForResponse(
      (r) => r.url().includes('/api/action-requests/cast/') && r.request().method() === 'POST'
    );
    await page.getByRole('button', { name: new RegExp(`^Cast ${seed.technique_name}`) }).click();
    const response = await cast;
    expect(response.status(), await response.text()).toBe(201);
    const technique = (
      (await response.json()) as {
        result: {
          technique_result: {
            containment_lines?: string[];
            power_parts?: { label: string; value: number }[];
            power_total?: number;
          } | null;
        };
      }
    ).result.technique_result;

    // What the cast response carries: the sentence naming the 3 past safe first, then a line for
    // each place the surplus landed (the thread, here), and the power as one row per part.
    const lines = technique?.containment_lines ?? [];
    expect(lines[0]).toBe(PUSHED);
    expect(lines.length, 'a line for what landed from the surplus').toBeGreaterThanOrEqual(2);
    expect(lines.slice(1).join(' ')).toContain(seed.devotion_name);
    const parts = technique?.power_parts ?? [];
    const labels = parts.map((part) => part.label);
    expect(labels.slice(0, 2)).toEqual(['Technique', 'Kindled']);
    // One row per stoked resonance; their order follows the burn and is not part of the claim.
    expect([...labels.slice(2)].sort()).toEqual(
      [`Stoked ${seed.cruelty_name}`, `Stoked ${seed.devotion_name}`].sort()
    );
    expect(parts[1].value).toBe(6);
    expect(parts.reduce((sum, part) => sum + part.value, 0)).toBe(technique?.power_total);

    // What she reads on the page.
    const result = page.getByTestId('cast-ledger-result');
    await expect(result).toBeVisible({ timeout: 20000 });
    await shot(testInfo, '02a-cast-result.png', page);
    const panel = page.getByTestId('containment-panel');
    await expect(
      panel,
      'the containment panel is on the page after the cast (ActionResult is called with the line only)'
    ).toBeVisible({ timeout: 10000 });
    await expect(panel.getByTestId('containment-pushed')).toHaveText(PUSHED);
    await expect(panel.getByTestId('containment-landed')).toContainText(seed.devotion_name);
    await shot(testInfo, '02b-containment-panel.png', panel);
  });

  test('screen 3: the Compulsion card names its resonance, what a missed resist stokes, and Break Free', async ({
    browser,
  }, testInfo) => {
    test.setTimeout(120_000);
    const seed = readSeed();
    const page = await signedInPage(browser, seed.compelled_username, seed.player_password);
    await enterGame(page, seed.compelled_name);
    await page
      .getByRole('navigation', { name: 'Sidebar modes' })
      .getByRole('button', { name: 'Combat', exact: true })
      .click({ timeout: 30000 });
    await expect(page.getByTestId('your-turn-section')).toBeVisible({ timeout: 30000 });

    const banner = page.getByTestId('compulsion-banner');
    await expect(banner).toBeVisible({ timeout: 30000 });
    await expect(banner).toContainText(
      `${seed.compelled_condition_name} compels: work ${seed.compelled_resonance_name} into your magic.`
    );
    const forced = banner.getByTestId('compulsion-forced-burn');
    await expect(forced).toContainText(
      `Each cast with a pulled thread needs a ${seed.compelled_check_name} check.`
    );
    await expect(forced).not.toContainText('missed resist');
    const breakFree = banner.getByTestId('compulsion-break-free');
    await expect(breakFree).toContainText(
      new RegExp(
        `Break Free: a ${seed.compelled_check_name} check, difficulty \\d+\\. ` +
          'Pass, and it stays off until this scene ends\\.'
      )
    );
    // One Break Free button per condition: it sits on the condition's own row, not the card.
    await expect(banner.getByTestId('compulsion-break-free-button')).toHaveCount(0);
    await expect(
      page.getByTestId('your-turn-section').locator('[data-testid^="break-free-"]')
    ).toHaveCount(1);
    // The note about attacking belongs to a Compulsion that wants an attack, not this one.
    await expect(page.getByTestId('compulsion-declare-note')).toHaveCount(0);

    await banner.scrollIntoViewIfNeeded();
    await shot(testInfo, '03a-compulsion-card.png', banner);
    await shot(testInfo, '03b-combat-panel.png', page);

    // Severity is the struggle meter (#5353): the condition's own page draws it as a bar.
    await page
      .locator('[data-testid^="condition-badge-"]')
      .filter({ has: page.locator(`[aria-label*="${seed.compelled_condition_name}"]`) })
      .or(page.getByRole('button', { name: new RegExp(seed.compelled_condition_name) }))
      .first()
      .click();
    const meter = page.getByRole('meter', { name: 'Severity' });
    await expect(meter).toBeVisible({ timeout: 15000 });
    const now = Number(await meter.getAttribute('aria-valuenow'));
    const max = Number(await meter.getAttribute('aria-valuemax'));
    expect(now).toBeGreaterThan(0);
    expect(max).toBeGreaterThanOrEqual(now);
    await expect(page.getByTestId('condition-modal-severity')).toContainText(`${now} / ${max}`);
    await shot(testInfo, '03c-severity-bar.png', page.getByRole('dialog'));
  });

  test('screen 4: the patient answers a nudge a vow perk offered, accepting one and declining the other', async ({
    browser,
  }, testInfo) => {
    test.setTimeout(120_000);
    const seed = readSeed();
    const page = await signedInPage(browser, seed.patient_username, seed.player_password);
    await page.goto(`/scenes/${seed.patient_scene_id}`);

    const prompt = page.getByTestId('nudge-consent-prompt');
    await expect(prompt).toBeVisible({ timeout: 45000 });
    const accept = prompt.getByTestId(`nudge-consent-${seed.nudge_accept_id}`);
    const decline = prompt.getByTestId(`nudge-consent-${seed.nudge_decline_id}`);
    for (const [card, healer, technique, vow, nudge] of [
      [
        accept,
        seed.nudge_accept_healer,
        seed.nudge_accept_technique,
        seed.nudge_accept_vow,
        seed.nudge_accept_name,
      ],
      [
        decline,
        seed.nudge_decline_healer,
        seed.nudge_decline_technique,
        seed.nudge_decline_vow,
        seed.nudge_decline_name,
      ],
    ] as const) {
      await expect(card).toContainText(`${healer}'s ${technique} mended you.`);
      await expect(card).toContainText(`Their vow perk ${vow} also offers ${nudge}.`);
      await expect(card).toContainText('Decline, and you keep the heal.');
      await expect(card.getByRole('button', { name: 'Accept the nudge' })).toBeVisible();
      await expect(card.getByRole('button', { name: 'Decline the nudge' })).toBeVisible();
    }
    await prompt.scrollIntoViewIfNeeded();
    await shot(testInfo, '04a-patient-nudge-prompt.png', prompt);
    await shot(testInfo, '04b-patient-scene.png', page);

    // Accepting one takes it on and leaves the other waiting; declining the other keeps the heal.
    await accept.getByTestId(`nudge-accept-${seed.nudge_accept_id}`).click();
    await expect(
      toastWith(page, `You accept ${seed.nudge_accept_name}. It takes hold of you.`)
    ).toBeVisible({ timeout: 15000 });
    await expect(accept).toHaveCount(0, { timeout: 15000 });
    await expect(decline).toBeVisible();
    await decline.getByTestId(`nudge-decline-${seed.nudge_decline_id}`).click();
    await expect(
      toastWith(page, `You decline ${seed.nudge_decline_name}, and keep the heal.`)
    ).toBeVisible({ timeout: 15000 });
    await expect(prompt).toHaveCount(0, { timeout: 15000 });
    await shot(testInfo, '04c-patient-answered.png', page);

    // The patient's conditions: the accepted nudge is on her and the declined one is gone.
    const conditions = await page.request.get('/api/conditions/character/', {
      headers: { 'X-Character-ID': String(seed.patient_id) },
    });
    expect(conditions.ok(), await conditions.text()).toBe(true);
    const names = ((await conditions.json()) as { name: string }[]).map((row) => row.name);
    expect(names).toContain(seed.nudge_accept_name);
    expect(names).not.toContain(seed.nudge_decline_name);
  });

  test('screen 5: a friend in danger and a covenant in bad shape kindle resonances and say why', async ({
    browser,
  }, testInfo) => {
    test.setTimeout(120_000);
    const seed = readSeed();
    const page = await signedInPage(browser, seed.kindled_username, seed.player_password);
    await page.goto(`/scenes/${seed.kindled_scene_id}`);

    const panel = page.getByTestId('kindled-resonances-panel');
    await expect(panel).toBeVisible({ timeout: 45000 });
    const rows = panel.getByTestId(/^kindled-resonance-\d+$/);
    const tie = rows.filter({ hasText: seed.tie_resonance_name });
    await expect(tie).toContainText('Primal');
    await expect(tie).toContainText('Blazing');
    await expect(tie).toContainText('Someone you have a thread to is in danger here.');
    const covenant = rows.filter({ hasText: seed.covenant_resonance_name });
    await expect(covenant).toContainText('Celestial');
    await expect(covenant).toContainText('Strong');
    await expect(covenant).toContainText('The covenant members here are in bad shape together.');
    const untouched = rows.filter({ hasText: seed.untouched_resonance_name });
    await expect(untouched).toContainText('Not kindled');
    await expect(untouched).not.toContainText('Kindled,');

    await panel.scrollIntoViewIfNeeded();
    await shot(testInfo, '05a-your-resonances-kindled-reasons.png', panel);
    await shot(testInfo, '05b-kindled-scene.png', page);
  });
});
