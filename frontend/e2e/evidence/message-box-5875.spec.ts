import { expect, test, type Page, type TestInfo } from '@playwright/test';
import {
  CHARACTER,
  type Connection,
  mockRestRoutes,
  NYX,
  pushLine,
  reachReadySession,
  type WireFrame,
} from '../support/gameHarness';

/**
 * Review evidence for #5875: where the game page sends a line, and what it keeps for the next
 * one. The API and the game socket are answered here, so each test shows what the PAGE sent and
 * did not send. It shows nothing about who the server then lets read the line.
 *
 * Every test prints the socket frames and the requests that followed its line.
 */

const BOB = { persona_id: 61, name: 'Bob', thumbnail_url: null, commands: [] as string[] };
const MASK_ID = 62;
/** How the room list writes a mask nobody has seen through, and the name the mask writes as. */
const MASKED = { ...BOB, persona_id: MASK_ID, name: 'a person wearing a Stag Mask' };
const MASK_NAME = 'Stag Mask';

/** The player's second character. */
const HOBB = {
  ...CHARACTER,
  id: 2,
  name: 'Hobb',
  character_id: 43,
  primary_persona_id: 8,
  active_persona_id: 8,
};

const FENWICK = {
  id: 9,
  name: 'Fenwick',
  archetype: { id: 1, name: 'Fox' },
  is_present: true,
};

/** The scene of `reachReadySession`, as `GET /api/scenes/1/` sends it. */
const SCENE = {
  id: 1,
  name: 'Evening in the courtyard',
  description: '',
  date_started: '2026-12-24T11:00:00Z',
  date_finished: null,
  is_active: true,
  location: { id: 2, name: 'Quiet courtyard' },
  participants: [],
  personas: [],
  is_owner: false,
  viewer_can_gm: false,
  privacy_mode: 'public',
  is_ephemeral: false,
  positions: [],
  persona_positions: [],
  active_round: null,
};

/** An action asked of one person, as the available-actions list sends it. */
const PERSUADE = {
  backend: 'registry',
  display_name: 'Persuade',
  description: '',
  check_card: null,
  prerequisite_met: true,
  prerequisite_reasons: [],
  check_type: null,
  action_template: null,
  ref: { backend: 'registry', registry_key: 'persuade' },
  target_spec: { kind: 'persona', cardinality: 'single' },
  enhancements: [],
};

/** One thing the page sent: a socket frame, or a request that writes. */
interface Sent {
  by: string;
  frame?: WireFrame;
  request?: { method: string; path: string; xCharacterId: string | null; body: unknown };
}

/** Every write request the page makes, in order, with the header naming the character. */
function recordRequests(page: Page): Sent[] {
  const requests: Sent[] = [];
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (!url.pathname.startsWith('/api/') || request.method() === 'GET') return;
    requests.push({
      by: 'request',
      request: {
        method: request.method(),
        path: url.pathname,
        xCharacterId: request.headers()['x-character-id'] ?? null,
        body: request.postData() ? (request.postDataJSON() as unknown) : null,
      },
    });
  });
  return requests;
}

/**
 * Marks now, and answers with what the page sends from here on. `names` says whose socket each
 * connection is, in the order the page opened them.
 */
function since(connections: Connection[], requests: Sent[], names: string[]) {
  const marks = connections.map((connection) => connection.sent.length);
  const from = requests.length;
  return (): Sent[] => [
    ...connections.flatMap((connection, index) =>
      connection.sent.slice(marks[index] ?? 0).map((raw) => ({
        by: `${names[index] ?? `socket ${index}`}'s socket`,
        frame: JSON.parse(raw) as WireFrame,
      }))
    ),
    ...requests.slice(from),
  ];
}

/** A request id is new on every run, so the printed record and the assertions leave it out. */
function withoutIds(sent: Sent[]): Sent[] {
  return JSON.parse(
    JSON.stringify(sent, (key, value: unknown) =>
      key === 'client_request_id' || key === 'interaction_request_id' ? undefined : value
    )
  ) as Sent[];
}

/** Waits for the page to send something if it will, then prints and attaches all it sent. */
async function record(
  page: Page,
  testInfo: TestInfo,
  label: string,
  sent: () => Sent[]
): Promise<Sent[]> {
  await page.waitForTimeout(1500);
  const all = withoutIds(sent());
  const text = JSON.stringify(all);
  console.log(`== ${label}: ${text}`);
  await testInfo.attach(`${label}.json`, { body: text, contentType: 'application/json' });
  return all;
}

async function shot(page: Page, testInfo: TestInfo, name: string): Promise<void> {
  await page.screenshot({ path: testInfo.outputPath(name) });
}

const box = (page: Page) => page.locator('.play-composer-safe textarea');

/** The text frame a socket carries a typed line in. */
function textFrame(line: string): Sent {
  return { by: "Tehom's socket", frame: ['text', [line], {}] };
}

/** Bob has paged Tehom, so the rail has Bob's page row. */
function pageFromBob(connection: Connection): void {
  connection.route.send(
    JSON.stringify([
      'text',
      ['Bob pages: are you there'],
      { type: 'page', from_persona_id: BOB.persona_id, from_name: BOB.name },
    ])
  );
}

async function openBobsPageRow(page: Page): Promise<void> {
  await page.getByTestId('rail-row').filter({ hasText: BOB.name }).click();
  await expect(page.getByText('Page Bob', { exact: true }).first()).toBeVisible();
}

/** The companions of the character named by `X-Character-ID`: Tehom has Fenwick, Hobb none. */
async function withCompanion(page: Page): Promise<(string | null)[]> {
  const asked: (string | null)[] = [];
  await page.route('**/api/companions/companions/**', async (route) => {
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    const header = route.request().headers()['x-character-id'] ?? null;
    asked.push(header);
    await route.fulfill({
      json: { results: header === String(CHARACTER.character_id) ? [FENWICK] : [] },
    });
  });
  return asked;
}

async function chooseFenwick(page: Page): Promise<void> {
  await page.getByTestId('companion-selector-trigger').click();
  await page.getByRole('menuitem', { name: /Fenwick/ }).click();
  await expect(page.getByTestId('companion-selector-trigger')).toHaveText('as Fenwick');
}

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
});

test('1: a page row line that opens with a verb goes to its reader only', async ({
  page,
}, testInfo) => {
  const requests = recordRequests(page);
  const connections = await reachReadySession(page, { scene: false, characters: [BOB, NYX] });
  pageFromBob(connections[0]);
  await openBobsPageRow(page);
  await box(page).fill('say nothing to her yet');
  await shot(page, testInfo, '1a-page-row-before-send.png');

  const sent = since(connections, requests, ['Tehom']);
  await box(page).press('Enter');
  const all = await record(page, testInfo, 'point-1', sent);
  await shot(page, testInfo, '1b-page-row-after-send.png');

  // One frame: a page to Bob. No say and no action to the room, and no request.
  expect(all).toEqual([textFrame('page Bob=say nothing to her yet')]);
});

test('2: a chosen companion never poses a page to the room', async ({ page }, testInfo) => {
  const requests = recordRequests(page);
  await withCompanion(page);
  const connections = await reachReadySession(page, { scene: false, characters: [BOB, NYX] });
  pageFromBob(connections[0]);
  await openBobsPageRow(page);
  await chooseFenwick(page);
  await box(page).fill('she knows about the letter');

  const sent = since(connections, requests, ['Tehom']);
  await box(page).press('Enter');
  const all = await record(page, testInfo, 'point-2', sent);
  await shot(page, testInfo, '2-companion-on-a-page-row.png');

  // Nothing went out at all: no companion emote, no frame. The line stays in the box.
  expect(all).toEqual([]);
  await expect(box(page)).toHaveValue('she knows about the letter');
  await expect(page.getByText("Pick 'as self' to send this line.", { exact: false })).toBeVisible();
});

test('3: page Name=text typed in a page row still pages that person', async ({
  page,
}, testInfo) => {
  const requests = recordRequests(page);
  await withCompanion(page);
  const connections = await reachReadySession(page, { scene: false, characters: [BOB, NYX] });
  pageFromBob(connections[0]);
  await openBobsPageRow(page);

  await box(page).fill('page Nyx=the boat leaves at dusk');
  const sent = since(connections, requests, ['Tehom']);
  await box(page).press('Enter');
  const plain = await record(page, testInfo, 'point-3-as-self', sent);
  await shot(page, testInfo, '3a-typed-page-as-self.png');
  // To Nyx, as typed, not wrapped in a page to Bob. `main` sends this one the same way.
  expect(plain).toEqual([textFrame('page Nyx=the boat leaves at dusk')]);

  // The same line with a companion still chosen: the companion does not speak it.
  await chooseFenwick(page);
  await box(page).fill('page Nyx=bring the lantern');
  const sentAsFenwick = since(connections, requests, ['Tehom']);
  await box(page).press('Enter');
  const chosen = await record(page, testInfo, 'point-3-companion-chosen', sentAsFenwick);
  await shot(page, testInfo, '3b-typed-page-companion-chosen.png');
  expect(chosen).toEqual([textFrame('page Nyx=bring the lantern')]);
});

/** One of the account's characters, as `GET /api/user/` lists it. */
const playable = (entry: typeof CHARACTER) => ({
  id: entry.character_id,
  roster_entry_id: entry.id,
  name: entry.name,
  portrait_url: null,
  character_type: 'PC',
  roster_status: 'Active',
  personas: [],
  last_location: null,
  currently_puppeted_in_session: false,
});

/** Tehom and Hobb, one player's two characters, in a scene. */
async function twoCharacters(page: Page): Promise<void> {
  await page.route('**/api/user/', (route) =>
    route.fulfill({
      json: {
        id: 1,
        username: 'test-player',
        display_name: 'Test player',
        email: '',
        email_verified: true,
        last_login: null,
        can_create_characters: false,
        is_staff: false,
        is_gm: false,
        available_characters: [playable(CHARACTER), playable(HOBB)],
        pending_applications: [],
        selected_entry_id: CHARACTER.id,
        selected_entry: CHARACTER,
      },
    })
  );
  await page.route('**/api/roster/entries/mine/', (route) =>
    route.fulfill({ json: [CHARACTER, HOBB] })
  );
  await page.route('**/api/roster/entries/select/', (route) => route.fulfill({ json: {} }));
  await page.route('**/api/scenes/1/', (route) => route.fulfill({ json: SCENE }));
  await page.route('**/api/interactions/submit-pose/', (route) =>
    route.fulfill({ json: { id: 990, replayed: false } })
  );
}

/** Press Hobb's face in the top bar, and put Hobb's new socket in the same room and scene. */
async function switchToHobb(page: Page, connections: Connection[]): Promise<void> {
  await page.getByTitle('Connect as Hobb').click();
  await expect.poll(() => connections.length).toBeGreaterThan(1);
  const socket = connections[connections.length - 1].route;
  socket.send(JSON.stringify(['puppet_changed', [], { character_id: 43, character_name: 'Hobb' }]));
  socket.send(
    JSON.stringify([
      'room_state',
      [],
      {
        character_name: 'Hobb',
        room: { dbref: '#2', name: 'Quiet courtyard', description: 'Rain rests on the stones.' },
        characters: [BOB],
        objects: [],
        exits: [],
        scene: { id: 1, name: SCENE.name, description: '', has_unseen_observer: false },
      },
    ])
  );
  await expect(page.getByText('In world', { exact: true })).toBeVisible();
  await expect(box(page)).toBeEnabled();
  // The switch saved the choice without complaint.
  await expect(page.getByText('Could not switch to that character.')).toHaveCount(0);
}

/** The one request a room pose makes in a scene. */
function poseRequest(sent: Sent[]): Sent['request'] | undefined {
  return sent.find((each) => each.request?.path === '/api/interactions/submit-pose/')?.request;
}

/** What a send may also do that is not the line: nothing that speaks or acts. */
function spoken(sent: Sent[]): Sent[] {
  return sent.filter(
    (each) =>
      each.frame?.[0] === 'execute_action' ||
      each.frame?.[0] === 'text' ||
      (each.request && !each.request.path.endsWith('/select/'))
  );
}

test('4: after a switch the new character writes as itself', async ({ page }, testInfo) => {
  const requests = recordRequests(page);
  await twoCharacters(page);
  const companionsAskedBy = await withCompanion(page);
  const connections = await reachReadySession(page, { characters: [BOB] });
  await chooseFenwick(page);
  await shot(page, testInfo, '4a-tehom-with-fenwick.png');

  await switchToHobb(page, connections);
  await expect.poll(() => companionsAskedBy).toContain(String(HOBB.character_id));
  await box(page).fill('bows.');
  await shot(page, testInfo, '4b-hobb-before-send.png');

  const sent = since(connections, requests, ['Tehom', 'Hobb']);
  await box(page).press('Enter');
  const all = await record(page, testInfo, 'point-4', sent);
  await shot(page, testInfo, '4c-hobb-after-send.png');

  // One write: Hobb's own pose, sent as Hobb. No companion emote and no socket line.
  expect(spoken(all)).toHaveLength(1);
  expect(poseRequest(all)).toMatchObject({
    method: 'POST',
    xCharacterId: String(HOBB.character_id),
    body: { persona_id: HOBB.active_persona_id, scene_id: 1, content: 'bows.' },
  });
  await expect(page.getByTestId('companion-selector-trigger')).toHaveCount(0);
});

test('5: an attached action is let go when the character changes', async ({ page }, testInfo) => {
  const requests = recordRequests(page);
  await twoCharacters(page);
  await page.route('**/api/actions/characters/*/available/**', (route) =>
    route.fulfill({ json: { count: 1, next: null, previous: null, results: [PERSUADE] } })
  );
  await page.route('**/api/actions/characters/*/people-here/', (route) =>
    route.fulfill({ json: [{ persona_id: BOB.persona_id, name: BOB.name }] })
  );
  const connections = await reachReadySession(page, { characters: [BOB] });

  await page.getByRole('button', { name: 'Attach action' }).click();
  await page.getByRole('button', { name: 'Persuade' }).click();
  await page.getByRole('button', { name: BOB.name, exact: true }).last().click();
  const attached = page
    .getByRole('button', { name: 'Detach action' })
    .filter({ hasText: 'on Bob' });
  await expect(attached).toBeVisible();
  await shot(page, testInfo, '5a-tehom-attached-persuade.png');

  await switchToHobb(page, connections);
  await box(page).fill('shrugs.');
  await shot(page, testInfo, '5b-hobb-before-send.png');

  const sent = since(connections, requests, ['Tehom', 'Hobb']);
  await box(page).press('Enter');
  const all = await record(page, testInfo, 'point-5', sent);
  await shot(page, testInfo, '5c-hobb-after-send.png');

  // The pose alone. No action request, which is what would write an action.
  expect(spoken(all).map((each) => each.request?.path)).toEqual(['/api/interactions/submit-pose/']);
  expect(poseRequest(all)).toMatchObject({
    xCharacterId: String(HOBB.character_id),
    body: { persona_id: HOBB.active_persona_id, content: 'shrugs.' },
  });
  await expect(attached).toHaveCount(0);
});

test('6: a conversation with a masked second person is answered', async ({ page }, testInfo) => {
  const requests = recordRequests(page);
  await page.route('**/api/scenes/1/', (route) => route.fulfill({ json: SCENE }));
  await page.route('**/api/interactions/submit-pose/', (route) =>
    route.fulfill({ json: { id: 990, replayed: false } })
  );
  const connections = await reachReadySession(page, { characters: [BOB, MASKED] });
  const me = CHARACTER.active_persona_id;
  // Bob poses to Tehom and the mask, and the mask replies, so the server holds both lines in one
  // thread. Each line carries its writer's name: the mask is "Stag Mask" here and a description
  // in the room list.
  const line = (id: number, personaId: number, name: string, other: number, content: string) =>
    pushLine(connections[0], {
      id,
      persona: { id: personaId, name, thumbnail_url: '' },
      content,
      line: `${name} ${content}`,
      thread_id: '55',
      target_persona_ids: [me, other],
    });
  line(910, BOB.persona_id, BOB.name, MASK_ID, 'leans in toward the two of you.');
  line(911, MASK_ID, MASK_NAME, BOB.persona_id, 'tilts an antlered head.');

  await page.getByTestId('rail-row').filter({ hasText: MASK_NAME }).click();
  await box(page).fill('lowers her voice for the two of you.');
  await shot(page, testInfo, '6a-masked-conversation-before-send.png');

  const sent = since(connections, requests, ['Tehom']);
  await box(page).press('Enter');
  const all = await record(page, testInfo, 'point-6', sent);
  await shot(page, testInfo, '6b-masked-conversation-after-send.png');

  // One pose, addressed to Bob and to the mask by the mask's name. No refusal.
  expect(spoken(all)).toHaveLength(1);
  expect(poseRequest(all)).toMatchObject({
    method: 'POST',
    xCharacterId: String(CHARACTER.character_id),
    body: {
      content: 'lowers her voice for the two of you.',
      target_names: [BOB.name, MASK_NAME],
    },
  });
  await expect(page.getByTestId('tag-refusal')).toHaveCount(0);
});
