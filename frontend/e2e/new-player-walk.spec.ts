import { test, expect, type Browser, type Page } from '@playwright/test';

/**
 * A new player's whole road, against a live server with nothing mocked: an invite, an account,
 * character creation, staff sending the character back and approving it, the first missions,
 * a room to live in, Shroudwatch Academy, the anima ritual, and a scene with another player.
 *
 * It answers "how far off are we". A step that the game cannot do yet is a soft check: the run
 * goes on, and the list of failures at the end is what is left. So this spec stays red until
 * the road is whole, and it is in manual-specs.txt, not in CI.
 *
 * It needs a throwaway copy of real content; `tools/new-player-walk.sh` makes one, starts the
 * server on it and runs this. Staff are WALK_STAFF / WALK_STAFF_PASSWORD.
 */

const STUB = '[PLACEHOLDER]';
const PASSWORD = 'Harbor-Mist-41!';
const RUN = Date.now()
  .toString(36)
  .replace(/\d/g, (d) => 'abcdefghij'[Number(d)]);
const FIRST_MISSION = /first steps: home, then the Academy/;
const RITUAL_MISSION = /first steps: learn the anima ritual/;
const RITUAL_NAME = `${STUB} ritual ${RUN}`;

interface Player {
  page: Page;
  first: string;
}

const button = (page: Page, name: string | RegExp) =>
  page.getByRole('button', { name, exact: typeof name === 'string' }).first();

const snap = (page: Page, name: string) =>
  page.screenshot({ path: `test-results/new-player-walk/${name}.png`, fullPage: true });

async function newPage(browser: Browser): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  context.setDefaultTimeout(12_000);
  return context.newPage();
}

async function logIn(page: Page, account: string, password: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(account);
  await page.getByPlaceholder('Password').fill(password);
  await button(page, 'Log In').click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'));
}

/** Waits for the draft to be saved, so the next choice is made on what the server holds. */
async function saves(page: Page, act: () => Promise<unknown>) {
  const saved = page.waitForResponse(
    (r) =>
      r.url().includes('/api/character-creation/drafts/') &&
      ['PATCH', 'POST', 'PUT'].includes(r.request().method())
  );
  await act();
  expect((await saved).ok()).toBe(true);
}

/** The newest draft of whoever is signed in, as the server holds it. */
async function draft(page: Page) {
  const res = await page.request.get('/api/character-creation/drafts/');
  const body = await res.json();
  return (body.results ?? body)[0];
}

async function signUp(browser: Browser, staff: Page, account: string): Promise<Page> {
  const email = `${account}@example.com`;
  await staff.goto('/staff/invites');
  await staff.getByLabel('Email', { exact: true }).fill(email);
  const issued = staff.waitForResponse(
    (r) => r.url().includes('invite') && r.request().method() === 'POST'
  );
  await button(staff, 'Issue Invite').click();
  const invite = await (await issued).json();

  const page = await newPage(browser);
  await page.goto(`/register?invite=${invite.token}`);
  await page.locator('#username').fill(account);
  await page.locator('#email').fill(email);
  await page.locator('#password1').fill(PASSWORD);
  await page.locator('#password2').fill(PASSWORD);
  await button(page, 'Register').click();
  await page.waitForURL('**/register/verify-email');

  await staff.locator('#verification-email').fill(email);
  const linked = staff.waitForResponse((r) => r.url().includes('verification-link'));
  await button(staff, 'Copy Verification Link').click();
  await page.goto(new URL((await (await linked).json()).link).pathname);
  await expect(page.getByRole('heading', { name: 'Email Verified!' })).toBeVisible();
  await logIn(page, account, PASSWORD);
  return page;
}

async function createCharacter({ page, first }: Player) {
  await page.goto('/characters/create');
  await button(page, 'Begin').click();

  await page.getByLabel('First name').fill(first);
  await saves(page, () => page.getByLabel('First name').blur());
  await saves(page, () => button(page, 'Select The City of Arx').click());
  await button(page, 'Next: Heritage').click();

  await saves(page, () => button(page, 'Select Caretaker').click());
  await saves(page, () => button(page, 'Select Human').click());
  await saves(page, () => button(page, 'Female').click());
  await button(page, 'Next: Lineage').click();

  await saves(page, () => button(page, 'Draw Random Card').click());
  await expect(page.getByText(/^Your character will be known as/)).toBeVisible();
  await button(page, 'Next: Path').click();

  await saves(page, () => button(page, 'Select Path of Steel').click());
  await button(page, 'Next: Gift').click();
  await saves(page, () => button(page, 'Select The Vigil').click());
  await saves(page, () => button(page, 'Select Shadowcraft').click());
  await saves(page, () => button(page, 'Select Shadowdash').click());
  await saves(page, () => button(page, 'Audax').click());
  // The step is there only once a style belongs to the tradition; any style will do.
  if (
    Object.values((await draft(page)).stage_errors)
      .flat()
      .includes('Choose a combat style')
  ) {
    const styles = page.getByRole('list', { name: 'Fighting styles' });
    await saves(page, () =>
      styles
        .getByRole('button', { name: /^Select / })
        .first()
        .click()
    );
  }
  await button(page, 'Next: Attributes & Skills').click();

  const raise: [string, number][] = [
    ['stamina', 3],
    ['strength', 3],
    ['charm', 2],
    ['perception', 2],
    ['willpower', 1],
  ];
  for (const [stat, times] of raise) {
    for (let i = 0; i < times; i += 1) await button(page, `Raise ${stat}`).click();
  }
  await expect.poll(async () => (await draft(page)).stats_points_remaining).toBe(0);
  await button(page, 'Next: Appearance').click();

  await page.getByLabel('Birthday month').fill('4');
  await page.getByLabel('Birthday day').fill('12');
  await saves(page, () => page.getByLabel('Birthday day').blur());
  await saves(page, () => page.locator('#height-band').selectOption({ label: 'Average' }));
  await saves(page, () => page.locator('#build').selectOption({ label: 'Athletic' }));
  for (const [group, choice] of [
    ['Hair Color', 'Auburn'],
    ['Eye Color', 'Hazel'],
    ['Skin Tone', 'Olive'],
  ]) {
    await saves(page, () =>
      page
        .getByRole('group', { name: group, exact: true })
        .getByRole('button', { name: choice, exact: true })
        .click()
    );
  }
  await page.getByLabel('Physical description').fill(STUB);
  await saves(page, () => page.getByLabel('Physical description').blur());
  await button(page, 'Next: Identity').click();
  await page.getByRole('textbox', { name: 'Character concept' }).fill(STUB);
  await saves(page, () => page.getByRole('textbox', { name: 'Character concept' }).blur());
  await button(page, 'Next: Final Touches').click();
  await button(page, 'Next: Review').click();

  const errors = Object.values((await draft(page)).stage_errors).flat();
  expect(errors, 'nothing is left to fill in').toEqual([]);
}

async function submit(page: Page, name: string) {
  await button(page, name).click();
  // Unspent points ask once more; with none there is no question.
  const anyway = button(page, 'Submit Anyway');
  const sent = page.waitForResponse((r) => /submit\/$/.test(r.url()));
  await Promise.race([sent, anyway.waitFor().then(() => anyway.click())]);
  expect((await sent).ok()).toBe(true);
}

async function openApplication(staff: Page, first: string) {
  await staff.goto('/staff/applications');
  await staff
    .getByRole('link', { name: new RegExp(`^${first}`) })
    .first()
    .click();
  await button(staff, 'Claim for Review').click();
  await expect(button(staff, 'Approve')).toBeVisible();
}

async function approve(staff: Page, first: string) {
  await openApplication(staff, first);
  const done = staff.waitForResponse((r) => r.url().includes('/approve/'));
  await button(staff, 'Approve').click();
  expect((await done).ok()).toBe(true);
}

async function enterWorld(player: Player, room = /starting housing/) {
  const { page, first } = player;
  await page.goto('/');
  await page
    .getByRole('button', { name: new RegExp(`${first} `) })
    .last()
    .click();
  await page
    .getByRole('link', { name: /enter the world|return to the world/i })
    .first()
    .click();
  await expect(page.getByRole('heading', { level: 3, name: room })).toBeVisible({
    timeout: 30_000,
  });
}

async function walk(page: Page, exit: string, room: RegExp | string) {
  await button(page, exit).click();
  await expect(page.getByRole('heading', { level: 3, name: room })).toBeVisible();
}

/** Opens the mission in the sidebar, takes its one choice, and goes back to the room. */
async function takeStep(page: Page, mission: RegExp, room: RegExp, last = false) {
  await button(page, 'Stories').click();
  await button(page, mission).click();
  await page.getByTestId('beat-option').getByRole('button').first().click();
  if (last) {
    await expect(button(page, mission)).toHaveCount(0);
    await expect
      .soft(page.getByTestId('beat-result'), 'the player can read how the mission ended')
      .toBeVisible({ timeout: 1500 });
  } else {
    await button(page, 'Continue').click();
  }
  await page
    .getByRole('complementary', { name: 'Play sidebar' })
    .getByRole('button', { name: room })
    .first()
    .click();
}

async function say(page: Page, words: string) {
  await page.locator('textarea').last().fill(words);
  await button(page, 'Send').click();
}

test('a new player goes from an invite to roleplay with another player', async ({ browser }) => {
  test.setTimeout(300_000);
  const staff = await newPage(browser);
  await logIn(staff, process.env.WALK_STAFF ?? '', process.env.WALK_STAFF_PASSWORD ?? '');
  const players: Player[] = [];
  await test.step('two people are invited, register and verify their email', async () => {
    for (const [prefix, first] of [
      ['wa', 'Wrenna'],
      ['os', 'Osrica'],
    ]) {
      const account = `${prefix}${RUN}`;
      const name = `${first}${RUN.slice(-3)}`;
      const page = await signUp(browser, staff, account);
      players.push({ page, first: name });
    }
  });
  const [player, partner] = players;

  await test.step('each makes a character and submits it', async () => {
    await Promise.all(
      players.map(async (p) => {
        await createCharacter(p);
        await submit(p.page, 'Submit for Review');
      })
    );
    await snap(player.page, '01-submitted');
  });

  const request = `${STUB} change the eye color`;
  await test.step('staff send the first one back with a comment', async () => {
    await openApplication(staff, player.first);
    await snap(staff, '02-staff-review');
    for (const fact of ['Path of Steel', 'The Vigil', 'Shadowcraft']) {
      await expect
        .soft(staff.getByText(fact).first(), `staff see "${fact}" on the review page`)
        .toBeVisible({ timeout: 1500 });
    }
    await staff.getByPlaceholder('Add a comment with your action...').fill(request);
    const done = staff.waitForResponse((r) => r.url().includes('/request-revisions/'));
    await button(staff, 'Request Revisions').click();
    expect((await done).ok()).toBe(true);
  });

  await test.step('the player reads the comment, edits and resubmits', async () => {
    const { page } = player;
    await page.goto('/characters/create/application');
    await expect(page.getByText(/sent back for revisions/)).toBeVisible();
    await expect
      .soft(page.getByText(request).first(), 'the player can read what staff asked for')
      .toBeVisible({ timeout: 1500 });
    await snap(page, '03-sent-back');
    await page.getByRole('link', { name: /^7 Appearance/ }).click();
    await saves(page, () =>
      page
        .getByRole('group', { name: 'Eye Color', exact: true })
        .getByRole('button', { name: 'Green', exact: true })
        .click()
    );
    await page.getByRole('link', { name: /^10 Review/ }).click();
    await submit(page, 'Resubmit for review');
  });

  await test.step('staff approve both, and both enter the world', async () => {
    for (const p of players) await approve(staff, p.first);
    for (const p of players) await enterWorld(p);
    await snap(player.page, '04-arrived');
  });

  await test.step('they start at home, use the room, and the first mission begins there', async () => {
    const { page } = player;
    await expect
      .soft(
        page
          .getByRole('complementary', { name: 'Play sidebar' })
          .getByRole('button', { name: new RegExp(partner.first) }),
        'a new character has a room of their own, not one shared with every other'
      )
      .toHaveCount(0, { timeout: 1500 });
    await button(page, 'Set as Home').click();
    await expect(button(page, 'Set as Home')).toHaveCount(0);
    await page.getByRole('combobox', { name: 'Room Aura' }).selectOption({ label: 'Audax' });
    await button(page, 'Tag Aura').click();
    await snap(page, '05-home');
    await takeStep(page, FIRST_MISSION, /starting housing$/);
    await takeStep(page, FIRST_MISSION, /starting housing$/);
    for (const p of players) await walk(p.page, 'out', 'The City Center');
  });

  await test.step('the mission leads to the Academy, whose teacher teaches the ritual', async () => {
    const { page } = player;
    await walk(page, 'academy', /Shroudwatch Academy/);
    await takeStep(page, FIRST_MISSION, /\] Shroudwatch Academy$/, true);
    await button(page, 'Talk').click();
    await button(page, /take the ritual mission/).click();
    await page.keyboard.press('Escape');
    await button(page, 'Talk').click();
    await button(page, /learn an anima ritual/).click();
    await page.getByLabel(/^Name/).fill(RITUAL_NAME);
    await page.getByLabel(/^Description/).fill(STUB);
    await page.getByRole('combobox', { name: 'Statistic' }).selectOption({ label: 'Willpower' });
    await page.getByRole('combobox', { name: 'Skill' }).selectOption({ label: 'Rites' });
    await snap(page, '06-ritual-form');
    await button(page, 'Create').click();
    await button(page, 'Stories').click();
    await expect(button(page, RITUAL_MISSION), 'the ritual mission is over').toHaveCount(0);
    // A mission with a giver ends only once it is reported, in front of them, from the journal.
    await page.getByRole('link', { name: /Full journal/ }).click();
    await expect
      .soft(
        page.getByTestId(/^report-mission-/),
        'the journal shows the mission waiting for a report without a reload'
      )
      .toBeVisible({ timeout: 1500 });
    // A reload shows it, but also takes her out of the world, where no report is accepted.
    await enterWorld(player, /Shroudwatch Academy/);
    await button(page, 'Stories').click();
    await page.getByRole('link', { name: /Full journal/ }).click();
    await page.getByTestId(/^report-mission-/).click();
    await snap(page, '07-report');
    await page
      .getByRole('dialog')
      .getByRole('button', { name: /^Report/ })
      .click();
    await expect(page.getByTestId(/^report-mission-/)).toHaveCount(0);
    await page.goto('/game');
  });

  await test.step('the two meet and pose to each other in a scene', async () => {
    const { page } = player;
    await walk(page, 'city', 'The City Center');
    await button(page, 'Start Scene').click();
    await say(page, `${STUB} first pose ${RUN}`);
    await expect(partner.page.getByText(`${STUB} first pose ${RUN}`).first()).toBeVisible();
    await say(partner.page, `${STUB} answer ${RUN}`);
    await expect(page.getByText(`${STUB} answer ${RUN}`).first()).toBeVisible();
    await snap(partner.page, '08-scene');
  });

  await test.step('the first performs the anima ritual with the second', async () => {
    const { page } = player;
    await page
      .getByRole('complementary', { name: 'Play sidebar' })
      .getByRole('button', { name: new RegExp(partner.first) })
      .click({ button: 'right' });
    await page.getByRole('menuitem', { name: 'Anima ritual', exact: true }).click();
    await expect(partner.page.getByText(/asks you to take part in their/)).toBeVisible();
    await snap(partner.page, '09-asked');
    await button(partner.page, 'Accept').click();
    // Her ritual holds no Celestial or Abyssal feeling, so there is nothing for him to endorse.
    await expect(page.getByText(/Your ritual with .+ is done\./).first()).toBeVisible();
    await snap(page, '10-ritual-performed');
    // Ended so that the next walk finds the square without a scene.
    await button(page, 'End').click();
    await expect(button(page, 'Start Scene')).toBeVisible();
  });
});
