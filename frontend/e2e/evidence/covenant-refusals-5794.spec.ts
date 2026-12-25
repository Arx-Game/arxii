import { expect, test, type Page, type TestInfo } from '@playwright/test';

import { CHARACTER, mockRestRoutes } from '../support/gameHarness';

/**
 * Pictures for #5794: the covenant page when the server refuses, a minor member's row, the
 * box for the right to ask for a GM, and the question before leaving. Made-up rows; what the
 * real server answers is shown in `test_covenant_ranks_and_refusals_journeys.py`.
 */

const KEEP_A_MANAGER = 'The covenant must keep at least one member who can manage ranks.';
const SECONDARY_ONLY = "A minor member's vow only ever burns in the secondary lane.";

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
async function openCovenant(page: Page, minor: boolean) {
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
    route.fulfill({ json: pageOf([]) })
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
          member(100, CHARACTER.character_id, 'Ysmay', RANKS[minor ? 1 : 0], own),
          member(101, 9001, 'Hobb', RANKS[1], minor ? { viewer_capabilities: NONE } : {}),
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
