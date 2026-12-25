import { test, expect, type Page, type TestInfo } from '@playwright/test';

/**
 * Review evidence for #5751: the application form and the pending notice on the real
 * `/characters/:entry` page of the production bundle. Every `/api/**` call is answered by
 * fixtures shaped like the serializers, and an application lives in the fixture's memory,
 * so sending and withdrawing change what the account payload says, as the server does.
 */
const shoot = (page: Page, info: TestInfo, name: string, fullPage = true) =>
  page.screenshot({ path: info.outputPath(name), fullPage, animations: 'disabled' });

const ENTRY_ID = 3;
const SHEET_ID = 20;
const TEXT = 'Her quarrel with the harbor guild is the story I would most like to play out.';
const REFUSAL =
  'Only one character with an activity requirement is allowed at a time; ' +
  'withdraw the pending application for Tamsin.';

const ENTRY = {
  id: ENTRY_ID,
  character: { id: SHEET_ID, name: 'Ysmay', galleries: [] },
  profile_picture: null,
  tenures: [],
  can_apply: true,
  fullname: 'Ysmay Vell',
  quote: '',
  description: '',
  creation_provenance: 'staff',
  creation_provenance_display: 'Staff-created',
  created_for_table_name: null,
};

function account(pending: boolean) {
  const application = {
    id: 9,
    character_id: SHEET_ID,
    character_name: 'Ysmay',
    status: 'pending',
    applied_date: '2026-12-24T12:00:00Z',
  };
  return {
    id: 1,
    username: 'corin',
    display_name: 'Corin',
    email: 'corin@example.com',
    email_verified: true,
    last_login: null,
    can_create_characters: true,
    character_slots: { total: 4, used: 0, activity_total: 1, activity_used: 0, holders: [] },
    is_staff: false,
    is_gm: false,
    is_guide: false,
    available_characters: [],
    pending_applications: pending ? [application] : [],
    selected_entry_id: null,
    selected_entry: null,
  };
}

async function openCharacter(page: Page, options: { pending: boolean; refuse?: boolean }) {
  let pending = options.pending;
  await page.route('**/api/**', async (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === '/api/user/') return route.fulfill({ json: account(pending) });
    if (pathname === '/api/roster/entries/mine/') return route.fulfill({ json: [] });
    if (pathname === `/api/roster/entries/${ENTRY_ID}/`) return route.fulfill({ json: ENTRY });
    if (pathname === `/api/roster/entries/${ENTRY_ID}/apply/`) {
      if (options.refuse) {
        const json = { code: ['activity_slot_full'], message: [REFUSAL] };
        return route.fulfill({ status: 400, json });
      }
      pending = true;
      return route.fulfill({ status: 204 });
    }
    if (pathname === '/api/roster/applications/9/withdraw/') {
      pending = false;
      return route.fulfill({ status: 204 });
    }
    return route.fulfill({ status: 404, json: { detail: 'Not provided by this fixture.' } });
  });
  await page.goto(`/characters/${ENTRY_ID}`);
  await expect(page.getByRole('heading', { name: 'Apply to Play' })).toBeVisible();
}

for (const [device, viewport] of [
  ['desktop', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test.describe(`roster application evidence, ${device} (#5751)`, () => {
    test.use({ viewport, deviceScaleFactor: 2 });

    test('the form states the length and shows the reason of a refusal', async ({
      page,
    }, testInfo) => {
      await openCharacter(page, { pending: false, refuse: true });
      const send = page.getByRole('button', { name: 'Send Application' });
      const text = page.getByPlaceholder('Why do you want to play this character?');

      await text.fill('Too short.');
      await expect(page.getByText('50 to 2000 characters. Written: 10')).toBeVisible();
      await expect(send).toBeDisabled();
      await shoot(page, testInfo, `1-form-short-${device}.png`);

      await text.fill(TEXT);
      await send.click();
      await expect(page.getByRole('alert').filter({ hasText: REFUSAL })).toBeVisible();
      await shoot(page, testInfo, `2-form-refused-${device}.png`);
    });

    test('the pending notice withdraws the application', async ({ page }, testInfo) => {
      await openCharacter(page, { pending: true });
      const withdraw = page.getByRole('button', { name: 'Withdraw' });
      await expect(withdraw).toBeVisible();
      await shoot(page, testInfo, `3-pending-${device}.png`);

      await withdraw.click();
      await expect(page.getByText('Withdraw the application for Ysmay?')).toBeVisible();
      await shoot(page, testInfo, `4-withdraw-confirm-${device}.png`, false);

      await page.getByRole('alertdialog').getByRole('button', { name: 'Withdraw' }).click();
      await expect(page.getByPlaceholder(/Why do you want/)).toBeVisible();
      await expect(page.getByText(/Application pending/)).toHaveCount(0);
      await expect(page.getByRole('alertdialog')).toHaveCount(0);
      await shoot(page, testInfo, `5-withdrawn-${device}.png`);
    });
  });
}
