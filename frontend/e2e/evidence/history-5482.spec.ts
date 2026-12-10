import { test, expect } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5482, History panel: it opens on the newest conversations with real
 * titles, who spoke and the last line, and a page that fails to load offers Try again.
 *
 * FIXTURE-BACKED like `history-threads.spec.ts`: the REST payloads are staged, the React
 * components, their CSS and their interactions are real. The server's own side (the ordering,
 * the titles, who may be named) is proved by `world.scenes.tests.test_play_history` and the
 * `test_play_history_journeys` journey. Run with
 * `just shot --spec e2e/evidence/history-5482.spec.ts`.
 */

const SNAPSHOT = '2026-12-10T12:00:00Z';

const conversation = (
  overrides: Record<string, unknown> & { key: string; title: string; kind?: string }
) => ({
  ref: { kind: overrides.kind ?? 'room', key: overrides.key },
  title: overrides.title,
  participants: [],
  excerpt: '',
  availability: 'retained',
  canRead: true,
  canSend: false,
  sceneId: null,
  latestVisiblePose: { id: '1', timestamp: SNAPSHOT },
  unread: 0,
  directUnread: 0,
  ...overrides,
});

const NEWEST_PAGE = {
  results: [
    conversation({
      key: 'scene:21',
      title: 'The Lantern Hour',
      participants: ['Ysmay', 'Hobb'],
      excerpt: 'The lamps gutter low as the door swings wide.',
      sceneId: '21',
    }),
    conversation({
      key: 'room:7',
      title: 'The Street (no scene)',
      participants: ['Wat'],
      excerpt: 'Wat sweeps the cobbles clear.',
    }),
    conversation({
      key: 'whisper:3,9',
      kind: 'whisper',
      title: 'Whisper with Hobb',
      participants: ['Hobb'],
      excerpt: 'Meet me at the gate.',
    }),
    conversation({
      key: 'room',
      title: 'Earlier talk outside a scene (room not recorded)',
      participants: ['Bram'],
      excerpt: 'An older line, kept before rooms were recorded.',
    }),
  ],
  before: 'cursor-older',
  after: null,
  snapshot: SNAPSHOT,
};

test('History opens on the newest conversations and retries a failed page (#5482)', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 1000 });
  await mockRestRoutes(page);
  await page.route('**/api/play/conversations/**', (route) => {
    const url = new URL(route.request().url());
    if (url.searchParams.get('before')) {
      return route.fulfill({ status: 500, json: { detail: 'Could not load this page.' } });
    }
    return route.fulfill({ json: NEWEST_PAGE });
  });
  await page.route('**/api/play/threads/**', (route) =>
    route.fulfill({
      json: { results: [], before: null, after: null, snapshot: SNAPSHOT },
    })
  );

  await reachReadySession(page);
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'History', exact: true })
    .click();

  const history = page.getByTestId('history-navigator');
  await expect(history.getByText('The Lantern Hour')).toBeVisible();
  await expect(history.getByText('The lamps gutter low as the door swings wide.')).toBeVisible();
  await expect(history.getByText('Earlier talk outside a scene (room not recorded)')).toBeVisible();
  await expect(history.getByRole('button', { name: /^older conversations$/i })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('1-history-newest-first.png') });

  await history.getByRole('button', { name: /^older conversations$/i }).click();
  await expect(history.getByRole('button', { name: /^try again$/i })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('2-history-failed-page.png') });
});
