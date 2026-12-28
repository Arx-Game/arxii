import { expect, test, type Locator, type Page } from '@playwright/test';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * A fight at a desktop and on a phone, in a room with positions and in one without. Three
 * fighters, two of them ready. The actions button covers no control, a room without
 * positions has no map, the count includes everybody who is ready, and a picked Strike goes
 * out with the Submit button, unless another action has taken its place. The scene page of
 * the same fight comes last.
 */

const ENCOUNTER_ID = 92;
const ME = 18; // the harness character's sheet id

function fighter(id: number, name: string, ready: boolean) {
  return {
    id,
    character_sheet_id: id === 5 ? ME : null,
    character_name: name,
    persona_id: null,
    is_ready: ready,
    status: 'active',
    health: id === 5 ? 100 : null,
    max_health: id === 5 ? 100 : null,
    active_conditions: [],
    thumbnail_url: null,
    current_position: null,
    strike_weapons:
      id === 5
        ? [
            {
              item_instance_id: null,
              name: 'bare hands',
              gear_kind: 'Unarmed',
              strike_skill: 'Unarmed Combat',
              thrown: false,
              damage_share: null,
            },
          ]
        : null,
  };
}

/** The condition row the server sends for a rider. */
const MOUNTED = {
  id: 1,
  name: 'Mounted',
  description: '',
  icon: '',
  color_hex: '',
  display_priority: 1,
  is_visible_to_others: true,
  category_name: 'Physical',
  is_negative: false,
  stacks: 1,
  max_stacks: 1,
  severity: 1,
  effective_severity: 1,
  severity_scale: 1,
  meter: null,
  duration_type: 'until_removed',
  rounds_remaining: null,
  stage_rounds_remaining: null,
  applied_at: '2026-12-27T20:00:00Z',
  expires_at: null,
  stage_name: null,
  stage_order: null,
  total_stages: null,
  is_suppressed: false,
  suppressed_until: null,
  awaiting_consent: false,
  source_character_name: null,
  source_technique_name: null,
  source_technique_is_mend: false,
  source_vow_name: null,
  source_description: '',
  nudge_source: null,
  nudge_source_name: null,
  can_break_free: false,
  condition_name: 'Mounted',
  is_feeling: false,
  feeling_reason: '',
  can_calm: false,
};

const PLACE = {
  id: 1,
  name: 'Courtyard',
  kind: 'feature',
  area_x: 0,
  area_y: 0,
  area_w: 4,
  area_h: 3,
};

interface FightExtras {
  hobbIsReady?: () => boolean;
  encounterType?: string;
  /** What Malvaine's page lists as available actions. */
  actions?: object[];
  /** Malvaine is on a horse, so the page offers a Charge. */
  mounted?: boolean;
  volatileObjects?: object[];
}

async function openFight(
  page: Page,
  positions: boolean,
  sent: unknown[],
  extras: FightExtras = {}
): Promise<void> {
  const { hobbIsReady = () => true, actions = [] } = extras;
  await mockRestRoutes(page, { activeEncounterId: ENCOUNTER_ID });
  await page.route(`**/api/combat/${ENCOUNTER_ID}/`, (route) =>
    route.fulfill({
      json: {
        id: ENCOUNTER_ID,
        scene: 1,
        encounter_type: extras.encounterType ?? 'party_combat',
        status: 'declaring',
        pace_mode: 'ready',
        round_number: 1,
        is_participant: true,
        is_gm: false,
        participants: [
          {
            ...fighter(5, 'Malvaine', false),
            active_conditions: extras.mounted ? [MOUNTED] : [],
          },
          fighter(6, 'Ysmay', true),
          fighter(7, 'Hobb', hobbIsReady()),
        ],
        opponents: [
          {
            id: 77,
            name: 'Bandit',
            tier: 'mook',
            status: 'active',
            health: 40,
            max_health: 40,
            active_conditions: [],
            harvest_offers: [],
            thumbnail_url: '',
            current_position: null,
          },
        ],
        current_round_actions: [],
        resolution_order: [5, 6, 7],
        surge_beats: [],
        clashes: [],
        engagement_locks: [],
        held_positions: [],
        volatile_objects: extras.volatileObjects ?? [],
        pending_attacks: [],
        forced_escape: false,
        is_lethal: false,
        duel_winner: null,
        outcome: '',
        completed_at: null,
        position_nodes: positions ? [PLACE] : [],
        position_edges: [],
        position_adjacency: [],
      },
    })
  );
  await page.route(`**/api/actions/characters/${ME}/available/**`, (route) =>
    route.fulfill({
      json: { count: actions.length, next: null, previous: null, results: actions },
    })
  );
  await page.route(`**/api/actions/characters/${ME}/dispatch/`, async (route) => {
    sent.push(route.request().postDataJSON());
    // Long enough to see the page while the request is under way.
    await new Promise((done) => setTimeout(done, 400));
    await route.fulfill({ json: { success: true, message: null, deferred: false } });
  });
  const emptyPage = { count: 0, next: null, previous: null, results: [] };
  for (const path of ['items/inventory/', 'items/equipped-items/', 'magic/threads/']) {
    await page.route(`**/api/${path}**`, (route) => route.fulfill({ json: emptyPage }));
  }
  await reachReadySession(page);
}

/** Whether a press on the middle of the control lands on it, and not on something over it. */
async function pressable(control: Locator): Promise<boolean> {
  await control.scrollIntoViewIfNeeded();
  return control.evaluate((element) => {
    const box = element.getBoundingClientRect();
    const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
    return element.contains(hit);
  });
}

/** Whether the two controls share no pixel. */
async function apart(one: Locator, other: Locator): Promise<boolean> {
  const a = (await one.boundingBox())!;
  const b = (await other.boundingBox())!;
  return (
    a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y
  );
}

const SIZES = {
  desktop: { width: 1280, height: 800 },
  phone: { width: 390, height: 844 },
};

for (const [device, size] of Object.entries(SIZES)) {
  for (const positions of [true, false]) {
    const room = positions ? 'with-positions' : 'without-positions';

    test(`a fight on a ${device} ${room}`, async ({ page }, testInfo) => {
      const sent: unknown[] = [];
      await page.setViewportSize({ width: 1280, height: 800 });
      await openFight(page, positions, sent);
      await page.setViewportSize(size);

      const map = page.getByTestId('combat-main-map');
      if (positions) await expect(map).toBeVisible();
      else await expect(map).toBeHidden();

      const send = page.getByRole('button', { name: 'Send' });
      const actions = page.locator('.play-action-fab button');
      await expect(actions).toBeVisible();
      expect(await pressable(send)).toBe(true);
      expect(await apart(send, actions)).toBe(true);
      await page.screenshot({ path: testInfo.outputPath(`${device}-${room}-story.png`) });

      if (device === 'phone') {
        const panes = page.getByRole('navigation', { name: 'Play panes' });
        await panes.getByRole('button', { name: 'Sidebar', exact: true }).click();
      }
      await page
        .getByRole('navigation', { name: 'Sidebar modes' })
        .getByRole('button', { name: 'Combat', exact: true })
        .click();
      await expect(page.getByTestId('round-flow-summary')).toContainText('2/3 acted');

      await expect(page.getByText('Passive Actions')).toBeVisible();
      await page.getByTestId('leading-pick').click();
      await expect(page.getByText('Passive Actions')).toHaveCount(0);
      await page
        .getByTestId('combatant-target-picker')
        .getByRole('button', { name: /Bandit/ })
        .click();
      await expect(page.getByTestId('strike-control').getByRole('button')).toHaveCount(0);
      const submit = page.getByTestId('submit-declarations-btn');
      expect(await pressable(submit)).toBe(true);
      await page.screenshot({ path: testInfo.outputPath(`${device}-${room}-turn.png`) });
      await submit.click();
      await expect(submit).toHaveText('Submitting…');
      await expect(submit).toBeDisabled();

      await expect.poll(() => sent.length).toBe(2);
      expect(sent).toMatchObject([
        { ref: { registry_key: 'combat_strike' }, kwargs: { opponent_id: 77 } },
        { ref: { registry_key: 'combat_ready' } },
      ]);
    });
  }
}

test("another fighter's choice shows on an open page", async ({ page }, testInfo) => {
  let ready = false;
  await page.setViewportSize(SIZES.desktop);
  await openFight(page, false, [], { hobbIsReady: () => ready });
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click();
  const count = page.getByTestId('round-flow-summary');
  await expect(count).toContainText('1/3 acted');

  ready = true;
  // Nothing is pressed: the page reads the fight again every ten seconds.
  await expect(count).toContainText('2/3 acted', { timeout: 15_000 });
  await count.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('another-fighter-is-ready.png') });
});

const OIL = 77;

function action(name: string, ref: Record<string, unknown>, more: object = {}) {
  return {
    backend: ref.backend,
    display_name: name,
    description: '',
    check_card: null,
    prerequisite_met: true,
    prerequisite_reasons: [],
    check_type: { id: 1, name: 'Melee' },
    action_template: null,
    ref,
    target_spec: null,
    enhancements: [],
    action_category: 'physical',
    reach: 'same',
    soulfray_warning: null,
    available_fury_tiers: [],
    eligible_fury_resonances: [],
    cast_resonance_options: [],
    cast_preview: null,
    volatile_object_options: [],
    enchants_strike: false,
    enchant_damage_types: [],
    ...more,
  };
}

const LANCE = action('Lance Thrust', { backend: 'combat', technique_id: 40 });
const SET_OFF_OIL = action(
  'Set off the oil',
  { backend: 'world_interaction', technique_id: null, application_id: 12, target_object_id: OIL },
  { target_object_id: OIL, action_category: null, reach: null }
);

async function choose(page: Page, picker: string, option: string): Promise<void> {
  await page.getByTestId(picker).click();
  await page.getByRole('option', { name: option }).click();
}

/** Each action that takes the place of a picked Strike, and how a player declares it. */
const INSTEAD_OF_A_STRIKE: {
  name: string;
  extras: FightExtras;
  sends: object;
  declare: (page: Page) => Promise<void>;
}[] = [
  {
    name: 'Rally',
    extras: {},
    sends: { ref: { registry_key: 'rally' }, kwargs: { ally_participant_id: 6 } },
    declare: async (page) => {
      await choose(page, 'rally-ally-select', 'Ysmay');
      await page.getByTestId('rally-confirm-btn').click();
    },
  },
  {
    name: 'set-off',
    extras: {
      actions: [SET_OFF_OIL],
      volatileObjects: [
        {
          id: OIL,
          persona_id: null,
          name: 'Spilled lamp oil',
          position_id: null,
          position_name: null,
          description: 'Slick lamp oil.',
          caught_names: ['Bandit'],
        },
      ],
    },
    sends: { ref: { backend: 'world_interaction', target_object_id: OIL } },
    declare: (page) => page.getByRole('button', { name: /Set off Spilled lamp oil/ }).click(),
  },
  {
    name: 'Charge',
    extras: { actions: [LANCE], mounted: true },
    sends: {
      ref: { registry_key: 'combat_charge' },
      kwargs: { opponent_id: 77, technique_id: 40 },
    },
    declare: async (page) => {
      await choose(page, 'charge-opponent-select', 'Bandit');
      await choose(page, 'charge-technique-select', 'Lance Thrust');
      await page.getByTestId('charge-confirm-btn').click();
    },
  },
  {
    name: 'Joust',
    extras: { actions: [LANCE], mounted: true, encounterType: 'duel' },
    sends: { ref: { registry_key: 'combat_joust' }, kwargs: { technique_id: 40 } },
    declare: async (page) => {
      await choose(page, 'joust-technique-select', 'Lance Thrust');
      await page.getByTestId('joust-confirm-btn').click();
    },
  },
  {
    name: 'Wait for an Opening',
    extras: { actions: [LANCE] },
    sends: { ref: { registry_key: 'combat_await_opening' }, kwargs: { technique_id: 40 } },
    declare: async (page) => {
      await choose(page, 'waiting-strike-technique-select', 'Lance Thrust');
      await page.getByTestId('waiting-strike-confirm-btn').click();
    },
  },
];

for (const { name, extras, sends, declare } of INSTEAD_OF_A_STRIKE) {
  test(`a ${name} takes the place of a picked Strike`, async ({ page }, testInfo) => {
    const sent: unknown[] = [];
    await page.setViewportSize(SIZES.desktop);
    await openFight(page, false, sent, extras);
    await page
      .getByRole('navigation', { name: 'Sidebar modes' })
      .getByRole('button', { name: 'Combat', exact: true })
      .click();
    await page.getByTestId('leading-pick').click();
    await page
      .getByTestId('combatant-target-picker')
      .getByRole('button', { name: /Bandit/ })
      .click();
    // The passive slots are away while Strike is picked, and come back when it is not.
    await expect(page.getByText('Passive Actions')).toHaveCount(0);

    await declare(page);
    await expect(page.getByText('Passive Actions')).toBeVisible();
    await page.screenshot({
      path: testInfo.outputPath(`${name.toLowerCase().replaceAll(' ', '-')}-for-a-strike.png`),
    });
    await page.getByTestId('submit-declarations-btn').click();

    await expect.poll(() => sent.length).toBe(2);
    expect(sent).toMatchObject([sends, { ref: { registry_key: 'combat_ready' } }]);
  });
}

const EMPTY = { count: 0, next: null, previous: null, results: [] };
const SCENE_PAGE: Record<string, unknown> = {
  'magic/soul-tether/stage-advance/pending/**': EMPTY,
  'magic/entry-flourish/pending/**': EMPTY,
  'magic/anima-ritual-endorsements/**': EMPTY,
  'reaction-windows/pending/**': EMPTY,
  'precapture-consent-requests/**': [],
  'roster/tenures/mine/**': [],
  'scenes/1/highlight-reel/': { featured: null, index: [] },
  'places/**': EMPTY,
  'scenes/1/': {
    id: 1,
    name: 'Evening in the courtyard',
    description: '',
    date_started: '2026-12-24T10:42:10Z',
    date_finished: null,
    is_active: true,
    location: { id: 2, name: 'Quiet courtyard' },
    participants: [],
    is_owner: false,
    viewer_can_gm: false,
    running_beat: null,
    privacy_mode: 'public',
    personas: [],
    positions: [],
    position_adjacency: [],
    position_nodes: [],
    position_edges: [],
    persona_positions: [],
    active_round: null,
  },
};

for (const [device, size] of Object.entries({
  desktop: { width: 1280, height: 720 },
  phone: { width: 390, height: 844 },
})) {
  test(`the scene page scrolled to its end on a ${device}`, async ({ page }, testInfo) => {
    await page.setViewportSize(SIZES.desktop);
    await openFight(page, false, []);
    for (const [path, json] of Object.entries(SCENE_PAGE)) {
      await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
    }
    await page.getByRole('link', { name: /Evening in the courtyard/ }).click();
    await page.setViewportSize(size);
    // The game page has the same button and panel, so wait for the scene page's own.
    // Its writing box comes last and makes it longer.
    const story = page.getByTestId('scene-detail-left');
    await expect(story.getByRole('button', { name: 'Send', exact: true })).toBeVisible();
    const actions = page.locator('.play-action-fab button');
    await expect(actions).toBeVisible();
    await expect(
      page.getByTestId('scene-detail-combat-rail').getByTestId('submit-declarations-btn')
    ).toBeVisible();
    await page.evaluate(() => {
      for (const element of document.querySelectorAll('*')) {
        element.scrollTop = element.scrollHeight;
      }
    });
    await expect(page.getByText('Powered by')).toBeInViewport();
    await page.screenshot({ path: testInfo.outputPath(`scene-page-end-${device}.png`) });

    const covered = await actions.evaluate((button) => {
      const fab = button.getBoundingClientRect();
      return [...document.querySelectorAll('button, a, input, select, textarea')]
        .filter((control) => {
          const box = control.getBoundingClientRect();
          const shared =
            Math.min(box.right, fab.right) > Math.max(box.left, fab.left) &&
            Math.min(box.bottom, fab.bottom) > Math.max(box.top, fab.top);
          return control !== button && box.width > 0 && shared;
        })
        .map((control) => control.textContent);
    });
    expect(covered).toEqual([]);
    await expect(page.getByText('Powered by')).toBeInViewport();
  });
}
