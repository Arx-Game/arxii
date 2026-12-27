import { expect, test } from '@playwright/test';
import { mockRestRoutes, pushForeignPose, reachReadySession } from '../support/gameHarness';

// Regression for #PRNUM. On a laptop, a room with places left the feed shorter than the timeline
// inside it. The timeline was at its end, and the newest lines were under the edge of the feed.
test('a laptop, a room with places, Chronological: the newest line can be seen', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1366, height: 850 });
  await mockRestRoutes(page);
  await page.route('**/api/places/**', (route) =>
    route.fulfill({
      json: {
        count: 1,
        next: null,
        previous: null,
        results: [{ id: 1, name: 'Corner Table', description: '', viewer_is_present: false }],
      },
    })
  );
  const [connection] = await reachReadySession(page);
  for (let pose = 1; pose <= 20; pose += 1) {
    pushForeignPose(connection, { id: 900 + pose, content: `Nyx counts ${pose}.` });
  }
  await expect(page.getByText('Nyx counts 20.')).toBeInViewport({ ratio: 1 });
  await page.getByRole('button', { name: 'Chronological' }).click();
  pushForeignPose(connection, { id: 921, content: 'Nyx counts 21.' });

  await expect(page.getByRole('button', { name: 'Corner Table' })).toBeVisible();
  await expect(page.getByText('Nyx counts 21.')).toBeInViewport({ ratio: 1 });
  await page.screenshot({ path: testInfo.outputPath('chronological-on-a-laptop.png') });
});
