import { expect, test, type Page, type Request, type TestInfo } from '@playwright/test';

import {
  CHARACTER,
  mockRestRoutes,
  pushLine,
  reachReadySession,
  type Connection,
} from '../support/gameHarness';
import { CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';

/**
 * Six repairs of pull request 5924, each seen on the production bundle. Every `/api/**` call
 * is answered here with made-up rows, and the game socket is played by the test. The shared
 * harness plays "Tehom".
 */

const ENCOUNTER_ID = 77;
const EMPTY = { count: 0, next: null, previous: null, results: [] };

/** The picture of the page at the moment that matters. */
const picture = (page: Page, info: TestInfo, name: string) =>
  page.screenshot({ path: info.outputPath(`${name}.png`) });

/** A fight whose first round is being declared, which this character is not in. */
function fight(mayJoinAfterAttack: boolean | undefined) {
  return {
    id: ENCOUNTER_ID,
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
    round_started_at: '2026-12-26T12:00:00Z',
    created_at: '2026-12-26T11:50:00Z',
    participants: [],
    opponents: [],
    current_round_actions: [],
    surge_beats: [],
    is_participant: false,
    ...(mayJoinAfterAttack === undefined ? {} : { may_join_after_attack: mayJoinAfterAttack }),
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
    position_nodes: [],
    position_edges: [],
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
  };
}

/** `/game` in a scene that holds a fight, with the Combat panel of the sidebar open. */
async function openTheFight(page: Page, mayJoinAfterAttack: boolean | undefined) {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await mockRestRoutes(page, { activeEncounterId: ENCOUNTER_ID });
  await page.route(`**/api/combat/${ENCOUNTER_ID}/`, (route) =>
    route.fulfill({ json: fight(mayJoinAfterAttack) })
  );
  for (const [path, json] of [
    [`combat/${ENCOUNTER_ID}/available_combos/`, []],
    ['magic/applicable-pulls/', []],
    ['checks/consequence-outcomes/**', EMPTY],
    [`actions/characters/${CHARACTER.character_id}/available/**`, EMPTY],
    ['items/inventory/**', EMPTY],
    ['magic/character-anima/**', EMPTY],
    ['magic/threads/**', EMPTY],
    ['magic/audere/pending/', EMPTY],
    ['magic/audere-majora/pending/', EMPTY],
  ] as const) {
    await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
  }
  const [connection] = await reachReadySession(page);
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click();
  await expect(page.getByTestId('combat-turn-panel')).toBeVisible();
  return connection;
}

test('1. whom a cast struck reads that they were attacked and can join', async ({
  page,
  context,
}, info) => {
  await openTheFight(page, true);
  const joins: Request[] = [];
  await page.route(`**/api/combat/${ENCOUNTER_ID}/join/`, async (route) => {
    joins.push(route.request());
    await route.fulfill({ json: fight(false) });
  });

  const attacked = page.getByText('You were attacked.', { exact: true });
  const join = page.getByRole('button', { name: 'Join Encounter', exact: true });
  await expect(attacked).toBeVisible();
  await expect(join).toBeVisible();
  await join.scrollIntoViewIfNeeded();
  await picture(page, info, '1-you-were-attacked');

  await join.click();
  await expect.poll(() => joins.length).toBe(1);
  expect(joins[0].method()).toBe('POST');
  expect(new URL(joins[0].url()).pathname).toBe(`/api/combat/${ENCOUNTER_ID}/join/`);
  expect(joins[0].postData()).toBeNull();
  expect(joins[0].headers()['x-character-id']).toBe(String(CHARACTER.character_id));

  // The same page with the field not set.
  const other = await context.newPage();
  await openTheFight(other, undefined);
  await expect(other.getByText('You were attacked.')).toHaveCount(0);
  await expect(other.getByRole('button', { name: 'Join Encounter' })).toHaveCount(0);
});

const color = (id: number, name: string, hex: string) => ({
  id,
  name: name.toLowerCase(),
  display_name: name,
  sort_order: id,
  color_hex: hex,
});

const feature = (id: number, name: string, label: string, options: object[]) => ({
  trait: { id, name, display_name: label, trait_type: 'color', eye: name === 'eye_color' },
  is_required: true,
  options,
});

const FEATURES = [
  feature(1, 'hair_color', 'Hair color', [
    color(11, 'Black', '#1b1716'),
    color(12, 'Auburn', '#7b3a26'),
    color(13, 'Blonde', '#d8b56c'),
  ]),
  feature(2, 'eye_color', 'Eye color', [
    color(21, 'Green', '#3f7a4a'),
    color(22, 'Grey', '#8a9096'),
  ]),
  feature(3, 'skin_tone', 'Skin tone', [
    color(31, 'Fair', '#f0d3bd'),
    color(32, 'Olive', '#b08a5e'),
  ]),
];

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 664 }, hasTouch: true, isMobile: true });

  test('2. a tap on a color saves it, and a save that fails says so', async ({ page }, info) => {
    const APPEARANCE_STAGE = 8;
    const draft = await mockCg(page, CRADLE);
    Object.assign(draft, {
      current_stage: APPEARANCE_STAGE,
      height_bands: [],
      ic_month_names: [],
      colorings: [],
    });
    /** What the made-up server keeps of the picks. */
    const kept: Record<string, number> = {};
    const saves: unknown[] = [];
    const server = { cut: false };
    await page.route(`**/api/character-creation/drafts/${DRAFT_ID}/`, async (route) => {
      if (route.request().method() !== 'PATCH') return route.fallback();
      const body = route.request().postDataJSON() as {
        draft_data: { form_traits: Record<string, number> };
      };
      saves.push(body);
      if (server.cut) return route.abort();
      Object.assign(kept, body.draft_data.form_traits);
      Object.assign(draft, { draft_data: { form_traits: { ...kept } } });
      await route.fulfill({ json: draft });
    });
    await page.route('**/api/character-creation/form-options/**', (route) =>
      route.fulfill({ json: { traits: FEATURES, inherited: [] } })
    );
    await page.goto('/characters/create');

    const swatch = (of: string, name: string) =>
      page.getByRole('group', { name: of }).getByRole('button', { name, exact: true });

    await swatch('Hair color', 'Auburn').tap();
    await expect.poll(() => saves.length).toBe(1);
    expect(saves[0]).toEqual({ draft_data: { form_traits: { hair_color: 12 } } });

    await swatch('Eye color', 'Green').tap();
    await expect.poll(() => saves.length).toBe(2);
    expect(saves[1]).toEqual({ draft_data: { form_traits: { hair_color: 12, eye_color: 21 } } });

    await swatch('Skin tone', 'Olive').tap();
    await expect.poll(() => saves.length).toBe(3);
    expect(saves[2]).toEqual({
      draft_data: { form_traits: { hair_color: 12, eye_color: 21, skin_tone: 32 } },
    });

    await page.reload();
    expect(kept).toEqual({ hair_color: 12, eye_color: 21, skin_tone: 32 });
    for (const [of, name] of [
      ['Hair color', 'Auburn'],
      ['Eye color', 'Green'],
      ['Skin tone', 'Olive'],
    ]) {
      await expect(swatch(of, name)).toHaveAttribute('aria-pressed', 'true');
    }

    server.cut = true;
    await swatch('Hair color', 'Blonde').tap();
    await expect.poll(() => saves.length).toBe(4);
    await expect(page.getByText('That did not save. Try again.', { exact: true })).toBeVisible();
    // The notice has finished sliding in.
    const notice = page.locator('[data-sonner-toast]');
    await expect(notice).toHaveCSS('opacity', '1');
    await expect.poll(() => notice.evaluate((el) => el.getAnimations().length)).toBe(0);
    await picture(page, info, '2-colors-on-a-phone');
  });
});

test("3. a voyage's leader can depart or cancel from the web card", async ({
  page,
  context,
}, info) => {
  const voyage = {
    id: 1,
    leader_id: CHARACTER.active_persona_id,
    leader_name: CHARACTER.name,
    status: 'DRAFT',
    origin_name: 'Example Quay',
    destination_name: 'Example Harbor',
    travel_method_id: 1,
    travel_method_name: 'Ferry',
    current_leg_index: 0,
    route_hubs: [],
    participants: [{ id: 1, persona_id: CHARACTER.active_persona_id, persona_name: 'Tehom' }],
    started_at: '2026-12-26T06:00:00Z',
    completed_at: null,
  };
  for (const [button, action] of [
    ['Depart', 'depart_voyage'],
    ['Cancel', 'abandon_voyage'],
  ] as const) {
    const run = button === 'Depart' ? page : await context.newPage();
    await run.setViewportSize({ width: 1280, height: 800 });
    await mockRestRoutes(run);
    await run.route('**/api/travel/voyages/', (route) => route.fulfill({ json: [voyage] }));
    const sent: unknown[] = [];
    await run.route(
      `**/api/actions/characters/${CHARACTER.character_id}/dispatch/`,
      async (route) => {
        expect(route.request().method()).toBe('POST');
        sent.push(route.request().postDataJSON());
        await route.fulfill({ json: { success: true, message: 'Done.' } });
      }
    );
    await reachReadySession(run, { scene: false });
    await run.getByRole('button', { name: 'Travel', exact: true }).click();
    const press = run.getByRole('button', { name: button, exact: true });
    await expect(press).toBeVisible();
    if (button === 'Depart') {
      await expect(run.getByRole('button', { name: 'Cancel', exact: true })).toBeVisible();
      await picture(run, info, '3-depart-and-cancel');
    }
    await press.click();
    await expect.poll(() => sent.length).toBe(1);
    expect(sent[0]).toEqual({ ref: { backend: 'registry', registry_key: action }, kwargs: {} });
  }
});

test('4. an idle page that the server closes comes back by itself', async ({ page }, info) => {
  await mockRestRoutes(page);
  const [first] = await reachReadySession(page);
  await expect(page.getByText('In world', { exact: true })).toBeVisible();

  // The server that is up again: a new socket that asks for its character gets the room.
  const later: Connection[] = [];
  await page.routeWebSocket('**', (route) => {
    const connection: Connection = { route, sent: [] };
    later.push(connection);
    route.onMessage((message) => {
      connection.sent.push(String(message));
      const [type] = JSON.parse(String(message)) as [string];
      if (type !== 'puppet') return;
      route.send(
        JSON.stringify([
          'room_state',
          [],
          {
            room: { dbref: '#2', name: 'Quiet courtyard', description: 'Rain on the stones.' },
            characters: [],
            objects: [],
            exits: [],
            scene: {
              id: 1,
              name: 'Evening in the courtyard',
              description: '',
              has_unseen_observer: false,
            },
          },
        ])
      );
      route.send(
        JSON.stringify([
          'puppet_changed',
          [],
          {
            session_id: 163,
            character_id: CHARACTER.character_id,
            character_name: CHARACTER.name,
          },
        ])
      );
    });
  });

  // What a restart does.
  await first.route.close({ code: 1000, reason: '' });

  await expect.poll(() => later.length).toBe(1);
  await expect(page.getByText('In world', { exact: true })).toBeVisible();
  await expect(page.getByRole('textbox')).toBeEnabled();
  await picture(page, info, '4-in-world-again');
});

test('5. a check a GM called for has its card and Roll on the game page', async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockRestRoutes(page);
  await page.route('**/api/checks/check-call-targets/', (route) =>
    route.fulfill({
      json: [
        {
          id: 4,
          call_id: 9,
          caller_display_name: 'Nyx',
          check_card: {
            check_name: 'Perception',
            difficulty_word: 'Normal',
            rank_gap: 0,
            can_kill: false,
            results: [],
            modifiers: [],
          },
        },
      ],
    })
  );
  for (const [path, json] of [
    ['goals/my-goals/**', { goals: [] }],
    ['quirks/my-quirks/**', { quirks: [] }],
    ['quirks/reveries/**', { held: 0, limit: 7 }],
  ] as const) {
    await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
  }
  const sent: unknown[] = [];
  await page.route(
    `**/api/actions/characters/${CHARACTER.character_id}/dispatch/`,
    async (route) => {
      expect(route.request().method()).toBe('POST');
      sent.push(route.request().postDataJSON());
      await route.fulfill({ json: { success: true, message: 'Check rolled.' } });
    }
  );
  await reachReadySession(page);

  const card = page.getByTestId('check-call-prompt-card');
  await expect(card).toContainText('Nyx calls for a check');
  await expect(card).toContainText('Perception');
  const roll = card.getByRole('button', { name: 'Roll', exact: true });
  await expect(roll).toBeVisible();
  await roll.scrollIntoViewIfNeeded();
  await picture(page, info, '5-called-check');

  await roll.click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0]).toEqual({
    ref: { backend: 'registry', registry_key: 'answer_check_call' },
    kwargs: { call_id: 9 },
  });
});

test('6. the result lines of a round share one read of the fight', async ({ page }, info) => {
  let reads = 0;
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === `/api/combat/${ENCOUNTER_ID}/`) reads += 1;
  });
  const connection = await openTheFight(page, undefined);
  await expect.poll(() => reads).toBeGreaterThan(0);
  // Let the reads of opening the page end. The page's own timed read is ten seconds off.
  await page.waitForTimeout(1000);
  reads = 0;

  // One round: eleven result lines, a few at a time over about half a second, then the
  // server's word that the round is committed.
  for (let line = 1; line <= 11; line += 1) {
    pushLine(connection, {
      id: 1000 + line,
      mode: 'outcome',
      content: `Result line ${line}: the Yard Brute is struck.`,
    });
    if (line % 3 === 0) await page.waitForTimeout(120);
  }
  connection.route.send(
    JSON.stringify(['combat_encounter_state', [], { encounter_id: ENCOUNTER_ID, round_number: 1 }])
  );
  await expect(page.getByText('Result line 11: the Yard Brute is struck.')).toBeVisible();
  // Long enough for a read that was still waiting to go out.
  await page.waitForTimeout(1500);
  console.log(`Reads of GET /api/combat/${ENCOUNTER_ID}/ for one round: ${reads}`);
  await picture(page, info, '6-a-crowded-round');
  expect(reads).toBe(1);
});
