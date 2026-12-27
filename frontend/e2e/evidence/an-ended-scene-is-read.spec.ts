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
    count: 2,
    results: [
      { id: 4, name: 'Corner Table', description: '', viewer_is_present: false },
      { id: 5, name: 'Card Table', description: '', viewer_is_present: true },
    ],
  },
  'tavern-games/games/': { ...NOTHING_WAITING, count: 1, results: [{ id: 3, name: 'Bones' }] },
  'tavern-games/sessions/**': NOTHING_WAITING,
  'gm/guides/**': NOTHING_WAITING,
  'scenes/1/cast-list/': [
    {
      kind: 'npc',
      name: 'Old Marrow',
      roster_entry_id: null,
      persona_id: 30,
      thumbnail_url: '',
      played_by: 'GM',
      played_by_role: 'gm',
      loan_id: null,
      loan_status: null,
      tier: null,
      count: null,
      description: '',
      opponent_ids: [],
    },
  ],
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
// it here, so the tools that need its GM go. Staff keep Award.
const listedTools = (isActive: boolean, staff: boolean) =>
  [
    'gm_invoke_check',
    'call_for_check',
    'set_situation',
    'grant_item',
    'list_room_traps',
    ...(isActive || staff ? ['gm_award_progression'] : []),
    ...(isActive ? ['gm_apply_condition', 'summon_player', 'stage_prop', 'run_beat'] : []),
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
  position_nodes: [
    {
      id: 8,
      name: 'Center',
      kind: 'primary',
      elevation_anchor_id: null,
      layout_x: 0,
      layout_y: 0,
      rampart_element: null,
      rampart_integrity: null,
      rampart_max_integrity: null,
      rampart_crack_state: null,
    },
  ],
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

async function openTheScene(page: Page, isActive: () => boolean, staff = false): Promise<void> {
  await mockRestRoutes(page, { staff });
  for (const [path, json] of Object.entries(ANSWERS)) {
    await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
  }
  await page.route('**/api/scenes/1/', (route) => route.fulfill({ json: scene(isActive()) }));
  await page.route('**/api/actions/characters/*/available/**', (route) =>
    route.fulfill({ json: { ...NOTHING_WAITING, results: listedTools(isActive(), staff) } })
  );
  await reachReadySession(page);
  await page.getByRole('link', { name: /Evening in the courtyard/ }).click();
}

// Review evidence for #5993: the page of one scene, before and after it ends, as its GM sees it
// and as staff do.
for (const { who, staff, isActive } of [
  { who: 'a-gm', staff: false, isActive: true },
  { who: 'a-gm', staff: false, isActive: false },
  { who: 'staff', staff: true, isActive: true },
  { who: 'staff', staff: true, isActive: false },
]) {
  const name = `${who}-reads-${isActive ? 'a-running' : 'an-ended'}-scene`;
  test(name, async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 1800 });
    await openTheScene(page, () => isActive, staff);

    const tabs = page.getByTestId('gm-adjudication-panel').getByRole('tab');
    const endedTools = staff ? ['Award', 'Grant Item'] : ['Grant Item'];
    await expect(tabs).toHaveText(isActive ? EVERY_TOOL : endedTools);
    const shown = isActive ? 1 : 0;
    await expect(page.getByRole('button', { name: 'Start Encounter' })).toHaveCount(shown);
    await expect(page.getByRole('button', { name: 'Corner Table' })).toHaveCount(shown);
    await expect(page.getByRole('combobox', { name: 'Game to open' })).toHaveCount(shown);
    await expect(page.getByRole('button', { name: 'Open Speaker Line' })).toHaveCount(shown);
    await expect(page.getByTestId('tactical-map')).toHaveCount(shown);
    // The cast is for staff and GMs of a table, not for every player who may run this scene.
    await expect(page.getByText('Old Marrow')).toHaveCount(staff ? shown : 0);
    await page.screenshot({
      path: testInfo.outputPath(`${name}.png`),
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
