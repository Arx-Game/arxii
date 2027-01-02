import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Review evidence for #6284: the GM's Call Check list shows a check with a code name in words,
 * and the round button on a scene page is called "Actions".
 *
 * The API is answered here, shaped like `SceneDetailSerializer` and `CheckTypeSerializer`.
 */
const SCENE_ID = 6284;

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
  viewer_can_name_tag_resonance: true,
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

const CHECK = {
  id: 8,
  name: 'endure_cold',
  category: 1,
  category_name: 'Survival',
  description: '',
  trait_summary: '',
};

const GM_CHECK_TOOL = {
  backend: 'registry',
  display_name: 'Call Check',
  description: '',
  ref: { backend: 'registry', registry_key: 'gm_invoke_check' },
  prerequisite_met: true,
  prerequisite_reasons: [],
  enhancements: [],
  strain: null,
};

/** One page of a list endpoint. */
function pageOf(...results: object[]) {
  return { count: results.length, next: null, previous: null, results };
}

for (const [size, viewport] of [
  ['desktop', { width: 1366, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`a check reads in words and the button has a name, at ${size} width`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize(viewport);
    await mockRestRoutes(page);
    await page.route(`**/api/scenes/${SCENE_ID}/`, (route) => route.fulfill({ json: SCENE }));
    await page.route('**/api/magic/soul-tether/stage-advance/pending/', (route) =>
      route.fulfill({ json: pageOf() })
    );
    await page.route('**/api/actions/characters/*/available/**', (route) =>
      route.fulfill({ json: pageOf(GM_CHECK_TOOL) })
    );
    await page.route('**/api/checks/check-types/**', (route) =>
      route.fulfill({ json: pageOf(CHECK) })
    );
    await page.goto(`/scenes/${SCENE_ID}`);

    const panel = page.getByTestId('gm-adjudication-panel');
    await panel.getByTestId('gm-check-type-select').selectOption({ label: 'Endure Cold' });
    await panel.screenshot({ path: testInfo.outputPath(`check-${size}.png`) });

    await page.getByRole('button', { name: 'Actions', exact: true }).click();
    await expect(page.getByText('No actions available.')).toBeVisible();
    await page.screenshot({
      path: testInfo.outputPath(`actions-${size}.png`),
      animations: 'disabled',
    });
  });
}
