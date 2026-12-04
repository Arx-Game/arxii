import { readFileSync, writeFileSync } from 'node:fs';

import {
  test,
  expect,
  type Browser,
  type Locator,
  type Page,
  type TestInfo,
} from '@playwright/test';

/**
 * Review evidence for #5405 (a check's difficulty comes from a level), against a live server (no
 * mocked /api/**), run by `just shot --spec e2e/evidence/check-levels-5405.spec.ts` on the
 * `rt_5405` database.
 *
 * Needs the rows `integration_tests.live_seeds.seed_check_levels_spec` writes (its result as JSON
 * in the file named by CHECK_LEVELS_SEED), and the seed run again before every run: the tests
 * give the scene a level, add opponents and mark the mission option Hard. They run in file order
 * with one worker, and the later scene tests read the level 3 the first one saves.
 *
 * One named PNG per screen state of the approved demo (screens 1 to 5).
 */

const SEED_FILE =
  process.env.CHECK_LEVELS_SEED ??
  '/tmp/claude-1000/s/928051616422/scratchpad/check-levels-seed.json';
const VIEWPORT = { width: 1440, height: 900 };
/** The scene page scrolls inside its own columns, so a tall window shows what a full page would. */
const TALL = { width: 1440, height: 1600 };
const REFUSAL = 'Level 8 is above the limit of 5 for this GM rank.';

interface Seed {
  gm_username: string;
  gm_password: string;
  staff_username: string;
  staff_password: string;
  participant_username: string;
  participant_password: string;
  participant_name: string;
  player_one_username: string;
  player_one_password: string;
  player_one_name: string;
  player_six_username: string;
  player_six_password: string;
  player_six_name: string;
  scene_id: number;
  beat_scene_id: number;
  encounter_id: number;
  check_type_id: number;
  threat_pool_name: string;
  named_npc_persona_id: number;
  named_npc_level: number;
  creature_name: string;
  creature_level: number;
  blank_creature_name: string;
  option_label: string;
  mission_name: string;
  mission_template_id: number;
  mission_node_id: number;
  mission_option_id: number;
  player_one_instance_id: number;
  player_six_instance_id: number;
  junior_cap_id: number;
  admin_creature_id: number;
  companion_archetype_id: number;
  vitals_config_id: number;
}

interface Opponent {
  name: string;
  level: number | null;
}

function readSeed(): Seed {
  return JSON.parse(readFileSync(SEED_FILE, 'utf8')) as Seed;
}

/** A fresh browser context signed in as one account. */
async function signedInPage(
  browser: Browser,
  username: string,
  password: string,
  viewport = VIEWPORT
): Promise<Page> {
  const context = await browser.newContext({ viewport });
  const page = await context.newPage();
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(password);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  return page;
}

function gmPage(browser: Browser, seed: Seed, viewport = VIEWPORT): Promise<Page> {
  return signedInPage(browser, seed.gm_username, seed.gm_password, viewport);
}

/** One PNG, full page when `target` is a page, named for the demo screen state it shows. */
async function shot(testInfo: TestInfo, name: string, target: Page | Locator) {
  const path = testInfo.outputPath(name);
  if ('goto' in target) {
    await target.screenshot({ path, fullPage: true });
  } else {
    await target.screenshot({ path });
  }
}

async function readJson<T>(page: Page, url: string): Promise<T> {
  const response = await page.request.get(url);
  expect(response.status(), url).toBe(200);
  return (await response.json()) as T;
}

async function opponents(page: Page, encounterId: number): Promise<Opponent[]> {
  const data = await readJson<{ opponents: Opponent[] }>(page, `/api/combat/${encounterId}/`);
  return data.opponents.map((o) => ({ name: o.name, level: o.level }));
}

/** The scene page's header editor, opened. */
async function openHeaderEditor(page: Page, sceneId: number): Promise<Locator> {
  await page.goto(`/scenes/${sceneId}`);
  const header = page.getByTestId('scene-header');
  await header.getByRole('button', { name: 'Edit', exact: true }).click({ timeout: 30000 });
  const form = page.locator('form').filter({ has: page.locator('input#level') });
  await expect(form).toBeVisible();
  return form;
}

/** The fight's Add Opponent dialog, opened from the rail's GM tab. */
async function openAddOpponent(page: Page, sceneId: number): Promise<Locator> {
  await page.goto(`/scenes/${sceneId}`);
  await page.getByTestId('rail-tab-gm').click({ timeout: 30000 });
  await page.getByTestId('add-opponent-trigger').click();
  const dialog = page.getByTestId('add-opponent-dialog');
  await expect(dialog).toBeVisible();
  return dialog;
}

/** The play page, entered as `name`, with the Stories tab open on one mission's beat. */
async function openBeat(
  page: Page,
  name: string,
  instanceId: number,
  missionName: string
): Promise<Locator> {
  await page.goto('/game');
  const stories = page.getByTestId('actions-fold').getByRole('button', { name: 'Stories' });
  const connect = page
    .locator(
      `button[title="Connect as ${name}"], button[title="Switch to ${name}"], ` +
        `button[title="${name}"], button:has-text("${name}")`
    )
    .first();
  await connect.click({ timeout: 30000 });
  await stories.click({ timeout: 60000 });
  const row = page.getByTestId(`story-row-${instanceId}`);
  await row.getByRole('button', { name: missionName }).click({ timeout: 30000 });
  await expect(row.getByTestId('beat-card')).toBeVisible({ timeout: 30000 });
  return row;
}

test.use({ viewport: VIEWPORT });

/** Press the admin form's Save and wait for the admin's own success message. */
async function saveAdminForm(page: Page) {
  await page.locator('[name="_save"]').first().click();
  await expect(page.locator('.messagelist .success')).toBeVisible({ timeout: 20000 });
}

test.describe('A check gets its difficulty from a level (#5405)', () => {
  test.setTimeout(150000);

  test('screen 1: the GM saves level 3 on the scene, and 8 is refused', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await gmPage(browser, seed);

    let form = await openHeaderEditor(page, seed.scene_id);
    await form.locator('input#level').fill('3');
    await shot(testInfo, '01a-scene-header-level-3-typed.png', page);
    await form.getByRole('button', { name: 'Save' }).click();
    await expect(form).toBeHidden();
    const saved = await readJson<{ level: number | null }>(page, `/api/scenes/${seed.scene_id}/`);
    expect(saved.level).toBe(3);

    form = await openHeaderEditor(page, seed.scene_id);
    await expect(form.locator('input#level')).toHaveValue('3');
    await shot(testInfo, '01b-scene-header-level-3-saved.png', page);

    await form.locator('input#level').fill('8');
    await form.getByRole('button', { name: 'Save' }).click();
    await expect(form.getByRole('alert')).toHaveText(REFUSAL);
    await shot(testInfo, '01c-scene-header-level-8-refused.png', page);
    const after = await readJson<{ level: number | null }>(page, `/api/scenes/${seed.scene_id}/`);
    expect(after.level).toBe(3);
    await page.context().close();
  });

  test('screen 1: a story beat of level 6 is the default, and a typed level replaces it', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await gmPage(browser, seed);
    const form = await openHeaderEditor(page, seed.beat_scene_id);
    const level = form.locator('input#level');
    await expect(level).toBeEnabled();
    await expect(level).toHaveValue('');
    await expect(level).toHaveAttribute('placeholder', '6');
    await expect(form).toContainText('Set by the story beat.');
    await shot(testInfo, '01d-scene-header-beat-default.png', page);

    await level.fill('3');
    await expect(form).not.toContainText('Set by the story beat.');
    await shot(testInfo, '01e-scene-header-beat-overridden.png', page);
    await form.getByRole('button', { name: 'Save' }).click();
    await expect(level).toBeHidden();
    const reopened = await openHeaderEditor(page, seed.beat_scene_id);
    await expect(reopened.locator('input#level')).toHaveValue('3');
    await page.context().close();
  });

  test('a check the GM calls in the scene is pitched at level 3', async ({ browser }, testInfo) => {
    const seed = readSeed();
    const page = await gmPage(browser, seed, TALL);
    await page.goto(`/scenes/${seed.scene_id}`);
    await page.getByTestId('scene-tools-trigger').click({ timeout: 30000 });
    await page.getByTestId('gm-tab-callforcheck').click();
    const tab = page.getByTestId('gm-adjudication-callforcheck-tab');
    await tab.getByTestId('gm-callforcheck-type-select').selectOption(String(seed.check_type_id));
    await tab
      .getByTestId('gm-callforcheck-targets')
      .getByRole('checkbox', { name: seed.participant_name })
      .check();
    const picker = tab.getByTestId('check-call-picker');
    await expect(picker).toContainText(/Scene level\s*3/);
    // A level 1 roller two levels under the scene reads Normal as Hard.
    await expect(picker.getByTestId('check-call-roller')).toContainText('level 1');
    await expect(picker.getByTestId('check-call-roller')).toContainText('Hard');
    await shot(testInfo, 'x1-gm-calls-a-check-at-level-3.png', tab);
    await tab.getByTestId('gm-callforcheck-submit').click();

    const player = await signedInPage(
      browser,
      seed.participant_username,
      seed.participant_password,
      TALL
    );
    await player.goto(`/scenes/${seed.scene_id}`);
    const prompt = player.getByTestId('check-call-prompt-card');
    await expect(prompt).toContainText('Hard', { timeout: 30000 });
    await shot(testInfo, 'x2-player-reads-the-called-check.png', prompt);
    await player.context().close();
    await page.context().close();
  });

  test('screen 2: a blank freehand opponent takes the grey level, and 8 is refused', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await gmPage(browser, seed, TALL);
    const dialog = await openAddOpponent(page, seed.scene_id);
    const level = dialog.getByTestId('add-opponent-level');

    await dialog.getByTestId('add-opponent-name').fill('‹opponent name›');
    await dialog.getByTestId('add-opponent-pool-select').click();
    await page.getByRole('option', { name: seed.threat_pool_name }).click();
    await expect(level).toHaveValue('');
    await expect(level).toHaveAttribute('placeholder', '3');
    await shot(testInfo, '02a-add-opponent-freehand-blank-grey-3.png', dialog);

    const named = dialog.getByTestId('add-opponent-named-npc');
    await named.selectOption(String(seed.named_npc_persona_id));
    await expect(level).toHaveAttribute('placeholder', String(seed.named_npc_level));
    await shot(testInfo, '02b-add-opponent-named-npc-grey-own-level.png', dialog);
    await named.selectOption('');
    await expect(level).toHaveAttribute('placeholder', '3');

    await level.fill('8');
    await dialog.getByTestId('add-opponent-submit').click();
    await expect(dialog.getByRole('alert')).toHaveText(REFUSAL);
    await shot(testInfo, '02c-add-opponent-freehand-level-8-refused.png', dialog);
    expect(await opponents(page, seed.encounter_id)).toEqual([]);

    await level.fill('');
    await dialog.getByTestId('add-opponent-submit').click();
    await expect(dialog).toBeHidden();
    const saved = await opponents(page, seed.encounter_id);
    expect(saved).toEqual([{ name: '‹opponent name›', level: 3 }]);
    writeFileSync(testInfo.outputPath('02-gm-read-back-freehand.json'), JSON.stringify(saved));
    await expect(page.getByTestId('gm-opponents-list')).toContainText('‹opponent name›');
    await shot(testInfo, '02d-after-adding-the-blank-opponent.png', page);
    await page.context().close();
  });

  test('screen 2: the From Bestiary tab has the same field', async ({ browser }, testInfo) => {
    const seed = readSeed();
    const page = await gmPage(browser, seed, TALL);
    const dialog = await openAddOpponent(page, seed.scene_id);
    await dialog.getByTestId('add-opponent-mode-bestiary').click();
    const creature = dialog.getByTestId('spawn-creature-select');
    const level = dialog.getByTestId('spawn-creature-level');

    await creature.selectOption(seed.blank_creature_name);
    await expect(level).toHaveAttribute('placeholder', '3');
    await shot(testInfo, '02e-bestiary-blank-creature-grey-scene-level.png', dialog);
    await creature.selectOption(seed.creature_name);
    await expect(level).toHaveAttribute('placeholder', String(seed.creature_level));
    await shot(testInfo, '02f-bestiary-levelled-creature-grey-own-level.png', dialog);

    await level.fill('8');
    await dialog.getByTestId('spawn-creature-submit').click();
    await expect(dialog.getByRole('alert')).toHaveText(REFUSAL);
    await expect(level).toHaveAttribute('aria-invalid', 'true');
    await shot(testInfo, '02g-bestiary-level-8-refused.png', dialog);

    await level.fill('');
    await dialog.getByTestId('spawn-creature-submit').click();
    await expect(dialog).toBeHidden();
    await expect
      .poll(async () =>
        (await opponents(page, seed.encounter_id)).find((o) => o.name === seed.creature_name)
      )
      .toEqual({ name: seed.creature_name, level: seed.creature_level });
    writeFileSync(
      testInfo.outputPath('02-gm-read-back-bestiary.json'),
      JSON.stringify(await opponents(page, seed.encounter_id))
    );
    await page.context().close();
  });

  test('a participant who is not the GM is sent no opponent level', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(
      browser,
      seed.participant_username,
      seed.participant_password,
      TALL
    );
    await page.goto(`/scenes/${seed.scene_id}`);
    await expect(page.getByTestId('combat-rail')).toBeVisible({ timeout: 30000 });
    const seen = await opponents(page, seed.encounter_id);
    expect(seen.length).toBeGreaterThan(0);
    expect(seen.map((o) => o.level)).toEqual(seen.map(() => null));
    writeFileSync(testInfo.outputPath('x3-participant-reads-no-level.json'), JSON.stringify(seen));
    await shot(testInfo, 'x3-participant-view-of-the-fight.png', page);
    await page.context().close();
  });

  test('screen 3: staff pick Hard on the mission option page and save', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, seed.staff_username, seed.staff_password);
    const url = `/staff/missions/${seed.mission_template_id}/nodes/${seed.mission_node_id}/options/${seed.mission_option_id}`;
    await page.goto(url);
    await expect(page.getByTestId('option-mission-level')).toContainText(
      '1, the bottom of the range 1 to 3',
      { timeout: 30000 }
    );
    const words = page.getByRole('radiogroup', { name: 'Difficulty' });
    await expect(words.getByRole('radio', { name: 'Normal' })).toBeChecked();
    await shot(testInfo, '03a-mission-option-page-normal.png', page);
    await words.getByRole('radio', { name: 'Hard' }).click();
    const saved = page.waitForResponse(
      (r) => r.url().includes('/api/missions/options/') && r.request().method() === 'PATCH'
    );
    await page.getByRole('button', { name: 'Save', exact: true }).click();
    expect((await saved).status()).toBe(200);
    await page.reload();
    await expect(words.getByRole('radio', { name: 'Hard' })).toBeChecked({ timeout: 30000 });
    await shot(testInfo, '03b-mission-option-page-hard-saved.png', page);
    await page.context().close();
  });

  test('screen 4: each character reads the word against their own level', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    const readers = [
      {
        file: '04a-level-1-character-reads-hard.png',
        username: seed.player_one_username,
        password: seed.player_one_password,
        name: seed.player_one_name,
        instance: seed.player_one_instance_id,
        word: /Hard/,
      },
      {
        // The same option reads easier to the stronger character; which easier word follows
        // from the seeded check ladder.
        file: '04b-level-6-character-reads-an-easier-word.png',
        username: seed.player_six_username,
        password: seed.player_six_password,
        name: seed.player_six_name,
        instance: seed.player_six_instance_id,
        word: /Easy|Trivial/,
      },
    ];
    for (const reader of readers) {
      const page = await signedInPage(browser, reader.username, reader.password, TALL);
      const row = await openBeat(page, reader.name, reader.instance, seed.mission_name);
      const option = row.getByTestId('beat-option');
      await expect(option).toContainText(seed.option_label);
      await expect(option).toContainText(reader.word);
      await shot(testInfo, reader.file, row);
      await shot(testInfo, reader.file.replace('.png', '-page.png'), page);
      await page.context().close();
    }
  });

  test('screen 5: staff set the limits and the levels in admin', async ({ browser }, testInfo) => {
    const seed = readSeed();
    const page = await signedInPage(browser, seed.staff_username, seed.staff_password);

    await page.goto(`/admin/arxii/gmlevelcap/${seed.junior_cap_id}/change/`);
    await expect(page.locator('#id_max_check_level')).toHaveValue('5', { timeout: 20000 });
    await expect(page.locator('body')).toContainText('Highest check level');
    await shot(testInfo, '05a-admin-gm-level-cap.png', page);
    await saveAdminForm(page);

    await page.goto(`/admin/arxii/creaturetemplate/${seed.admin_creature_id}/change/`);
    await expect(page.locator('#id_level')).toHaveValue('', { timeout: 20000 });
    await expect(page.locator('body')).toContainText("Blank takes the scene's level.");
    await shot(testInfo, '05b-admin-creature-template.png', page);
    await saveAdminForm(page);

    await page.goto(`/admin/arxii/companionarchetype/${seed.companion_archetype_id}/change/`);
    await expect(page.locator('#id_level')).toHaveValue('', { timeout: 20000 });
    await expect(page.locator('body')).toContainText("Blank takes the scene's level.");
    await shot(testInfo, '05c-admin-companion-archetype.png', page);
    await saveAdminForm(page);

    await page.goto(`/admin/arxii/vitalsconsequenceconfig/${seed.vitals_config_id}/change/`);
    await expect(page.locator('#id_death_base_difficulty_level')).toHaveValue('1', {
      timeout: 20000,
    });
    for (const label of ['Death', 'Knockout', 'Wound', 'Waking']) {
      await expect(page.locator('body')).toContainText(`${label}: levels above the scene`);
    }
    await expect(page.locator('body')).toContainText("0 means the scene's own level.");
    await shot(testInfo, '05d-admin-vitals-consequence-config.png', page);
    await saveAdminForm(page);
    await page.context().close();
  });
});
