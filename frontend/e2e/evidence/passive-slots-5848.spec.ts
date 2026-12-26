import { expect, test, type Page } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5848: each passive slot of the fight panel lists only the techniques
 * of its own category, and a Leave made at the wrong moment says what the fight is doing.
 *
 * Expected, from the issue: the "passive social" card offers the social technique and no
 * other, and so on for physical and mental.
 *
 * REST is answered here; that the server sends the sentence and refuses a wrong technique is
 * shown by `src/integration_tests/test_passive_slots_and_refusals_journeys.py`.
 */

const WRONG_MOMENT = 'The fight is taking declarations right now.';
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

/** An open fight between rounds, seen by the player of the tab's character. */
function fight(joined: boolean, status = 'between_rounds') {
  const others = [fighter(502, 22, 'Tobias')];
  return {
    id: ENCOUNTER_ID,
    scene: 1,
    room: null,
    encounter_type: 'open_encounter',
    status,
    outcome: '',
    completed_at: null,
    round_number: 1,
    risk_level: 'moderate',
    stakes_level: 'local',
    pace_mode: 'ready',
    pace_timer_minutes: 10,
    is_paused: false,
    round_started_at: null,
    created_at: '2026-12-24T11:50:00Z',
    participants: joined
      ? [fighter(501, CHARACTER.character_id, CHARACTER.name), ...others]
      : others,
    opponents: [BRUTE],
    current_round_actions: [],
    surge_beats: [],
    is_participant: joined,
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
  };
}

/** The running scene, as a player in it reads it. */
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
  viewer_can_gm: false,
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

/** One technique of the list the panel reads, of one category. */
function technique(id: number, name: string, category: string) {
  return {
    backend: 'combat',
    display_name: name,
    description: '',
    difficulty: null,
    prerequisite_met: true,
    prerequisite_reasons: [],
    check_type: null,
    action_template: null,
    action_category: category,
    enhancements: [],
    strain: null,
    ref: {
      backend: 'combat',
      challenge_instance_id: null,
      approach_id: null,
      technique_id: id,
      registry_key: null,
    },
  };
}

const TECHNIQUES = [
  technique(1, 'Iron Stance', 'physical'),
  technique(2, 'Cold Stare', 'social'),
  technique(3, 'Still Mind', 'mental'),
];

async function openTheFight(page: Page, status: string) {
  await mockRestRoutes(page, { activeEncounterId: ENCOUNTER_ID });
  await page.route(`**/api/combat/${ENCOUNTER_ID}/`, (route) =>
    route.fulfill({ json: fight(true, status) })
  );
  await page.route(`**/api/combat/${ENCOUNTER_ID}/leave/`, (route) =>
    route.fulfill({ status: 400, json: { detail: WRONG_MOMENT } })
  );
  // The reads the rail makes beside the fight, each with the answer of a quiet character.
  for (const [path, json] of [
    ['scenes/1/', SCENE],
    [`combat/${ENCOUNTER_ID}/available_combos/`, []],
    ['magic/applicable-pulls/', []],
    ['checks/consequence-outcomes/**', EMPTY],
    [
      `actions/characters/${CHARACTER.character_id}/available/**`,
      { ...EMPTY, count: TECHNIQUES.length, results: TECHNIQUES },
    ],
    ['items/inventory/**', EMPTY],
    ['magic/character-anima/**', EMPTY],
    ['magic/threads/**', EMPTY],
    ['magic/audere/pending/', EMPTY],
    ['magic/audere-majora/pending/', EMPTY],
  ] as const) {
    await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
  }
  await reachReadySession(page);
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click();
}

const SLOTS = [
  ['passive physical', 'Iron Stance'],
  ['passive social', 'Cold Stare'],
  ['passive mental', 'Still Mind'],
] as const;

test.use({ viewport: { width: 1440, height: 1000 } });

test('each passive slot lists its own category', async ({ page }, testInfo) => {
  await openTheFight(page, 'declaring');
  // Tall enough that the sidebar shows all three cards in one picture.
  await page.setViewportSize({ width: 1440, height: 2600 });

  const label = page.getByText('Passive Actions', { exact: true });
  await expect(label).toBeVisible();
  const section = label.locator('..');
  for (const [slot, name] of SLOTS) {
    const card = section
      .locator('div.rounded-lg')
      .filter({ has: page.getByRole('heading', { name: slot }) });
    await expect(card.getByText(name, { exact: true })).toBeVisible();
    for (const [, other] of SLOTS) {
      if (other !== name) await expect(card.getByText(other, { exact: true })).toHaveCount(0);
    }
  }
  await section.screenshot({
    path: testInfo.outputPath('passive-slots.png'),
    animations: 'disabled',
  });
});

test('a leave at the wrong moment says what the fight is doing', async ({ page }, testInfo) => {
  await openTheFight(page, 'between_rounds');

  await page.getByTestId('open-encounter-leave-btn').click();

  await expect(page.getByText(WRONG_MOMENT, { exact: true })).toBeInViewport();
  await page.screenshot({
    path: testInfo.outputPath('leave-wrong-moment.png'),
    animations: 'disabled',
  });
});
