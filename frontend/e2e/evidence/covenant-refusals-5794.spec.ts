import { expect, test, type Locator, type Page, type TestInfo } from '@playwright/test';

import { CHARACTER, mockRestRoutes } from '../support/gameHarness';

/**
 * Pictures for #5794: the covenant page when the server refuses, a minor member's row, the
 * box for the right to ask for a GM, and the question before leaving. Made-up rows; what the
 * real server answers is shown in `test_covenant_ranks_and_refusals_journeys.py`.
 */

const KEEP_A_MANAGER = 'The covenant must keep at least one member who can manage ranks.';
const SECONDARY_ONLY = "A minor member's vow only ever burns in the secondary lane.";

/** The membership ids of the two rows. */
const OWN = 100;
const HOBB = 101;

const RIGHTS = { can_invite: false, can_kick: true, can_manage_ranks: true, can_request_gm: true };
const NONE = { can_invite: false, can_kick: false, can_manage_ranks: false, can_request_gm: false };
const RANKS = [
  { id: 1, covenant: 7, name: 'Founder', tier: 1, description: '', ...RIGHTS },
  { id: 2, covenant: 7, name: 'Member', tier: 2, description: '', ...NONE },
];
const ROLE = {
  id: 5,
  name: 'Lanternbearer',
  sword_weight: '0.000',
  shield_weight: '1.000',
  crown_weight: '0.000',
  technique_specialties: [],
};

const member = (id: number, sheet: number, name: string, rank: object, more: object) => ({
  id,
  character_sheet: sheet,
  display_name: name,
  covenant: 7,
  covenant_role: ROLE,
  anchor_role: ROLE,
  rank,
  standing: 'core',
  engaged: false,
  can_engage: true,
  engage_blocked_reason: null,
  joined_at: '2026-12-01T12:00:00Z',
  left_at: null,
  is_active: true,
  viewer_capabilities: RIGHTS,
  ...more,
});

const pageOf = (results: object[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

/** The covenant page of a character who is a leader, or a minor member. */
async function openCovenant(page: Page, minor: boolean, gmRequests: object[] = []) {
  const own = minor
    ? {
        standing: 'minor',
        can_engage: false,
        engage_blocked_reason: SECONDARY_ONLY,
        viewer_capabilities: NONE,
      }
    : {};
  await mockRestRoutes(page);
  await page.route('**/api/magic/rituals/?*', (route) => route.fulfill({ json: pageOf([]) }));
  await page.route('**/api/magic/rituals/', (route) => route.fulfill({ json: pageOf([]) }));
  await page.route('**/api/group-story-requests/**', (route) =>
    route.fulfill({ json: pageOf(gmRequests) })
  );
  await page.route('**/api/covenants/**', (route) => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() !== 'GET') {
      return route.fulfill({ status: 400, json: { detail: KEEP_A_MANAGER } });
    }
    if (path.endsWith('/powers/')) return route.fulfill({ json: { rites: [], role_powers: [] } });
    if (path.includes('/ranks/')) return route.fulfill({ json: pageOf(RANKS) });
    if (path.includes('/character-roles/')) {
      return route.fulfill({
        json: pageOf([
          member(OWN, CHARACTER.character_id, 'Ysmay', RANKS[minor ? 1 : 0], own),
          member(HOBB, 9001, 'Hobb', RANKS[1], minor ? { viewer_capabilities: NONE } : {}),
        ]),
      });
    }
    return route.fulfill({
      json: {
        id: 7,
        name: 'The Lantern Oath',
        covenant_type: 'durance',
        covenant_type_display: 'Covenant of the Durance',
        sworn_objective: 'Keep the road lit.',
        member_count: 2,
        level: 1,
        is_active: true,
        is_dormant: false,
        battle_binding: '',
        battle_binding_display: '',
        treasury_balance: 0,
      },
    });
  });
  await page.goto('/covenants/7');
  await expect(page.getByTestId('member-row')).toHaveCount(2);
}

async function picture(page: Page, info: TestInfo, name: string) {
  // Nothing hangs over the side of a phone, where the buttons once covered the reason.
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    page.viewportSize()!.width
  );
  await page.screenshot({
    path: info.outputPath(`${name}.png`),
    fullPage: true,
    animations: 'disabled',
  });
}

for (const [name, size] of [
  ['desktop', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`a leader is refused at ${name} width`, async ({ page }, info) => {
    await page.setViewportSize(size);
    await openCovenant(page, false);

    const row = page.getByTestId('member-row').filter({ hasText: 'Ysmay' });
    await row.getByRole('button', { name: 'Leave' }).click();
    await expect(page.getByRole('alertdialog')).toContainText(
      'You lose your role and rank here, and you can only return if the covenant inducts you again.'
    );
    await picture(page, info, `the-question-before-leaving-${name}`);
    await page.getByRole('alertdialog').getByRole('button', { name: 'Leave' }).click();
    await expect(row.getByRole('alert')).toHaveText(KEEP_A_MANAGER);

    const founder = page.getByTestId('rank-row').first();
    await founder.getByRole('button', { name: 'Edit' }).click();
    await expect(founder.getByRole('checkbox', { name: 'can_request_gm' })).toBeChecked();
    await founder.getByRole('checkbox', { name: 'can_manage_ranks' }).uncheck();
    await founder.getByRole('button', { name: 'Save' }).click();
    await expect(founder.getByRole('alert')).toHaveText(KEEP_A_MANAGER);
    await picture(page, info, `refused-to-leave-and-to-change-a-rank-${name}`);
  });

  test(`a minor member's Engage button is off at ${name} width`, async ({ page }, info) => {
    await page.setViewportSize(size);
    await openCovenant(page, true);

    const row = page.getByTestId('member-row').filter({ hasText: 'Ysmay' });
    await expect(row.getByRole('button', { name: 'Engage' })).toBeDisabled();
    await expect(row.getByText(SECONDARY_ONLY)).toBeVisible();
    await picture(page, info, `a-minor-member-${name}`);
  });
}

interface RefusedRequest {
  /** What the player asks for; the picture is named for it. */
  asks: string;
  /** The one request the page sends for it. */
  sends: string;
  answer: { status: number; json: object };
  /** The server's sentence, as the page shows it. */
  reads: string;
  /** The part of the page that has to show the sentence. */
  where: (page: Page) => Locator;
  press: (page: Page, where: Locator) => Promise<void>;
  /** The viewer is the minor member, not the leader. */
  minor?: true;
  /** A request for a GM is open. */
  gmRequest?: true;
}

/** A refusal of the covenant endpoints. */
const says = (detail: string) => ({ status: 400, json: { detail } });
/** A refusal of an action: the dispatch endpoint answers 200, and `success` says that it failed. */
const refuses = (message: string) => ({ status: 200, json: { success: false, message } });

const DISPATCH = `POST /api/actions/characters/${CHARACTER.character_id}/dispatch/`;
const BELOW_YOU = 'You can only remove members ranked below you.';
const ALL_AT_ONCE = "You must reorder all of the covenant's ranks at once.";
const NAME_TAKEN = 'A rank with this name already exists for this covenant.';
const ONE_REQUEST =
  'A covenant can have one open request for a GM. Withdraw it before you post another.';
const NOT_OPEN = 'This group story request cannot be processed in its current state.';
const NO_TRANSFER = 'The covenant treasury transfer could not be completed.';
const NO_AUTHORITY = 'Your rank does not carry the authority to spend from the covenant treasury.';

const ONE_CHAMPION =
  'Only one Champion can be engaged at a time. Ask the other one to disengage first.';

const memberRow = (name: string) => (page: Page) =>
  page.getByTestId('member-row').filter({ hasText: name });
const founderRank = (page: Page) => page.getByTestId('rank-row').first();
const treasury = (page: Page) => page.getByTestId('treasury-panel');
const recruiting = (page: Page) =>
  page.locator('section').filter({ has: page.getByText('Recruiting a GM', { exact: true }) });

/** Presses a button and then the same button in the question that opens. */
const pressTwice = (name: string) => async (page: Page, where: Locator) => {
  await where.getByRole('button', { name }).click();
  await page.getByRole('alertdialog').getByRole('button', { name }).click();
};
const moveCoppers = (button: string) => async (_page: Page, where: Locator) => {
  await where.getByTestId('treasury-amount-input').fill('500');
  await where.getByRole('button', { name: button }).click();
};

// Each sentence is what the real server sends for that request; the comment names its line.
// Disengage is not here: the server has no refusal for it (`disengage`, covenants/views.py:182).
const REFUSED: RefusedRequest[] = [
  {
    asks: 'engage a vow',
    sends: `POST /api/covenants/character-roles/${OWN}/engage/`,
    // covenants/views.py:174; `test_a_second_champion_is_told_that_the_seat_is_taken`.
    answer: says(ONE_CHAMPION),
    reads: ONE_CHAMPION,
    where: memberRow('Ysmay'),
    press: async (_page, where) => {
      await where.getByRole('button', { name: 'Engage' }).click();
    },
  },
  {
    asks: 'remove a member',
    sends: `POST /api/covenants/character-roles/${HOBB}/kick/`,
    // covenants/views.py:237, raised at covenants/services.py:656: Hobb has risen meanwhile.
    answer: says(BELOW_YOU),
    reads: BELOW_YOU,
    where: memberRow('Hobb'),
    press: pressTwice('Remove'),
  },
  {
    asks: 'give a rank',
    sends: 'POST /api/covenants/ranks/2/assign-member/',
    // covenants/views.py:775; `test_one_leader_moves_the_other_down_and_no_further`.
    answer: says(KEEP_A_MANAGER),
    reads: KEEP_A_MANAGER,
    where: memberRow('Ysmay'),
    press: async (_page, where) => {
      await where.getByTestId('assign-rank-select').selectOption('2');
    },
  },
  {
    asks: 'move a rank',
    sends: 'POST /api/covenants/ranks/reorder/',
    // covenants/views.py:740, raised at covenants/services.py:1245: another leader made a rank.
    answer: says(ALL_AT_ONCE),
    reads: ALL_AT_ONCE,
    where: founderRank,
    press: async (_page, where) => {
      await where.getByRole('button', { name: 'Move rank down' }).click();
    },
  },
  {
    asks: 'delete a rank',
    sends: 'DELETE /api/covenants/ranks/1/',
    // covenants/views.py:705, raised at covenants/services.py:1127.
    answer: says(KEEP_A_MANAGER),
    reads: KEEP_A_MANAGER,
    where: founderRank,
    press: pressTwice('Delete'),
  },
  {
    asks: 'create a rank',
    sends: 'POST /api/covenants/ranks/',
    // covenants/serializers.py:175; `test_a_rank_name_that_is_taken_is_refused_in_words`.
    answer: { status: 400, json: { name: [NAME_TAKEN] } },
    reads: `name: ${NAME_TAKEN}`,
    where: (page) => page.getByTestId('rank-management-panel'),
    press: async (_page, where) => {
      await where.getByPlaceholder('New rank name').fill('Member');
      await where.getByRole('button', { name: 'Create' }).click();
    },
  },
  {
    asks: 'request a GM',
    sends: DISPATCH,
    // actions/definitions/gm_stories.py:667; `test_the_founder_asks_for_a_gm`.
    answer: refuses(ONE_REQUEST),
    reads: ONE_REQUEST,
    where: recruiting,
    press: async (page, where) => {
      await where.getByRole('button', { name: 'Request a GM' }).click();
      await where.getByLabel('Message to prospective GMs').fill('We need a road.');
      await where.getByRole('button', { name: 'Post Request' }).click();
    },
  },
  {
    asks: 'withdraw the request for a GM',
    sends: DISPATCH,
    // actions/definitions/gm_stories.py:791, stories/exceptions.py:52: a GM has claimed it.
    answer: refuses(NOT_OPEN),
    reads: NOT_OPEN,
    where: recruiting,
    press: async (_page, where) => {
      await where.getByRole('button', { name: 'Withdraw' }).click();
    },
    gmRequest: true,
  },
  {
    asks: 'put money in the treasury',
    sends: DISPATCH,
    // `deposit_covenant_funds`, covenants/treasury.py:54: the purse holds less.
    answer: refuses(NO_TRANSFER),
    reads: NO_TRANSFER,
    where: treasury,
    press: moveCoppers('Deposit'),
  },
  {
    asks: 'take money from the treasury',
    sends: DISPATCH,
    // `withdraw_covenant_funds`, covenants/treasury.py:69: only the first rank may spend.
    answer: refuses(NO_AUTHORITY),
    reads: NO_AUTHORITY,
    where: treasury,
    press: moveCoppers('Withdraw'),
    minor: true,
  },
];

for (const refused of REFUSED) {
  test(`refused in words: ${refused.asks}`, async ({ page }, info) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    const open = { id: 3, covenant: 7, message: 'We need a road.', status: 'pending' };
    await openCovenant(page, refused.minor ?? false, refused.gmRequest ? [open] : []);
    const sent: string[] = [];
    await page.route('**/api/**', (route) => {
      const method = route.request().method();
      if (method === 'GET') return route.fallback();
      sent.push(`${method} ${new URL(route.request().url()).pathname}`);
      return route.fulfill(refused.answer);
    });

    const where = refused.where(page);
    await refused.press(page, where);

    await expect(where.getByRole('alert')).toHaveText(refused.reads);
    expect(sent).toEqual([refused.sends]);
    await picture(page, info, `refused-to-${refused.asks.replaceAll(' ', '-')}`);
  });
}
