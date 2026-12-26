import { expect, test, type Page, type Request, type TestInfo } from '@playwright/test';

import {
  CHARACTER,
  mockRestRoutes,
  reachReadySession,
  type Connection,
} from '../support/gameHarness';

/**
 * Review evidence for #5877: one tab, two characters of one player in a fight. What the
 * player chose or finished as the first is not on the panel of the second.
 *
 * Expected, from the pull request: the second character declares as usual, is asked to
 * acknowledge the risk in their own lethal duel, and has no place picked. A lethal duel has
 * one player character, so that test uses two duels, one for each character.
 *
 * REST and the game socket are answered here. A character is answered by the
 * `X-Character-ID` header the request carries. Each test prints the button it read and the
 * request that left the page.
 */

const TOMAS = {
  ...CHARACTER,
  id: 2,
  name: 'Tomas',
  character_id: 19,
  primary_persona_id: 8,
  active_persona_id: 8,
};

const EMPTY = { count: 0, next: null, previous: null, results: [] };

type Who = typeof CHARACTER;

const PLACES = ['Yard', 'Barn'].map((name, index) => ({
  id: index + 1,
  name,
  kind: index === 0 ? 'primary' : 'feature',
  elevation_anchor_id: null,
  layout_x: null,
  layout_y: null,
  area_x: null,
  area_y: null,
  area_w: null,
  area_h: null,
  terrain_name: null,
  terrain_art_url: null,
  rampart_element: null,
  rampart_integrity: null,
  rampart_max_integrity: null,
  rampart_crack_state: null,
  is_roofed: false,
  screens_ranged: false,
}));

/** A technique aimed at one place. Both characters know it. */
const GALE_STEP = {
  backend: 'combat',
  display_name: 'Gale Step',
  description: '',
  check_card: null,
  prerequisite_met: true,
  prerequisite_reasons: [],
  check_type: null,
  action_template: null,
  ref: {
    backend: 'combat',
    technique_id: 5,
    registry_key: null,
    challenge_instance_id: null,
    approach_id: null,
    participant_id: null,
    clash_id: null,
    position_id: null,
  },
  target_spec: null,
  enhancements: [],
  action_category: 'physical',
  position_target_shape: 'single',
};

function fighter(id: number, who: { character_id: number; name: string }) {
  return {
    id,
    character_sheet_id: who.character_id,
    persona_id: null,
    character_name: who.name,
    status: 'active',
    health: 40,
    max_health: 50,
    character_status: 'healthy',
    available_strain: null,
    fatigue: null,
    active_conditions: [],
    thumbnail_url: '',
    thumbnail_media_url: null,
    escalation_level: null,
    intensity_modifier: null,
    control_modifier: null,
    current_position: null,
    current_square: null,
    aftermath: null,
    reactions_used: null,
    reactions_remaining: null,
    dodge_plan: null,
  };
}

function fight(over: Record<string, unknown>) {
  return {
    id: 77,
    scene: 1,
    room: null,
    encounter_type: 'open_encounter',
    status: 'declaring',
    outcome: '',
    completed_at: null,
    round_number: 1,
    risk_level: 'moderate',
    stakes_level: 'local',
    pace_mode: 'ready',
    pace_timer_minutes: 10,
    is_paused: false,
    waiting_for: [],
    other_duelist_away: false,
    round_started_at: '2026-12-25T12:00:00Z',
    created_at: '2026-12-25T11:50:00Z',
    participants: [fighter(501, CHARACTER), fighter(502, TOMAS)],
    opponents: [],
    current_round_actions: [] as object[],
    surge_beats: [],
    is_participant: true,
    is_gm: false,
    clashes: [],
    engagement_locks: [],
    marks: [],
    pending_attacks: [],
    companion_orders: [],
    resolution_order: [],
    escalation_curve: null,
    escalation_curve_name: null,
    escalation_start_round: null,
    escalation_tick_narration: null,
    forced_escape: false,
    position_adjacency: [],
    position_nodes: PLACES,
    position_edges: [],
    held_positions: [],
    volatile_objects: [],
    objective: null,
    pending_selections: [],
    sustained_actions: [],
    protection_commitments: [],
    standoff: null,
    gm_standoff: null,
    standoff_summary: null,
    is_lethal: false,
    duel_winner: null,
    ...over,
  };
}

/** A request that left the page to make the character do something. */
interface Sent {
  path: string;
  character: string | undefined;
  body: unknown;
}

function read(request: Request): Sent {
  return {
    path: new URL(request.url()).pathname,
    character: request.headers()['x-character-id'],
    body: request.postDataJSON(),
  };
}

function sceneRoom(scene: number) {
  return JSON.stringify([
    'room_state',
    [],
    {
      room: { dbref: `#${scene + 1}`, name: 'Quiet courtyard', description: 'Rain.' },
      characters: [],
      objects: [],
      exits: [],
      scene: {
        id: scene,
        name: 'Evening in the courtyard',
        description: '',
        has_unseen_observer: false,
      },
    },
  ]);
}

interface Setup {
  /** The scene each character stands in. */
  scenes?: { first: number; second: number };
  /** The fight of the given id, as the character who asked reads it. */
  encounter: (id: number, character: string | undefined) => object;
}

/** Open the game with both characters in the world, the first one in the tab. */
async function openWithTwo(page: Page, { scenes = { first: 1, second: 1 }, encounter }: Setup) {
  const sent: Sent[] = [];
  await mockRestRoutes(page, { activeEncounterId: 77 });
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
        available_characters: [],
        pending_applications: [],
        selected_entry_id: CHARACTER.id,
        selected_entry: CHARACTER,
      },
    })
  );
  await page.route('**/api/roster/entries/mine/', (route) =>
    route.fulfill({ json: [CHARACTER, TOMAS] })
  );
  await page.route('**/api/roster/entries/select/', (route) =>
    route.fulfill({ json: { selected_entry_id: TOMAS.id, selected_entry: TOMAS } })
  );
  const encounterOfScene = (scene: number) => (scene === scenes.first ? 77 : 78);
  await page.route(
    (url) => url.pathname === '/api/combat/',
    (route) => {
      const scene = Number(new URL(route.request().url()).searchParams.get('scene'));
      const id = encounterOfScene(scene);
      return route.fulfill({
        json: {
          count: 1,
          next: null,
          previous: null,
          results: [{ id, scene, status: 'declaring', encounter_type: 'open_encounter' }],
        },
      });
    }
  );
  await page.route(/\/api\/combat\/(77|78)\/$/, (route) => {
    const id = Number(new URL(route.request().url()).pathname.split('/')[3]);
    return route.fulfill({
      json: encounter(id, route.request().headers()['x-character-id']),
    });
  });
  for (const [path, json] of [
    ['combat/*/available_combos/', []],
    ['magic/applicable-pulls/**', []],
    ['checks/consequence-outcomes/**', EMPTY],
    ['actions/characters/*/available/**', { ...EMPTY, count: 1, results: [GALE_STEP] }],
    ['items/inventory/**', EMPTY],
    ['magic/character-anima/**', EMPTY],
    ['magic/threads/**', EMPTY],
    ['magic/audere/pending/', EMPTY],
    ['magic/audere-majora/pending/', EMPTY],
  ] as const) {
    await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
  }
  await page.route('**/api/actions/characters/*/dispatch/', (route) => {
    sent.push(read(route.request()));
    return route.fulfill({
      json: {
        backend: 'registry',
        deferred: false,
        success: true,
        message: 'Done.',
        data: null,
      },
    });
  });

  await page.setViewportSize({ width: 1440, height: 1000 });
  const connections: Connection[] = await reachReadySession(page);

  // Both characters come into the world, then the tab goes back to the first.
  await page.getByTitle(`Connect as ${TOMAS.name}`).click();
  await expect.poll(() => connections.length).toBe(2);
  await expect.poll(() => connections[1].sent.length).toBeGreaterThan(0);
  connections[1].route.send(sceneRoom(scenes.second));
  connections[1].route.send(
    JSON.stringify([
      'puppet_changed',
      [],
      { session_id: 163, character_id: TOMAS.character_id, character_name: TOMAS.name },
    ])
  );
  await openCombat(page);
  await switchTo(page, CHARACTER);
  return sent;
}

async function openCombat(page: Page) {
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click();
  await expect(page.getByTestId('combat-turn-panel')).toBeVisible();
}

/** Take the tab to another of the player's characters, by the top bar. */
async function switchTo(page: Page, who: Who) {
  const asked = page.waitForRequest(
    (request) =>
      new URL(request.url()).pathname.startsWith('/api/') &&
      request.headers()['x-character-id'] === String(who.character_id)
  );
  await page.getByTitle(`Switch to ${who.name}`).click();
  await asked;
  await expect(page.getByTestId('combat-turn-panel')).toBeVisible();
}

/** The whole fight panel. The window is made tall so the sidebar does not cut it off. */
async function picture(page: Page, testInfo: TestInfo, name: string) {
  const size = page.viewportSize()!;
  await page.setViewportSize({ width: size.width, height: 3000 });
  await page.getByTestId('combat-turn-panel').screenshot({
    path: testInfo.outputPath(name),
    animations: 'disabled',
  });
  await page.setViewportSize(size);
}

/** What the button is like right now, in words. */
async function stateOf(page: Page, testId: string | null, name?: string) {
  const button = testId ? page.getByTestId(testId) : page.getByRole('button', { name });
  if ((await button.count()) === 0) return 'absent';
  return (await button.isEnabled()) ? 'enabled' : 'disabled';
}

const SUBMIT = 'Submit and mark ready';

test('the second character declares after the first is ready', async ({ page }, testInfo) => {
  let firstIsReady = false;
  const sent = await openWithTwo(page, {
    encounter: (_id, character) =>
      fight({
        current_round_actions:
          firstIsReady && character === String(CHARACTER.character_id)
            ? [{ participant: 501, is_ready: true, maneuver: null }]
            : [],
      }),
  });

  await picture(page, testInfo, '5-first-character-untouched.png');
  firstIsReady = true;
  await page.getByRole('button', { name: SUBMIT }).click();
  await expect(page.getByTestId('ready-badge')).toBeVisible();
  console.log(`point 1, first character sent ${JSON.stringify(sent)}`);
  expect(sent.length).toBeGreaterThan(0);
  expect(new Set(sent.map((r) => r.character))).toEqual(new Set([String(CHARACTER.character_id)]));
  const before = sent.length;

  await switchTo(page, TOMAS);
  const state = await stateOf(page, null, SUBMIT);
  const badges = await page.getByTestId('ready-badge').count();
  console.log(`point 1, second character: Submit ${state}, ready marks ${badges}`);
  await picture(page, testInfo, '1-second-character.png');
  expect(badges).toBe(0);
  expect(state).toBe('enabled');

  await page.getByRole('button', { name: SUBMIT }).click();
  await expect.poll(() => sent.length).toBeGreaterThan(before);
  console.log(`point 1, second character sent ${JSON.stringify(sent.slice(before))}`);
  expect(sent[before]).toMatchObject({
    path: `/api/actions/characters/${TOMAS.character_id}/dispatch/`,
    character: String(TOMAS.character_id),
  });
});

test('the second character is asked about the risk of their own duel', async ({
  page,
}, testInfo) => {
  const sent = await openWithTwo(page, {
    scenes: { first: 1, second: 2 },
    encounter: (id) =>
      fight({
        id,
        scene: id === 77 ? 1 : 2,
        encounter_type: 'duel',
        is_lethal: true,
        participants: [fighter(id === 77 ? 501 : 502, id === 77 ? CHARACTER : TOMAS)],
      }),
  });
  const risk = 'duel-acknowledge-risk-btn';

  await page.getByTestId(risk).click();
  await expect(page.getByTestId(risk)).toHaveCount(0);
  console.log(`point 2, first character sent ${JSON.stringify(sent)}`);
  expect(sent).toHaveLength(1);
  expect(sent[0].character).toBe(String(CHARACTER.character_id));

  await switchTo(page, TOMAS);
  const state = await stateOf(page, risk);
  console.log(`point 2, second character: Acknowledge the Risk ${state}`);
  await picture(page, testInfo, '2-second-character.png');
  expect(state).toBe('enabled');

  await page.getByTestId(risk).click();
  await expect.poll(() => sent.length).toBe(2);
  console.log(`point 2, second character sent ${JSON.stringify(sent[1])}`);
  expect(sent[1]).toMatchObject({
    path: `/api/actions/characters/${TOMAS.character_id}/dispatch/`,
    character: String(TOMAS.character_id),
  });
});

test('a place picked for the first character is not picked for the second', async ({
  page,
}, testInfo) => {
  const sent = await openWithTwo(page, { encounter: () => fight({}) });
  const picker = page.getByTestId('position-picker-single');
  const clear = picker.getByRole('button', { name: 'Clear position' });

  await page.getByRole('button', { name: 'Gale Step' }).first().click();
  await page.getByTestId('tactical-map-node-2').click();
  await expect(clear).toBeEnabled();

  await switchTo(page, TOMAS);
  // With the old panel the technique is still chosen. With a fresh one the second
  // character chooses it here.
  if ((await picker.count()) === 0)
    await page.getByRole('button', { name: 'Gale Step' }).first().click();
  await expect(picker).toBeVisible();
  const state = (await clear.isEnabled()) ? 'enabled' : 'disabled';
  const submit = await stateOf(page, null, SUBMIT);
  console.log(`point 3, second character: Clear position ${state}, Submit ${submit}`);
  await picture(page, testInfo, '3-second-character.png');

  // What would go to the server now. With no place the panel holds the declaration back.
  if (submit === 'enabled') {
    await page.getByRole('button', { name: SUBMIT }).click();
    await expect.poll(() => sent.length).toBeGreaterThan(0);
  }
  console.log(`point 3, second character sent before picking ${JSON.stringify(sent)}`);
  expect(state).toBe('disabled');
  expect(submit).toBe('disabled');
  expect(sent).toEqual([]);

  await picker.getByRole('button', { name: /Yard/ }).click();
  await page.getByRole('button', { name: SUBMIT }).click();
  await expect.poll(() => sent.length).toBeGreaterThan(0);
  console.log(`point 3, second character sent after picking Yard ${JSON.stringify(sent)}`);
  expect(sent[0]).toMatchObject({
    path: `/api/actions/characters/${TOMAS.character_id}/dispatch/`,
    character: String(TOMAS.character_id),
    body: { kwargs: { position_params: { destination_position_id: 1 } } },
  });
});
