import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes, NYX, reachReadySession, type Connection } from '../support/gameHarness';

/**
 * Review evidence for #5694: the play, combat and battle screens after the wording pass. The
 * production build, with prepared data. Each test reads the exact words, then takes the picture.
 */

const NONE = { count: 0, next: null, previous: null, results: [] };
const HARNESS_CHARACTER = 18;

/** A middle dot between two phrases is the mark this change removes. */
async function expectNoMiddleDot(page: Page): Promise<void> {
  await expect(page.locator('body')).not.toContainText('·');
}

/** Labels sit in ordinary case: the text as drawn is the text as written. */
async function expectOrdinaryCase(page: Page, label: string): Promise<void> {
  const heading = page.getByText(label, { exact: true }).first();
  await expect(heading).toBeVisible();
  await expect(heading).toHaveCSS('text-transform', 'none');
}

function pageFromNyx(connection: Connection): void {
  connection.route.send(
    JSON.stringify([
      'text',
      ['Nyx pages: Are you around on Sunday?'],
      { type: 'page', from_persona_id: NYX.persona_id, from_name: NYX.name },
    ])
  );
}

test.describe('the play page', () => {
  test('the empty scene feed says "No poses yet."', async ({ page }, testInfo) => {
    await mockRestRoutes(page);
    await reachReadySession(page);
    await expect(page.getByText('No poses yet.', { exact: true })).toBeVisible();
    await expect(page.getByText('Begin the scene')).toHaveCount(0);
    await expectNoMiddleDot(page);
    await page.screenshot({ path: testInfo.outputPath('empty-feed.png') });
  });

  test('the composer names the room, then the page', async ({ page }, testInfo) => {
    await mockRestRoutes(page);
    const [connection] = await reachReadySession(page);
    await expect(page.getByText('Pose in Evening in the courtyard', { exact: true })).toBeVisible();
    await expect(page.locator('body')).not.toContainText('→');
    await page.screenshot({ path: testInfo.outputPath('composer-room.png') });

    pageFromNyx(connection);
    await page
      .getByRole('complementary', { name: 'Conversations' })
      .getByRole('button', { name: /^Nyx\s+page/ })
      .click();
    await expect(page.getByText('Page Nyx', { exact: true })).toBeVisible();
    await expect(page.locator('body')).not.toContainText('→');
    await page.screenshot({ path: testInfo.outputPath('composer-page.png') });
  });

  test('the clock tooltip puts the time of day in brackets', async ({ page }, testInfo) => {
    await mockRestRoutes(page);
    await page.route('**/api/clock/', (route) =>
      route.fulfill({
        json: {
          ic_datetime: '1247-03-12T14:05:00Z',
          year: 1247,
          month: 3,
          month_name: 'Thawing',
          date_display: 'the 12th of the Month of Thawing, Year 1247',
          day: 12,
          hour: 14,
          minute: 5,
          phase: 'day',
          season: 'summer',
          light_level: 1,
          paused: false,
        },
      })
    );
    await reachReadySession(page);
    const clock = page.getByLabel('The world clock');
    const tooltip = 'the 12th of the Month of Thawing, Year 1247, 14:05 (Day)';
    await expect(clock).toHaveAttribute('title', tooltip);
    // The browser draws a title outside the page, so a picture cannot hold it. Print it on the
    // page for the picture only.
    await clock.evaluate((element) => {
      const note = document.createElement('div');
      note.textContent = `title="${element.getAttribute('title')}"`;
      note.style.cssText =
        'position:fixed;top:64px;right:16px;z-index:9999;background:#fff;color:#000;padding:8px';
      document.body.append(note);
    });
    await page.screenshot({ path: testInfo.outputPath('clock-tooltip.png') });
  });

  test('the history banner says "History:" and the title', async ({ page }, testInfo) => {
    await mockRestRoutes(page);
    const when = '2026-06-14T10:00:00Z';
    const ref = { id: '11', timestamp: when };
    await page.route('**/api/play/conversations/**', (route) =>
      route.fulfill({
        json: {
          results: [
            {
              ref: { kind: 'room', key: 'scene:412' },
              title: 'The Long Night',
              participants: [],
              excerpt: '',
              availability: 'retained',
              canRead: true,
              canSend: false,
              sceneId: '412',
              latestVisiblePose: ref,
              unread: 0,
              directUnread: 0,
            },
          ],
          before: null,
          after: null,
          snapshot: when,
        },
      })
    );
    await page.route('**/api/play/threads/**', (route) =>
      route.fulfill({
        json: {
          results: [
            {
              id: 'a1',
              conversation: { kind: 'room', key: 'scene:412' },
              root: ref,
              firstVisible: ref,
              latestVisible: ref,
              opening: 'You came anyway.',
              visiblePoseCount: 1,
              unread: 0,
              directUnread: 0,
            },
          ],
          before: null,
          after: null,
          snapshot: when,
        },
      })
    );
    await page.route('**/api/play/context/**', (route) =>
      route.fulfill({
        json: {
          results: [
            {
              id: 11,
              thread_id: 'a1',
              persona: { id: 30, name: 'Nyx' },
              content: 'You came anyway.',
              mode: 'pose',
              visibility: 'default',
              timestamp: when,
              scene: 412,
              reactions: [],
              is_favorited: false,
              place: null,
              place_name: null,
              receiver_persona_ids: [],
              target_persona_ids: [],
              action_links: [],
              pose_kind: 'standard',
              endorsee_sheet_id: null,
              endorsable_resonances: [],
              pose_endorsers: [],
              my_pose_endorsement: null,
              entry_endorsers: [],
              entry_endorsed_by_me: false,
              check_lines: [],
            },
          ],
          threadId: 'a1',
          before: null,
          after: null,
        },
      })
    );
    await reachReadySession(page);
    await page
      .getByRole('navigation', { name: 'Sidebar modes' })
      .getByRole('button', { name: 'History', exact: true })
      .click();
    const navigator = page.getByTestId('history-navigator');
    await navigator.getByRole('button', { name: 'Threads', exact: true }).click();
    await navigator.getByRole('button', { name: /You came anyway/ }).click();
    await expect(page.getByTestId('pose-unit').getByText('You came anyway.')).toBeVisible();
    await expect(page.getByText('History: The Long Night', { exact: true })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('history-banner.png') });
  });
});

test.describe('combat', () => {
  const place = (id: number, name: string, x: number, w: number) => ({
    id,
    name,
    kind: 'feature',
    elevation_anchor_id: null,
    layout_x: null,
    layout_y: null,
    area_x: x,
    area_y: 0,
    area_w: w,
    area_h: 5,
    terrain_name: null,
    terrain_art_url: null,
    rampart_element: null,
    rampart_integrity: null,
    rampart_max_integrity: null,
    rampart_crack_state: null,
    is_roofed: false,
    screens_ranged: false,
  });
  const nodes = [place(1, 'Doorway', 0, 4), place(2, 'Floor', 4, 6)];
  const participant = (id: number, sheet: number, name: string) => ({
    id,
    character_sheet_id: sheet,
    character_name: name,
    status: 'active',
    health: 80,
    max_health: 100,
    character_status: null,
    available_strain: null,
    fatigue: null,
    active_conditions: [],
    thumbnail_url: null,
    thumbnail_media_url: null,
    escalation_level: 0,
    intensity_modifier: 0,
    control_modifier: 0,
    current_position: { id: 2, name: 'Floor' },
    current_square: null,
    aftermath: null,
    reactions_used: null,
    dodge_plan: null,
  });

  test('the combat rail has ordinary-case labels', async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1500, height: 1600 });
    await mockRestRoutes(page, { activeEncounterId: 91 });
    await page.route('**/api/combat/91/', (route) =>
      route.fulfill({
        json: {
          id: 91,
          scene: 1,
          encounter_type: 'party_combat',
          status: 'declaring',
          round_number: 2,
          is_participant: true,
          is_gm: false,
          participants: [participant(5, HARNESS_CHARACTER, 'Tehom'), participant(6, 31, 'Bram')],
          opponents: [],
          current_round_actions: [],
          surge_beats: [],
          clashes: [],
          engagement_locks: [],
          resolution_order: [],
          forced_escape: true,
          is_lethal: false,
          duel_winner: null,
          outcome: '',
          completed_at: null,
          position_nodes: nodes,
          position_edges: [
            {
              position_a_id: 1,
              position_b_id: 2,
              is_passable: true,
              flight_ward_level: 0,
              gating_challenge_name: null,
              integrity: null,
              max_integrity: null,
            },
          ],
          position_adjacency: [],
          held_positions: [],
          pending_attacks: [
            {
              id: 9,
              opponent_id: 40,
              opponent_name: 'Harrow',
              target_participant_id: 6,
              target_name: 'Bram',
              declared_round: 1,
              resolves_round: 2,
              rounds_until_landing: 0,
              downgrades: 0,
              called_out: true,
              damage_scale: 1,
              cancelled: false,
              attack_name: 'Holy fire',
              covered_position_id: 2,
              covered_position_name: 'Floor',
            },
          ],
        },
      })
    );
    for (const path of ['items/inventory/', 'items/equipped-items/', 'magic/threads/']) {
      await page.route(`**/api/${path}**`, (route) => route.fulfill({ json: NONE }));
    }
    await reachReadySession(page);
    await page
      .getByRole('navigation', { name: 'Sidebar modes' })
      .getByRole('button', { name: 'Combat', exact: true })
      .click();
    const rail = page.getByTestId('combat-rail');
    await expect(rail).toBeVisible();
    await expect(page.getByText('You cannot win this fight. Run.')).toBeVisible();
    await expect(page.getByText('Bracing does not avoid it. Leave the Floor.')).toBeVisible();
    for (const label of [
      'Round Flow',
      'Vital Pools',
      'Combatants',
      'Focused Action',
      'Maneuvers',
    ]) {
      await expectOrdinaryCase(page, label);
    }
    await expect(rail).toContainText('Round 2 0/2 acted');
    await expect(rail).not.toContainText('·');
    await page.screenshot({ path: testInfo.outputPath('combat.png') });
  });
});

test.describe('battles', () => {
  const battle = {
    id: 42,
    scene_id: 1,
    name: 'Siege of the Gate',
    outcome: 'unresolved',
    risk_level: 'high',
    is_paused: false,
    round: { number: 2, status: 'declaring' },
    created_at: '2026-06-14T10:00:00Z',
    concluded_at: null,
    deeds: [],
    sides: [
      {
        id: 1,
        role: 'attacker',
        victory_points: 8,
        victory_threshold: 10,
        posture: 'aggressive',
        covenant_id: 1,
        covenant_name: 'Iron Vanguard',
      },
      {
        id: 2,
        role: 'defender',
        victory_points: 3,
        victory_threshold: 10,
        posture: 'defensive',
        covenant_id: null,
        covenant_name: null,
      },
    ],
    places: [
      {
        id: 900,
        name: 'The Ford',
        terrain_type: 'flooded',
        movement_cost: 2,
        x: 0,
        y: 0,
        footprint_radius: 2,
        controlled_by_id: 1,
        encounter_scene_id: null,
        encounter_roster: null,
        vehicle: null,
        fortifications: [],
      },
    ],
    units: [
      {
        id: 7,
        name: 'Ford Guard',
        descriptor: 'Spears',
        quality: 'trained',
        status: 'active',
        strength: 60,
        morale: 50,
        individual_count: '40',
        side_id: 2,
        place_id: 900,
      },
    ],
    participants: [
      {
        id: 1,
        status: 'active',
        side_id: 1,
        place_id: 900,
        persona: { id: 7, name: 'Tehom', thumbnail_url: null, thumbnail_media_url: null },
        is_mine: true,
        is_champion: false,
        declared_this_round: true,
      },
    ],
  };

  test.beforeEach(async ({ page }) => {
    await mockRestRoutes(page);
    await page.route('**/api/battles/?**', (route) =>
      route.fulfill({ json: { ...NONE, count: 1, results: [battle] } })
    );
    await page.route('**/api/battles/42/', (route) => route.fulfill({ json: battle }));
    await page.route('**/api/scenes/1/', (route) =>
      route.fulfill({ json: { id: 1, name: 'Siege of the Gate', viewer_can_gm: true } })
    );
  });

  test('the battle map panel', async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1500, height: 1300 });
    await page.goto('/scenes/1/battle');
    await expect(page.getByText('No place selected.')).toBeVisible();
    await expect(page.getByText("Submitting again replaces this round's action.")).toBeVisible();
    await page.getByRole('button', { name: 'Conclude Battle' }).click();
    await expect(page.getByText('This ends the war. It cannot be undone.')).toBeVisible();
    await expectOrdinaryCase(page, 'Round Lifecycle (GM)');
    await expectOrdinaryCase(page, 'Declare Round Action');
    await page.screenshot({ path: testInfo.outputPath('battle-map.png') });

    await page.getByTestId('battle-map-canvas-column').getByText('The Ford').click();
    await expectOrdinaryCase(page, 'Units');
    await expectOrdinaryCase(page, 'Participants');
    await expectNoMiddleDot(page);
    await page.screenshot({ path: testInfo.outputPath('battle-place.png') });
  });

  test('the battle writeup', async ({ page }, testInfo) => {
    await page.goto('/battles/42');
    await expect(page.getByTestId('battle-writeup-side').first()).toContainText(
      'VP: 8/10 aggressive'
    );
    await expect(page.getByText('No legendary deeds.', { exact: true })).toBeVisible();
    await expectNoMiddleDot(page);
    await page.screenshot({ path: testInfo.outputPath('battle-writeup.png') });
  });
});
