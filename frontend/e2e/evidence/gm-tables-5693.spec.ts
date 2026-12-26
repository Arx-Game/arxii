import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Review evidence for #5693: what a GM sees on their tables. The list of tables, the form that
 * opens a new one, and the Hooks tab, where the GM reads a player's hooks and is told why the
 * hooks of a character they play stay closed.
 *
 * The answers are given here; that the server gives them is shown by
 * `src/integration_tests/test_table_hooks_journeys.py`.
 */
const REFUSAL =
  "Only the GM who runs this table can read its players' hooks. " +
  'A GM cannot read the hooks of their own character.';

const TABLE = {
  id: 12,
  gm: 5,
  gm_username: 'Marlowe',
  name: 'The Ashen Court',
  description: 'Intrigue among the river houses.',
  status: 'active',
  created_at: '2026-12-01T12:00:00Z',
  archived_at: null,
  member_count: 2,
  story_count: 0,
  viewer_role: 'gm',
};

const seat = (id: number, sheet: number, name: string) => ({
  id,
  table: TABLE.id,
  table_name: TABLE.name,
  persona: id + 100,
  persona_name: name,
  character_sheet: sheet,
  joined_at: '2026-12-02T12:00:00Z',
  left_at: null,
});

const pageOf = (results: unknown[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

/** Marlowe runs one table, seats Hobb there, and seats Wren, whom Marlowe plays. */
async function signInAsTheGM(page: Page): Promise<void> {
  await mockRestRoutes(page);
  await page.route('**/api/user/', (route) =>
    route.fulfill({
      json: {
        id: 1,
        username: 'Marlowe',
        display_name: 'Marlowe',
        email: '',
        email_verified: true,
        last_login: null,
        can_create_characters: false,
        is_staff: false,
        is_gm: true,
        available_characters: [],
        pending_applications: [],
        selected_entry_id: null,
        selected_entry: null,
      },
    })
  );
  await page.route('**/api/roster/entries/mine/', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/stories/**', (route) => route.fulfill({ json: pageOf([]) }));
  await page.route('**/api/gm/tables/', (route) => route.fulfill({ json: pageOf([TABLE]) }));
  await page.route(`**/api/gm/tables/${TABLE.id}/`, (route) => route.fulfill({ json: TABLE }));
  await page.route('**/api/gm/table-memberships/?*', (route) =>
    route.fulfill({ json: pageOf([seat(1, 31, 'Hobb'), seat(2, 32, 'Wren')]) })
  );
  await page.route(`**/api/gm/tables/${TABLE.id}/players/31/hooks/`, (route) =>
    route.fulfill({
      json: [
        {
          id: 7,
          kind: 'Secret',
          content: 'He dreams of a drowned bell.',
          consequences: '',
          level: 1,
          provenance: 'creation',
          aware: true,
          truths: [],
        },
      ],
    })
  );
  await page.route(`**/api/gm/tables/${TABLE.id}/players/32/hooks/`, (route) =>
    route.fulfill({ status: 403, json: { detail: REFUSAL } })
  );
}

for (const [name, size] of [
  ['wide', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test.describe(`a GM's tables, ${name} screen`, () => {
    test.use({ viewport: size });
    test.beforeEach(({ page }) => signInAsTheGM(page));

    test('the list, and the form that opens a table', async ({ page }, testInfo) => {
      await page.goto('/tables');
      await expect(page.getByRole('heading', { name: 'Tables I Run' })).toBeVisible();
      await expect(page.getByText(TABLE.name)).toBeVisible();
      await page.screenshot({ path: testInfo.outputPath(`table-list-${name}.png`) });

      await page.getByRole('button', { name: '+ Create Table' }).click();
      await expect(page.getByRole('dialog')).toHaveCSS('opacity', '1');
      await page.screenshot({ path: testInfo.outputPath(`create-table-${name}.png`) });
    });

    test('the hooks tab', async ({ page }, testInfo) => {
      await page.goto(`/tables/${TABLE.id}`);
      await page.getByRole('tab', { name: 'Hooks' }).click();

      await expect(page.getByText('He dreams of a drowned bell.')).toBeVisible();
      await expect(page.getByText(REFUSAL)).toBeVisible({ timeout: 15_000 });
      await page.screenshot({
        path: testInfo.outputPath(`table-hooks-${name}.png`),
        fullPage: true,
      });
    });
  });
}
