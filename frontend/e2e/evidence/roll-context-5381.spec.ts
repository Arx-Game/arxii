import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect, type Page, type Route } from '@playwright/test';
import {
  CHARACTER,
  mockRestRoutes,
  reachReadySession,
  type Connection,
} from '../support/gameHarness';

/**
 * Review evidence for #5381, demo screens 2 and 3, on the production bundle with every
 * `/api/**` call answered by fixtures shaped like the serializers and the socket mocked.
 *
 * Screen 2: a roll's set-up holds one Context menu with a thread pull, a goal, a like or a
 * struggle and one "Reverie" checkbox reading held/limit. It is shown here on the scene action
 * panel, where the Context of a targeted action opens once the target is chosen (the pull
 * needs the target), and on the composer with an action attached to a pose. What is expected
 * of the request comes from the server's fields (`pull {tier, thread_ids}`, `tag_goal_id`,
 * `tag_quirk_id`, `spend_reverie`).
 *
 * Screen 3: the pose while the target has not answered, as a bystander reads it (the
 * sentence the server writes in `pending_actions`, "<Actor> is trying to <act> <target>.",
 * with the player's aim after it when one was written, and no result), the prompt the
 * target answers, which shows that sentence, and then the same feed row as three kinds of
 * reader. The fixtures are the three payloads
 * `world.quirks.readers.check_context_payload` sends: nothing to another player, the tags and
 * the reverie to staff, and the same with the record's id to the roll's own player.
 *
 * The harness plays "Tehom", so the roll's own player is Tehom here where the demo names
 * Kathryn; the other two readers watch Kathryn's roll. Run it with an output folder of its
 * own, so the pictures of the other review specs are not cleared:
 * `pnpm exec playwright test e2e/evidence/roll-context-5381.spec.ts --output <a scratch folder>`.
 */
const here = path.dirname(fileURLToPath(import.meta.url));
const shot = (name: string) =>
  path.join(here, '..', '..', 'test-results', 'roll-context-5381', name);

const SIZES = [
  { width: 1366, height: 900 },
  { width: 390, height: 844 },
] as const;
const THEMES = ['light', 'dark'] as const;

const GOALS = {
  goals: [
    {
      id: 3,
      title: 'Win the summer tourney',
      description: '',
      ordinal: 1,
      points: 10,
      status: 'active',
      completed_at: null,
      updated_at: '2026-12-01T00:00:00Z',
    },
    {
      id: 4,
      title: 'Outshine her mother',
      description: '',
      ordinal: 2,
      points: 20,
      status: 'active',
      completed_at: null,
      updated_at: '2026-12-01T00:00:00Z',
    },
  ],
  points_used: 30,
  points_total: 30,
  points_remaining: 0,
  point_limit: 30,
};

const quirk = (id: number, kind: 'like' | 'struggle', name: string) => ({
  id,
  kind,
  name,
  description: '',
  status: 'active',
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
});
const QUIRKS = {
  quirks: [
    quirk(11, 'like', 'Risking herself'),
    quirk(12, 'like', 'A crowd watching'),
    quirk(13, 'struggle', 'Taking the bait'),
    quirk(14, 'struggle', 'Being told to wait'),
  ],
};

const INTIMIDATE = {
  backend: 'registry',
  display_name: 'Intimidate',
  description: '',
  check_card: {
    check_name: 'Intimidation',
    difficulty_word: 'Normal',
    rank_gap: 0,
    can_kill: false,
    results: [
      { success_level: 1, name: 'Success', chance_percent: 55, can_kill: false, outcomes: [] },
      { success_level: -1, name: 'Failure', chance_percent: 45, can_kill: false, outcomes: [] },
    ],
    modifiers: [],
  },
  prerequisite_met: true,
  prerequisite_reasons: [],
  check_type: { id: 1, name: 'Intimidation' },
  action_template: { id: 4, name: 'Intimidate', default_delivery: 'pose' },
  ref: {
    backend: 'registry',
    challenge_instance_id: null,
    approach_id: null,
    technique_id: null,
    registry_key: 'intimidate',
  },
  target_spec: {
    kind: 'persona',
    cardinality: 'single',
    filters: { in_same_scene: true, exclude_self: true, must_be_conscious: false },
  },
  enhancements: [],
  strain: null,
};

/** Calm, the action that talks a berserk character down (it was "Restore to Sense"). */
const CALM = {
  ...INTIMIDATE,
  display_name: 'Calm',
  check_card: { ...INTIMIDATE.check_card, check_name: 'Persuasion' },
  check_type: { id: 2, name: 'Persuasion' },
  action_template: { id: 9, name: 'Calm', default_delivery: 'pose' },
  ref: { ...INTIMIDATE.ref, registry_key: 'restore_sense' },
};

/** What the player says the action is for: the tail of the sentence the server writes. */
const AIM = 'into giving up the letter';

const SCENE = {
  id: 1,
  name: 'Evening in the courtyard',
  description: '',
  date_started: '2026-12-05T12:00:00Z',
  location: null,
  participants: [
    { id: CHARACTER.active_persona_id, name: CHARACTER.name },
    { id: 99, name: 'Ser Aldric' },
  ],
  is_active: true,
  is_owner: false,
  is_ephemeral: false,
};

/** One thread the character may pull on an action aimed at Ser Aldric. */
const THREAD = {
  id: 7,
  owner: CHARACTER.character_id,
  resonance: 1,
  resonance_name: 'Fury',
  resonances: [],
  target_kind: 'RELATIONSHIP_TRACK',
  target_trait_id: null,
  target_technique_id: null,
  name: 'Her rivalry with Ser Aldric',
  display_name: 'Her rivalry with Ser Aldric',
  description: '',
  level: 20,
  developed_points: 0,
  level_cap: 30,
  anchor_cap: 30,
  effective_cap: 30,
  retired_at: null,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

const PULL_PREVIEW = {
  resonance_cost: 1,
  anima_cost: 0,
  affordable: true,
  capped_intensity: false,
  resolved_effects: [],
  per_thread: [],
  burn: null,
  safe: null,
  power: null,
};

const TAGS = [
  { entry_kind: 'goal', id: 3, name: 'Win the summer tourney' },
  { entry_kind: 'struggle', id: 13, name: 'Taking the bait' },
];

/** Ser Aldric as the room's state lists him: with his persona, so the composer can address him. */
const SER_ALDRIC = {
  dbref: '#51',
  name: 'Ser Aldric',
  thumbnail_url: null,
  persona_id: 99,
  commands: [] as string[],
};

/** What this character may do to Ser Aldric: the persona menu's own scene actions. */
const ALDRIC_MENU = {
  persona_id: 99,
  description: '',
  is_self: false,
  scene_id: 1,
  viewer_persona_id: CHARACTER.active_persona_id,
  notice: '',
  items: [],
  groups: [],
  scene_actions: [INTIMIDATE],
  anima_ritual_available: false,
};

type Reader = 'bystander' | 'staff' | 'own';
/**
 * Whether the target has answered: before it, the feed holds the pose alone, with the
 * server's sentence under it (`pending-aim`: the sentence ends in the player's aim).
 */
type Stage = 'pending' | 'pending-aim' | 'answered';

/** The sentence the server composes; the page shows it as sent and builds none of it. */
const pendingLine = (actor: string, stage: Stage) =>
  stage === 'pending-aim'
    ? `${actor} is trying to intimidate Ser Aldric ${AIM}.`
    : `${actor} is trying to intimidate Ser Aldric.`;

/** The request as the target's prompt is sent it, with the initiator's aim. */
const INCOMING_REQUEST = {
  id: 6,
  scene: 1,
  initiator_persona: 55,
  initiator_name: 'Kathryn',
  target_persona: CHARACTER.active_persona_id,
  target_name: CHARACTER.name,
  action_key: 'intimidate',
  action_name: 'Intimidate',
  action_template: 4,
  technique: null,
  technique_name: null,
  delivery: '',
  status: 'pending',
  difficulty_choice: 'normal',
  result_interaction: null,
  action_interaction: null,
  strain_commitment: 0,
  combat_risk_level: null,
  combat_stakes: null,
  boon: null,
  resist_only: false,
  resist_check_name: null,
  ritual_partner_effect: '',
  check_card: null,
  aim: AIM,
  attempt_line: `Kathryn is trying to intimidate ${CHARACTER.name} ${AIM}.`,
  created_at: '2026-12-05T12:00:00Z',
  resolved_at: null,
};

/**
 * The pose and, once the target has answered, the result row of one tagged roll, as the
 * server sends them to `reader`. While it is pending the pose carries the server's sentence.
 */
function feedRows(reader: Reader, stage: Stage = 'answered') {
  const roller =
    reader === 'own'
      ? { id: CHARACTER.active_persona_id, name: CHARACTER.name }
      : { id: 55, name: 'Kathryn' };
  const when = (minutesAgo: number) => new Date(Date.now() - minutesAgo * 60_000).toISOString();
  const row = {
    persona: { ...roller, thumbnail_url: null },
    visibility: 'default',
    scene: 1,
    reactions: [],
    is_favorited: false,
    place: null,
    place_name: null,
    receiver_persona_ids: [],
    action_links: [],
    pose_kind: 'standard',
    endorsee_sheet_id: 40,
    endorsable_resonances: [],
    pose_endorsers: [],
    my_pose_endorsement: null,
    entry_endorsers: [],
    entry_endorsed_by_me: false,
    act_marks: [],
    pending_picks: [],
  };
  const context: Record<Reader, unknown> = {
    bystander: null,
    staff: { tagged_check_id: null, tags: TAGS, reverie_spent: true },
    own: { tagged_check_id: 91, tags: TAGS, reverie_spent: true },
  };
  const pose = `${roller.name} sets her cup down very carefully. "Say that again," she says, already standing.`;
  const poseRow = {
    ...row,
    id: 900,
    mode: 'pose',
    content: pose,
    line: pose,
    timestamp: when(10),
    target_persona_ids: [],
    check_lines: [],
    check_context: null,
    pending_actions:
      stage === 'answered'
        ? []
        : [
            {
              action_name: 'Intimidate',
              target_name: 'Ser Aldric',
              line: pendingLine(roller.name, stage),
            },
          ],
  };
  if (stage !== 'answered') return [poseRow];
  return [
    {
      ...row,
      id: 901,
      mode: 'action',
      content: `${roller.name} attempts to intimidate Ser Aldric: Failure`,
      timestamp: when(9),
      target_persona_ids: [99],
      check_lines: [
        {
          outcome_id: 31,
          roller_persona_id: roller.id,
          roller_name: roller.name,
          check_name: 'Intimidation',
          difficulty_word: 'Normal',
          rank_gap: 0,
          success_level: -1,
          success_level_name: 'Failure',
          outcome_label: '',
          can_kill: false,
          is_critical: false,
        },
      ],
      check_context: context[reader],
      pending_actions: [],
    },
    poseRow,
  ];
}

/**
 * Who reads a whisper that carries an action on the target. The server sends the target the
 * whisper with the sentence under it; a third player is not sent the row at all, so the
 * server's answer to them is an empty feed.
 */
type WhisperReader = 'target' | 'third';

function whisperRows(reader: WhisperReader) {
  if (reader === 'third') return [];
  const text = 'Say that again.';
  return [
    {
      id: 910,
      persona: { id: 55, name: 'Kathryn', thumbnail_url: null },
      visibility: 'default',
      scene: 1,
      reactions: [],
      is_favorited: false,
      place: null,
      place_name: null,
      receiver_persona_ids: [CHARACTER.active_persona_id],
      action_links: [],
      pose_kind: 'standard',
      endorsee_sheet_id: 40,
      endorsable_resonances: [],
      pose_endorsers: [],
      my_pose_endorsement: null,
      entry_endorsers: [],
      entry_endorsed_by_me: false,
      act_marks: [],
      pending_picks: [],
      mode: 'whisper',
      content: text,
      line: `Kathryn whispers, "${text}"`,
      timestamp: new Date(Date.now() - 5 * 60_000).toISOString(),
      target_persona_ids: [CHARACTER.active_persona_id],
      check_lines: [],
      check_context: null,
      pending_actions: [
        {
          action_name: 'Intimidate',
          target_name: CHARACTER.name,
          line: `Kathryn is trying to intimidate ${CHARACTER.name}.`,
        },
      ],
    },
  ];
}

interface Sent {
  /** The game socket's connection, for frames the page is sent after it is ready. */
  connections: Connection[];
  /** How many times the page has read the feed. */
  feedReads: number;
  actionRequests: Record<string, unknown>[];
  poses: Record<string, unknown>[];
  /** What the pull picker asked about: which threads apply to this action and target. */
  applicablePulls: Record<string, unknown>[];
}

/**
 * Reaches the scene on `/game` with the fixtures above, then sets the screen to `at`; records
 * what the page posts. The session is reached on a wide screen because the harness waits for
 * a status word the header hides on a phone.
 */
async function openScene(
  page: Page,
  theme: (typeof THEMES)[number],
  at: (typeof SIZES)[number],
  options: { reader?: Reader; stage?: Stage; incoming?: boolean; whisper?: WhisperReader } = {}
): Promise<Sent> {
  const sent: Sent = {
    connections: [],
    feedReads: 0,
    actionRequests: [],
    poses: [],
    applicablePulls: [],
  };
  await page.addInitScript((value) => window.localStorage.setItem('theme', value), theme);
  await mockRestRoutes(page, { staff: options.reader === 'staff' });
  await page.route('**/api/**', async (route: Route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    const method = route.request().method();
    if (p === `/api/actions/characters/${CHARACTER.character_id}/available/`) {
      await route.fulfill({
        json: { count: 2, next: null, previous: null, results: [INTIMIDATE, CALM] },
      });
    } else if (
      p ===
      `/api/actions/characters/${CHARACTER.character_id}/personas/${SER_ALDRIC.persona_id}/menu/`
    ) {
      await route.fulfill({ json: ALDRIC_MENU });
    } else if (p === `/api/actions/characters/${CHARACTER.character_id}/people-here/`) {
      // Who the character sees here, which the target pickers list (#5777).
      await route.fulfill({
        json: [{ persona_id: SER_ALDRIC.persona_id, name: SER_ALDRIC.name, thumbnail_url: null }],
      });
    } else if (p === '/api/scenes/1/') {
      await route.fulfill({ json: SCENE });
    } else if (p === '/api/goals/my-goals/') {
      await route.fulfill({ json: GOALS });
    } else if (p === '/api/quirks/my-quirks/') {
      await route.fulfill({ json: QUIRKS });
    } else if (p === '/api/quirks/reveries/') {
      await route.fulfill({ json: { held: 2, limit: 7 } });
    } else if (p === '/api/action-requests/castable-techniques/') {
      await route.fulfill({ json: [] });
    } else if (p === '/api/magic/threads/') {
      await route.fulfill({ json: { count: 1, next: null, previous: null, results: [THREAD] } });
    } else if (p === '/api/magic/applicable-pulls/') {
      // Who is asking travels as a header (#5643); the body holds only the action's context.
      sent.applicablePulls.push({
        ...(route.request().postDataJSON() as Record<string, unknown>),
        acting_character: route.request().headers()['x-character-id'],
      });
      await route.fulfill({
        json: [
          {
            thread_id: THREAD.id,
            applicable: true,
            inapplicable_reason: null,
            inapplicable_reason_label: null,
          },
        ],
      });
    } else if (p === '/api/magic/thread-pull-preview/') {
      await route.fulfill({ json: PULL_PREVIEW });
    } else if (p === '/api/magic/character-resonances/') {
      await route.fulfill({ json: [] });
    } else if (p === '/api/action-requests/' && method === 'POST') {
      sent.actionRequests.push(route.request().postDataJSON() as Record<string, unknown>);
      await route.fulfill({ json: { id: 5, status: 'pending' } });
    } else if (p === '/api/action-requests/') {
      // The requests waiting on this player's answer: one, for the prompt's picture.
      const results =
        options.incoming && url.searchParams.get('role') === 'incoming' ? [INCOMING_REQUEST] : [];
      await route.fulfill({
        json: { count: results.length, next: null, previous: null, results },
      });
    } else if (p === '/api/interactions/submit-pose/' && method === 'POST') {
      sent.poses.push(route.request().postDataJSON() as Record<string, unknown>);
      await route.fulfill({ json: { id: 950 } });
    } else if (p === '/api/interactions/' && url.searchParams.get('mode') === null) {
      sent.feedReads += 1;
      let results: unknown[] = [];
      if (options.whisper) results = whisperRows(options.whisper);
      else if (options.reader) results = feedRows(options.reader, options.stage);
      await route.fulfill({ json: { results, next: null } });
    } else {
      await route.fallback();
    }
  });
  await page.setViewportSize(SIZES[0]);
  sent.connections = await reachReadySession(page);
  await page.setViewportSize(at);
  return sent;
}

const panelOf = (page: Page) => page.locator('[data-radix-popper-content-wrapper] > *').first();

/**
 * A picture is of the resting state: every opening or closing animation of a popover has run
 * to its end. This waits on what the page shows (no finite animation still running inside a
 * popover), never on a clock.
 */
async function expectPopoversSettled(page: Page) {
  await expect
    .poll(() =>
      page.evaluate(
        () =>
          document.getAnimations().filter((animation) => {
            const effect = animation.effect as KeyframeEffect | null;
            const target = effect?.target;
            const endTime = effect?.getComputedTiming().endTime;
            return (
              target instanceof Element &&
              target.closest('[data-radix-popper-content-wrapper]') !== null &&
              animation.playState === 'running' &&
              typeof endTime === 'number' &&
              Number.isFinite(endTime)
            );
          }).length
      )
    )
    .toBe(0);
}

async function expectNoSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth
  );
  expect(overflow).toBeLessThanOrEqual(0);
}

test.describe('The Context of a roll and what the feed shows of it (#5381)', () => {
  for (const theme of THEMES) {
    for (const at of SIZES) {
      test(`${theme} at ${at.width}px: the scene action panel, its Context with a thread pull`, async ({
        page,
      }) => {
        const sent = await openScene(page, theme, at);

        // The owner's order: the action on the target first, then its Context.
        await page.locator('.play-action-fab button').first().click();
        await expect(panelOf(page).getByText('Actions', { exact: true })).toBeVisible();
        // The action that talks a berserk character down reads "Calm", never its old name.
        await expect(panelOf(page).getByRole('button', { name: /Calm/ })).toBeVisible();
        await expect(page.getByText('Restore to Sense')).toHaveCount(0);
        await panelOf(page)
          .getByRole('button', { name: /Intimidate/ })
          .click();
        // The target picker has finished opening before its picture is taken: it is open,
        // nothing in a popover is still animating, and it is fully opaque.
        const picker = page.locator('[data-radix-popper-content-wrapper] > *', {
          has: page.locator('p', { hasText: 'Select target' }),
        });
        await expect(picker).toBeVisible();
        await expect(picker).toHaveAttribute('data-state', 'open');
        await expect(picker.getByRole('button', { name: 'Ser Aldric' })).toBeVisible();
        await expectPopoversSettled(page);
        await expect(picker).toHaveCSS('opacity', '1');
        await page.screenshot({ path: shot(`panel-target-${theme}-${at.width}.png`) });
        await page.getByRole('button', { name: 'Ser Aldric' }).click();
        // Choosing the target sends nothing: the action's own card does.
        const panel = page.getByTestId('action-set-up');
        await expect(panel).toBeVisible();
        expect(sent.actionRequests).toHaveLength(0);
        await expect(panel.getByTestId('action-set-up-target')).toHaveText('Target: Ser Aldric');
        // One Context on the panel, already open, and it belongs to this action and target.
        await expect(panelOf(page).getByTestId('check-context')).toHaveCount(1);

        // The thread pull, in the "Thread" block the cast uses, asked about this target.
        await expect(panel.getByText('Thread', { exact: true })).toBeVisible();
        await expect(panel.getByText('Her rivalry with Ser Aldric')).toBeVisible();
        expect(sent.applicablePulls.at(-1)).toMatchObject({
          acting_character: String(CHARACTER.character_id),
          target_persona_id: 99,
          scene_id: 1,
          exclude_gift: true,
        });
        await panel.getByTestId(`tier-btn-${THREAD.id}-1`).click();
        await expect(panel.getByTestId(`tier-btn-${THREAD.id}-1`)).toHaveAttribute(
          'aria-checked',
          'true'
        );

        // One goal select, one quirk select under Likes and Struggles, one Reverie checkbox.
        const goal = panel.getByRole('combobox', { name: 'Goal' });
        await expect(goal.locator('option')).toHaveText([
          'None',
          '1. Win the summer tourney',
          '2. Outshine her mother',
        ]);
        const quirkSelect = panel.getByRole('combobox', { name: 'Quirk' });
        await expect(quirkSelect.locator('optgroup')).toHaveCount(2);
        expect(
          await quirkSelect
            .locator('optgroup')
            .evaluateAll((groups) => groups.map((group) => group.getAttribute('label')))
        ).toEqual(['Likes', 'Struggles']);
        await expect(panel.getByRole('checkbox', { name: 'Reverie' })).toHaveCount(1);
        await expect(panel.getByTestId('check-context-reveries')).toHaveText('2/7');
        // Effort sits in the same menu, and the actor sets no difficulty.
        await expect(panel.getByRole('combobox', { name: 'Effort level' })).toBeVisible();
        await expect(panel.getByLabel('Difficulty')).toHaveCount(0);

        await goal.selectOption({ label: '1. Win the summer tourney' });
        await quirkSelect.selectOption({ label: 'Taking the bait' });
        await panel.getByRole('checkbox', { name: 'Reverie' }).check();

        // A rule reaches the menu: it is a bordered box, and its selects are bordered too.
        const border = (testId: string) =>
          panel.getByTestId(testId).evaluate((el) => getComputedStyle(el).borderTopWidth);
        expect(await border('check-context')).toBe('1px');
        expect(await border('check-context-goal')).toBe('1px');

        // The panel stays inside the screen with the Context open.
        const box = await panelOf(page).boundingBox();
        expect(box).not.toBeNull();
        expect(box!.x).toBeGreaterThanOrEqual(0);
        expect(box!.x + box!.width).toBeLessThanOrEqual(at.width);
        expect(box!.y).toBeGreaterThanOrEqual(0);
        expect(box!.y + box!.height).toBeLessThanOrEqual(at.height);
        // The picker's "Show inapplicable" toggle stays inside the Context box.
        const contextBox = await panel.getByTestId('check-context').boundingBox();
        const toggleBox = await panel.getByText('Show inapplicable').boundingBox();
        expect(contextBox).not.toBeNull();
        expect(toggleBox).not.toBeNull();
        expect(toggleBox!.x + toggleBox!.width).toBeLessThanOrEqual(
          contextBox!.x + contextBox!.width
        );
        await expectNoSidewaysScroll(page);
        await expectPopoversSettled(page);
        await page.screenshot({ path: shot(`panel-context-${theme}-${at.width}.png`) });

        // What the action is for: one short optional line in the same card, with no label.
        const aim = panel.getByTestId('action-aim');
        await expect(aim).toHaveAttribute('maxlength', '120');
        await expect(aim).toHaveValue('');
        await aim.fill(AIM);
        const withAim = await panelOf(page).boundingBox();
        expect(withAim!.x).toBeGreaterThanOrEqual(0);
        expect(withAim!.x + withAim!.width).toBeLessThanOrEqual(at.width);
        await expectNoSidewaysScroll(page);
        await aim.scrollIntoViewIfNeeded();
        await page.screenshot({ path: shot(`panel-aim-${theme}-${at.width}.png`) });

        // The card's own button sends it, with the pull, the three fields and the aim.
        await panel.getByRole('button', { name: 'Intimidate', exact: true }).click();
        await expect.poll(() => sent.actionRequests.length).toBe(1);
        expect(sent.actionRequests[0]).toMatchObject({
          scene: 1,
          action_key: 'intimidate',
          target_persona: 99,
          pull: { tier: 1, thread_ids: [THREAD.id] },
          tag_goal_id: 3,
          tag_quirk_id: 13,
          spend_reverie: true,
          aim: AIM,
        });
      });

      test(`${theme} at ${at.width}px: an action attached to a pose, with Context open`, async ({
        page,
      }) => {
        const sent = await openScene(page, theme, at);

        await page.getByRole('button', { name: 'Attach action' }).click();
        await page.getByRole('button', { name: 'Intimidate' }).click();
        // An action on a person asks who it is for before it is attached (#5777).
        await page.getByRole('button', { name: 'Ser Aldric' }).click();
        await expect(page.getByRole('button', { name: 'Detach action' })).toContainText(
          'Ser Aldric'
        );
        const composer = page.locator('.play-composer-safe');
        // The draft is the composer's one textarea; the Context has inputs of its own.
        await composer
          .locator('textarea')
          .fill('sets her cup down very carefully. "Say that again," she says, already standing.');
        // An action on someone opens the Context by itself (#5381), so nothing is clicked here.
        await composer
          .getByRole('combobox', { name: 'Goal' })
          .selectOption({ label: '1. Win the summer tourney' });
        await composer
          .getByRole('combobox', { name: 'Quirk' })
          .selectOption({ label: 'Taking the bait' });
        // With a roll attached the reverie is offered; a pose alone has none.
        await composer.getByRole('checkbox', { name: 'Reverie' }).check();
        await expect(composer.getByTestId('check-context-reveries')).toHaveText('2/7');
        await expectNoSidewaysScroll(page);
        // The floating actions button stands over the composer's right end on a phone. The
        // chevron that folds the Context and the reverie count at the end of its last row
        // are drawn clear of it at every width.
        const fab = await page.locator('.play-action-fab button').first().boundingBox();
        expect(fab).not.toBeNull();
        for (const part of [
          composer.locator('.check-context-toggle svg'),
          composer.getByTestId('check-context-reveries'),
        ]) {
          const box = await part.boundingBox();
          expect(box).not.toBeNull();
          if (fab && box) {
            const apart =
              box.x + box.width <= fab.x ||
              fab.x + fab.width <= box.x ||
              box.y + box.height <= fab.y ||
              fab.y + fab.height <= box.y;
            expect(apart).toBe(true);
          }
        }
        await page.screenshot({ path: shot(`composer-context-${theme}-${at.width}.png`) });

        await composer.locator('textarea').press('Enter');
        await expect.poll(() => sent.poses.length).toBe(1);
        await expect.poll(() => sent.actionRequests.length).toBe(1);
        // The roll is recorded once: the three fields go with the action, none with the pose.
        expect(sent.poses[0]).not.toHaveProperty('tag_goal_id');
        expect(sent.poses[0]).not.toHaveProperty('tag_quirk_id');
        expect(sent.actionRequests[0]).toMatchObject({
          action_key: 'intimidate',
          tag_goal_id: 3,
          tag_quirk_id: 13,
          spend_reverie: true,
        });
        // The action names the pose it was sent with, so the server stores the two together
        // and the pose's readers read that the action is being tried.
        expect(sent.actionRequests[0].interaction_request_id).toBe(sent.poses[0].client_request_id);
      });

      test(`${theme} at ${at.width}px: the pose while the target has not answered, as a bystander`, async ({
        page,
      }) => {
        await openScene(page, theme, at, { reader: 'bystander', stage: 'pending' });

        // The owner's ruling: the scene sees that she is trying it, and no result.
        const line = page.getByTestId('pending-action-line');
        await expect(line).toHaveCount(1, { timeout: 15000 });
        await expect(line).toHaveText('Kathryn is trying to intimidate Ser Aldric.');
        await expect(page.getByTestId('check-line')).toHaveCount(0);
        await expect(page.getByTestId('check-context-chips')).toHaveCount(0);
        await expect(page.getByText(/Goal:|Struggle:|Reverie|Failure|Success/)).toHaveCount(0);
        // The line sits under the pose it was made with.
        const body = page.getByTestId('pose-body').first();
        const bodyBox = await body.boundingBox();
        const lineBox = await line.boundingBox();
        expect(lineBox!.y).toBeGreaterThanOrEqual(bodyBox!.y + bodyBox!.height - 1);
        // A rule reaches the line: it is set apart from the pose's own text.
        expect(await line.evaluate((el) => getComputedStyle(el).fontStyle)).toBe('italic');
        await expectNoSidewaysScroll(page);
        await line.scrollIntoViewIfNeeded();
        await page.screenshot({ path: shot(`feed-pending-bystander-${theme}-${at.width}.png`) });
      });

      test(`${theme} at ${at.width}px: the pending line with the player's aim, as a bystander`, async ({
        page,
      }) => {
        await openScene(page, theme, at, { reader: 'bystander', stage: 'pending-aim' });

        // The sentence is the server's, aim and all; the page shows it as sent.
        const line = page.getByTestId('pending-action-line');
        await expect(line).toHaveCount(1, { timeout: 15000 });
        await expect(line).toHaveText(`Kathryn is trying to intimidate Ser Aldric ${AIM}.`);
        await expect(page.getByTestId('check-line')).toHaveCount(0);
        await expect(page.getByText(/Goal:|Struggle:|Reverie|Failure|Success/)).toHaveCount(0);
        await expectNoSidewaysScroll(page);
        await line.scrollIntoViewIfNeeded();
        await page.screenshot({
          path: shot(`feed-pending-aim-bystander-${theme}-${at.width}.png`),
        });
      });

      test(`${theme} at ${at.width}px: the same feed row as three kinds of reader`, async ({
        browser,
      }) => {
        const colours: Record<string, string> = {};
        for (const reader of ['bystander', 'staff', 'own'] as const) {
          const context = await browser.newContext({ hasTouch: true });
          const page = await context.newPage();
          await openScene(page, theme, at, { reader });

          const line = page.getByTestId('check-line');
          await expect(line).toHaveCount(1, { timeout: 15000 });
          // Everyone reads the result, and the "is trying" line is gone.
          await expect(line).toContainText('Intimidation');
          await expect(line).toContainText('Failure');
          await expect(page.getByTestId('pending-action-line')).toHaveCount(0);
          const chips = page.getByTestId('check-context-chips');
          if (reader === 'bystander') {
            // Another player reads the result alone: no tag, no reverie mark.
            await expect(chips).toHaveCount(0);
            await expect(page.getByText(/Goal:|Struggle:/)).toHaveCount(0);
          } else {
            await expect(chips.getByTestId('check-context-tag-goal')).toHaveText(
              'Goal: Win the summer tourney'
            );
            await expect(chips.getByTestId('check-context-tag-struggle')).toHaveText(
              'Struggle: Taking the bait'
            );
            const reverie = chips.getByTestId('check-context-reverie-spent');
            await expect(reverie).toHaveText('Reverie');
            // A rule reaches the chips: the reverie mark is not the colour of a tag.
            colours[reader] = await reverie.evaluate((el) => getComputedStyle(el).color);
            const tagColour = await chips
              .getByTestId('check-context-tag-goal')
              .evaluate((el) => getComputedStyle(el).color);
            expect(colours[reader]).not.toBe(tagColour);
            // The chips sit on the row of the roll, at the height of its result or under it.
            const lineBox = await line.boundingBox();
            const chipBox = await chips.boundingBox();
            expect(chipBox!.y).toBeGreaterThanOrEqual(lineBox!.y - 1);
          }
          await expectNoSidewaysScroll(page);
          await line.scrollIntoViewIfNeeded();
          await page.screenshot({ path: shot(`feed-${reader}-${theme}-${at.width}.png`) });
          await context.close();
        }
      });
    }
  }

  // An action on a person, attached to a whisper to them: the composer's Context holds the
  // thread pull and the aim, as the action panel's set-up card does.
  for (const at of SIZES) {
    test(`light at ${at.width}px: a whisper with an action on its target, Context open with aim and pull`, async ({
      page,
    }) => {
      const sent = await openScene(page, 'light', at);
      const [connection] = sent.connections;
      // The room lists Ser Aldric with his persona, and he has whispered to this character,
      // so the rail offers the whisper and the composer is addressed to him.
      connection.route.send(
        JSON.stringify([
          'room_state',
          [],
          {
            room: {
              dbref: '#2',
              name: 'Quiet courtyard',
              description: 'Rain rests on the stones.',
            },
            // The harness's Nyx has the persona id these fixtures give Ser Aldric.
            characters: [SER_ALDRIC],
            objects: [],
            exits: [],
            scene: {
              id: 1,
              name: 'Evening in the courtyard',
              description: '',
              is_owner: false,
              has_unseen_observer: false,
            },
          },
        ])
      );
      connection.route.send(
        JSON.stringify([
          'interaction',
          [],
          {
            id: 920,
            timestamp: new Date().toISOString(),
            scene_id: 1,
            place_id: null,
            place_name: null,
            receiver_persona_ids: [CHARACTER.active_persona_id],
            target_persona_ids: [],
            persona: { id: 99, name: 'Ser Aldric', thumbnail_url: '' },
            content: 'A word, if you have a moment.',
            line: 'Ser Aldric whispers, "A word, if you have a moment."',
            mode: 'whisper',
          },
        ])
      );
      const rail = page.getByRole('complementary', { name: 'Conversations' });
      const row = rail.getByRole('button', { name: /^Ser Aldric\s+whisper/ });
      const panes = page.getByRole('navigation', { name: 'Play panes' });
      if (at.width < 960) await panes.getByRole('button', { name: 'Conversations' }).click();
      await row.click();
      if (at.width < 960) await panes.getByRole('button', { name: 'Story' }).click();
      await expect(page.getByText('Whisper to Ser Aldric', { exact: true }).first()).toBeVisible();

      await page.getByRole('button', { name: 'Attach action' }).click();
      // The server's own list of what may be done to him, under his name.
      const onHim = page.getByRole('group', { name: 'Ser Aldric' });
      await onHim.getByRole('button', { name: /Intimidate/ }).click();
      await expect(page.getByRole('button', { name: 'Detach action' })).toContainText('Ser Aldric');
      const composer = page.locator('.play-composer-safe');
      // An action on someone opens the Context by itself, so nothing is clicked here.

      // The aim and the thread pull are in the Context, asked about this target.
      await expect(composer.getByText('Her rivalry with Ser Aldric')).toBeVisible();
      expect(sent.applicablePulls.at(-1)).toMatchObject({
        acting_character: String(CHARACTER.character_id),
        target_persona_id: 99,
        scene_id: 1,
      });
      await composer.getByTestId(`tier-btn-${THREAD.id}-1`).click();
      await expect(composer.getByTestId(`tier-btn-${THREAD.id}-1`)).toHaveAttribute(
        'aria-checked',
        'true'
      );
      const aim = composer.getByTestId('action-aim');
      await aim.fill(AIM);
      await expect(aim).toHaveValue(AIM);
      await expectNoSidewaysScroll(page);
      await aim.scrollIntoViewIfNeeded();
      await page.screenshot({ path: shot(`composer-target-context-light-${at.width}.png`) });
    });

    for (const reader of ['target', 'third'] as const) {
      test(`light at ${at.width}px: a whisper carrying an action, as ${
        reader === 'target' ? 'its target' : 'a third player'
      } reads it`, async ({ page }) => {
        const sent = await openScene(page, 'light', at, { whisper: reader });
        await expect.poll(() => sent.feedReads).toBeGreaterThan(0);
        if (reader === 'target') {
          // The target reads the whisper and that Kathryn is trying the action on them; the
          // sentence is the server's, and there is no result yet.
          const line = page.getByTestId('pending-action-line');
          await expect(line).toHaveCount(1, { timeout: 15000 });
          await expect(line).toHaveText(`Kathryn is trying to intimidate ${CHARACTER.name}.`);
          await expect(page.getByText('Say that again.')).toBeVisible();
          await expect(page.getByTestId('check-line')).toHaveCount(0);
          await line.scrollIntoViewIfNeeded();
        } else {
          // A third player is not sent the row: nothing of the whisper or the action is on
          // their page.
          await expect(page.getByText('No poses yet.')).toBeVisible();
          await expect(page.getByTestId('pending-action-line')).toHaveCount(0);
          await expect(page.getByText(/Say that again|trying to intimidate/)).toHaveCount(0);
        }
        await expectNoSidewaysScroll(page);
        await page.screenshot({ path: shot(`feed-whisper-${reader}-light-${at.width}.png`) });
      });
    }
  }

  test("light at 1366px: the target's prompt shows what the action is for", async ({ page }) => {
    await openScene(page, 'light', SIZES[0], { incoming: true });

    // Where the target decides the difficulty or refuses, they read the server's sentence.
    const sentence = page.getByTestId('consent-attempt-line');
    await expect(sentence).toHaveCount(1, { timeout: 15000 });
    await expect(sentence).toHaveText(`Kathryn is trying to intimidate ${CHARACTER.name} ${AIM}.`);
    const actions = page.getByTestId('consent-actions');
    await expect(actions).toBeVisible();
    // The notice of the same request has finished sliding in before the picture is taken.
    const notice = page.locator('[data-sonner-toast]', { hasText: 'Consent request' });
    await expect(notice).toBeVisible();
    await expect(notice).toHaveCSS('opacity', '1');
    await expect.poll(() => notice.evaluate((el) => el.getAnimations().length)).toBe(0);
    await expectNoSidewaysScroll(page);
    await sentence.scrollIntoViewIfNeeded();
    await page.screenshot({ path: shot('prompt-aim-light-1366.png') });
  });
});
