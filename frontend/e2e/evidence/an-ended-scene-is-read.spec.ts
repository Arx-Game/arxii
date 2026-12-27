import { expect, test, type Page } from '@playwright/test';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

const NOTHING_WAITING = {
  count: 0,
  next: null,
  previous: null,
  page_size: 20,
  num_pages: 1,
  current_page: 1,
  results: [],
};

const ANSWERS: Record<string, unknown> = {
  'magic/soul-tether/stage-advance/pending/**': NOTHING_WAITING,
  'magic/entry-flourish/pending/**': NOTHING_WAITING,
  'magic/anima-ritual-endorsements/**': NOTHING_WAITING,
  'reaction-windows/pending/**': NOTHING_WAITING,
  'precapture-consent-requests/**': [],
  'roster/tenures/mine/**': [],
  'scenes/1/highlight-reel/': { featured: null, index: [] },
  'places/**': {
    ...NOTHING_WAITING,
    count: 1,
    results: [{ id: 4, name: 'Corner Table', description: '', viewer_is_present: false }],
  },
};

const EVERY_TOOL = [
  'Call Check',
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

// What the server lists for a Senior GM with no fight. Once the scene ends nobody is running
// it here, so the tools that need its GM go, Award among them.
const listedTools = (isActive: boolean) =>
  [
    'gm_invoke_check',
    'call_for_check',
    'set_situation',
    'grant_item',
    'list_room_traps',
    ...(isActive
      ? ['gm_award_progression', 'gm_apply_condition', 'summon_player', 'stage_prop', 'run_beat']
      : []),
  ].map((registry_key) => ({
    backend: 'registry',
    display_name: registry_key,
    ref: { backend: 'registry', registry_key },
    prerequisite_met: true,
    target_spec: null,
    enhancements: [],
  }));

const scene = (isActive: boolean) => ({
  id: 1,
  name: 'Evening in the courtyard',
  description: 'Rain, and two people who should not have met.',
  date_started: '2026-12-24T10:42:10Z',
  date_finished: isActive ? null : '2026-12-24T12:42:10Z',
  is_active: isActive,
  location: { id: 2, name: 'Quiet courtyard' },
  participants: [],
  is_owner: false,
  viewer_can_gm: true,
  viewer_can_name_tag_resonance: true,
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
});

async function openTheScene(page: Page, isActive: () => boolean): Promise<void> {
  await mockRestRoutes(page);
  for (const [path, json] of Object.entries(ANSWERS)) {
    await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
  }
  await page.route('**/api/scenes/1/', (route) => route.fulfill({ json: scene(isActive()) }));
  await page.route('**/api/actions/characters/*/available/**', (route) =>
    route.fulfill({ json: { ...NOTHING_WAITING, results: listedTools(isActive()) } })
  );
  await reachReadySession(page);
  await page.getByRole('link', { name: /Evening in the courtyard/ }).click();
}

// Review evidence for #5993: the page of one scene, as its GM sees it before and after it ends.
for (const isActive of [true, false]) {
  test(`a GM reads ${isActive ? 'a running' : 'an ended'} scene's page`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 1400 });
    await openTheScene(page, () => isActive);

    const shown = isActive ? 1 : 0;
    await expect(page.getByRole('button', { name: 'Start Encounter' })).toHaveCount(shown);
    await expect(page.getByRole('button', { name: 'Corner Table' })).toHaveCount(shown);
    await expect(page.getByRole('button', { name: 'Open Speaker Line' })).toHaveCount(shown);
    await expect(page.getByTestId('gm-adjudication-panel').getByRole('tab')).toHaveText(
      isActive ? EVERY_TOOL : ['Grant Item']
    );
    await page.screenshot({
      path: testInfo.outputPath(`${isActive ? 'running' : 'ended'}-scene.png`),
      animations: 'disabled',
    });
  });
}

test('a scene that ends while its page is open leaves a tool selected', async ({ page }) => {
  let running = true;
  await openTheScene(page, () => running);
  const tools = page.getByTestId('gm-adjudication-panel');
  await expect(tools.getByRole('tab', { selected: true })).toHaveText('Call Check');

  running = false;
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  // The page reads the accepted tools again every 10 seconds.
  await expect(tools.getByRole('tab', { selected: true })).toHaveText('Grant Item', {
    timeout: 15_000,
  });
  await expect(tools.getByTestId('gm-adjudication-grantitem-tab')).toBeVisible();
});
