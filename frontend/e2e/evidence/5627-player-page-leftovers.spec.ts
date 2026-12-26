import { expect, test, type Page, type TestInfo } from '@playwright/test';

import type { components } from '../../src/generated/api';
import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { ENTRY_ID, SHEET_ID, listOf, open as openSheet } from '../support/sheetHarness';

/**
 * The player pages of the #5627 leftovers: labels in ordinary case, and no middle dot between
 * facts. Every `/api/**` call is answered here with made-up rows.
 */

type Schemas = components['schemas'];

const pageOf = <T>(results: T[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

async function picture(page: Page, info: TestInfo, name: string) {
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: info.outputPath(`${name}.png`),
    fullPage: true,
    animations: 'disabled',
  });
}

/** Answers one path, over whatever the harness answers. */
async function answer(page: Page, pathname: string, json: unknown) {
  await page.route(
    (url) => url.pathname === pathname,
    (route) => route.fulfill({ json })
  );
}

test('01 the mission journal', async ({ page }, info) => {
  const entry: Schemas['JournalEntry'] = {
    instance_id: 1,
    template_name: 'A made-up errand',
    status: 'active',
    current_node_key: 'start',
    is_contract_holder: true,
    deeds: [{ node_key: 'gate', outcome_name: 'Success' } as Schemas['JournalDeed']],
    summary: 'A made-up summary.',
    epilogue: '',
    current_node_flavor: 'The gate is shut.',
    compass_rooms: ['Lantern Row Inn', 'Merchants Guildhall'],
    compass_anywhere: false,
    pending_invites: [],
    participant_count: 1,
    tale: null,
    can_tell_tale: true,
    last_unseen_count: 0,
  };
  await mockRestRoutes(page, { availableCharacters: [CHARACTER] });
  await answer(page, '/api/missions/journal/', pageOf([entry]));
  await answer(page, '/api/missions/journal/pending-invites/', []);
  await answer(page, '/api/missions/journal/opportunities/', {
    here: [],
    nearby: [],
    your_organizations: [],
  });
  await page.goto('/missions/journal');
  await expect
    .soft(page.getByTestId('journal-compass'))
    .toHaveText('Where: Lantern Row Inn, Merchants Guildhall');
  await expect
    .soft(page.getByRole('heading', { name: 'Active stories' }))
    .toHaveCSS('text-transform', 'none');
  await picture(page, info, '01-journal');
});

test("02 a table's bulletin", async ({ page }, info) => {
  const table = {
    id: 5,
    gm: 2,
    gm_username: 'Hobb',
    name: 'A made-up table',
    description: '',
    status: 'active',
    created_at: '2026-12-01T12:00:00Z',
    archived_at: null,
    member_count: 3,
    story_count: 0,
    viewer_role: 'member',
    viewer_memberships: [],
  };
  const post = {
    id: 1,
    table: 5,
    story: null,
    author_persona: 7,
    author_persona_name: 'Nyx',
    title: 'Next session',
    body: 'We meet at the harbor.',
    allow_replies: true,
    created_at: '2026-12-20T12:00:00Z',
    updated_at: '2026-12-21T12:00:00Z',
    replies: [],
  };
  await mockRestRoutes(page);
  await answer(page, '/api/gm/tables/5/', table);
  await answer(page, '/api/table-bulletin-posts/', pageOf([post]));
  await answer(page, '/api/stories/', pageOf([]));
  await page.goto('/tables/5');
  await page.getByRole('tab', { name: 'Bulletin' }).click();
  await expect.soft(page.getByText('(edited)')).toBeVisible();
  await expect.soft(page.locator('body')).not.toContainText('·');
  await picture(page, info, '02-bulletin');
});

/** A mission in two places, with one option that rolls and may be helped by a god's favor. */
async function missionInTheTray(page: Page) {
  const entry: Schemas['JournalEntry'] = {
    instance_id: 7,
    template_name: 'A made-up errand',
    status: 'active',
    current_node_key: 'start',
    is_contract_holder: true,
    deeds: [],
    summary: 'A made-up summary.',
    epilogue: '',
    current_node_flavor: 'The gate is shut.',
    compass_rooms: ['Lantern Row Inn', 'Merchants Guildhall'],
    compass_anywhere: false,
    pending_invites: [],
    participant_count: 1,
    tale: null,
    can_tell_tale: false,
    last_unseen_count: 0,
  };
  const beat: Schemas['BeatView'] = {
    instance_id: 7,
    template_name: 'A made-up errand',
    node_key: 'start',
    flavor_text: 'The gate is shut.',
    options: [
      {
        option_id: 31,
        approach_id: null,
        label: 'Look over the gate',
        kind: 'check',
        check_type_name: 'Investigation',
        base_risk: 3,
        reasons: [],
        rolls_check: true,
        feeds: [],
        check_card: null,
      },
    ],
    is_paused: false,
    track: null,
  };
  const invocation = {
    beings: [
      {
        being_id: 5,
        being_name: 'The Lamp',
        favor: 44,
        can_invoke: true,
        refusal: '',
        uses_left: 3,
        uses_per_week: 3,
        check_card: {
          check_name: 'Invocation',
          difficulty_word: 'Easy',
          rank_gap: 1,
          can_kill: false,
          results: [],
          modifiers: [],
        },
        eased_by: [],
        worn: null,
      },
    ],
    bonuses: [
      { outcome_name: 'Critical Success', success_level: 2, has_bonus: true, size: 'Large' },
      { outcome_name: 'Success', success_level: 1, has_bonus: true, size: 'Moderate' },
      { outcome_name: 'Failure', success_level: -1, has_bonus: false, size: '' },
    ],
  };
  // Later routes win, so these stand over the harness's own.
  await mockRestRoutes(page);
  await answer(page, '/api/missions/journal/', pageOf([entry]));
  await answer(page, '/api/missions/journal/7/beat/', beat);
  await answer(page, '/api/worship/beings/invocation-options/', invocation);
  await answer(page, '/api/goals/my-goals/', {
    goals: [
      {
        id: 3,
        domain: 1,
        domain_name: 'Standing',
        title: 'Win the summer tourney',
        status: 'active',
        ordinal: 1,
        points: 10,
        notes: '',
      },
    ],
    points_used: 10,
    points_total: 30,
    points_remaining: 20,
    point_limit: 30,
  });
  await answer(page, '/api/quirks/my-quirks/', { quirks: [] });
  await answer(page, '/api/quirks/reveries/', { held: 1, limit: 3 });
  await reachReadySession(page, { scene: false });
  await page.getByTestId('actions-fold').getByRole('button', { name: 'Stories' }).click();
}

test('03 the story tray, a mission option and the check context', async ({ page }, info) => {
  await missionInTheTray(page);
  const row = page.getByTestId('story-row-7');
  await expect
    .soft(row.getByTestId('story-compass'))
    .toHaveText('Lantern Row Inn, Merchants Guildhall');
  await picture(page, info, '03-story-tray');

  await row.getByRole('button', { name: 'A made-up errand' }).click();
  const option = row.getByTestId('beat-option');
  await expect.soft(option).toContainText('Investigation risk 3');
  await expect.soft(option).not.toContainText('·');
  const context = row.getByRole('button', { name: 'Context' });
  await expect.soft(context).toHaveCSS('text-transform', 'none');
  await context.click();
  await expect.soft(row.getByTestId('check-context-goal')).toBeVisible();
  await picture(page, info, '04-mission-option-and-context');

  await option.getByTestId('call-on-favor').click();
  const favor = page.getByTestId('call-on-favor-dialog');
  await expect
    .soft(favor.getByTestId('invocation-bonuses'))
    .toHaveText('Critical Success: Large bonus, Success: Moderate bonus, Failure: none');
  await picture(page, info, '05-call-on-favor');
});

test('06 a story page', async ({ page }, info) => {
  const story = {
    id: 4,
    title: 'A made-up story',
    owner: 'character',
    character_sheet: SHEET_ID,
    tenure_id: null,
    primary_table: null,
    can_send_ooc: false,
    progress: null,
  };
  const active = {
    story_id: 4,
    story_title: 'A made-up story',
    owner: 'character',
    current_episode_id: 12,
    current_episode_title: 'The shut gate',
    chapter_title: 'Arrival',
    status: 'waiting_on_beats',
    status_label: 'Waiting on beats',
    progress_status: 'active',
    chapter_order: 1,
    episode_order: 2,
    open_session_request_id: null,
    scheduled_event_id: null,
    scheduled_real_time: null,
  };
  await openSheet(page, '/stories/4', {
    '/api/stories/4/': story,
    '/api/stories/my-active/': {
      character_stories: [active],
      group_stories: [],
      global_stories: [],
    },
    '/api/episodes/12/': { id: 12, title: 'The shut gate', description: 'A made-up episode.' },
    '/api/beats/': listOf([
      {
        id: 1,
        predicate_type: 'gm_marked',
        player_hint: 'Find a way past the gate.',
        outcome: 'unsatisfied',
        can_mark: false,
        deadline: null,
      },
    ]),
    '/api/stories/4/log/': { entries: [] },
    '/api/narrative/story-mutes/': listOf([]),
  });
  await expect.soft(page.getByText('Chapter 1: Arrival Episode 2: The shut gate')).toBeVisible();
  await expect
    .soft(page.getByRole('heading', { name: 'Beats' }))
    .toHaveCSS('text-transform', 'none');
  await expect.soft(page.getByText('Find a way past the gate.')).toBeVisible();
  await expect.soft(page.getByText('This part did not load.')).toHaveCount(0);
  await picture(page, info, '06-story-page');
});

test('07 the worship pledge and a vision', async ({ page }, info) => {
  const card: Schemas['PledgeCard'] = {
    id: 1,
    character_sheet: SHEET_ID,
    pledge: {
      id: 3,
      being: 8,
      being_name: 'The Lamp',
      name: 'The Long Watch',
      description: 'Keep a light burning.',
      favor_target: 20,
      span_weeks: 2,
      closing_rite_name: 'Rite of the Wick',
      pact_offer: null,
    },
    state: 'open',
    progress: 8,
    target: 20,
    time_limit: '2027-01-09T12:00:00Z',
    close_attempts: 0,
    retry_available: false,
    favor: 8,
    credits: [],
    terms: {
      being_id: 8,
      being_name: 'The Lamp',
      rate: { base: 100, chosen_bonus: 100, modifiers: 0, worn_bonus: 0, total: 200 },
      lines: [],
      weekly_deed_cap: 8,
    },
    requests: [],
  };
  await openSheet(page, `/characters/${ENTRY_ID}`, {
    '/api/worship/pledge-cards/': [card],
    '/api/worship/visions/': [
      {
        id: 2,
        being_name: 'The Lamp',
        body: 'A light moves along the shore.',
        sent_at: '2026-12-20T12:00:00Z',
        clue_name: '',
        follow_up_footnote: '',
        condition_names: [],
        episode_title: '',
      },
    ],
  });
  const pledge = page.getByTestId('pledge-card');
  await expect.soft(pledge).toContainText('200% Chosen');
  await expect.soft(pledge).not.toContainText('·');
  const vision = page.getByTestId('vision-card');
  await expect
    .soft(vision.getByText('Vision', { exact: true }))
    .toHaveCSS('text-transform', 'none');
  await expect.soft(vision).toContainText('A light moves along the shore.');
  await picture(page, info, '07-pledge-and-vision');
});

test("08 an entry's uses and journal on the sheet", async ({ page }, info) => {
  const stamps = { created_at: '2026-12-01T12:00:00Z', updated_at: '2026-12-01T12:00:00Z' };
  const quirk = {
    id: 13,
    kind: 'struggle',
    name: 'Taking the bait',
    description: 'A made-up struggle.',
    status: 'active',
    visibility: 'private',
    is_shareable: false,
    public_reach: '',
    secret_level: null,
    ...stamps,
  };
  const use = {
    id: 1,
    created_at: '2026-12-10T12:00:00Z',
    scene_id: 8,
    scene_name: 'The Gilded Hart',
    check_name: 'Intimidation',
    outcome_name: 'Failure',
    success_level: -1,
    goal: 3,
    goal_title: 'Win the summer tourney',
    quirk: 13,
    quirk_name: 'Taking the bait',
    note: 'A made-up note.',
  };
  await openSheet(page, `/characters/${ENTRY_ID}`, {
    '/api/quirks/my-quirks/': { quirks: [quirk] },
    '/api/quirks/tagged-checks/': listOf([use]),
    '/api/quirks/journals/': listOf([
      {
        id: 1,
        title: 'The bell tower',
        content: 'A made-up entry.',
        is_public: true,
        xp_awarded: 1,
        created_at: '2026-12-11T12:00:00Z',
      },
    ]),
  });
  await page.getByRole('button', { name: 'Taking the bait' }).click();
  const uses = page.getByRole('list', { name: 'Record' });
  await expect
    .soft(uses)
    .toContainText('The Gilded Hart Intimidation: Failure with the goal Win the summer tourney');
  await expect.soft(uses).not.toContainText('·');
  const journal = page.getByRole('list', { name: 'Journal' });
  await expect.soft(journal).toContainText('The bell tower Public 1 XP');
  await expect.soft(journal).not.toContainText('·');
  await picture(page, info, '08-sheet-uses-and-journal');
});

test('09 the missive list', async ({ page }, info) => {
  await mockRestRoutes(page);
  await answer(page, '/api/missives/unread-count/', { count: 0 });
  await answer(
    page,
    '/api/missives/',
    pageOf([
      {
        id: 1,
        direction: 'received',
        counterpart_name: 'Nyx',
        own_persona_id: 7,
        own_persona_name: 'Tehom',
        method_name: 'Courier',
        body: 'Meet me at the harbor.',
        ic_date: '3 Frost 1042',
        sent_at: '2026-12-20T12:00:00Z',
        is_read: true,
        in_reply_to: null,
        attachments: [],
      },
    ])
  );
  await reachReadySession(page, { scene: false });
  await page.getByRole('button', { name: 'Missives' }).click();
  const heading = page.getByRole('heading', { name: 'To Tehom', exact: true });
  await expect.soft(heading).toHaveCSS('text-transform', 'none');
  await page.getByRole('button', { name: 'Nyx', exact: true }).click();
  await expect.soft(page.getByText('Meet me at the harbor.')).toBeVisible();
  await picture(page, info, '09-missive-list');
});
