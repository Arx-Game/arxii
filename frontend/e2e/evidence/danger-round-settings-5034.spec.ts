import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Review evidence for #5034: the round settings of a round that danger began say who may change
 * them. While somebody in the round is in danger, the server takes changes from the scene's GM
 * and staff only, so the dialog says so. The API is answered here, shaped like
 * `SceneDetailSerializer`.
 */
const SCENE_ID = 5034;

const SCENE = {
  id: SCENE_ID,
  name: 'A quiet hall',
  description: '',
  date_started: '2026-12-01T00:00:00Z',
  location: { id: 10, name: 'The Long Hall' },
  participants: [],
  is_active: true,
  is_owner: true,
  viewer_can_gm: true,
  personas: [{ id: 99, name: 'Nyx', persona_type: 'primary', character_sheet: 55 }],
  positions: [],
  position_adjacency: [],
  persona_positions: [],
  active_round: {
    mode: 'strict',
    advance_quorum_pct: 60,
    max_actions_per_round: 1,
    per_target_repeat_lock: false,
    status: 'declaring',
    round_number: 2,
    is_danger: true,
  },
  position_nodes: [],
  position_edges: [],
  running_beat: null,
  declared_risk: null,
  clock: null,
  art_url: null,
};

for (const [size, viewport] of [
  ['desktop', { width: 1366, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`the settings of a danger round say whose they are, at ${size} width`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize(viewport);
    await mockRestRoutes(page);
    await page.route(`**/api/scenes/${SCENE_ID}/`, (route) => route.fulfill({ json: SCENE }));
    await page.goto(`/scenes/${SCENE_ID}`);
    await page.getByRole('button', { name: 'Round settings' }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog).toContainText(
      "While somebody in it is in danger, only the scene's GM or staff can change its settings."
    );
    await page.screenshot({ path: testInfo.outputPath(`danger-round-${size}.png`) });
  });
}
