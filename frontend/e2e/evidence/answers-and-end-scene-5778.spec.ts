import { expect, test, type Page, type TestInfo } from '@playwright/test';
import {
  CHARACTER,
  type Connection,
  executeActionFrames,
  frames,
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
const CANNOT_REPLY = 'You cannot reply to that.';
/** Said when a companion is chosen where the room does not hear: the body's one new sentence. */
const SPEAK_AS_YOURSELF =
  "The whole room would see your companion's pose. Pick 'as self' to send this line.";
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

/** The toast, on the screen and at rest. */
async function expectToast(page: Page, words: string): Promise<void> {
  await expect(page.locator('[data-sonner-toast]')).toContainText(words);
  await expect(page.locator('[data-sonner-toast]')).toBeInViewport({ ratio: 1 });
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

/** The first row of the conversations: everything the scene holds. */
const wholeScene = (page: Page) =>
  page.getByLabel('Conversations').getByText('All', { exact: true });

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

/** The ways of speaking the composer offers somebody who sits nowhere, and at a table. */
const STANDING = ['Pose', 'Say', 'Emit', 'Whisper'];
const SEATED = [...STANDING, 'Tabletalk'];

/** The composer's menu offers exactly these; `whileOpen` runs before it is closed again. */
async function expectModes(
  page: Page,
  offered: string[],
  whileOpen?: () => Promise<void>
): Promise<void> {
  const modes = page.getByRole('menuitem');
  await composer(page).getByRole('button', { name: 'Pose', exact: true }).click();
  await expect(modes).toHaveText(offered);
  await whileOpen?.();
  await page.keyboard.press('Escape');
  await expect(modes).toHaveCount(0);
}

const photographModes = (page: Page, testInfo: TestInfo, offered: string[], name: string) =>
  expectModes(page, offered, () => shot(page, testInfo, name));

/** A page that is loaded again loses this mark. */
const markThePage = (page: Page) =>
  page.evaluate(() => document.body.setAttribute('data-first-load', 'yes'));
const expectTheSamePage = (page: Page) =>
  expect(page.locator('body')).toHaveAttribute('data-first-load', 'yes');

/** The Hearth in the list of places. Sitting down and standing up also send the room again. */
async function serveTheHearth(page: Page) {
  let seated = false;
  const hearth = {
    connection: undefined as Connection | undefined,
    sit() {
      seated = true;
      pushRoom(hearth.connection!, { seat: HEARTH });
    },
    stand() {
      seated = false;
      pushRoom(hearth.connection!);
    },
  };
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
  return hearth;
}

/** The server takes a line that was sent as an action. */
function acceptLine(connection: Connection, sent: Record<string, unknown>): void {
  connection.route.send(
    JSON.stringify([
      'action_result',
      [],
      { success: true, message: null, data: null, client_request_id: sent.client_request_id },
    ])
  );
}

/** Every pose the page posts to the scene; the server takes each. */
function postedPoses(page: Page): Record<string, unknown>[] {
  const posted: Record<string, unknown>[] = [];
  void page.route('**/api/interactions/submit-pose/', (route) => {
    posted.push(route.request().postDataJSON());
    return route.fulfill({ status: 201, json: { id: 950, replayed: false } });
  });
  return posted;
}

// These two are first because the evidence check opens the first twenty pictures of a page.
test('table talk for another table is refused', async ({ page }, testInfo) => {
  const WINDOW_SEAT = 5;
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const posted = postedPoses(page);
  const [connection] = await reachReadySession(page);
  pushRoom(connection, { seat: WINDOW_SEAT });
  pushLine(connection, {
    id: 906,
    timestamp: SENT_AT,
    content: 'deals Tehom a card.',
    line: 'Nyx deals Tehom a card.',
    place_id: WINDOW_SEAT,
    place_name: 'The Window Seat',
    receiver_persona_ids: [CHARACTER.active_persona_id],
    target_persona_ids: [CHARACTER.active_persona_id],
  });
  await page.getByRole('button', { name: 'Answer this' }).click();
  await expect(page.getByText('Table talk at The Window Seat', { exact: true })).toBeVisible();
  await shot(page, testInfo, 'table-talk-names-the-table.png');
  pushRoom(connection, { seat: HEARTH });
  await composer(page).locator('textarea').fill('folds.');
  await composer(page).getByRole('button', { name: 'Send' }).click();
  await expectToast(page, 'You are not at that place.');
  await expect(composer(page).locator('textarea')).toHaveValue('folds.');
  expect(executeActionFrames(connection, 'pose')).toEqual([]);
  expect(JSON.stringify(connection.sent)).not.toContain('folds.');
  expect(posted).toEqual([]);
  await shot(page, testInfo, 'table-talk-for-another-table.png');
});

test('picking another conversation drops the answer that was begun', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const posted = postedPoses(page);
  const [connection] = await reachReadySession(page);
  pushWhisper(connection);
  await page.getByRole('button', { name: 'Answer this' }).click();
  await expect(page.getByTestId('reply-context')).toBeVisible();
  await expect(page.getByText(`Whisper to ${NYX.name}`, { exact: true }).first()).toBeVisible();

  await wholeScene(page).click();
  await expect(page.getByTestId('reply-context')).toHaveCount(0);
  await expect(page.getByText('Pose in Evening in the courtyard', { exact: true })).toBeVisible();
  await shot(page, testInfo, 'another-conversation-drops-the-answer.png');

  await composer(page).locator('textarea').fill('opens the shutters.');
  await composer(page).locator('textarea').press('Enter');
  await expect.poll(() => posted).toHaveLength(1);
  expect(posted[0]).toMatchObject({ content: 'opens the shutters.', scene_id: 1 });
  expect(posted[0]).not.toHaveProperty('reply_to');
  expect(executeActionFrames(connection, 'whisper')).toEqual([]);
});

test('an answer to a whisper is whispered back, and the banner goes with it', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  pushWhisper(connection);

  await page.getByRole('button', { name: 'Answer this' }).click();
  await expect(page.getByText(`Whisper to ${NYX.name}`, { exact: true }).first()).toBeVisible();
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
  await expect(page.getByText(`Whisper to ${NYX.name}`, { exact: true }).first()).toBeVisible();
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
  await expect(page.getByText('Pose in Evening in the courtyard', { exact: true })).toBeVisible();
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
  const hearth = await serveTheHearth(page);
  // The server sends the room again and then answers the request.
  await page.route(`**/api/places/${HEARTH}/join/`, (route) => {
    hearth.sit();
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
    hearth.stand();
    return route.fulfill({ status: 204 });
  });
  [hearth.connection] = await reachReadySession(page);
  await openTheScenePage(page);
  await markThePage(page);

  const table = page.getByRole('button', { name: 'The Hearth' });
  const photographTheModes = (offered: string[], name: string) =>
    photographModes(page, testInfo, offered, name);
  await photographTheModes(STANDING, 'scene-page-1-no-seat.png');

  // The bar underlines the table once the server has answered.
  await table.click();
  await expect(table).toHaveClass(/underline/);
  await photographTheModes(SEATED, 'scene-page-2-at-the-hearth.png');

  await table.click();
  await expect(table).not.toHaveClass(/underline/);
  await photographTheModes(STANDING, 'scene-page-3-left-the-hearth.png');

  // A seat taken by a typed command or in another client: the page is only sent the room again.
  hearth.sit();
  await photographTheModes(SEATED, 'scene-page-4-seated-elsewhere.png');
  await expectTheSamePage(page);
});

/**
 * The other way to a seat: the menu that a right-click on the table opens (`TargetMenu`, which
 * `PlaceBar` puts around every table). The server composes its entries.
 */
test('a seat taken from the right-click menu of the table brings Tabletalk', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockRestRoutes(page, {
    availableCharacters: [
      {
        id: CHARACTER.character_id,
        roster_entry_id: CHARACTER.id,
        name: CHARACTER.name,
        portrait_url: null,
        character_type: 'PC',
        roster_status: 'Active',
        personas: [],
        last_location: { id: ROOM_ID, name: 'Quiet courtyard' },
        currently_puppeted_in_session: true,
      },
    ],
  });
  await page.route('**/api/scenes/1/', (route) =>
    route.fulfill({ json: sceneFor({ viewer_can_gm: false }) })
  );
  const hearth = await serveTheHearth(page);
  const target = { kind: 'places', target_id: HEARTH };
  const ref = {
    backend: 'registry',
    challenge_instance_id: null,
    approach_id: null,
    technique_id: null,
    registry_key: 'join_place',
    clash_id: null,
    clash_action_slot: null,
    action_slot: null,
    position_id: null,
    blueprint_id: null,
    feature_id: null,
    application_id: null,
    target_object_id: null,
    target_persona_id: null,
  };
  const actor = `**/api/actions/characters/${CHARACTER.character_id}`;
  await page.route(`${actor}/places/${HEARTH}/menu/`, (route) =>
    route.fulfill({
      json: {
        actor_id: CHARACTER.character_id,
        target,
        label: 'The Hearth',
        groups: [{ key: 'movement', label: 'Movement and places' }],
        entries: [
          {
            key: 'join_place',
            label: 'Join',
            group: 'movement',
            ref,
            kwargs: { menu_target: target },
            available: true,
            reasons: [],
            inputs: [],
            candidates: [],
            next_candidate_cursor: null,
            action: null,
          },
        ],
      },
    })
  );
  const dispatched: unknown[] = [];
  await page.route(`${actor}/dispatch/`, (route) => {
    dispatched.push(route.request().postDataJSON());
    hearth.sit();
    return route.fulfill({
      json: {
        backend: 'registry',
        deferred: false,
        message: 'You join The Hearth.',
        data: { presence_id: 3 },
        success: true,
      },
    });
  });
  [hearth.connection] = await reachReadySession(page);
  await openTheScenePage(page);
  await markThePage(page);
  await expectModes(page, STANDING);

  await page.getByRole('button', { name: 'The Hearth' }).click({ button: 'right' });
  await expect(page.getByTestId('target-menu-label')).toHaveText('The Hearth');
  await expect(page.getByRole('menuitem')).toHaveText(['Join']);
  await shot(page, testInfo, 'table-menu-1-open.png');

  await page.getByRole('menuitem', { name: 'Join' }).click();
  await expectToast(page, 'You join The Hearth.');
  expect(dispatched).toEqual([{ ref, kwargs: { menu_target: target } }]);
  await photographModes(page, testInfo, SEATED, 'table-menu-2-seated.png');
  await expectTheSamePage(page);
});

test('a scene started from the room panel is sent without a name', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const asked: unknown[] = [];
  await page.route('**/api/scenes/', (route) => {
    asked.push(route.request().postDataJSON());
    // `test_the_request_of_the_room_panel_names_the_scene_after_the_room` has the real answer.
    return route.fulfill({
      status: 201,
      json: { ...sceneFor({ viewer_can_gm: true }), name: 'Scene at Quiet courtyard' },
    });
  });
  await reachReadySession(page, { scene: false });
  await page.getByRole('button', { name: 'Start Scene' }).click();
  await expect(page.getByRole('link', { name: 'Scene: Scene at Quiet courtyard' })).toBeVisible();
  expect(asked).toEqual([{ location_id: ROOM_ID }]);
  await shot(page, testInfo, 'scene-from-the-room-panel.png');
});

test('a sentence that opens with "say" or "pose" stays in the whisper or at the table', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  pushRoom(connection, { seat: HEARTH });
  pushWhisper(connection);
  await page.getByRole('button', { name: 'Answer this' }).click();
  const typedLines = () => frames(connection).filter(([type]) => type === 'text');
  const before = typedLines();
  const box = composer(page).locator('textarea');

  async function sendsWhole(action: string, words: string, audience: object, picture?: string) {
    const earlier = executeActionFrames(connection, action).length;
    await box.fill(words);
    if (picture) await shot(page, testInfo, picture);
    await box.press('Enter');
    await expect
      .poll(() => executeActionFrames(connection, action).slice(earlier))
      .toEqual([expect.objectContaining({ text: words, ...audience })]);
    const [sent] = executeActionFrames(connection, action).slice(earlier);
    acceptLine(connection, sent);
    await expect(box).toHaveValue('');
  }

  const toNyx = { target_persona_id: NYX.persona_id };
  await expect(page.getByText(`Whisper to ${NYX.name}`, { exact: true }).first()).toBeVisible();
  await sendsWhole('whisper', 'say nothing to her.', toNyx, 'say-stays-in-the-whisper.png');
  await sendsWhole('whisper', 'pose as her brother.', toNyx);

  // A whisper that is answered keeps its audience, so the table is chosen from the whole scene.
  await wholeScene(page).click();
  await chooseMode(page, 'Pose', 'Tabletalk');
  const atTheHearth = { place: HEARTH };
  await sendsWhole('pose', 'pose no questions here.', atTheHearth, 'pose-stays-at-the-table.png');
  await sendsWhole('pose', 'say no more about it.', atTheHearth);
  // Nothing went out as a typed command, which the whole room would hear.
  expect(typedLines()).toEqual(before);
  expect(executeActionFrames(connection, 'say')).toEqual([]);
});

/** Tehom heard the line at the window seat and has moved to the Hearth since. */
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
