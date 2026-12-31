import { expect, type Page } from '@playwright/test';

import { mockRestRoutes, pushForeignPose, reachReadySession } from './gameHarness';

const LONG = 'Lorem ipsum dolor sit amet, consectetur adipiscing elit. '.repeat(12);

async function playInOrder(page: Page, readerMode: 'chronological' | 'threads') {
  await mockRestRoutes(page);
  await page.addInitScript(
    (mode) =>
      localStorage.setItem(
        'arx:play-preferences:v2:account:1',
        JSON.stringify({ readerMode: mode })
      ),
    readerMode
  );
  return (await reachReadySession(page))[0];
}

/**
 * Lines of different heights arrive, two of them late, so that they belong above lines already
 * drawn (#6171). Returns how far any line reaches into the one after it, in pixels.
 */
export async function overlapAfterLateLines(
  page: Page,
  readerMode: 'chronological' | 'threads'
): Promise<() => Promise<number>> {
  const connection = await playInOrder(page, readerMode);
  const pose = (id: number, content: string, secondsAgo: number) =>
    pushForeignPose(connection, {
      id,
      content,
      timestamp: new Date(Date.now() - secondsAgo * 1000).toISOString(),
    });
  pose(901, LONG, 90);
  pose(902, 'Lorem ipsum.', 60);
  connection.route.send(JSON.stringify(['text', ['You pick up a lorem.'], {}]));
  await expect(page.getByText('You pick up a lorem.')).toBeVisible();
  pose(899, 'Dolor sit.', 100);
  pose(900, LONG, 75);
  await expect(page.locator('.play-feed-body [data-index]')).toHaveCount(5);
  return () =>
    page.evaluate(() => {
      const boxes = [...document.querySelectorAll('.play-feed-body [data-index]')]
        .map((row) => row.getBoundingClientRect())
        .sort((a, b) => a.top - b.top);
      return Math.max(0, ...boxes.slice(1).map((box, i) => boxes[i].bottom - box.top));
    });
}
