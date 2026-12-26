import { expect, test, type Page, type TestInfo } from '@playwright/test';
import {
  CHARACTER,
  mockRestRoutes,
  NYX,
  pushForeignPose,
  reachReadySession,
} from '../support/gameHarness';

/**
 * Pictures of what #5777 changes on the game page. Tehom is played, and Nyx is an NPC.
 *
 * - An action boosted with a technique asks who it is done to, and its card names both. After
 *   a Soulfray warning it asks the same.
 * - An action picked from the composer's list asks the same before it is attached.
 * - One capability on two shutters: the row that is pressed opens its own card, and no other.
 * - The panel is open again after the target of a cast is picked.
 * - In a fight, the menu on a name leaves the techniques to the turn panel.
 * - The change in an NPC's regard shows for an action from a name and from a pose.
 *
 * The fixtures have the shape the server sends for the same cast. They were copied from its
 * answers in the hall that `src/integration_tests/test_scene_actions_reach_someone_journeys.py`
 * builds (two shutters, Ash Ward, Cinder Lash, Silver Tongue on Intimidate, one NPC):
 *
 * - `GET /api/actions/characters/<id>/available/`, also in a fight, and with too little anima
 * - `GET /api/actions/characters/<id>/personas/<id>/menu/` in a fight, which still lists the
 *   techniques in `scene_actions`: the page leaves them out
 * - `GET .../people-here/`, `GET /api/action-requests/castable-techniques/`
 * - `POST /api/action-requests/` for a flirt with the NPC, and `POST .../dispatch/`
 * - what the panels read beside them (inventory, threads, anima, conditions): `BESIDE`
 * - `POST /api/interactions/submit-pose/`, and `GET /api/combat/<id>/`
 *
 * Ids, names and prose are made up.
 */

const NYX_REGARD = "Nyx's regard for you warms slightly.";
const ENCOUNTER_ID = 91;
const ORRIN = { persona_id: 100, name: 'Orrin Vale', thumbnail_url: null, commands: [] };

const NOTHING = {
  challenge_instance_id: null,
  approach_id: null,
  technique_id: null,
  registry_key: null,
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

/** One roll as the server describes it: odds are null until the action has a target. */
function checkCard(check_name: string, difficulty_word: string | null, chances: (number | null)[]) {
  return {
    check_name,
    difficulty_word,
    rank_gap: difficulty_word === null ? null : 0,
    can_kill: false,
    results: ['Success', 'Partial Success', 'Failure'].map((name, index) => ({
      success_level: 1 - index,
      name,
      chance_percent: chances[index],
      can_kill: false,
      outcomes: [],
    })),
    modifiers: [],
  };
}

function action(display_name: string, ref: Record<string, unknown>, more: object = {}) {
  return {
    backend: ref.backend,
    display_name,
    description: '',
    check_card: null,
    prerequisite_met: true,
    prerequisite_reasons: [],
    check_type: { id: 1, name: 'Presence' },
    action_template: null,
    ref: { ...NOTHING, ...ref },
    target_spec: null,
    enhancements: [],
    action_category: null,
    reach: null,
    protective_flavor: null,
    reactive_anima_cost: null,
    position_target_shape: 'none',
    is_movement: false,
    soulfray_warning: null,
    available_fury_tiers: [],
    eligible_fury_resonances: [],
    cast_resonance_options: [],
    cast_preview: null,
    volatile_object_options: [],
    target_object_id: ref.target_object_id ?? null,
    target_persona_id: null,
    is_ultimate: false,
    enchants_strike: false,
    enchant_damage_types: [],
    mends: false,
    ...more,
  };
}

function social(name: string, id: number, check: string, enhancements: object[] = []) {
  return action(
    name,
    { backend: 'registry', registry_key: name.toLowerCase() },
    {
      check_card: checkCard(check, null, [null, null, null]),
      action_template: { id, name, default_delivery: 'pose' },
      target_spec: { kind: 'persona', cardinality: 'single' },
      action_category: 'social',
      enhancements,
    }
  );
}

/** Intimidate, with the technique that boosts it. */
function intimidate(effective_cost: number, soulfray_warning: object | null = null) {
  return social('Intimidate', 1, 'Intimidation', [
    { technique_id: 9, technique_name: 'Silver Tongue', effective_cost, soulfray_warning },
  ]);
}

/** One of the hall's two shutters: the rows differ in nothing but the object they name. */
function forceShutter(target_object_id: number) {
  return action(
    'Force it open',
    { backend: 'world_interaction', application_id: 5, target_object_id },
    {
      description: 'Put a shoulder to the bar.',
      check_card: checkCard('Forcing', 'Hard', [52, 21, 27]),
    }
  );
}

const PREVIEW = {
  intensity: 1,
  control: 1,
  effective_anima_cost: 2,
  surroundings: [],
  soulfray_warning: null,
};

const TECHNIQUES = ['Ash Ward', 'Cinder Lash', 'Silver Tongue'];

/** A fight's techniques, as both the turn panel's list and the menu on a name carry them. */
const FIGHT_TECHNIQUES = TECHNIQUES.map((name, index) =>
  action(
    name,
    { backend: 'combat', technique_id: 7 + index },
    {
      action_template: { id: 14 + index, name, default_delivery: 'pose' },
      target_spec: { kind: 'persona', cardinality: 'single' },
      action_category: 'physical',
      reach: 'any',
      cast_preview: PREVIEW,
    }
  )
);

const FLIRT = social('Flirt', 2, 'Seduction');
const ACTIONS = [forceShutter(61), forceShutter(62), intimidate(2), FLIRT];

const WARD_EFFECT = {
  relationship: 'ally',
  hostile: false,
  target_type: 'single',
  reach: 'any',
  reach_hops: 1,
  arena: 'physical',
  anima_cost: 2,
  applies: [
    {
      name: 'Ash-Warded',
      description: 'Ash settles on them and turns a blow aside.',
      target_kind: 'ally',
      minimum_success_level: 1,
      stack_count: 1,
    },
  ],
  removes: [],
  damage: [],
  treatments: [],
  grants: [],
  summary:
    'Cast on an ally, anywhere in the room, in the physical arena. Costs 2 anima. Applies Ash-Warded.',
  is_underspecified: false,
};

const ASH_WARD = {
  id: 7,
  name: 'Ash Ward',
  catalog_name: 'Ash Ward',
  description: 'A veil of ash against the next blow.',
  anima_cost: 2,
  tier: 1,
  intensity: 1,
  control: 1,
  hostile: false,
  target_type: 'single',
  reach: 'any',
  target_spec: { kind: 'persona', cardinality: 'single' },
  effect_summary: WARD_EFFECT,
  forms: [
    {
      variant_id: null,
      name: 'Ash Ward',
      resonance_id: null,
      resonance_name: '',
      intensity: 1,
      control: 1,
      is_default: true,
      is_locked: false,
      unlock_thread_level: 0,
      thread_level: 0,
      is_early: false,
      effect_summary: WARD_EFFECT,
    },
  ],
  resonance_options: [],
  reactive_anima_cost: null,
  cast_preview: PREVIEW,
};

/** The menu on Nyx: in a fight the server lists the techniques before the social actions. */
function menuOnNyx(scene_actions: object[]) {
  const item = (key: string, label: string, group: string, reason = '') => ({
    key,
    label,
    group,
    available: reason === '',
    reason,
    conditions: [],
  });
  return {
    persona_id: NYX.persona_id,
    description: '',
    is_self: false,
    scene_id: 1,
    viewer_persona_id: CHARACTER.active_persona_id,
    notice: '',
    items: [
      item('look', 'Look', 'perception'),
      item('study', 'Study', 'perception'),
      item('challenge', 'Challenge to a duel', 'conflict'),
      item('treat', 'Treat\u2026', 'scene', 'Nothing you can treat on them right now.'),
      item('mute', 'Mute', 'social'),
      item('block', 'Block\u2026', 'social'),
    ],
    groups: ['perception', 'conflict', 'scene', 'social'].map((key) => ({ key, empty_state: '' })),
    scene_actions,
    anima_ritual_available: false,
  };
}

/** What the server answers when Tehom flirts with an NPC: it is resolved in the same reply. */
const FLIRT_ANSWERED = {
  id: 1,
  scene: 1,
  initiator_persona: CHARACTER.active_persona_id,
  initiator_name: CHARACTER.name,
  target_persona: NYX.persona_id,
  target_name: NYX.name,
  action_key: 'flirt',
  action_name: 'Flirt',
  action_template: 2,
  technique: null,
  technique_name: null,
  delivery: '',
  status: 'resolved',
  difficulty_choice: 'normal',
  result_interaction: 1,
  action_interaction: null,
  combat_risk_level: null,
  combat_stakes: null,
  boon: null,
  resist_only: false,
  resist_check_name: null,
  ritual_partner_effect: '',
  check_card: checkCard('Seduction', 'Normal', [67, 17, 16]),
  aim: '',
  attempt_line: 'Tehom is trying to flirt with Nyx.',
  created_at: '2026-12-24T16:29:15Z',
  resolved_at: '2026-12-24T16:29:15Z',
  result: {
    progress: null,
    action_key: 'flirt',
    action_resolution: {
      current_phase: 'complete',
      main_result: { step_label: 'main', check_outcome: 'Success', consequence_id: 18 },
      gate_results: [],
    },
    technique_result: null,
    anima_recovery: null,
    power_ledger: null,
    fizzle_note: null,
    disposition_message: NYX_REGARD,
  },
};

/** The server's answer to the pose that carries the flirt. */
const POSE_ACCEPTED = {
  id: 905,
  thread_id: null,
  root_thread_id: null,
  reply_to: null,
  conversation: {
    kind: 'room',
    key: 'scene:1',
  },
  availability: 'retained',
  is_unread: true,
  persona: {
    id: 7,
    name: 'Tehom',
    thumbnail_url: '',
  },
  scene: 1,
  place: null,
  room: null,
  content: 'smiles at Nyx across the well.',
  line: 'Tehom smiles at Nyx across the well.',
  mode: 'pose',
  visibility: 'default',
  timestamp: '2026-12-24T16:31:56Z',
  pose_kind: 'standard',
  is_muted: false,
  language_id: null,
  language_name: null,
  attributed_companion: null,
  endorsee_sheet_id: 18,
  is_favorited: false,
  reactions: [],
  reaction_windows: [],
  receiver_persona_ids: [],
  place_name: null,
  target_persona_ids: [],
  action_links: [],
  dramatic_moment_tags: [],
  check_lines: [],
  narrates: null,
  endorsable_resonances: [],
  act_marks: [],
  pending_picks: [],
  pending_actions: [],
  check_context: null,
  reached_resonance: null,
  pose_endorsers: [],
  my_pose_endorsement: null,
  entry_endorsers: [],
  entry_endorsed_by_me: false,
  replayed: false,
};

const EMPTY_PAGE = {
  count: 0,
  next: null,
  previous: null,
  page_size: 20,
  num_pages: 1,
  current_page: 1,
  results: [],
};

/** What the panels read beside the actions: Tehom owns nothing and has all of the anima. */
const BESIDE: Record<string, unknown> = {
  'items/inventory/': EMPTY_PAGE,
  'magic/threads/': EMPTY_PAGE,
  'magic/kindled-resonances/': { ...EMPTY_PAGE, impulses: [] },
  'magic/character-anima/': [
    {
      id: 5,
      character: CHARACTER.character_id,
      current: 20,
      maximum: 20,
      band: 'brimming',
      last_recovery: null,
    },
  ],
  'conditions/character/': [],
  [`combat/${ENCOUNTER_ID}/available_combos/`]: [],
};

interface HallOptions {
  actions?: object[];
  /** What the menu on Nyx lists as scene actions. */
  menuActions?: object[];
  fighting?: boolean;
}

/** What the page sent, by endpoint. */
interface Sent {
  requests: Record<string, unknown>[];
  dispatches: Record<string, unknown>[];
}

async function enterTheHall(page: Page, options: HallOptions = {}) {
  const { actions = ACTIONS, menuActions = [FLIRT], fighting = false } = options;
  const sent: Sent = { requests: [], dispatches: [] };
  const character = `**/api/actions/characters/${CHARACTER.character_id}`;
  await mockRestRoutes(page, fighting ? { activeEncounterId: ENCOUNTER_ID } : {});
  await page.route(`**/api/combat/${ENCOUNTER_ID}/`, (route) => route.fulfill({ json: FIGHT }));
  for (const [path, json] of Object.entries(BESIDE)) {
    await page.route(`**/api/${path}**`, (route) => route.fulfill({ json }));
  }
  await page.route(`${character}/available/**`, (route) =>
    route.fulfill({
      json: { count: actions.length, next: null, previous: null, results: actions },
    })
  );
  // The server's list has everybody in the room, the player's own character too.
  await page.route(`${character}/people-here/`, (route) =>
    route.fulfill({
      json: [
        { persona_id: CHARACTER.active_persona_id, name: CHARACTER.name },
        { persona_id: NYX.persona_id, name: NYX.name },
        { persona_id: ORRIN.persona_id, name: ORRIN.name },
      ],
    })
  );
  await page.route(`${character}/personas/${NYX.persona_id}/menu/`, (route) =>
    route.fulfill({ json: menuOnNyx(menuActions) })
  );
  await page.route(`${character}/dispatch/`, (route) => {
    sent.dispatches.push(route.request().postDataJSON());
    return route.fulfill({
      json: {
        backend: 'world_interaction',
        deferred: false,
        message: '[Forcing \u00b7 Hard (0)] Tehom: Success.',
        data: {
          challenge_instance_id: 1,
          resolution_type: 'personal',
          challenge_deactivated: false,
        },
        success: null,
      },
    });
  });
  await page.route('**/api/action-requests/', (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    sent.requests.push(route.request().postDataJSON());
    return route.fulfill({ status: 201, json: FLIRT_ANSWERED });
  });
  await page.route('**/api/action-requests/castable-techniques/**', (route) =>
    route.fulfill({ json: [ASH_WARD] })
  );
  // Not read by any claim here: the pose that carries the action has to be accepted first.
  await page.route('**/api/interactions/submit-pose/', (route) =>
    route.fulfill({ status: 201, json: POSE_ACCEPTED })
  );
  await page.setViewportSize({ width: 1280, height: 1000 });
  const [connection] = await reachReadySession(page);
  // Orrin walks in: the server sends the room again.
  connection.route.send(
    JSON.stringify([
      'room_state',
      [],
      {
        room: { dbref: '#2', name: 'Quiet courtyard', description: 'Rain rests on the stones.' },
        characters: [NYX, ORRIN],
        objects: [],
        exits: [],
        scene: {
          id: 1,
          name: 'Evening in the courtyard',
          description: '',
          is_owner: false,
          has_unseen_observer: false,
        },
      },
    ])
  );
  await expect(page.getByRole('button', { name: 'OR Orrin Vale' })).toBeVisible();
  return { sent, connection };
}

/** Round 1 of a fight, as the server describes it to Tehom: Nyx is on the same side. */
const FIGHT = {
  id: 91,
  scene: 2,
  room: 8,
  encounter_type: 'party_combat',
  status: 'declaring',
  outcome: '',
  completed_at: null,
  round_number: 1,
  risk_level: 'moderate',
  stakes_level: 'local',
  pace_mode: 'timed',
  pace_timer_minutes: 10,
  is_paused: false,
  round_started_at: null,
  created_at: '2026-12-24T16:29:14Z',
  participants: [
    {
      id: 5,
      character_sheet_id: 18,
      character_name: 'Tehom',
      persona_id: 7,
      status: 'active',
      health: null,
      max_health: null,
      character_status: null,
      fatigue: null,
      active_conditions: [],
      audere_state: null,
      thumbnail_url: '',
      thumbnail_media_url: null,
      escalation_level: null,
      intensity_modifier: null,
      control_modifier: null,
      fury_control_surrendered: null,
      current_position: null,
      current_square: null,
      aftermath: null,
      reactions_used: null,
      dodge_plan: null,
      compulsion: null,
      dig_deep: null,
      conjure: null,
      strike_weapons: null,
      rally_eases: null,
    },
    {
      id: 6,
      character_sheet_id: 9,
      character_name: 'Nyx',
      persona_id: 99,
      status: 'active',
      health: 50,
      max_health: 50,
      character_status: 'alive',
      fatigue: {
        physical: {
          current: 0,
          capacity: 0,
        },
        social: {
          current: 0,
          capacity: 0,
        },
        mental: {
          current: 0,
          capacity: 0,
        },
      },
      active_conditions: [],
      audere_state: null,
      thumbnail_url: '',
      thumbnail_media_url: null,
      escalation_level: null,
      intensity_modifier: null,
      control_modifier: null,
      fury_control_surrendered: null,
      current_position: null,
      current_square: null,
      aftermath: null,
      reactions_used: 0,
      dodge_plan: null,
      compulsion: null,
      dig_deep: {
        free_dig_deeps: 0,
        fatigue_category: 'mental',
        fatigue_cost: 3,
        dug_deep_this_round: false,
        given_by: null,
      },
      conjure: null,
      strike_weapons: [
        {
          item_instance_id: null,
          name: 'bare hands',
          gear_kind: 'Unarmed',
          strike_skill: 'Unarmed Attack',
          thrown: false,
          damage_share: null,
        },
      ],
      rally_eases: null,
    },
  ],
  opponents: [
    {
      id: 9,
      objectdb_id: 70,
      persona_id: null,
      name: 'Hired blade',
      description: '',
      tier: 'mook',
      level: null,
      health: 50,
      max_health: 50,
      soak_value: null,
      probing_current: 0,
      probing_threshold: null,
      current_phase: 1,
      phase_count: null,
      damage_multiplier: null,
      break_bar_current: null,
      break_bar_threshold: null,
      vulnerability_rounds_remaining: null,
      morale: null,
      max_morale: null,
      morale_state: 'steady',
      is_enraged: false,
      is_wall_broken: false,
      status: 'active',
      allegiance: 'enemy',
      active_conditions: [],
      thumbnail_url: null,
      thumbnail_media_url: null,
      harvest_offers: [],
      current_position: null,
      current_square: null,
      mirrors_participant_id: null,
    },
  ],
  current_round_actions: [],
  surge_beats: [],
  is_participant: true,
  is_gm: false,
  clashes: [],
  engagement_locks: [],
  marks: [],
  pending_attacks: [],
  companion_orders: [],
  resolution_order: [5, 6],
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
  declared_set_off: null,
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

/** A picture with the popovers at rest, not halfway through opening. */
async function shot(page: Page, testInfo: TestInfo, name: string) {
  await page.screenshot({ path: testInfo.outputPath(name), animations: 'disabled' });
}

function picker(page: Page) {
  return page.locator('[data-radix-popper-content-wrapper]').filter({ hasText: 'Select target' });
}

async function openThePanel(page: Page) {
  await page.locator('.play-action-fab button').first().click();
}

/** Opens the menu with a right click on Nyx's name in the room panel. */
async function openTheMenuOnTheName(page: Page) {
  await page.getByRole('button', { name: 'NY Nyx', exact: true }).click({ button: 'right' });
  const menu = page.getByRole('menu').first();
  await expect(menu.getByText('Flirt', { exact: true }).first()).toBeVisible();
  return menu;
}

test('a boosted action asks for its target', async ({ page }, testInfo) => {
  await enterTheHall(page);
  await openThePanel(page);
  await page.getByTitle('Show enhancements').click();
  await page.getByRole('button', { name: /Silver Tongue/ }).click();
  await expect(picker(page).getByRole('button', { name: 'Orrin Vale' })).toBeVisible();
  await shot(page, testInfo, '1-who-the-boost-is-for.png');

  await picker(page).getByRole('button', { name: 'Orrin Vale' }).click();
  const card = page.getByTestId('action-set-up');
  await expect(card.getByText('Technique: Silver Tongue')).toBeVisible();
  await expect(card.getByText('Target: Orrin Vale')).toBeVisible();
  await shot(page, testInfo, '2-the-card-names-both.png');
});

test("the composer's list asks for the target", async ({ page }, testInfo) => {
  await enterTheHall(page);
  await page.getByRole('button', { name: 'Attach action' }).click();
  const list = page.locator('[data-radix-popper-content-wrapper]');
  await expect(list.getByRole('button', { name: 'Flirt' })).toBeVisible();
  await expect(list.getByText('Force it open')).toHaveCount(0);
  await shot(page, testInfo, '3-what-a-line-can-carry.png');

  await list.getByRole('button', { name: 'Flirt' }).click();
  await picker(page).getByRole('button', { name: 'Orrin Vale' }).click();
  await expect(page.getByRole('button', { name: 'Detach action' })).toContainText('Orrin Vale');
  await shot(page, testInfo, '4-attached-to-somebody.png');
});

test('a boost with a Soulfray warning asks for its target after the warning', async ({
  page,
}, testInfo) => {
  const warning = {
    stage_name: 'Tearing',
    stage_description: 'The soul begins to tear.',
    has_death_risk: false,
    anima_shortfall: 8,
    shortfall_line: 'This costs 8 more anima than you have, so it will leave you in Tearing.',
    loss_risk: null,
    loss_risk_line: '',
  };
  // The warning's text is drawn for the dark theme and is faint on the light one.
  await page.addInitScript(() => window.localStorage.setItem('theme', 'dark'));
  const { sent } = await enterTheHall(page, { actions: [intimidate(14, warning), FLIRT] });
  await openThePanel(page);
  await page.getByTitle('Show enhancements').click();
  await page.getByRole('button', { name: /Silver Tongue/ }).click();
  await expect(page.getByText(warning.shortfall_line)).toBeVisible();
  await expect(picker(page)).toHaveCount(0);
  await shot(page, testInfo, '5-the-soulfray-warning.png');

  await page.getByRole('button', { name: 'Proceed' }).click();
  await expect(picker(page).getByRole('button', { name: NYX.name })).toBeVisible();
  expect(sent.requests).toEqual([]);
  await shot(page, testInfo, '6-the-picker-after-the-warning.png');
});

test('one shutter of two opens one card', async ({ page }, testInfo) => {
  const { sent } = await enterTheHall(page);
  await openThePanel(page);
  const rows = page.getByRole('button', { name: /^Force it open/ });
  await expect(rows).toHaveCount(2);
  await expect(page.getByTestId('action-confirm-card')).toHaveCount(0);
  await shot(page, testInfo, '7-two-shutters.png');

  await rows.nth(1).click();
  const card = page.getByTestId('action-confirm-card');
  await expect(card).toHaveCount(1);
  await shot(page, testInfo, '8-one-card-for-the-second-shutter.png');

  await card.getByRole('button', { name: 'Force it open' }).click();
  await expect
    .poll(() => sent.dispatches)
    .toEqual([
      { ref: expect.objectContaining({ application_id: 5, target_object_id: 62 }), kwargs: {} },
    ]);
  expect(sent.requests).toEqual([]);
});

test("the panel is open again after a cast's target is picked", async ({ page }, testInfo) => {
  await enterTheHall(page);
  await openThePanel(page);
  await page.getByRole('button', { name: 'Cast', exact: true }).click();
  await page.getByRole('button', { name: /^Ash Ward/ }).click();
  await expect(page.getByRole('button', { name: 'Choose persona\u2026' })).toBeVisible();
  await page.getByRole('button', { name: 'Self / Room' }).scrollIntoViewIfNeeded();
  await shot(page, testInfo, '9-before-the-cast-has-a-target.png');

  await page.getByRole('button', { name: 'Choose persona\u2026' }).click();
  await expect(picker(page)).toBeVisible();
  await shot(page, testInfo, '10-picking-the-target-of-the-cast.png');

  await picker(page).getByRole('button', { name: NYX.name }).click();
  await expect(picker(page)).toHaveCount(0);
  const cast = page.getByRole('button', { name: 'Cast Ash Ward' });
  await expect(cast).toBeEnabled();
  await cast.scrollIntoViewIfNeeded();
  await expect(
    page.locator('#cast-section').getByRole('button', { name: NYX.name, exact: true })
  ).toBeInViewport();
  await expect(cast).toBeInViewport();
  await shot(page, testInfo, '11-the-panel-after-the-pick.png');
});

test('in a fight the menu on a name leaves the techniques to the turn panel', async ({
  page,
}, testInfo) => {
  await enterTheHall(page, {
    actions: [...FIGHT_TECHNIQUES, ...ACTIONS],
    menuActions: [...FIGHT_TECHNIQUES, intimidate(2), FLIRT],
    fighting: true,
  });
  const menu = await openTheMenuOnTheName(page);
  await expect(menu.getByText('Intimidate', { exact: true }).first()).toBeVisible();
  for (const name of TECHNIQUES) await expect(menu.getByText(name)).toHaveCount(0);
  await shot(page, testInfo, '12-the-menu-on-a-name-in-a-fight.png');

  await page.keyboard.press('Escape');
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click();
  const turn = page.getByTestId('your-turn-section');
  for (const name of TECHNIQUES) {
    await expect(turn.getByRole('button', { name, exact: true }).first()).toBeVisible();
  }
  await turn
    .getByRole('button', { name: TECHNIQUES[2], exact: true })
    .first()
    .scrollIntoViewIfNeeded();
  await shot(page, testInfo, '13-the-turn-panel-has-them.png');
});

test("an NPC's regard shows for a flirt from the menu on the name", async ({ page }, testInfo) => {
  const { sent } = await enterTheHall(page);
  const menu = await openTheMenuOnTheName(page);
  await menu.getByRole('menuitem', { name: 'Flirt' }).first().click();
  const send = page.getByRole('menuitem', { name: 'Default (pose)' });
  await expect(send).toBeVisible();
  await expect(page.getByText(NYX_REGARD)).toHaveCount(0);
  await shot(page, testInfo, '14-a-flirt-from-the-name.png');

  await send.click();
  await expect(page.getByText(NYX_REGARD)).toBeVisible();
  expect(sent.requests).toEqual([
    expect.objectContaining({ action_key: 'flirt', target_persona: NYX.persona_id }),
  ]);
  await shot(page, testInfo, '15-the-regard-after-the-name.png');
});

test("an NPC's regard shows for a flirt sent with a pose", async ({ page }, testInfo) => {
  const { sent, connection } = await enterTheHall(page);
  pushForeignPose(connection, {
    content: 'leans on the well.',
    line: 'Nyx leans on the well.',
  });
  const pose = page.locator('[data-testid="pose-unit"]').first();
  await pose.getByTestId('pose-avatar').getByRole('button').click();
  const menu = page.getByRole('menu').first();
  await expect(menu.getByText('Attach to Pose')).toBeVisible();
  await menu.getByRole('menuitem', { name: 'Flirt', exact: true }).last().click();
  await expect(page.getByRole('button', { name: 'Detach action' })).toContainText(NYX.name);
  await page.locator('.play-composer-safe textarea').fill('smiles at Nyx across the well.');
  await expect(page.getByText(NYX_REGARD)).toHaveCount(0);
  await shot(page, testInfo, '16-a-flirt-with-a-pose.png');

  await page.locator('.play-composer-safe').getByRole('button', { name: 'Send' }).click();
  await expect(page.getByText(NYX_REGARD)).toBeVisible();
  expect(sent.requests).toEqual([
    expect.objectContaining({ action_key: 'flirt', target_persona: NYX.persona_id }),
  ]);
  await shot(page, testInfo, '17-the-regard-after-the-pose.png');
});
