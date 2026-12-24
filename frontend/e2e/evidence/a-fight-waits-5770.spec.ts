import { expect, test, type Page } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5770: a fighter's page says that the fight is paused and whose return
 * it waits for, and the notice goes when that player is back.
 *
 * Expected, from the issue: "Players on the web and on telnet see that the fight is paused and
 * whom it waits for." A GM's own pause waits for nobody, so its notice names nobody.
 *
 * REST is answered here, and so is the frame that says a fight changed. That the server pauses,
 * resumes and sends that frame is what `frontend/e2e/a-duel-goes-on.spec.ts` shows, against a
 * live server.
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

type Pause = Parameters<typeof fight>[0];

async function openTheFight(page: Page, pause: Pause) {
  await mockRestRoutes(page, { activeEncounterId: ENCOUNTER_ID });
  await page.route(`**/api/combat/${ENCOUNTER_ID}/`, (route) =>
    route.fulfill({ json: fight(pause) })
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
