import { expect, test, type Page, type TestInfo } from '@playwright/test';
import {
  CHARACTER,
  type Connection,
  executeActionFrames,
  mockRestRoutes,
  NYX,
  pushLine,
  reachReadySession,
} from '../support/gameHarness';

/**
 * Review evidence for #5778. Tehom is the character being played and Nyx is in the room.
 * Who else reads an answer is the server's to decide: see
 * `src/integration_tests/test_replies_and_scene_controls_journeys.py`.
 *
 * The fixtures have the shape the server sends for the evening that module builds. They were
 * copied from its answers and frames there: the `interaction` frames of a whisper that answers
 * a whisper and of a line the game wrote, the `room_state` frame a person is sent when they
 * take or leave a seat, `GET /api/places/`, its `join` and `leave`, `GET /api/scenes/<id>/` as
 * a player, a GM who owns nothing and staff read it, and `GET /api/companions/companions/`.
 * Ids, names and prose are made up.
 */

const SENT_AT = '2026-12-24T11:00:00Z';
/** The server's refusal, `CANNOT_REPLY` in the journeys. */
const CANNOT_REPLY = 'Cannot reply to that interaction.';
/** Said when a companion is chosen where the room does not hear: the body's one new sentence. */
const SPEAK_AS_YOURSELF =
  "The whole room would see your companion's pose. Speak as yourself to send this line.";
const NARRATOR = { id: 500, name: 'Narrator', thumbnail_url: '' };

function pushWhisper(connection: Connection): void {
  pushLine(connection, {
    id: 903,
    timestamp: SENT_AT,
    content: 'The key is under the stone.',
    line: 'Nyx whispers, "The key is under the stone."',
    mode: 'whisper',
    receiver_persona_ids: [CHARACTER.active_persona_id],
    target_persona_ids: [CHARACTER.active_persona_id],
    // The whisper answers an earlier one, so it belongs to a thread.
    thread_id: '7f0c9d52-6f5b-4b52-9a57-0c1f7a3f5778',
  });
}

/** A picture with menus and messages at rest, not halfway through opening. */
async function shot(page: Page, testInfo: TestInfo, name: string): Promise<void> {
  await page.screenshot({ path: testInfo.outputPath(name), animations: 'disabled' });
}

const composer = (page: Page) => page.locator('.play-composer-safe');

const ROOM_ID = 2;
const HEARTH = 4;

/** The room as the server sends it again when somebody arrives, leaves or changes seat. */
function pushRoom(
  connection: Connection,
  { characters = [NYX] as object[], seat = null as number | null } = {}
): void {
  connection.route.send(
    JSON.stringify([
      'room_state',
      [],
      {
        room: {
          name: 'Quiet courtyard',
          thumbnail_url: null,
          persona_id: null,
          roster_entry_id: null,
          is_mission_board: false,
          place_id: null,
          in_scene: null,
          dbref: `#${ROOM_ID}`,
          description: 'Rain rests on the stones.',
          ancestry: [],
          realm: null,
          is_owner: false,
          is_public: true,
        },
        characters,
        objects: [],
        exits: [],
        viewer_place_id: seat,
        scene: {
          id: 1,
          name: 'Evening in the courtyard',
          description: '',
          viewer_can_gm: false,
          has_unseen_observer: false,
          viewer_entered: true,
        },
        heat: null,
        hub: null,
        npc_givers: [],
        decorations: [],
        comfort_level: 5,
        has_unseen_presence: false,
        primum: { sensed: [], line: '', harvestable: [] },
        charge: { sensed: [], line: '' },
        character_name: CHARACTER.name,
      },
    ])
  );
}

/** A hound of Tehom's that stands in the room, so the composer offers to speak as it. */
async function bringAHound(page: Page): Promise<void> {
  await page.route('**/api/companions/companions/', (route) =>
    route.fulfill({
      json: {
        count: 1,
        next: null,
        previous: null,
        results: [
          {
            id: 1,
            name: 'Bracken',
            archetype: {
              id: 1,
              domain: 'BEAST',
              name: 'Hound',
              description: 'A dog that keeps to your heel.',
              bind_difficulty_level: 1,
              capacity_cost: 10,
            },
            bonded_at: '2026-12-01T16:42:11Z',
            released_at: null,
            is_present: true,
            objectdb_id: 42,
          },
        ],
      },
    })
  );
}

async function speakAsTheHound(page: Page): Promise<void> {
  await composer(page).getByTestId('companion-selector-trigger').click();
  await page.getByRole('menuitem', { name: /^Bracken/ }).click();
  await expect(composer(page).getByTestId('companion-selector-trigger')).toHaveText('as Bracken');
}

/** Picks a way of speaking from the composer's menu. */
async function chooseMode(page: Page, from: string, to: string): Promise<void> {
  await composer(page).getByRole('button', { name: from, exact: true }).click();
  await page.getByRole('menuitem', { name: to, exact: true }).click();
  await expect(composer(page).getByRole('button', { name: to, exact: true })).toBeVisible();
}

/** The scene as the server describes it to one viewer; `viewer` holds what differs by viewer. */
function sceneFor(viewer: { viewer_can_gm: boolean; viewer_can_set_level?: boolean }) {
  return {
    id: 1,
    name: 'Evening in the courtyard',
    description: 'Rain, and two people who should not have met.',
    date_started: '2026-12-24T10:42:10Z',
    location: { id: ROOM_ID, name: 'Quiet courtyard' },
    participants: [],
    is_owner: false,
    viewer_can_name_tag_resonance: viewer.viewer_can_gm,
    running_beat: null,
    date_finished: null,
    is_active: true,
    privacy_mode: 'public',
    is_ephemeral: false,
    personas: [],
    positions: [],
    position_adjacency: [],
    position_nodes: [],
    position_edges: [],
    persona_positions: [],
    active_round: null,
    declared_risk: null,
    clock: null,
    art_url: null,
    level: null,
    beat_level: null,
    viewer_can_set_level: false,
    has_unseen_presence: false,
    ...viewer,
  };
}

const NOTHING_WAITING = {
  count: 0,
  next: null,
  previous: null,
  page_size: 20,
  num_pages: 1,
  current_page: 1,
  results: [],
};

/** What the scene page asks for beside the scene, as the server answers when nothing waits. */
const SCENE_PAGE_LISTS: Record<string, unknown> = {
  'magic/soul-tether/stage-advance/pending/': NOTHING_WAITING,
  'magic/entry-flourish/pending/': NOTHING_WAITING,
  'magic/anima-ritual-endorsements/': NOTHING_WAITING,
  'reaction-windows/pending/': NOTHING_WAITING,
  'precapture-consent-requests/': [],
  'roster/tenures/mine/': [{ id: 24, display_name: `1st player of ${CHARACTER.name}` }],
  'scenes/1/highlight-reel/': { featured: null, index: [] },
};

/** From the game page to the scene page by the link in the room panel, as a player goes. */
async function openTheScenePage(page: Page): Promise<void> {
  for (const [path, json] of Object.entries(SCENE_PAGE_LISTS)) {
    await page.route(`**/api/${path}**`, (route) => route.fulfill({ json }));
  }
  await page.getByRole('link', { name: /Evening in the courtyard/ }).click();
  await expect(page).toHaveURL(/\/scenes\/1$/);
  await expect(page.getByRole('button', { name: 'Refresh', exact: true })).toBeVisible();
}

test('an answer to a whisper is whispered back, and the banner goes with it', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  pushWhisper(connection);

  await page.getByRole('button', { name: 'Answer this' }).click();
  await expect(page.getByText(`Whisper \u2192 ${NYX.name}`, { exact: true })).toBeVisible();
  await composer(page).locator('textarea').fill('Which stone.');
  await shot(page, testInfo, 'answer-a-whisper.png');
  await composer(page).locator('textarea').press('Enter');

  await expect
    .poll(() => executeActionFrames(connection, 'whisper'))
    .toEqual([
      expect.objectContaining({
        text: 'Which stone.',
        target_persona_id: NYX.persona_id,
        reply_to: { id: 903, timestamp: SENT_AT },
      }),
    ]);
  const [sent] = executeActionFrames(connection, 'whisper');
  await expect(page.getByTestId('reply-context')).toBeVisible();
  connection.route.send(
    JSON.stringify([
      'action_result',
      [],
      { success: true, message: null, data: null, client_request_id: sent.client_request_id },
    ])
  );
  await expect(page.getByTestId('reply-context')).toHaveCount(0);
  await expect(page.getByText(`Whisper \u2192 ${NYX.name}`, { exact: true })).toBeVisible();
  await shot(page, testInfo, 'after-the-answer.png');
});

/**
 * Two people in the room wear the same mask, and the whisper came from the second. "Answer this"
 * goes to the face that wrote it, whatever the room calls them.
 */
test('an answer to a mask goes to the one who wrote', async ({ page }, testInfo) => {
  const WRITER = 62;
  const masked = (persona_id: number) => ({
    ...NYX,
    persona_id,
    name: 'a man wearing a stag mask',
  });
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page, { characters: [masked(61), masked(WRITER)] });
  pushLine(connection, {
    id: 905,
    timestamp: SENT_AT,
    persona: { id: WRITER, name: 'Stag Mask', thumbnail_url: '' },
    content: 'You did not see me here.',
    line: 'Stag Mask whispers, "You did not see me here."',
    mode: 'whisper',
    receiver_persona_ids: [CHARACTER.active_persona_id],
    target_persona_ids: [CHARACTER.active_persona_id],
  });

  await page.getByRole('button', { name: 'Answer this' }).click();
  await composer(page).locator('textarea').fill('See whom.');
  await shot(page, testInfo, 'answer-a-mask.png');
  await composer(page).locator('textarea').press('Enter');

  await expect
    .poll(() => executeActionFrames(connection, 'whisper'))
    .toEqual([
      expect.objectContaining({
        text: 'See whom.',
        target_persona_id: WRITER,
        reply_to: { id: 905, timestamp: SENT_AT },
      }),
    ]);
});

test('the banner and the words stay when an answer is refused', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  pushWhisper(connection);
  await page.getByRole('button', { name: 'Answer this' }).click();
  await composer(page).locator('textarea').fill('Which stone.');
  await composer(page).locator('textarea').press('Enter');
  await expect.poll(() => executeActionFrames(connection, 'whisper')).toHaveLength(1);
  const [sent] = executeActionFrames(connection, 'whisper');
  connection.route.send(
    JSON.stringify([
      'action_result',
      [],
      {
        success: false,
        message: CANNOT_REPLY,
        data: null,
        client_request_id: sent.client_request_id,
      },
    ])
  );
  await expect(page.locator('[data-sonner-toast]')).toContainText(CANNOT_REPLY);
  await expect(page.locator('[data-sonner-toast]')).toBeInViewport({ ratio: 1 });
  await expect(page.getByTestId('reply-context')).toBeVisible();
  await expect(composer(page).locator('textarea')).toHaveValue('Which stone.');
  await shot(page, testInfo, 'after-a-refused-answer.png');
});

test('a line of a fight is answered to the room', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  pushLine(connection, {
    id: 904,
    persona: NARRATOR,
    content: "The blow splits Tehom's shield.",
    line: "The blow splits Tehom's shield.",
    mode: 'outcome',
    target_persona_ids: [CHARACTER.active_persona_id],
  });

  await page.getByRole('button', { name: 'Answer this' }).click();
  await expect(
    page.getByText('Pose \u2192 Evening in the courtyard', { exact: true })
  ).toBeVisible();
  await shot(page, testInfo, 'answer-a-fight-names-the-room.png');
  await composer(page).locator('textarea').fill('throws the halves aside.');
  await expect(composer(page).getByRole('button', { name: 'Send' })).toBeEnabled();
  await shot(page, testInfo, 'answer-a-fight.png');
});

test('a GM who does not own the scene can end it from the room panel', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  await expect(page.getByRole('button', { name: 'End', exact: true })).toHaveCount(0);
  connection.route.send(
    JSON.stringify([
      'scene',
      [],
      {
        action: 'update',
        scene: {
          id: 1,
          name: 'Evening in the courtyard',
          description: '',
          viewer_can_gm: true,
        },
      },
    ])
  );
  await expect(page.getByRole('button', { name: 'End', exact: true })).toBeVisible();
  await shot(page, testInfo, 'end-the-scene.png');
});

test('a whisper with nobody here to hear it says why it does not go out', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  // Nyx leaves, so Tehom is alone.
  pushRoom(connection, { characters: [] });
  await expect(page.getByText('Characters (1)')).toBeVisible();
  await chooseMode(page, 'Pose', 'Whisper');
  await composer(page).locator('textarea').fill('Are you still there.');
  await shot(page, testInfo, 'whisper-to-nobody-before.png');

  await composer(page).getByRole('button', { name: 'Send' }).click();
  await expect(page.locator('[data-sonner-toast]')).toContainText(
    'That person is not here to hear a whisper.'
  );
  await expect(page.locator('[data-sonner-toast]')).toBeInViewport({ ratio: 1 });
  await expect(composer(page).locator('textarea')).toHaveValue('Are you still there.');
  expect(executeActionFrames(connection, 'whisper')).toEqual([]);
  await shot(page, testInfo, 'whisper-to-nobody-after.png');
});

test('a companion does not speak in a whisper', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  await bringAHound(page);
  const [connection] = await reachReadySession(page);
  pushWhisper(connection);
  await page.getByRole('button', { name: 'Answer this' }).click();
  await speakAsTheHound(page);
  await composer(page).locator('textarea').fill('Bracken growls.');
  await composer(page).getByRole('button', { name: 'Send' }).click();
  await expect(page.locator('[data-sonner-toast]')).toContainText(SPEAK_AS_YOURSELF);
  await expect(page.locator('[data-sonner-toast]')).toBeInViewport({ ratio: 1 });
  await expect(composer(page).locator('textarea')).toHaveValue('Bracken growls.');
  await shot(page, testInfo, 'companion-in-a-whisper.png');
});

test('a companion does not speak at a table', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  await bringAHound(page);
  const [connection] = await reachReadySession(page);
  pushRoom(connection, { seat: HEARTH });
  await chooseMode(page, 'Pose', 'Tabletalk');
  await speakAsTheHound(page);
  await composer(page).locator('textarea').fill('Bracken noses the cards.');
  await composer(page).getByRole('button', { name: 'Send' }).click();
  await expect(page.locator('[data-sonner-toast]')).toContainText(SPEAK_AS_YOURSELF);
  await expect(page.locator('[data-sonner-toast]')).toBeInViewport({ ratio: 1 });
  await expect(composer(page).locator('textarea')).toHaveValue('Bracken noses the cards.');
  await shot(page, testInfo, 'companion-at-a-table.png');
});

test('Tabletalk on the scene page follows the seat, on one page', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockRestRoutes(page);
  await page.route('**/api/scenes/1/', (route) =>
    route.fulfill({ json: sceneFor({ viewer_can_gm: false }) })
  );
  let seated = false;
  const socket: { connection?: Connection } = {};
  await page.route('**/api/places/?**', (route) =>
    route.fulfill({
      json: {
        count: 1,
        next: null,
        previous: null,
        results: [
          {
            id: HEARTH,
            name: 'The Hearth',
            description: 'Two chairs and a low table.',
            room: ROOM_ID,
            status: 'active',
            created_at: '2026-12-24T09:42:10Z',
            presence_count: seated ? 1 : 0,
            viewer_is_present: seated,
          },
        ],
      },
    })
  );
  // The server sends the room again and then answers the request.
  await page.route(`**/api/places/${HEARTH}/join/`, (route) => {
    seated = true;
    pushRoom(socket.connection!, { seat: HEARTH });
    return route.fulfill({
      json: {
        id: 3,
        place: HEARTH,
        persona: CHARACTER.active_persona_id,
        persona_name: CHARACTER.name,
        arrived_at: '2026-12-24T11:01:00Z',
      },
    });
  });
  await page.route(`**/api/places/${HEARTH}/leave/`, (route) => {
    seated = false;
    pushRoom(socket.connection!);
    return route.fulfill({ status: 204 });
  });
  [socket.connection] = await reachReadySession(page);
  await openTheScenePage(page);
  // A page that is loaded again loses this mark.
  await page.evaluate(() => document.body.setAttribute('data-first-load', 'yes'));

  const hearth = page.getByRole('button', { name: 'The Hearth' });
  const modes = page.getByRole('menuitem');
  async function photographTheModes(offered: string[], name: string) {
    await composer(page).getByRole('button', { name: 'Pose', exact: true }).click();
    await expect(modes).toHaveText(offered);
    await shot(page, testInfo, name);
    await page.keyboard.press('Escape');
    await expect(modes).toHaveCount(0);
  }
  const standing = ['Pose', 'Say', 'Emit', 'Whisper'];
  await photographTheModes(standing, 'scene-page-1-no-seat.png');

  // The bar underlines the table once the server has answered.
  await hearth.click();
  await expect(hearth).toHaveClass(/underline/);
  await photographTheModes([...standing, 'Tabletalk'], 'scene-page-2-at-the-hearth.png');

  await hearth.click();
  await expect(hearth).not.toHaveClass(/underline/);
  await photographTheModes(standing, 'scene-page-3-left-the-hearth.png');

  // A seat taken by a typed command or in another client: the page is only sent the room again.
  seated = true;
  pushRoom(socket.connection!, { seat: HEARTH });
  await photographTheModes([...standing, 'Tabletalk'], 'scene-page-4-seated-elsewhere.png');
  await expect(page.locator('body')).toHaveAttribute('data-first-load', 'yes');
});

for (const viewer of [
  { who: 'a GM who owns nothing', file: 'scene-page-gm', staff: false, ends: true, level: false },
  { who: 'staff', file: 'scene-page-staff', staff: true, ends: true, level: true },
  { who: 'another player', file: 'scene-page-player', staff: false, ends: false, level: false },
]) {
  test(`the scene page of ${viewer.who} ${viewer.ends ? 'has' : 'has no'} End Scene`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await mockRestRoutes(page, { staff: viewer.staff });
    await page.route('**/api/scenes/1/', (route) =>
      route.fulfill({
        json: sceneFor({ viewer_can_gm: viewer.ends, viewer_can_set_level: viewer.level }),
      })
    );
    await reachReadySession(page);
    await openTheScenePage(page);
    const end = page.getByRole('button', { name: 'End Scene', exact: true });
    if (viewer.ends) await expect(end).toBeInViewport();
    else await expect(end).toHaveCount(0);
    await shot(page, testInfo, `${viewer.file}.png`);
  });
}
