import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * The staff pages: the inbox shows only the category clicked, with each one's open count;
 * every page has a trail up and a Back arrow beside its title; a red alert stands on every
 * staff page while a character application waits; and new and roster characters' applications
 * share one list, which opens on every application still in progress, a claimed one included.
 * The API is answered by fixtures.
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

const FRESH_APPLICATION = {
  id: 1,
  draft: 2,
  draft_name: 'Aldric',
  player_name: 'playerone',
  status: 'submitted',
  submitted_at: '2026-12-30T00:00:00Z',
  reviewer: null,
  reviewer_name: null,
  reviewed_at: null,
  submission_notes: '',
  expires_at: null,
};

/** Claimed and left: still in progress, so it stays in the default list. */
const CLAIMED_APPLICATION = {
  ...FRESH_APPLICATION,
  id: 3,
  draft: 4,
  draft_name: 'Brannoc',
  status: 'in_review',
  reviewer: 9,
  reviewer_name: 'Wren',
};

const ROSTER_APPLICATION = {
  id: 12,
  character_name: 'Sabella Velenosa',
  player_username: 'playertwo',
  status: 'pending',
  status_display: 'Pending',
  applied_date: '2026-12-29T00:00:00Z',
};

const page1 = <T>(results: T[]) => ({ count: results.length, next: null, previous: null, results });

test('staff pages: the category clicked, Back, the applications alert and one list', async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await mockRestRoutes(page, { staff: true });
  await page.route('**/api/staff-inbox/**', async (route) => {
    const url = new URL(route.request().url());
    const asked = url.searchParams.getAll('categories');
    const results = asked.length ? ROWS.filter((r) => asked.includes(r.source_type)) : ROWS;
    await route.fulfill({
      json: {
        ...page1(results),
        page_size: 50,
        num_pages: 1,
        current_page: 1,
        category_counts: COUNTS,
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
  // Two new characters and one roster character wait.
  await page.route('**/api/character-creation/applications/pending-count/', (route) =>
    route.fulfill({ json: { count: 2 } })
  );
  await page.route('**/api/roster/applications/pending-count/', (route) =>
    route.fulfill({ json: { count: 1 } })
  );
  await page.route('**/api/character-creation/applications/?*', async (route) => {
    const asked = new URL(route.request().url()).searchParams.get('status__in') ?? '';
    const rows = [FRESH_APPLICATION, CLAIMED_APPLICATION];
    await route.fulfill({
      json: page1(asked ? rows.filter((row) => asked.split(',').includes(row.status)) : rows),
    });
  });
  await page.route('**/api/roster/applications/?*', async (route) => {
    const status = new URL(route.request().url()).searchParams.get('status');
    await route.fulfill({ json: page1(status === 'pending' ? [ROSTER_APPLICATION] : []) });
  });

  await page.goto('/staff/inbox');
  await expect(page.getByText('Bug: the door to the Lantern sticks')).toBeVisible();
  await expect(page.getByRole('alert')).toContainText('3 character applications are waiting.');
  await expect(page.getByTestId('staff-applications-badge')).toHaveText('3');
  // A catalog suggestion opens on its admin page; a check proposal has no review page.
  await expect(page.getByRole('link', { name: /A flooded cellar/ })).toHaveAttribute(
    'href',
    '/admin/arxii/catalogsuggestion/9/change/'
  );
  await expect(page.getByText('Check Proposal: Riverside Tracking')).toBeVisible();
  await expect(page.getByRole('link', { name: /Riverside Tracking/ })).toHaveCount(0);
  await page.screenshot({ animations: 'disabled', path: info.outputPath('inbox-all.png') });

  // The profile menu's staff section reaches the dashboard, the inbox and the invites.
  await page.getByText('Test player').click();
  for (const [name, href] of [
    ['Staff Dashboard', '/staff'],
    ['Staff Inbox', '/staff/inbox'],
    ['Invites', '/staff/invites'],
  ]) {
    await expect(page.getByRole('menuitem', { name })).toHaveAttribute('href', href);
  }
  await page.keyboard.press('Escape');

  await page.getByRole('button', { name: 'Bug Reports 2' }).click();
  await expect(page).toHaveURL(/\?category=bug_report$/);
  await expect(page.getByText('Feedback: the map is lovely')).toHaveCount(0);
  await expect(page.getByText('Bug: the city map is blank after a reload')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Show ignored senders' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Full list →' })).toHaveAttribute(
    'href',
    '/staff/bug-reports'
  );

  await page.getByText('Bug: the door to the Lantern sticks').click();
  await expect(page.getByRole('heading', { name: 'Bug Report Detail' })).toBeVisible();
  const trail = page.getByRole('navigation', { name: 'Breadcrumb' });
  await expect(trail.getByRole('link', { name: 'Bug Reports' })).toHaveAttribute(
    'href',
    '/staff/bug-reports'
  );
  await expect(trail.getByRole('link', { name: 'Staff' })).toHaveAttribute('href', '/staff');
  await page.screenshot({ animations: 'disabled', path: info.outputPath('bug-report.png') });

  // The arrow beside the title returns to the inbox on the category chosen.
  await page.getByRole('button', { name: 'Back' }).click();
  await expect(page).toHaveURL(/\/staff\/inbox\?category=bug_report$/);
  await expect(page.getByRole('button', { name: 'Bug Reports 2' })).toHaveAttribute(
    'aria-pressed',
    'true'
  );

  // The inbox was opened directly and the category changed in place, so nothing in the
  // app is behind it: Back goes up to the staff hub.
  await page.getByRole('button', { name: 'Back', exact: true }).click();
  await expect(page).toHaveURL(/\/staff$/);

  // The alert leads to the one list of applications, which holds both kinds.
  await page.getByRole('alert').getByRole('link', { name: 'Review' }).click();
  await expect(page).toHaveURL(/\/staff\/applications$/);
  await expect(page.getByRole('alert')).toHaveCount(0);
  const fresh = page.getByRole('region', { name: 'New characters' });
  const roster = page.getByRole('region', { name: 'Roster characters' });
  await expect(fresh.getByRole('link', { name: /Aldric/ })).toHaveAttribute(
    'href',
    '/staff/applications/1'
  );
  // The one a reviewer claimed is still here, with who holds it.
  await expect(fresh.getByRole('link', { name: /Brannoc/ })).toContainText('Wren');
  await expect(fresh.getByRole('link', { name: /Brannoc/ })).toContainText('In Review');
  await expect(roster.getByRole('link', { name: /Sabella Velenosa/ })).toHaveAttribute(
    'href',
    '/staff/roster-applications/12'
  );
  await page.screenshot({ animations: 'disabled', path: info.outputPath('applications.png') });

  // A closed status shows only its own.
  await page.getByRole('button', { name: 'Approved' }).click();
  await expect(page).toHaveURL(/\?status=approved$/);
  await expect(fresh.getByText('No applications.')).toBeVisible();
  await expect(roster.getByText('No applications.')).toBeVisible();
});
