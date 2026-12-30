import { expect, test } from '@playwright/test';

import {
  makeCharacterResonance,
  makePullPreview,
  makeThread,
  makeThreadHubSummary,
} from '../../src/test/utils/threadFixtures';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { listOf, open, SHEET_ID } from '../support/sheetHarness';

/** Pictures for #6123, against made-up rows. Regression for #6123. */

test.use({ timezoneId: 'America/New_York' });

test('01 the game hour, the open missions and the log of an ended scene', async ({
  page,
}, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/weather/conditions/**', (route) =>
    route.fulfill({
      json: {
        ic_time: '0012-03-04T00:03:00+00:00',
        phase: 'night',
        season: 'winter',
        moon_phase: null,
        weather_type: null,
        emit_text: null,
      },
    })
  );
  const run = { instance_id: 7, template_name: 'Lorem Job', status: 'active' };
  await page.route('**/api/missions/journal/', (route) => route.fulfill({ json: listOf([run]) }));
  const [connection] = await reachReadySession(page);
  await expect(page.getByLabel('Local time and weather')).toContainText('12:03 AM');
  await expect(page.getByRole('button', { name: 'Stories 1' })).toBeVisible();

  connection.route.send(
    JSON.stringify(['scene', [], { action: 'end', scene: { id: 1, viewer_has_log: true } }])
  );
  const log = page.getByRole('link', { name: 'Scene log' });
  await expect(log).toHaveAttribute('href', '/scenes/1');
  await page.screenshot({ path: info.outputPath('01-play-page.png'), animations: 'disabled' });
});

test('02 what the next level of a thread costs', async ({ page }, info) => {
  await open(page, '/threads/1', {
    '/api/magic/threads/1/': makeThread({
      owner: SHEET_ID,
      name: 'Lorem',
      developed_points: 25,
      next_level_cost: 40,
    }),
    '/api/magic/character-resonances/': [makeCharacterResonance({ balance: 197 })],
    '/api/magic/thread-hub-summary/': makeThreadHubSummary(),
    '/api/magic/thread-pull-preview/': makePullPreview(),
    '/api/magic/thread-perks/': {
      points: { earned: 0, spent: 0, free: 0 },
      owned: [],
      available: [],
      refund_ap_cost: 0,
    },
  });
  await expect(page.getByTestId('imbue-next-level')).toHaveText(
    'Next level: 25 / 40 developed points'
  );
  await page.getByTestId('imbue-panel').scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('02-next-level.png') });
});
