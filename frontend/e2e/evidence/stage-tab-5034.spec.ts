import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Review evidence for #5034: the GM panel on a scene page shows its Stage tab to the scene's GM
 * and to staff only, because the server refuses staging from anyone else. A player who owns the
 * scene and is not its GM keeps every other tab.
 *
 * The API is answered here, shaped like `SceneDetailSerializer`; the two viewers differ only in
 * `viewer_can_name_tag_resonance`, the field that says "the scene's GM or staff".
 */
const SCENE_ID = 5034;

function scene(isItsGM: boolean) {
  return {
    id: SCENE_ID,
    name: 'A quiet hall',
    description: '',
    date_started: '2026-12-01T00:00:00Z',
    location: { id: 10, name: 'The Long Hall' },
    participants: [],
    is_active: true,
    is_owner: !isItsGM,
    viewer_can_gm: true,
    viewer_can_name_tag_resonance: isItsGM,
    personas: [{ id: 99, name: 'Nyx', persona_type: 'primary', character_sheet: 55 }],
    positions: [],
    position_adjacency: [],
    persona_positions: [],
    active_round: null,
    position_nodes: [],
    position_edges: [],
    running_beat: null,
    declared_risk: null,
    clock: null,
    art_url: null,
  };
}

async function openScene(page: Page, isItsGM: boolean) {
  await mockRestRoutes(page);
  await page.route(`**/api/scenes/${SCENE_ID}/`, (route) =>
    route.fulfill({ json: scene(isItsGM) })
  );
  await page.goto(`/scenes/${SCENE_ID}`);
  const panel = page.getByTestId('gm-adjudication-panel');
  await expect(panel).toBeVisible();
  return panel;
}

for (const [size, viewport] of [
  ['desktop', { width: 1366, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`an owner who is not the GM has no Stage tab, at ${size} width`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize(viewport);
    const panel = await openScene(page, false);
    await expect(panel.getByTestId('gm-tab-check')).toBeVisible();
    await expect(panel.getByTestId('gm-tab-traps')).toBeVisible();
    await expect(panel.getByTestId('gm-tab-stage')).toHaveCount(0);
    await panel.screenshot({ path: testInfo.outputPath(`owner-${size}.png`) });
  });

  test(`the scene's GM has the Stage tab, at ${size} width`, async ({ page }, testInfo) => {
    await page.setViewportSize(viewport);
    const panel = await openScene(page, true);
    await panel.getByTestId('gm-tab-stage').click();
    await expect(panel.getByTestId('gm-tab-stage')).toHaveAttribute('data-state', 'active');
    await panel.screenshot({ path: testInfo.outputPath(`gm-${size}.png`) });
  });
}
