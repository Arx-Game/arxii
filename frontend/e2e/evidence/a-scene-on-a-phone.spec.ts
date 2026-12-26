import { expect, test } from '@playwright/test';
import { mockRestRoutes, pushForeignPose, reachReadySession } from '../support/gameHarness';

/** What a phone's browser leaves of an 844px screen: its own bars take the rest. */
const PHONE = { width: 390, height: 664 };

/**
 * A scene on a phone. An empty writing box of five lines and two rows of filter chips once left
 * the story a strip, and with a long name in the box one line of it, under the chips.
 */
test('the story has room above the writing box on a phone', async ({ page }, testInfo) => {
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  await page.setViewportSize(PHONE);
  for (let id = 901; id < 907; id += 1) {
    pushForeignPose(connection, {
      id,
      content: 'Nyx shakes the rain from her cloak and looks for a place near the fire.',
    });
  }
  // The harness signs in on a wide window, and the box is measured again when its text changes.
  const words = page.locator('.play-composer-safe textarea');
  await words.fill('x');
  await words.fill('');
  const feed = page.getByTestId('feed-scroll-container');
  await expect(feed.getByText(/shakes the rain/).last()).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('a-scene-on-a-phone.png') });

  const story = (await feed.boundingBox())!;
  expect(story.height).toBeGreaterThan(PHONE.height / 2);
  // Every chip is above the story, All included, which stays in sight.
  const strip = page.getByRole('toolbar', { name: 'Feed filters' });
  for (const chip of await strip.getByRole('button').all()) {
    const box = (await chip.boundingBox())!;
    expect(box.y + box.height).toBeLessThanOrEqual(story.y);
  }
  await expect(strip.getByRole('button', { name: 'All', exact: true })).toBeInViewport();

  // The writing box still grows with what is written.
  const empty = (await words.boundingBox())!.height;
  await words.fill('One line.\nAnd another.\nAnd a third.\nAnd a fourth.');
  await expect.poll(async () => (await words.boundingBox())!.height).toBeGreaterThan(empty);
});
