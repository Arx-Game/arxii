import { readFileSync } from 'node:fs';

import { test, expect, type Browser, type Page, type TestInfo } from '@playwright/test';

/**
 * Review evidence for #5603, against a live server (no mocked /api/**), run by
 * `ANIMA_TEACHER_SEED=<json> just shot --spec e2e/evidence/anima-ritual-teacher-5603.spec.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_anima_ritual_teacher_spec` writes: Wren
 * Lanternkeeper, played by e2e_test_account, in The Lantern Hall with no anima ritual; the empty
 * Practice Hall next door; a staff account; and dice that always answer Failure. ANIMA_TEACHER_SEED
 * names the JSON file its result was saved in.
 *
 * Expected, from the approved spec on the issue and never from the code's output:
 *   1. with no teacher, Wren's Magic tab offers "Create anima ritual";
 *   2. staff tick the teacher's group on the default rows page, and it makes one teacher with
 *      one offer under PLACEHOLDER names and places no NPC, so Wren still has her button;
 *   3. staff rename the rows, press every other group, and get no second teacher;
 *   4. staff place the NPC in the Practice Hall, and Wren's Magic tab then reads "Ritual Teacher
 *      teaches this in The Practice Hall." with no button;
 *   5. a create sent from the Lantern Hall is refused and makes nothing;
 *   6. in the Practice Hall she talks to the NPC, and the offer opens the ritual form;
 *   7. Create makes the ritual she designed, and she reads the Failure and its side effect;
 *   8. her Magic tab shows the ritual, and the NPC has nothing more to offer her.
 */

const VIEWPORT = { width: 1440, height: 1000 };
const WREN = 'Wren Lanternkeeper';
const HALL = 'The Practice Hall';
const TEACHER = 'Ritual Teacher';
const TEACHER_GROUP = 'Anima ritual teacher';
const OFFER = 'Learn your anima ritual';
const SIDE_EFFECT = 'A mark that fades by morning';
const DESCRIPTION = 'Wren keeps a candle lit through the night and speaks her losses to it.';

interface Seed {
  character_id: number;
  stat_id: number;
  skill_id: number;
  staff_username: string;
  staff_password: string;
}

const seed = JSON.parse(readFileSync(process.env.ANIMA_TEACHER_SEED as string, 'utf8')) as Seed;

async function signedInPage(browser: Browser, username: string, password: string): Promise<Page> {
  const context = await browser.newContext({ viewport: VIEWPORT });
  const page = await context.newPage();
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(password);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  return page;
}

async function shot(testInfo: TestInfo, name: string, page: Page) {
  await page.screenshot({ path: testInfo.outputPath(name) });
}

async function openMagicTab(page: Page) {
  const res = await page.request.get('/api/roster/entries/mine/');
  const rows = (await res.json()) as { id: number; name: string }[];
  const entry = rows.find((row) => row.name === WREN);
  expect(entry, `${WREN} is played by the test account`).toBeTruthy();
  await page.goto(`/characters/${entry!.id}`);
  await page.getByRole('button', { name: 'Magic', exact: true }).click();
  await expect(page.getByText('Anima ritual', { exact: true }).first()).toBeVisible({
    timeout: 15000,
  });
}

/** Open the row an admin list links as `from`, change its name in `field`, and save it. */
async function renameInAdmin(page: Page, model: string, field: string, from: string, to: string) {
  await page.goto(`/admin/arxii/${model}/?q=${encodeURIComponent(from)}`);
  const row = page
    .locator('#result_list tbody tr')
    .filter({ has: page.getByText(from, { exact: true }) });
  await row.locator('th a').click();
  await page.locator(`#id_${field}`).fill(to);
  await page.locator('input[name="_save"]').click();
  await expect(page.locator('.messagelist .success')).toBeVisible();
}

/** Tick these groups on the default rows page, or every group that is ready, and press once. */
async function pressDefaultRows(page: Page, ...groups: string[]) {
  await page.goto('/admin/_default_rows/');
  const ready = page.locator('input[name=group]:not([disabled])');
  for (const box of await ready.all()) {
    if (groups.length === 0 || groups.includes((await box.getAttribute('value')) ?? '')) {
      await box.check();
    }
  }
  await page.locator('.submit-row input[type="submit"]').click();
  await expect(page.locator('.messagelist')).toBeVisible();
}

/** The Required content page's row about the lesson, listed only while something is missing. */
async function missingTeacherRow(page: Page) {
  await page.goto('/admin/_ops/');
  await expect(page.getByRole('heading', { name: 'Required-Content Sentinel' })).toBeVisible({
    timeout: 60000,
  });
  return page
    .locator('tr.required-content-row--missing')
    .filter({ hasText: 'An NPC teaches the first anima ritual' });
}

async function lessonOffers(page: Page): Promise<number> {
  await page.goto('/admin/arxii/npcserviceoffer/?kind__exact=anima_ritual');
  return page.locator('#result_list tbody tr').count();
}

test('staff place the teacher and Wren learns her anima ritual from them', async ({
  browser,
}, testInfo) => {
  test.setTimeout(300_000);
  const wren = await signedInPage(browser, 'e2e_test_account', 'TestPass123!');
  const staff = await signedInPage(browser, seed.staff_username, seed.staff_password);

  // 1. No teacher: the sheet makes the ritual.
  await openMagicTab(wren);
  await expect(wren.getByTestId('anima-ritual-create-button')).toBeVisible();
  await shot(testInfo, '1-no-teacher-the-sheet-has-the-button.png', wren);

  // 2. One press makes the teacher's rows and places nobody.
  const teacherGroup = staff.locator(`input[name=group][value="${TEACHER_GROUP}"]`);
  await staff.goto('/admin/_default_rows/');
  await expect(teacherGroup).toBeEnabled();
  // Her outcomes hang on the check outcomes, which a new database does not have yet.
  await pressDefaultRows(staff, 'Check outcomes', TEACHER_GROUP);
  await expect(teacherGroup).toHaveCount(0);
  await shot(testInfo, '2-default-rows-pressed.png', staff);
  expect(await lessonOffers(staff)).toBe(1);
  await shot(testInfo, '2b-the-placeholder-offer.png', staff);
  await openMagicTab(wren);
  await expect(wren.getByTestId('anima-ritual-create-button')).toBeVisible();

  // 3. Renamed rows are not made again.
  await renameInAdmin(staff, 'npcrole', 'name', 'PLACEHOLDER anima ritual teacher', TEACHER);
  await renameInAdmin(
    staff,
    'npcserviceoffer',
    'label',
    'PLACEHOLDER learn an anima ritual',
    OFFER
  );
  await renameInAdmin(staff, 'consequence', 'label', 'PLACEHOLDER lesson: Failure', SIDE_EFFECT);
  await pressDefaultRows(staff);
  expect(await lessonOffers(staff)).toBe(1);
  await expect(staff.locator('#result_list tbody tr')).toContainText(OFFER);
  await shot(testInfo, '3-renamed-and-pressed-again.png', staff);

  const missing = await missingTeacherRow(staff);
  await expect(missing).toContainText(
    'No NPC who teaches the anima ritual stands in a published room'
  );
  await missing.scrollIntoViewIfNeeded();
  await shot(testInfo, '3b-required-content-says-nobody-is-placed.png', staff);

  // 4. Placing the NPC sends Wren to them.
  await staff.goto('/staff/world-builder');
  await staff.getByTestId('index-unfiled-room').filter({ hasText: HALL }).click();
  await staff.getByTestId('marginalia-door-people').click();
  const people = staff.getByTestId('door-body-people');
  await people.getByRole('combobox').click();
  await staff.getByRole('option', { name: TEACHER }).click();
  await people.getByRole('button', { name: 'Assign' }).click();
  await expect(people.getByRole('button', { name: 'Remove' })).toBeVisible({ timeout: 15000 });
  await shot(testInfo, '4-staff-place-the-npc.png', staff);
  await expect(await missingTeacherRow(staff)).toHaveCount(0);

  await openMagicTab(wren);
  await expect(wren.getByTestId('anima-ritual-teacher')).toHaveText(
    `${TEACHER} teaches this in ${HALL}.`,
    { timeout: 15000 }
  );
  await expect(wren.getByTestId('anima-ritual-create-button')).toHaveCount(0);
  await shot(testInfo, '5-the-sheet-names-the-teacher.png', wren);

  // 5. A create from the wrong room is refused.
  const csrf = (await wren.context().cookies()).find((cookie) => cookie.name === 'csrftoken');
  const options = await wren.request.get(
    `/api/magic/anima-ritual/resonances/?character_sheet=${seed.character_id}`
  );
  expect(((await options.json()) as { teacher: unknown }).teacher).toEqual({
    name: TEACHER,
    room: HALL,
  });
  const refused = await wren.request.post(
    `/api/magic/anima-ritual/define/?character_sheet=${seed.character_id}`,
    {
      headers: { 'X-CSRFToken': csrf?.value ?? '', Referer: wren.url() },
      data: {
        name: 'The Lantern Vigil',
        description: DESCRIPTION,
        stat_id: seed.stat_id,
        skill_id: seed.skill_id,
      },
    }
  );
  expect(refused.status()).toBe(400);
  expect(await refused.text()).toContain(
    `That cannot be done now. No ${TEACHER} functionary is here.`
  );

  // 6. She walks to the Practice Hall and talks to the NPC.
  await wren.goto('/game');
  await wren
    .locator(
      `button[title="Connect as ${WREN}"], button[title="Switch to ${WREN}"], ` +
        `button[title="${WREN}"]`
    )
    .first()
    .click({ timeout: 30000 });
  await wren.getByRole('button', { name: 'practice', exact: true }).click({ timeout: 45000 });
  const here = wren.getByTestId('npc-givers-block');
  await expect(here).toContainText(TEACHER, { timeout: 30000 });
  await shot(testInfo, '6-the-npc-is-in-the-room.png', wren);
  await here.getByRole('button', { name: 'Talk' }).click();
  await expect(wren.getByRole('button', { name: OFFER })).toBeVisible({ timeout: 15000 });
  await shot(testInfo, '7-the-npc-offers-the-lesson.png', wren);
  await wren.getByRole('button', { name: OFFER }).click();

  // 7. The offer opens the same form the sheet used.
  const form = wren.getByRole('dialog').filter({ hasText: 'Create Anima Ritual' });
  await expect(form).toBeVisible({ timeout: 15000 });
  await form.getByTestId('field-name').fill('The Lantern Vigil');
  await form.getByTestId('field-description').fill(DESCRIPTION);
  await form.getByLabel('Statistic').selectOption({ label: 'Willpower' });
  await form.getByLabel('Skill').selectOption({ label: 'Ritualism' });
  await form.getByRole('button', { name: 'Hollow' }).click();
  await form.getByRole('button', { name: 'Ruin' }).click();
  await shot(testInfo, '8-the-form-is-filled.png', wren);
  await form.getByRole('button', { name: 'Create', exact: true }).click();
  await expect(wren.getByText(SIDE_EFFECT).first()).toBeVisible({ timeout: 15000 });
  await shot(testInfo, '9-the-roll-and-its-side-effect.png', wren);
  await expect(form).toHaveCount(0);

  // 8. The ritual is hers, and there is nothing more to learn.
  await here.getByRole('button', { name: 'Talk' }).click();
  await expect(wren.getByText('They have nothing to offer you right now.')).toBeVisible({
    timeout: 15000,
  });
  await wren.keyboard.press('Escape');
  await openMagicTab(wren);
  const ritual = wren.getByTestId('spellbook-anima-ritual');
  await expect(ritual).toContainText(DESCRIPTION, { timeout: 15000 });
  for (const tag of ['willpower', 'Ritualism', 'Hollow', 'Ruin']) {
    await expect(ritual).toContainText(tag);
  }
  await shot(testInfo, '10-the-ritual-is-hers.png', wren);
});
