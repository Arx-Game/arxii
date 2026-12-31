import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * The staff inbox shows only the category clicked, each with its open count, and every
 * staff page has a trail back up to the dashboard. The API is answered by fixtures.
 */
type Category =
  | 'player_feedback'
  | 'bug_report'
  | 'player_report'
  | 'character_application'
  | 'gm_application'
  | 'system_error'
  | 'petition'
  | 'catalog_suggestion'
  | 'check_proposal';

const row = (source_type: Category, source_pk: number, title: string, hoursAgo: number) => ({
  source_type,
  source_pk,
  title,
  reporter_summary: 'Ysmay (Account ysmay)',
  created_at: new Date(Date.now() - hoursAgo * 3_600_000).toISOString(),
  status: 'open',
  detail_url: `/api/${source_type}/${source_pk}/`,
  sender_context:
    source_type === 'petition'
      ? { kudos_total: 12, actioned_count: 3, dismissed_count: 0, is_ignored: false }
      : null,
});

const ROWS = [
  row('petition', 7, 'Petition (Other emergency): Someone is spamming the square', 1),
  row('bug_report', 4, 'Bug: the door to the Lantern sticks', 2),
  row('player_feedback', 2, 'Feedback: the map is lovely', 5),
  row('bug_report', 5, 'Bug: the city map is blank after a reload', 9),
  row('catalog_suggestion', 9, 'Catalog Suggestion (Situation): A flooded cellar', 20),
  row('check_proposal', 11, 'Check Proposal: Riverside Tracking', 30),
  row('system_error', 3, 'Error: KeyError in weekly.sweep', 50),
];

const COUNTS = Object.fromEntries(
  (
    [
      'player_feedback',
      'bug_report',
      'player_report',
      'character_application',
      'gm_application',
      'system_error',
      'petition',
      'catalog_suggestion',
      'check_proposal',
    ] as Category[]
  ).map((c) => [c, ROWS.filter((r) => r.source_type === c).length])
);

for (const colorScheme of ['light', 'dark'] as const) {
  test(`the inbox shows the category clicked, ${colorScheme}`, async ({ page }, info) => {
    await page.emulateMedia({ colorScheme });
    await page.setViewportSize({ width: 1280, height: 720 });
    await mockRestRoutes(page, { staff: true });
    await page.route('**/api/staff-inbox/**', async (route) => {
      const url = new URL(route.request().url());
      const asked = url.searchParams.getAll('categories');
      const results = asked.length ? ROWS.filter((r) => asked.includes(r.source_type)) : ROWS;
      await route.fulfill({
        json: {
          count: results.length,
          next: null,
          previous: null,
          page_size: 50,
          num_pages: 1,
          current_page: 1,
          category_counts: COUNTS,
          results,
        },
      });
    });
    await page.route('**/api/player-submissions/bug-reports/4/', async (route) => {
      await route.fulfill({
        json: {
          id: 4,
          reporter_account: 1,
          reporter_account_username: 'ysmay',
          reporter_persona: 1,
          reporter_persona_name: 'Ysmay',
          description: 'The door to the Lantern sticks.',
          location: null,
          created_at: new Date().toISOString(),
          status: 'open',
          github_issue_number: null,
          github_issue_url: '',
          issue_draft: { title: 'The door sticks', body: '', stub_body: '' },
        },
      });
    });

    await page.goto('/staff/inbox');
    await expect(page.getByText('Bug: the door to the Lantern sticks')).toBeVisible();
    await page.screenshot({
      animations: 'disabled',
      path: info.outputPath(`inbox-all-${colorScheme}.png`),
    });

    await page.getByRole('button', { name: 'Bug Reports 2' }).click();
    await expect(page).toHaveURL(/\?category=bug_report$/);
    await expect(page.getByText('Feedback: the map is lovely')).toHaveCount(0);
    await expect(page.getByText('Bug: the city map is blank after a reload')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Show ignored senders' })).toHaveCount(0);
    await expect(page.getByRole('link', { name: 'Full list →' })).toHaveAttribute(
      'href',
      '/staff/bug-reports'
    );
    await page.screenshot({
      animations: 'disabled',
      path: info.outputPath(`inbox-bug-reports-${colorScheme}.png`),
    });

    await page.getByText('Bug: the door to the Lantern sticks').click();
    const trail = page.getByRole('navigation', { name: 'Breadcrumb' });
    await expect(trail.getByRole('link', { name: 'Bug Reports' })).toHaveAttribute(
      'href',
      '/staff/bug-reports'
    );
    await expect(trail.getByRole('link', { name: 'Staff' })).toHaveAttribute('href', '/staff');
    await page.screenshot({
      animations: 'disabled',
      path: info.outputPath(`bug-report-crumbs-${colorScheme}.png`),
    });

    // Back returns to the inbox on the category chosen.
    await page.goBack();
    await expect(page).toHaveURL(/\?category=bug_report$/);
    await expect(page.getByRole('button', { name: 'Bug Reports 2' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
  });
}
