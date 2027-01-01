import { expect, test } from '@playwright/test';

import { CRADLE, mockCg } from './fixtures/cgLineage';
import { mockRestRoutes, pushForeignPose, reachReadySession } from '../support/gameHarness';

/**
 * Pictures for #6211: the feed of a scene with one pose, the end of that scene, and the
 * Selections panel in a short window. The rules are held by `pose-after-pose.spec.ts` and
 * `selections-fit.spec.ts`.
 */
test('a scene with one pose, and its end', async ({ page }, testInfo) => {
  await mockRestRoutes(page);
  await page.addInitScript(() =>
    localStorage.setItem(
      'arx:play-preferences:v2:account:1',
      JSON.stringify({ readerMode: 'chronological' })
    )
  );
  const [connection] = await reachReadySession(page);
  pushForeignPose(connection, { id: 901, content: 'Lorem ipsum.' });
  await expect(page.getByTestId('pose-unit').first()).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('scene-feed.png') });
  const scene = { id: 1, viewer_has_log: true };
  connection.route.send(JSON.stringify(['scene', [], { action: 'end', scene }]));
  await expect(page.getByRole('link', { name: 'Scene log' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('scene-ended.png') });
});

test('the Selections panel in a short window', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1456, height: 400 });
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  draft.current_stage = 7;
  draft.draft_data = { first_name: 'Testcharactertwentyseven' };
  await page.goto('/characters/create');
  await expect(page.locator('.record-rail .row').first()).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('selections.png') });
});
