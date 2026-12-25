import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Review evidence for #5764: the form that opens a table shows a refusal about a field it has no
 * box for, a member has a button to leave the table, and a player with two characters there says
 * which one leaves. A guest, who has a story at the table and no seat, is not given the table by
 * the server, so their page has no button to leave it.
 *
 * The answers are given here; that the server gives them is shown by
 * `src/integration_tests/test_minding_the_gm_desk_journeys.py`.
 */
const REFUSAL = 'Choose the GM who runs this table.';

const TABLE = {
  id: 12,
  gm: 5,
  gm_username: 'Marlowe',
  name: 'The Ashen Court',
  description: 'Intrigue among the river houses.',
  status: 'active',
  created_at: '2026-12-01T12:00:00Z',
  archived_at: null,
  member_count: 3,
  story_count: 0,
  viewer_role: 'member',
  viewer_memberships: [
    { id: 41, persona_name: 'Hobb' },
    { id: 42, persona_name: 'Wren' },
  ],
};

/** The server's answer to a guest: `test_a_guest_with_a_story_and_no_seat_is_not_shown_the_table`. */
const GUEST_REFUSAL = { detail: 'No GMTable matches the given query.' };

const pageOf = (results: unknown[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

/** Signs in with one table on the server, which refuses to open another. */
async function signIn(page: Page, isGm: boolean): Promise<void> {
  await mockRestRoutes(page);
  await page.route('**/api/user/', (route) =>
    route.fulfill({
      json: {
        id: 1,
        username: 'Tamsin',
        display_name: 'Tamsin',
        email: '',
        email_verified: true,
        last_login: null,
        can_create_characters: false,
        is_staff: false,
        is_gm: isGm,
        available_characters: [],
        pending_applications: [],
        selected_entry_id: null,
        selected_entry: null,
      },
    })
  );
  await page.route('**/api/roster/entries/mine/', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/stories/**', (route) => route.fulfill({ json: pageOf([]) }));
  await page.route('**/api/gm/tables/', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ status: 400, json: { gm: [REFUSAL] } })
      : route.fulfill({ json: pageOf(isGm ? [] : [TABLE]) })
  );
  await page.route(`**/api/gm/tables/${TABLE.id}/`, (route) => route.fulfill({ json: TABLE }));
}

for (const [name, size] of [
  ['wide', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test.describe(`a first table and leaving one, ${name} screen`, () => {
    test.use({ viewport: size });

    test('a refusal about a field the form has no box for', async ({ page }, testInfo) => {
      await signIn(page, true);
      await page.goto('/tables');
      await page.getByRole('button', { name: '+ Create Table' }).click();
      const form = page.getByRole('dialog');
      await form.getByLabel('Name *').fill('The Lantern');
      await form.getByRole('button', { name: 'Create Table' }).click();

      await expect(form.getByText(REFUSAL)).toBeVisible();
      await expect(form).toHaveCSS('opacity', '1');
      await page.screenshot({ path: testInfo.outputPath(`create-table-refused-${name}.png`) });
    });

    test('the button that leaves, and who leaves', async ({ page }, testInfo) => {
      await signIn(page, false);
      await page.goto(`/tables/${TABLE.id}`);
      const leave = page.getByRole('button', { name: 'Leave Table' });
      await expect(leave).toBeVisible();
      await page.screenshot({ path: testInfo.outputPath(`member-table-${name}.png`) });

      await leave.click();
      const dialog = page.getByRole('dialog');
      await expect(dialog.getByRole('button', { name: 'Leave Table' })).toBeDisabled();
      await dialog.getByLabel('Who leaves').selectOption('Wren');
      await expect(dialog.getByRole('button', { name: 'Leave Table' })).toBeEnabled();
      await expect(dialog).toHaveCSS('opacity', '1');
      await page.screenshot({ path: testInfo.outputPath(`who-leaves-${name}.png`) });
    });

    test('a guest, with a story there and no seat, has no button', async ({ page }, testInfo) => {
      await signIn(page, false);
      const url = `**/api/gm/tables/${TABLE.id}/`;
      await page.route(url, (route) => route.fulfill({ status: 404, json: GUEST_REFUSAL }));
      await page.goto(`/tables/${TABLE.id}`);

      // The page has its answer and has drawn it: the refusal is there and nothing still loads.
      const main = page.getByRole('main');
      await expect(main.getByText(GUEST_REFUSAL.detail)).toBeVisible({ timeout: 20_000 });
      await expect(main.locator('.animate-pulse')).toHaveCount(0);
      await expect(page.getByRole('button', { name: 'Leave Table' })).toHaveCount(0);
      await expect(page.getByText(TABLE.name)).toHaveCount(0);
      await page.screenshot({ path: testInfo.outputPath(`guest-table-${name}.png`) });
    });
  });
}
