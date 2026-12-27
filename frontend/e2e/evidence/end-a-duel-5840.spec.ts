import { expect, test, type Page } from '@playwright/test';

import { makeActionRef, makePlayerAction } from '../../src/test/utils/playerActionFixtures';
import { makePositionNode } from '../../src/test/utils/encounterFixtures';
import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5840: a duel's one button reads "End the duel" while the other player
 * is away, and Yield again when they are back.
 *
 * Expected, from the issue: "While the other duelist is away, the button in the fight panel
 * reads End the duel in place of Yield." and "You end the duel. Nobody wins it."
 *
 * REST is answered here, and so is the frame that says a fight changed. That the server says
 * who is away and ends the duel with no winner is what
 * `src/integration_tests/test_ending_a_duel_journeys.py` shows.
 *
 * The duel here is one Wynn is losing: her body in it is at 30 of 50 while her own health is
 * at 40. The panel shows 30. The last tests are about who stands on which side of the panel
 * and of the map (#5991), in this duel and in a fight that a cast at a player began.
 */

const ENCOUNTER_ID = 77;
const EMPTY = { count: 0, next: null, previous: null, results: [] };
const ASH = {
  id: 7,
  name: 'Ash',
  archetype: { id: 1, name: 'Direwolf' },
  bonded_at: '2026-12-01T00:00:00Z',
  released_at: null,
  objectdb_id: 77,
  is_present: true,
};

/** A technique that can also send a guarded blow somewhere else. */
const TURNING_HAND = makePlayerAction({
  backend: 'combat',
  display_name: 'Turning Hand',
  ref: makeActionRef({ backend: 'combat', technique_id: 30 }),
  action_category: 'physical',
  protective_flavor: 'redirect',
});

function duelist(id: number, sheet: number | null, name: string) {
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

/** The opponent row the server sends for each duelist's own body. */
function body(id: number, participantId: number | null, name: string, health: number) {
  return {
    id,
    objectdb_id: null,
    persona_id: null,
    name,
    description: '',
    tier: 'elite',
    status: 'active',
    allegiance: 'enemy',
    health,
    max_health: 50,
    morale_state: 'steady',
    is_enraged: false,
    is_wall_broken: false,
    active_conditions: [],
    thumbnail_url: '',
    thumbnail_media_url: null,
    current_square: null,
    current_position: null,
    harvest_offers: [],
    mirrors_participant_id: participantId,
    is_viewer: false,
    belongs_to_viewer: false,
  };
}

const CENTER = { id: 101, name: 'Center' };

interface Here {
  other_duelist_away: boolean;
  waiting_for?: string[];
  /** The page of somebody who only looks on, in place of Wynn's. */
  watching?: boolean;
  /** Wynn has sent her companion Ash into the duel, and Tobias his companion Fang. */
  companion?: boolean;
  /** The room has a position, and everybody stands on it. */
  onTheMap?: boolean;
}

function duel(here: Here) {
  const watching = here.watching ?? false;
  const waiting = here.waiting_for ?? [];
  return {
    id: ENCOUNTER_ID,
    scene: 1,
    room: null,
    encounter_type: 'duel',
    status: 'declaring',
    outcome: '',
    completed_at: null,
    round_number: 2,
    risk_level: 'moderate',
    stakes_level: 'local',
    pace_mode: 'ready',
    pace_timer_minutes: 10,
    is_paused: waiting.length > 0,
    waiting_for: waiting,
    other_duelist_away: here.other_duelist_away,
    round_started_at: '2026-12-25T12:00:00Z',
    created_at: '2026-12-25T11:50:00Z',
    participants: [
      duelist(501, watching ? null : CHARACTER.character_id, 'Wynn'),
      duelist(502, null, 'Tobias'),
    ].map((row) => ({ ...row, current_position: here.onTheMap ? CENTER : null })),
    opponents: [
      { ...body(601, 501, 'Wynn', 30), is_viewer: !watching },
      body(602, 502, 'Tobias', 40),
      ...(here.companion
        ? [
            {
              ...body(603, null, 'Ash', 20),
              objectdb_id: ASH.objectdb_id,
              allegiance: 'ally',
              belongs_to_viewer: true,
            },
            { ...body(604, null, 'Fang', 20), allegiance: 'ally' },
          ]
        : []),
    ].map((row) => ({ ...row, current_position: here.onTheMap ? CENTER : null })),
    current_round_actions: [],
    surge_beats: [],
    is_participant: !watching,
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
    position_nodes: here.onTheMap ? [makePositionNode(CENTER)] : [],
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

/**
 * Not a duel: a cast at `struck` began this fight, and they joined it. A brute is in it too.
 * After a change of face the server sends no face for the body any more.
 */
function fightACastBegan(struck: 'Wynn' | 'Tobias', healthOnTheBody: number, newFace = false) {
  const face = struck === 'Wynn' ? 89 : 90;
  const here = newFace ? { current_position: CENTER } : {};
  return {
    ...duel({ other_duelist_away: false, onTheMap: newFace }),
    encounter_type: 'open_encounter',
    participants: [
      { ...duelist(501, CHARACTER.character_id, 'Wynn'), persona_id: 89, ...here },
      { ...duelist(502, null, 'Tobias'), persona_id: 90, ...here },
    ],
    opponents: [
      {
        ...body(601, null, struck, healthOnTheBody),
        persona_id: newFace ? null : face,
        is_viewer: struck === 'Wynn',
        ...here,
      },
      { ...body(605, null, 'Brute', 50), ...here },
    ],
  };
}

async function openTheDuel(page: Page, first: Here, fight: object = duel(first)) {
  await mockRestRoutes(page, { activeEncounterId: ENCOUNTER_ID });
  await page.route(`**/api/combat/${ENCOUNTER_ID}/`, (route) => route.fulfill({ json: fight }));
  for (const [path, json] of [
    [`combat/${ENCOUNTER_ID}/available_combos/`, []],
    ['magic/applicable-pulls/', []],
    ['checks/consequence-outcomes/**', EMPTY],
    [
      `actions/characters/${CHARACTER.character_id}/available/**`,
      { ...EMPTY, count: 1, results: [TURNING_HAND] },
    ],
    ['items/inventory/**', EMPTY],
    ['magic/character-anima/**', EMPTY],
    ['magic/threads/**', EMPTY],
    ['magic/audere/pending/', EMPTY],
    ['magic/audere-majora/pending/', EMPTY],
    ['companions/companions/**', { results: first.companion ? [ASH] : [] }],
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

// The server ties an old face to a new one for nobody but the player who wears both.
for (const [struck, tokens] of [
  ['Wynn', ['Wynn', 'Tobias', 'Brute']],
  ['Tobias', ['Wynn', 'Tobias', 'Tobias', 'Brute']],
] as const) {
  test(`after a change of face, ${struck} struck, the map draws ${tokens.length}`, async ({
    page,
  }, testInfo) => {
    await openTheDuel(page, { other_duelist_away: false }, fightACastBegan(struck, 15, true));
    await openCombat(page);

    await expect(page.getByTestId('occupant-token')).toHaveCount(tokens.length);
    await expect(page.getByTestId('vital-health-bar')).toContainText(
      struck === 'Wynn' ? '15 / 50' : '40 / 50'
    );
    await page.getByTestId('vital-health-bar').scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath(`new-face-${struck}.png`) });
  });
}

for (const [name, size] of [
  ['wide', { width: 1440, height: 1000 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`with the other player away, the button ends the duel, ${name}`, async ({
    page,
  }, testInfo) => {
    await openTheDuel(page, { other_duelist_away: true, waiting_for: ['Tobias'] });
    // The shared harness needs a wide screen to enter; the page is resized before any check.
    await page.setViewportSize(size);
    if (name === 'phone') await page.getByRole('button', { name: 'Sidebar', exact: true }).click();
    await openCombat(page);

    const button = page.getByRole('button', { name: 'End the duel', exact: true });
    await expect(button).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole('button', { name: 'Yield Duel' })).toHaveCount(0);
    await page.screenshot({ path: testInfo.outputPath(`away-${name}.png`) });
  });
}

test('the button on an open page changes when the other player returns', async ({
  page,
}, testInfo) => {
  const [connection] = await openTheDuel(page, {
    other_duelist_away: true,
    waiting_for: ['Tobias'],
  });
  await openCombat(page);
  await expect(page.getByRole('button', { name: 'End the duel' })).toBeVisible();

  await page.route(`**/api/combat/${ENCOUNTER_ID}/`, (route) =>
    route.fulfill({ json: duel({ other_duelist_away: false }) })
  );
  connection.route.send(
    JSON.stringify(['combat_encounter_state', [], { encounter_id: ENCOUNTER_ID, round_number: 2 }])
  );

  await expect(page.getByRole('button', { name: 'Yield Duel' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'End the duel' })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('back-again.png') });
});

test('a press says that nobody wins', async ({ page }, testInfo) => {
  await openTheDuel(page, { other_duelist_away: true });
  let sent: unknown = null;
  await page.route(`**/api/actions/characters/${CHARACTER.character_id}/dispatch/`, (route) => {
    sent = route.request().postDataJSON();
    return route.fulfill({
      json: {
        backend: 'registry',
        deferred: false,
        success: true,
        message: 'You end the duel. Nobody wins it.',
        data: null,
      },
    });
  });
  await openCombat(page);

  await page.getByRole('button', { name: 'End the duel' }).click();

  await expect(page.getByTestId('duel-yield-confirmed')).toHaveText(
    'You end the duel. Nobody wins it.'
  );
  expect(sent).toMatchObject({ kwargs: { end_without_winner: true } });
  await page.screenshot({ path: testInfo.outputPath('ended.png') });
});

test('a duelist sees her own health in the duel and cannot act on herself', async ({
  page,
}, testInfo) => {
  await openTheDuel(page, { other_duelist_away: false });
  await openCombat(page);

  await expect(page.getByTestId('vital-health-bar')).toContainText('30 / 50');
  await expect(page.getByTestId('participant-row-501')).toContainText('30/50');
  await page.getByTestId('vital-health-bar').scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('losing.png') });

  const own = page.getByTestId('opponent-row-601');
  await expect(own).toContainText('30/50');
  await expect(page.getByTestId('opponent-menu-trigger-601')).toHaveCount(0);
  await expect(page.getByTestId('opponent-menu-trigger-602')).toBeVisible();
  await own.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('opponents.png') });
});

/** Opens a picker, reads what it offers, takes a picture and closes it again. */
async function offers(page: Page, picker: string, expected: string[], picture: string) {
  await page.getByTestId(picker).scrollIntoViewIfNeeded();
  await page.getByTestId(picker).click();
  const list = page.getByRole('listbox');
  await expect(list.getByRole('option')).toHaveText(expected);
  await page.screenshot({ path: picture });
  await page.keyboard.press('Escape');
  await expect(list).toHaveCount(0);
}

test('a duel offers the rival as the only target and nobody to protect', async ({
  page,
}, testInfo) => {
  await openTheDuel(page, { other_duelist_away: false });
  await openCombat(page);

  const targets = page.getByTestId('combatant-target-picker').first();
  await expect(targets.getByRole('button', { name: 'Tobias' })).toBeVisible();
  await expect(targets.getByRole('button', { name: 'Wynn' })).toHaveCount(0);
  await targets.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('technique-targets.png') });

  const picture = (name: string) => testInfo.outputPath(`${name}.png`);
  await offers(page, 'cover-ally-select', ['No allies available'], picture('nobody-to-cover'));
  await offers(page, 'guard-ally-select', ['Anyone'], picture('nobody-to-guard'));
  await page.getByTestId('guard-technique-select').click();
  await page.getByRole('option', { name: /Turning Hand/ }).click();
  await offers(
    page,
    'guard-redirect-destination-select',
    ['Away (default)', 'Tobias'],
    picture('where-a-guarded-blow-goes')
  );
});

test('a companion in a duel attacks the rival and defends its owner', async ({
  page,
}, testInfo) => {
  await openTheDuel(page, { other_duelist_away: false, companion: true });
  await openCombat(page);

  const picture = (name: string) => testInfo.outputPath(`${name}.png`);
  const list = page.getByTestId('combatants-list-section');
  const under = (heading: string) => list.getByText(heading, { exact: true }).locator('..');
  await expect(under('Allies')).toContainText('Ash');
  await expect(under('Allies')).not.toContainText('Fang');
  await expect(under('Opponents')).toContainText('Fang');
  await list.scrollIntoViewIfNeeded();
  await page.screenshot({ path: picture('companion-under-allies') });
  const targets = page.getByTestId('combatant-target-picker').first();
  await expect(targets.getByText('Allies', { exact: true })).toBeVisible();
  await targets.scrollIntoViewIfNeeded();
  await page.screenshot({ path: picture('companion-as-a-target') });

  await page.getByTestId('companion-attack_target-7').click();
  await offers(page, 'companion-attack-target-7', ['Tobias'], picture('companion-attack'));
  await page.getByTestId('companion-defend_ally-7').click();
  await offers(page, 'companion-defend-ally-7', ['Wynn'], picture('companion-defend'));
});

test('somebody who watches sees both duelists as opponents', async ({ page }, testInfo) => {
  await openTheDuel(page, { other_duelist_away: false, watching: true });
  await openCombat(page);

  await expect(page.getByTestId('opponent-row-601')).toBeVisible();
  await expect(page.getByTestId('opponent-row-602')).toBeVisible();
  await page.getByTestId('opponent-row-602').scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('watching.png') });
});

for (const watching of [false, true]) {
  test(`the map draws each duelist once, ${watching ? 'for a watcher' : 'for a duelist'}`, async ({
    page,
  }, testInfo) => {
    await openTheDuel(page, { other_duelist_away: false, onTheMap: true, watching });

    const tokens = page.getByTestId('occupant-token');
    await expect(tokens).toHaveCount(2);
    await expect(tokens.filter({ hasText: 'Wynn' })).toHaveAttribute(
      'data-side',
      watching ? 'enemy' : 'ally'
    );
    await expect(tokens.filter({ hasText: 'Tobias' })).toHaveAttribute('data-side', 'enemy');
    await page.screenshot({
      path: testInfo.outputPath(`map-${watching ? 'watcher' : 'duelist'}.png`),
    });
  });
}

test('a player whom a cast struck can be aimed at, guarded and healed', async ({
  page,
}, testInfo) => {
  await openTheDuel(page, { other_duelist_away: false }, fightACastBegan('Tobias', 15));
  await openCombat(page);

  const targets = page.getByTestId('combatant-target-picker').first();
  await expect(targets.getByRole('button', { name: 'Tobias' })).toHaveCount(2);
  await targets.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('struck-as-a-target.png') });
  // Nobody struck Wynn herself, so her bar reads her own health.
  await expect(page.getByTestId('vital-health-bar')).toContainText('40 / 50');
  await page.getByTestId('vital-health-bar').scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('not-struck-herself.png') });
  await offers(
    page,
    'guard-ally-select',
    ['Anyone', 'Tobias'],
    testInfo.outputPath('struck-to-guard.png')
  );
});

for (const [onTheBody, shown] of [
  [15, '15 / 50'],
  [45, '40 / 50'],
] as const) {
  test(`a struck player reads the lower health, ${shown}`, async ({ page }, testInfo) => {
    await openTheDuel(page, { other_duelist_away: false }, fightACastBegan('Wynn', onTheBody));
    await openCombat(page);

    await expect(page.getByTestId('vital-health-bar')).toContainText(shown);
    await page.getByTestId('vital-health-bar').scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath(`struck-${onTheBody}.png`) });
  });
}
