import { expect, test, type Page } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5753: the GM opens the next round on every pace. The fight is on
 * Ready pace and round one has resolved, so it waits between rounds. Before the change the
 * button showed on Manual pace alone, and this GM had none.
 *
 * Expected, from the issue: "The GM sees Begin Round whenever a fight is between rounds. The
 * pace no longer matters. Resolve Round stays as it is." Resolve Round is for Manual pace,
 * so it shows neither before the press nor after it.
 *
 * REST is answered here; that the server opens the round is shown on a real server in the
 * pull request.
 */

const ENCOUNTER_ID = 77;
const EMPTY = { count: 0, next: null, previous: null, results: [] };

function fighter(id: number, sheet: number, name: string) {
  return {
    id,
    character_sheet_id: sheet,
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

const BRUTE = {
  id: 10,
  objectdb_id: null,
  name: 'Yard Brute',
  description: '',
  tier: 'mook',
  level: 1,
  health: 48,
  max_health: 60,
  soak_value: 0,
  probing_current: 0,
  probing_threshold: null,
  current_phase: 1,
  phase_count: null,
  damage_multiplier: null,
  break_bar_current: null,
  break_bar_threshold: null,
  vulnerability_rounds_remaining: null,
  morale: 100,
  max_morale: 100,
  morale_state: 'steady',
  is_enraged: false,
  is_wall_broken: false,
  status: 'active',
  allegiance: null,
  active_conditions: [],
  audere_state: null,
  thumbnail_url: '',
  thumbnail_media_url: null,
  current_position: null,
  current_square: null,
  mirrors_participant_id: null,
  harvest_offers: [],
};

/** The fight as its GM reads it: round one resolved, or round two open. */
function fight(roundTwoIsOpen: boolean) {
  return {
    id: ENCOUNTER_ID,
    scene: 1,
    room: null,
    encounter_type: 'party_combat',
    status: roundTwoIsOpen ? 'declaring' : 'between_rounds',
    outcome: '',
    completed_at: null,
    round_number: roundTwoIsOpen ? 2 : 1,
    risk_level: 'moderate',
    stakes_level: 'local',
    pace_mode: 'ready',
    pace_timer_minutes: 10,
    is_paused: false,
    round_started_at: roundTwoIsOpen ? '2026-12-24T12:00:00Z' : null,
    created_at: '2026-12-24T11:50:00Z',
    participants: [fighter(501, 21, 'Wynn'), fighter(502, 22, 'Tobias')],
    opponents: [BRUTE],
    current_round_actions: [],
    surge_beats: [],
    is_participant: false,
    is_gm: true,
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

/** The running scene, as the GM of it reads it: that is what shows the rail's GM tab. */
const SCENE = {
  id: 1,
  name: 'Evening in the courtyard',
  description: '',
  date_started: '2026-12-24T11:45:00Z',
  date_finished: null,
  location: { id: 2, name: 'Quiet courtyard' },
  participants: [],
  is_active: true,
  is_owner: false,
  viewer_can_gm: true,
  positions: [],
  position_adjacency: [],
  persona_positions: [],
  active_round: null,
  position_nodes: [],
  position_edges: [],
  running_beat: null,
  declared_risk: null,
  scene_clock: null,
};

async function openTheFightAsItsGm(
  page: Page,
  state: { open: boolean; presses: number },
  changes: object = {}
) {
  await mockRestRoutes(page, { activeEncounterId: ENCOUNTER_ID });
  await page.route(`**/api/combat/${ENCOUNTER_ID}/`, (route) =>
    route.fulfill({ json: { ...fight(state.open), ...changes } })
  );
  await page.route(`**/api/combat/${ENCOUNTER_ID}/begin_round/`, async (route) => {
    expect(route.request().method()).toBe('POST');
    state.presses += 1;
    state.open = true;
    await route.fulfill({ json: fight(true) });
  });
  // The reads the rail makes beside the fight, each with the answer of a quiet character.
  for (const [path, json] of [
    ['scenes/1/', SCENE],
    [`combat/${ENCOUNTER_ID}/available_combos/`, []],
    ['combat/escalation-curves/**', EMPTY],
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
  await reachReadySession(page);
}

for (const [name, size] of [
  ['wide', { width: 1440, height: 1000 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`a GM opens the next round on Ready pace, ${name} screen`, async ({ page }, testInfo) => {
    const state = { open: false, presses: 0 };
    // The shared harness waits for the words "In world", which a phone does not show, so the
    // GM enters on a wide screen and the page is made phone-sized before anything is checked.
    await page.setViewportSize({ width: 1440, height: 1000 });
    await openTheFightAsItsGm(page, state);
    await page.setViewportSize(size);
    if (name === 'phone') await page.getByRole('button', { name: 'Sidebar', exact: true }).click();
    await page
      .getByRole('navigation', { name: 'Sidebar modes' })
      .getByRole('button', { name: 'Combat', exact: true })
      .click();
    await page.getByTestId('rail-tab-gm').click();

    const controls = page.getByTestId('gm-encounter-controls');
    await expect(controls.getByTestId('encounter-pace-select')).toContainText('Ready');
    const begin = controls.getByRole('button', { name: 'Begin Round', exact: true });
    await expect(begin).toBeEnabled();
    await expect(controls.getByTestId('resolve-round-btn')).toHaveCount(0);
    await begin.scrollIntoViewIfNeeded();
    await expect(begin).toBeInViewport({ ratio: 1 });
    await page.screenshot({ path: testInfo.outputPath(`between-rounds-${name}.png`) });

    // Regression for a Pace select too narrow for its words.
    const pace = controls.getByTestId('encounter-pace-select');
    const [needed, shown] = await pace.evaluate((box) => [box.scrollWidth, box.clientWidth]);
    expect(needed).toBeLessThanOrEqual(shown);
    const words = await pace
      .locator('span')
      .first()
      .evaluate((span) => {
        return span.getClientRects().length && span.getBoundingClientRect().height;
      });
    expect(words).toBeLessThan(24);

    await begin.click();

    await expect(begin).toHaveCount(0);
    await expect(controls.getByTestId('resolve-round-btn')).toHaveCount(0);
    expect(state.presses).toBe(1);
    await page.screenshot({ path: testInfo.outputPath(`round-two-open-${name}.png`) });
  });
}

for (const [name, gm_climax] of [
  [
    'ordinary',
    'This counts as an ordinary fight. ' +
      'Beat #12 ("Search the crypt") is still open in this episode. ' +
      'The stake "The well runs dry" has no loss written.',
  ],
  ['deciding', 'This fight decides the story.'],
] as const) {
  // Issue #6145: before the fight starts, its GM reads whether it counts as deciding and
  // what is missing. The server's own answer is in test_audere_peak_journeys.py.
  test(`a GM reads what a fight decides before round one, ${name}`, async ({ page }, testInfo) => {
    await openTheFightAsItsGm(page, { open: false, presses: 0 }, { round_number: 0, gm_climax });
    await page
      .getByRole('navigation', { name: 'Sidebar modes' })
      .getByRole('button', { name: 'Combat', exact: true })
      .click();
    await page.getByTestId('rail-tab-gm').click();

    const note = page.getByTestId('gm-encounter-controls').getByTestId('gm-climax');
    await expect(note).toHaveText(gm_climax);
    await note.scrollIntoViewIfNeeded();
    await expect(note).toBeInViewport({ ratio: 1 });
    await page.screenshot({ path: testInfo.outputPath(`before-round-one-${name}.png`) });
  });
}

// Issue #6175: the GM reads which escalation curve the game suggests, picks another for a
// fight that matters more, and takes the suggestion back.
test('a GM reads the suggested escalation and picks another', async ({ page }, testInfo) => {
  const curves = ['Duel', 'Chapter Climax', 'Story Climax'];
  // The longest name the default rows can suggest.
  const suggested = { escalation_curve: null, escalation_curve_name: 'Chapter Climax' };
  const state = { open: false, presses: 0 };
  // Before round one, the server sends what the fight decides until its GM picks a curve.
  const decides = 'This fight decides the chapter.';
  const changes = { round_number: 0, gm_climax: decides, ...suggested };
  await openTheFightAsItsGm(page, state, changes);
  await page.route('**/api/combat/escalation-curves/**', (route) =>
    route.fulfill({
      json: { ...EMPTY, count: 3, results: curves.map((name, i) => ({ id: i + 1, name })) },
    })
  );
  await page.route(`**/api/combat/${ENCOUNTER_ID}/settings/`, async (route) => {
    const picked = route.request().postDataJSON().escalation_curve;
    Object.assign(
      changes,
      picked === null
        ? { ...suggested, gm_climax: decides }
        : {
            escalation_curve: picked,
            escalation_curve_name: curves[picked - 1],
            gm_climax: null,
          }
    );
    await route.fulfill({ json: { ...fight(false), ...changes } });
  });
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click();
  await page.getByTestId('rail-tab-gm').click();

  const select = page.getByTestId('encounter-curve-select');
  await expect(select).toHaveText('Suggested: Chapter Climax');
  await expect(page.getByTestId('gm-climax')).toHaveText(decides);
  await page.screenshot({ path: testInfo.outputPath('escalation-suggested.png') });
  const words = await select
    .locator('span')
    .first()
    .evaluate((span) => [span.getBoundingClientRect().height, span.scrollWidth, span.clientWidth]);
  expect(words[0]).toBeLessThan(24);
  expect(words[1]).toBeLessThanOrEqual(words[2]);

  await select.click();
  await expect(page.getByRole('option')).toHaveText(['Suggested', ...curves]);
  await page.screenshot({ path: testInfo.outputPath('escalation-list.png') });
  await page.getByRole('option', { name: 'Story Climax' }).click();
  await expect(select).toHaveText('Story Climax');
  await expect(page.getByTestId('gm-climax')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('escalation-picked.png') });

  await select.click();
  await page.getByRole('option', { name: 'Suggested' }).click();
  await expect(select).toHaveText('Suggested: Chapter Climax');
});
