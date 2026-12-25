import { expect, test, type Page } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5770: a fighter's page says that the fight is paused and whose return
 * it waits for, and the notice goes when that player is back.
 *
 * Expected, from the issue: "Players on the web and on telnet see that the fight is paused and
 * whom it waits for." A GM's own pause waits for nobody, so its notice names nobody.
 *
 * REST is answered here, and so is the frame that says a fight changed. That the server pauses
 * and resumes is what `src/integration_tests/test_a_fight_goes_on_journeys.py` shows.
 */

const ENCOUNTER_ID = 77;
const EMPTY = { count: 0, next: null, previous: null, results: [] };

function fighter(id: number, sheet: number, name: string) {
  return {
    id,
    character_sheet_id: sheet,
    persona_id: null,
    character_name: name,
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

function fight(pause: { is_paused: boolean; waiting_for: string[] }) {
  return {
    id: ENCOUNTER_ID,
    scene: 1,
    room: null,
    encounter_type: 'party_combat',
    status: 'declaring',
    outcome: '',
    completed_at: null,
    round_number: 2,
    risk_level: 'moderate',
    stakes_level: 'local',
    pace_mode: 'timed',
    pace_timer_minutes: 10,
    ...pause,
    round_started_at: '2026-12-24T12:00:00Z',
    created_at: '2026-12-24T11:50:00Z',
    participants: [
      fighter(501, CHARACTER.character_id, 'Wynn'),
      fighter(502, 22, 'Tobias'),
      fighter(503, 23, 'Orla'),
    ],
    opponents: [],
    current_round_actions: [],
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

/** What the GM reads of the fight. Resolve Round is on the page only at manual pace. */
const RUN_BY_THE_GM = { is_gm: true, is_participant: false, pace_mode: 'manual' };

/** The scene of the fight, as its GM reads it. */
const SCENE_OF_THE_GM = {
  id: 1,
  name: 'Evening in the courtyard',
  is_active: true,
  is_owner: true,
  viewer_can_gm: true,
  personas: [],
  participants: [],
  positions: [],
  position_adjacency: [],
  persona_positions: [],
  position_nodes: [],
  position_edges: [],
  active_round: null,
  running_beat: null,
};

function battleSide(id: number, role: string, covenant_name: string) {
  return {
    id,
    role,
    victory_points: 3,
    victory_threshold: 10,
    posture: 'balanced',
    covenant_id: id,
    covenant_name,
  };
}

function battlePlace(id: number, name: string, x: number) {
  return {
    id,
    name,
    terrain_type: 'open',
    movement_cost: 1,
    x,
    y: 0,
    footprint_radius: 1,
    controlled_by_id: null,
    encounter_scene_id: null,
    encounter_roster: null,
    vehicle: null,
    fortifications: [],
  };
}

function enlisted(id: number, name: string, is_mine: boolean) {
  return {
    id,
    status: 'active',
    side_id: 1,
    place_id: 1,
    persona: { id, name, thumbnail_url: null, thumbnail_media_url: null },
    is_mine,
    is_champion: false,
    declared_this_round: false,
  };
}

const BATTLE = {
  id: 9,
  name: 'The Battle of the Ford',
  scene_id: 1,
  outcome: 'unresolved',
  risk_level: 'moderate',
  is_paused: true,
  waiting_for: ['Tobias'],
  round: { number: 2, status: 'declaring' },
  sides: [
    battleSide(1, 'defender', 'The Lantern Oath'),
    battleSide(2, 'attacker', 'The Iron Banner'),
  ],
  places: [battlePlace(1, 'The Ford', 0), battlePlace(2, 'The Mill', 6)],
  units: [],
  participants: [enlisted(1, 'Wynn', true), enlisted(2, 'Tobias', false)],
  concluded_at: null,
  created_at: '2026-12-24T11:50:00Z',
  campaign_story_id: null,
  deeds: [],
};

type Pause = Parameters<typeof fight>[0];

async function openTheFight(page: Page, pause: Pause, gm = false) {
  await mockRestRoutes(page, { activeEncounterId: ENCOUNTER_ID });
  await page.route(`**/api/combat/${ENCOUNTER_ID}/`, (route) =>
    route.fulfill({ json: { ...fight(pause), ...(gm && RUN_BY_THE_GM) } })
  );
  if (gm) {
    await page.route('**/api/scenes/1/', (route) => route.fulfill({ json: SCENE_OF_THE_GM }));
  }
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
  await page.setViewportSize({ width: 1440, height: 1000 });
  return reachReadySession(page);
}

async function openCombat(page: Page) {
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click();
}

for (const [name, size] of [
  ['wide', { width: 1440, height: 1000 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`a paused fight says whom it waits for, ${name} screen`, async ({ page }, testInfo) => {
    await openTheFight(page, { is_paused: true, waiting_for: ['Tobias', 'Orla'] });
    // The shared harness needs a wide screen to enter; the page is resized before any check.
    await page.setViewportSize(size);
    if (name === 'phone') await page.getByRole('button', { name: 'Sidebar', exact: true }).click();
    await openCombat(page);

    const notice = page.getByTestId('pause-notice');
    await expect(notice).toHaveText('The fight is paused. The fight waits for Tobias and Orla.');
    await notice.scrollIntoViewIfNeeded();
    await expect(notice).toBeInViewport({ ratio: 1 });
    await page.screenshot({ path: testInfo.outputPath(`waits-${name}.png`) });
  });
}

test("a GM's own pause names nobody", async ({ page }, testInfo) => {
  await openTheFight(page, { is_paused: true, waiting_for: [] });
  await openCombat(page);
  await expect(page.getByTestId('pause-notice')).toHaveText('The fight is paused.');
  await page.screenshot({ path: testInfo.outputPath('gm-pause.png') });
});

test('a fight that goes on shows no notice', async ({ page }, testInfo) => {
  await openTheFight(page, { is_paused: false, waiting_for: [] });
  await openCombat(page);
  await expect(page.getByTestId('round-flow-summary')).toBeVisible();
  await expect(page.getByTestId('pause-notice')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('goes-on.png') });
});

test('the notice goes from an open page when the player is back', async ({ page }, testInfo) => {
  const [connection] = await openTheFight(page, { is_paused: true, waiting_for: ['Tobias'] });
  await openCombat(page);
  const notice = page.getByTestId('pause-notice');
  await expect(notice).toHaveText('The fight is paused. The fight waits for Tobias.');
  // A page that loads again loses this, so it tells that both pictures show one page.
  await page.evaluate(() => Object.assign(window, { setBeforeTheReturn: 'still here' }));
  await page.screenshot({ path: testInfo.outputPath('1-before-the-return.png') });

  // Tobias is back: the next read of the fight says so, and the server sends this frame
  // (`combat_encounter_state`, `world/combat/services/encounter/state_ping.py`).
  await page.route(`**/api/combat/${ENCOUNTER_ID}/`, (route) =>
    route.fulfill({ json: fight({ is_paused: false, waiting_for: [] }) })
  );
  connection.route.send(
    JSON.stringify(['combat_encounter_state', [], { encounter_id: ENCOUNTER_ID, round_number: 2 }])
  );

  await expect(notice).toHaveCount(0);
  await expect(page.getByTestId('round-flow-summary')).toBeVisible();
  expect(await page.evaluate(() => Reflect.get(window, 'setBeforeTheReturn'))).toBe('still here');
  await page.screenshot({ path: testInfo.outputPath('2-after-the-return.png') });
});

test('a GM who resolves a round during the pause reads that the fight is paused', async ({
  page,
}, testInfo) => {
  await openTheFight(page, { is_paused: true, waiting_for: ['Tobias'] }, true);
  // The server's answer: `test_a_gm_reads_on_the_web_that_the_fight_is_paused`.
  let asked = 0;
  await page.route(`**/api/combat/${ENCOUNTER_ID}/resolve_round/`, (route) => {
    asked += 1;
    return route.fulfill({ status: 400, json: { detail: 'The fight is paused.' } });
  });
  await openCombat(page);
  await page.getByTestId('rail-tab-gm').click();
  const answer = page.getByText('The fight is paused.', { exact: true });
  await expect(answer).toHaveCount(0);

  await page.getByRole('button', { name: 'Resolve Round' }).click();

  await expect(answer).toBeInViewport({ ratio: 1 });
  expect(asked).toBe(1);
  await page.screenshot({
    path: testInfo.outputPath('gm-resolves-while-paused.png'),
    animations: 'disabled',
  });
});

test("a paused battle's page says whom it waits for", async ({ page }, testInfo) => {
  await mockRestRoutes(page);
  await page.route('**/api/battles/?*', (route) =>
    route.fulfill({ json: { ...EMPTY, count: 1, results: [BATTLE] } })
  );
  await page.route(`**/api/battles/${BATTLE.id}/`, (route) => route.fulfill({ json: BATTLE }));
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`/scenes/${BATTLE.scene_id}/battle`);

  const notice = page.getByTestId('battle-map-header').getByTestId('pause-notice');
  await expect(notice).toHaveText('The battle is paused. The battle waits for Tobias.');
  await expect(notice).toBeInViewport({ ratio: 1 });
  await expect(page.getByTestId('battle-map-canvas-column')).toContainText('The Ford');
  await page.screenshot({ path: testInfo.outputPath('battle-waits.png'), animations: 'disabled' });
});
