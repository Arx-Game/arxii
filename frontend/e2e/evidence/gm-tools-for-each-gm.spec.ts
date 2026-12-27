import { expect, test, type Page } from '@playwright/test';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5996: the GM tools of one running scene, as three people see them,
 * without a fight and in one. The lists are the ones `test_running_an_encounter_journeys` reads
 * from the server for them.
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
const SENIOR = ['gm_invoke_check', ...JUNIOR];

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
  { name: 'senior-gm', keys: SENIOR, tabs: ['Call Check', ...JUNIOR_TABS] },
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

const FIGHT = {
  id: 77,
  scene: 1,
  room: null,
  encounter_type: 'party_combat',
  status: 'between_rounds',
  outcome: '',
  completed_at: null,
  round_number: 1,
  risk_level: 'moderate',
  stakes_level: 'local',
  pace_mode: 'ready',
  pace_timer_minutes: 10,
  is_paused: false,
  round_started_at: null,
  created_at: '2026-12-24T11:50:00Z',
  participant_count: 0,
  opponent_count: 0,
  participants: [],
  opponents: [],
  current_round_actions: [],
  surge_beats: [],
  is_participant: false,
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
  position_nodes: [],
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
  'combat/77/available_combos/': [],
  'combat/escalation-curves/**': NOTHING,
  'magic/applicable-pulls/': [],
  'checks/consequence-outcomes/**': NOTHING,
  'items/inventory/**': NOTHING,
  'magic/character-anima/**': NOTHING,
  'magic/threads/**': NOTHING,
  'magic/audere/pending/': NOTHING,
  'magic/audere-majora/pending/': NOTHING,
};

const entry = (registry_key: string, display_name = registry_key) => ({
  backend: 'registry',
  display_name,
  description: '',
  ref: { backend: 'registry', registry_key },
  prerequisite_met: true,
  prerequisite_reasons: [],
  check_card: null,
  target_spec: null,
  enhancements: [],
});

/** What the server answers this viewer now. A test changes it while the page is open. */
interface Answer {
  keys: string[];
  /** The fight in the scene: this viewer runs it, somebody else does, or there is none. */
  fight?: 'mine' | 'theirs';
}

async function openTheScene(page: Page, answer: Answer): Promise<void> {
  await page.setViewportSize({ width: 1280, height: 1400 });
  await mockRestRoutes(page);
  for (const [path, json] of Object.entries(ANSWERS)) {
    await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
  }
  const fight = () => ({ ...FIGHT, is_gm: answer.fight === 'mine' });
  await page.route('**/api/combat/77/', (route) => route.fulfill({ json: fight() }));
  await page.route(/\/api\/combat\/\?/, (route) =>
    route.fulfill({ json: { ...NOTHING, results: answer.fight ? [fight()] : [] } })
  );
  let listed = false;
  await page.route('**/api/actions/characters/*/available/**', async (route) => {
    const results = [entry('intimidate', 'Intimidate'), ...answer.keys.map((key) => entry(key))];
    await route.fulfill({ json: { ...NOTHING, results } });
    listed = true;
  });
  await reachReadySession(page);
  await page.getByRole('link', { name: /Evening in the courtyard/ }).click();
  await expect.poll(() => listed).toBe(true);
}

const shot = (name: string) => ({
  path: test.info().outputPath(`${name}.png`),
  animations: 'disabled' as const,
});

for (const viewer of VIEWERS) {
  test(`the GM tools for ${viewer.name}`, async ({ page }) => {
    await openTheScene(page, { keys: viewer.keys });

    await expect(page.getByRole('button', { name: 'Start Encounter' })).toBeVisible();
    const panel = page.getByTestId('gm-adjudication-panel');
    await expect(panel).toHaveCount(viewer.tabs.length ? 1 : 0);
    await expect(panel.getByRole('tab')).toHaveText(viewer.tabs);
    await page.screenshot(shot(viewer.name));
  });
}

test('the player who started the scene has no GM tab in its fight', async ({ page }) => {
  await openTheScene(page, { keys: [], fight: 'theirs' });

  const rail = page.getByTestId('combat-rail');
  await expect(rail).toContainText('Round 1');
  await expect(rail.getByTestId('rail-tab-gm')).toHaveCount(0);
  await expect(page.getByTestId('gm-adjudication-panel')).toHaveCount(0);
  await page.screenshot(shot('started-the-scene-in-a-fight'));
});

test('a fight that starts brings its tools to an open page', async ({ page }) => {
  test.setTimeout(60_000);
  const answer: Answer = { keys: SENIOR };
  await openTheScene(page, answer);
  await expect(page.getByTestId('gm-adjudication-panel').getByRole('tab')).toHaveCount(10);

  answer.keys = [...SENIOR, 'gm_trigger_dramatic_beat'];
  answer.fight = 'mine';
  // Nothing is pressed: the page reads both again by itself.
  await page.getByTestId('rail-tab-gm').click({ timeout: 25_000 });
  await expect(page.getByTestId('combat-rail').getByTestId('gm-adjudication-panel')).toContainText(
    'Dramatic Beat',
    { timeout: 15_000 }
  );
  await page.screenshot(shot('a-fight-starts'));
});

test('the general actions menu lists none of the GM tools', async ({ page }) => {
  await openTheScene(page, { keys: SENIOR });

  await page.locator('.play-action-fab button').click();
  await expect(page.getByRole('heading', { name: 'Actions', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Intimidate' })).toBeVisible();
  for (const key of SENIOR) await expect(page.getByText(key, { exact: true })).toHaveCount(0);
  await page.screenshot(shot('general-actions-menu'));
});
