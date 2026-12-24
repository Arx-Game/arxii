import { readFileSync } from 'node:fs';

import { test, expect, type Browser, type Locator, type Page } from '@playwright/test';

/**
 * What a player sends arrives (#5759), against a live server (no mocked /api/**). Runs with
 * `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_player_words_spec` writes: Maren Quill and
 * Tobin Reed, each on an account of its own, in one room and one running scene, with one pose
 * each. The real-test workflow writes the ids to the JSON file named by PLAYER_WORDS_SEED.
 *
 * - An action attached to a pose on the scene page goes out with the pose, as the face she wears.
 * - A whisper is answered from the list of conversations: before the other person has answered,
 *   after, on the game page and on the scene page. It reaches the other person every time, and
 *   both lists name them.
 * - A thread of poses is answered from the list on both pages: the list and the box name the
 *   other person, and the server saves the answer as addressed to them alone.
 * - Braces, a dollar sign and a backslash read as typed on both screens, and the box is free
 *   for the next line.
 * - In a second room, where no scene runs, a whisper that nobody has answered is answered from
 *   the list. Three other accounts play this case, so the evening above is not disturbed. The
 *   other person reads both lines, a bystander is sent neither, and the server has saved them
 *   as whispers to that person with no scene.
 */

interface Person {
  username: string;
  name: string;
  persona_id: number;
}

interface Seed {
  scene_id: number;
  password: string;
  writer_username: string;
  writer_name: string;
  writer_persona_id: number;
  other_username: string;
  other_name: string;
  other_persona_id: number;
  quiet_room_name: string;
  /** The writer, the other person and the bystander of the room with no scene. */
  quiet_people: [Person, Person, Person];
}

let SEED: Seed;
let writer: Page;
let other: Page;

// One evening: the two stay in the world from the first test to the last, because a scene ends
// when the last character leaves its room.
test.describe.configure({ mode: 'serial', timeout: 90_000 });

test.beforeAll(async ({ browser }) => {
  test.setTimeout(90_000);
  SEED = JSON.parse(
    readFileSync(process.env.PLAYER_WORDS_SEED ?? '/tmp/player-words-seed.json', 'utf8')
  ) as Seed;
  writer = await signIn(browser, SEED.writer_username);
  other = await signIn(browser, SEED.other_username);
  await enter(writer, SEED.writer_name);
  await enter(other, SEED.other_name);
});

/** Sign in on a browser of their own. */
async function signIn(browser: Browser, username: string): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  page.setDefaultTimeout(15_000);
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(SEED.password);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15_000 });
  return page;
}

/** Take up the character on the game page. */
async function enter(page: Page, name: string, arrived = sceneLink(page)): Promise<void> {
  await page.goto('/game');
  await page.locator(`button[title="Connect as ${name}"], button[title="${name}"]`).first().click();
  // The scene in the room panel says the character is in the world and in the scene's room.
  await expect(arrived).toBeVisible({ timeout: 30_000 });
}

function sceneLink(page: Page): Locator {
  return page.locator(`a[href="/scenes/${SEED.scene_id}"]`).first();
}

/** The scene page, reached by its link so the character stays in the world. */
async function openScene(page: Page): Promise<void> {
  await sceneLink(page).click();
  // The game page shows the same poses, so wait for what only the scene page has.
  await expect(threadSidebar(page)).toBeVisible();
  await expect(poseBy(page, SEED.other_name)).toBeVisible();
  // The first poses of the scene come from the saved history, so the list is whole.
  await expect(page.getByText('takes a seat by the lamp.')).toHaveCount(2);
}

function threadSidebar(page: Page): Locator {
  return page.getByRole('navigation', { name: 'Thread sidebar' });
}

function poseBy(page: Page, name: string): Locator {
  return page.locator(`[data-testid="pose-unit"][data-persona-name="${name}"]`).first();
}

function composer(page: Page): Locator {
  return page.locator('.play-composer-safe').locator('textarea');
}

/** Type a line and send it. The box empties only once the server has taken the line. */
async function send(page: Page, line: string): Promise<void> {
  await composer(page).fill(line);
  await composer(page).press('Enter');
  await expect(composer(page)).toHaveValue('', { timeout: 15_000 });
}

/** The conversation row on the left of the game page that is named after *name* alone. */
function railWhisper(page: Page, name: string): Locator {
  return page.getByTestId('rail-row').filter({ hasText: name }).filter({ hasText: 'whisper' });
}

/** The whisper in the scene page's list that is named after *name* alone. */
function sceneWhisper(page: Page, name: string): Locator {
  return threadSidebar(page).getByRole('button', { name: `Whisper: ${name}`, exact: true });
}

/** The row of a thread of poses that is named after *name* alone. */
function railThread(page: Page, name: string): Locator {
  return page
    .getByTestId('rail-row')
    .filter({ hasText: name })
    .filter({ hasText: 'thread' })
    .first();
}

/** Answer the chosen thread of poses: the box names *name*, and the server saves them as addressed. */
async function answerThread(page: Page, name: string, personaId: number, line: string) {
  await expect(
    page.locator('.play-composer-safe').getByText(`Pose \u2192 ${name}`, { exact: true })
  ).toBeVisible();
  const posed = page.waitForResponse(
    (res) => res.url().includes('/submit-pose/') && res.request().method() === 'POST'
  );
  await composer(page).fill(line);
  await page.locator('.play-composer-safe').getByRole('button', { name: 'Send' }).click();
  const answer = await posed;
  expect(answer.request().postDataJSON().target_names).toEqual([name]);
  expect(answer.status()).toBe(201);
  expect((await answer.json()).target_persona_ids).toEqual([personaId]);
  await expect(composer(page)).toHaveValue('');
}

test('an action attached to a pose on the scene page is sent with it', async () => {
  await openScene(writer);
  await openScene(other);

  await poseBy(writer, SEED.other_name).getByTestId('pose-avatar').getByRole('button').click();
  const menu = writer.getByRole('menu').first();
  await expect(menu.getByText('Attach to Pose')).toBeVisible();
  // The menu lists the action twice: to do now, then under "Attach to Pose".
  await menu.getByRole('menuitem', { name: 'Intimidate', exact: true }).last().click();

  const line = `leans across the table. ${Date.now()}`;
  const posed = writer.waitForResponse(
    (res) => res.url().includes('/submit-pose/') && res.request().method() === 'POST'
  );
  const asked = writer.waitForResponse(
    (res) => res.url().endsWith('/api/action-requests/') && res.request().method() === 'POST'
  );
  await send(writer, line);
  expect((await posed).status()).toBe(201);
  const answer = await asked;
  expect(answer.request().postDataJSON()).toMatchObject({
    action_key: 'intimidate',
    initiator_persona: SEED.writer_persona_id,
    target_persona: SEED.other_persona_id,
  });
  expect(answer.status()).toBe(201);

  await expect(writer.getByText(line)).toBeVisible();
  // The other player is asked to answer it.
  await expect(other.getByText(/intimidate/i).first()).toBeVisible({ timeout: 20_000 });
  await writer.screenshot({ path: test.info().outputPath('attached-action-writer.png') });
  await other.screenshot({ path: test.info().outputPath('attached-action-other.png') });
});

test('a whisper is answered from the list, and reaches the other person', async () => {
  await enter(writer, SEED.writer_name);
  await enter(other, SEED.other_name);
  const mark = Date.now();

  await send(writer, `/whisper ${SEED.other_name}=First word ${mark}.`);
  await expect(other.getByText(`First word ${mark}.`)).toBeVisible();

  // Nobody has answered yet: the row and the composer name the person it was sent to.
  await railWhisper(writer, SEED.other_name).click();
  await send(writer, `Second word ${mark}.`);
  await expect(other.getByText(`Second word ${mark}.`)).toBeVisible();
  await writer.screenshot({ path: test.info().outputPath('unanswered-whisper.png') });

  // The scene page's list names the same person.
  await openScene(writer);
  await expect(sceneWhisper(writer, SEED.other_name)).toBeVisible();
  await sceneWhisper(writer, SEED.other_name).scrollIntoViewIfNeeded();
  await writer.screenshot({ path: test.info().outputPath('unanswered-whisper-scene-page.png') });
  await enter(writer, SEED.writer_name);
  await railWhisper(writer, SEED.other_name).click();

  await railWhisper(other, SEED.writer_name).click();
  await send(other, `An answer ${mark}.`);
  await expect(writer.getByText(`An answer ${mark}.`)).toBeVisible();

  // Both have written now, the player first.
  await send(writer, `Third word ${mark}.`);
  await expect(other.getByText(`Third word ${mark}.`)).toBeVisible();

  await openScene(writer);
  await sceneWhisper(writer, SEED.other_name).click();
  await send(writer, `Last word ${mark}.`);
  await expect(other.getByText(`Last word ${mark}.`)).toBeVisible();
  await writer.screenshot({ path: test.info().outputPath('answered-whisper-writer.png') });
  await other.screenshot({ path: test.info().outputPath('answered-whisper-other.png') });
});

test('an answer in a thread of poses goes to the other person in it', async () => {
  await enter(writer, SEED.writer_name);
  await enter(other, SEED.other_name);
  const mark = Date.now();

  // The writer replies to the other person's pose, which makes a thread both have written in.
  await poseBy(writer, SEED.other_name).getByTestId('pose-avatar').getByRole('button').click();
  await writer.getByRole('menuitem', { name: 'Reply', exact: true }).click();
  await send(writer, `raises a cup in reply. ${mark}`);

  // Each of them answers from the list. It names the other person, and so does the box.
  await railThread(writer, SEED.other_name).click();
  await answerThread(writer, SEED.other_name, SEED.other_persona_id, `drinks first. ${mark}`);
  await expect(other.getByText(`drinks first. ${mark}`).first()).toBeVisible();
  await writer.screenshot({ path: test.info().outputPath('thread-writer.png') });

  // "All" shows every line of the room, whichever row it is listed under.
  await writer.locator('[data-rail-key="all"]').getByRole('button').click();
  await railThread(other, SEED.writer_name).click();
  await answerThread(other, SEED.writer_name, SEED.writer_persona_id, `drinks second. ${mark}`);
  await expect(writer.getByText(`drinks second. ${mark}`).first()).toBeVisible();
  await other.screenshot({ path: test.info().outputPath('thread-other.png') });
  await other.locator('[data-rail-key="all"]').getByRole('button').click();

  // The scene page's list and box name the same person.
  await openScene(writer);
  await threadSidebar(writer)
    .getByRole('button', { name: SEED.other_name, exact: true })
    .first()
    .click();
  await answerThread(writer, SEED.other_name, SEED.other_persona_id, `drinks last. ${mark}`);
  await expect(other.getByText(`drinks last. ${mark}`).first()).toBeVisible();
  await writer.screenshot({ path: test.info().outputPath('thread-scene-page.png') });
});

test('braces, a dollar sign and a backslash read as typed', async () => {
  await enter(writer, SEED.writer_name);
  await enter(other, SEED.other_name);
  const mark = Date.now();
  const lines = [
    `leaves a {smile} behind ${mark}.`,
    `opens a { and never closes it ${mark}.`,
    `pays $5 and $$5 and $You() and draws a \\ ${mark}.`,
  ];
  async function readsOnBoth(line: string): Promise<void> {
    for (const page of [writer, other]) await expect(page.getByText(line).first()).toBeVisible();
  }

  for (const line of lines) {
    await send(writer, line);
    await readsOnBoth(line);
  }
  await writer.screenshot({ path: test.info().outputPath('braces-writer.png') });
  await other.screenshot({ path: test.info().outputPath('braces-other.png') });

  const said = `Is that a {smile} or a { I see, ${mark}`;
  await send(writer, `/say ${said}`);
  await readsOnBoth(said);
  const whispered = `Not here, {friend} { ${mark}`;
  await send(writer, `/whisper ${SEED.other_name}=${whispered}`);
  await readsOnBoth(whispered);
  await expect(writer.getByTestId('send-rejected-banner')).toHaveCount(0);

  await openScene(writer);
  const posed = `bows to the {empty} chair { ${mark}.`;
  await send(writer, posed);
  await readsOnBoth(posed);
  await writer.screenshot({ path: test.info().outputPath('braces-scene-page.png') });
});

/** Everything the server sends this page over the game's socket, from now on. */
function framesTo(page: Page): string[] {
  const frames: string[] = [];
  page.on('websocket', (socket) =>
    socket.on('framereceived', ({ payload }) => frames.push(payload.toString()))
  );
  return frames;
}

test('a whisper where no scene runs is answered from the list', async ({ browser }) => {
  const [writing, addressed] = SEED.quiet_people;
  const pages: Page[] = [];
  for (const person of SEED.quiet_people) pages.push(await signIn(browser, person.username));
  const [quietWriter, quietOther, bystander] = pages;
  const bystanderFrames = framesTo(bystander);
  for (const [index, page] of pages.entries()) {
    const room = page.getByText(SEED.quiet_room_name, { exact: true }).first();
    await enter(page, SEED.quiet_people[index].name, room);
  }
  const mark = Date.now();
  const first = `Low word ${mark}.`;
  const second = `Lower word ${mark}.`;

  await send(quietWriter, `/whisper ${addressed.name}=${first}`);
  await expect(quietOther.getByText(first)).toBeVisible();

  // The other person has written nothing. The row and the box name them, and the answer arrives.
  await railWhisper(quietWriter, addressed.name).click();
  await expect(
    quietWriter
      .locator('.play-composer-safe')
      .getByText(`Whisper \u2192 ${addressed.name}`, { exact: true })
  ).toBeVisible();
  await send(quietWriter, second);
  await expect(quietOther.getByText(second)).toBeVisible();
  await quietWriter.screenshot({ path: test.info().outputPath('no-scene-whisper-writer.png') });
  await quietOther.screenshot({ path: test.info().outputPath('no-scene-whisper-other.png') });

  // The bystander hears what is said aloud afterwards, and was sent neither whisper.
  const aloud = `Good evening to the stair ${mark}.`;
  await quietWriter.locator('[data-rail-key="all"]').getByRole('button').click();
  await send(quietWriter, `/say ${aloud}`);
  await expect(bystander.getByText(aloud).first()).toBeVisible();
  expect(bystanderFrames.filter((frame) => frame.includes(aloud))).not.toEqual([]);
  expect(bystanderFrames.filter((frame) => /low(er)? word/i.test(frame))).toEqual([]);
  await expect(bystander.getByText(/low(er)? word/i)).toHaveCount(0);
  await bystander.screenshot({ path: test.info().outputPath('no-scene-whisper-bystander.png') });

  // What the server saved, read by the writer. The bystander may not read it.
  const saved = await quietWriter.request.get(
    `/api/interactions/?mode=whisper&persona=${writing.persona_id}`
  );
  expect(saved.status()).toBe(200);
  const rows = (await saved.json()).results as { id: number; content: string }[];
  for (const content of [first, second]) {
    const row = rows.find((item) => item.content === content);
    expect(row).toMatchObject({
      mode: 'whisper',
      scene: null,
      receiver_persona_ids: [addressed.persona_id],
      target_persona_ids: [addressed.persona_id],
    });
    expect((await quietOther.request.get(`/api/interactions/${row!.id}/`)).status()).toBe(200);
    expect((await bystander.request.get(`/api/interactions/${row!.id}/`)).status()).toBe(404);
  }

  for (const page of pages) await page.context().close();
});
