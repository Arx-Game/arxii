import { expect, test } from '@playwright/test';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5996: the GM tools of one running scene, as three people see them. The
 * lists are the ones `test_running_an_encounter_journeys` reads from the server for them.
 */

const NOTHING = {
  count: 0,
  next: null,
  previous: null,
  page_size: 20,
  num_pages: 1,
  current_page: 1,
  results: [],
};

const JUNIOR = [
  'call_for_check',
  'gm_award_progression',
  'gm_apply_condition',
  'set_situation',
  'summon_player',
  'grant_item',
  'stage_prop',
  'list_room_traps',
  'run_beat',
];

const JUNIOR_TABS = [
  'Call for a check',
  'Award',
  'Condition',
  'Situation',
  'Summon',
  'Grant Item',
  'Stage',
  'Traps',
  'Run Beat',
];

const VIEWERS = [
  { name: 'junior-gm', keys: JUNIOR, tabs: JUNIOR_TABS },
  { name: 'senior-gm', keys: ['gm_invoke_check', ...JUNIOR], tabs: ['Call Check', ...JUNIOR_TABS] },
  { name: 'started-the-scene', keys: [], tabs: [] },
];

const SCENE = {
  id: 1,
  name: 'Evening in the courtyard',
  description: 'Rain, and two people who should not have met.',
  date_started: '2026-12-24T10:42:10Z',
  date_finished: null,
  is_active: true,
  location: { id: 2, name: 'Quiet courtyard' },
  participants: [],
  is_owner: false,
  viewer_can_gm: true,
  viewer_can_name_tag_resonance: false,
  viewer_can_set_level: false,
  running_beat: null,
  privacy_mode: 'public',
  is_ephemeral: false,
  personas: [],
  positions: [],
  position_adjacency: [],
  position_nodes: [],
  position_edges: [],
  persona_positions: [],
  active_round: null,
  declared_risk: null,
  clock: null,
  art_url: null,
  level: null,
  beat_level: null,
  has_unseen_presence: false,
};

const ANSWERS: Record<string, unknown> = {
  'magic/soul-tether/stage-advance/pending/**': NOTHING,
  'magic/entry-flourish/pending/**': NOTHING,
  'magic/anima-ritual-endorsements/**': NOTHING,
  'reaction-windows/pending/**': NOTHING,
  'precapture-consent-requests/**': [],
  'roster/tenures/mine/**': [],
  'scenes/1/highlight-reel/': { featured: null, index: [] },
  'places/**': NOTHING,
  'scenes/1/': SCENE,
};

for (const viewer of VIEWERS) {
  test(`the GM tools for ${viewer.name}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 1400 });
    await mockRestRoutes(page);
    for (const [path, json] of Object.entries(ANSWERS)) {
      await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
    }
    const results = viewer.keys.map((registry_key) => ({
      backend: 'registry',
      display_name: registry_key,
      ref: { backend: 'registry', registry_key },
      prerequisite_met: true,
      target_spec: null,
      enhancements: [],
    }));
    let listed = false;
    await page.route('**/api/actions/characters/*/available/**', async (route) => {
      await route.fulfill({ json: { ...NOTHING, results } });
      listed = true;
    });
    await reachReadySession(page);
    await page.getByRole('link', { name: /Evening in the courtyard/ }).click();

    await expect(page.getByRole('button', { name: 'Start Encounter' })).toBeVisible();
    await expect.poll(() => listed).toBe(true);
    const panel = page.getByTestId('gm-adjudication-panel');
    await expect(panel).toHaveCount(viewer.tabs.length ? 1 : 0);
    await expect(panel.getByRole('tab')).toHaveText(viewer.tabs);
    await page.screenshot({
      path: testInfo.outputPath(`${viewer.name}.png`),
      animations: 'disabled',
    });
  });
}
