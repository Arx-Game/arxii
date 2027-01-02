import { expect, test } from '@playwright/test';

import { openLongCodexEntry } from '../support/longCodexEntry';

/**
 * Review evidence for #6245, on the production bundle with every `/api/**` call answered
 * with made-up rows: a Codex entry longer than the window.
 */

test('a long Codex entry keeps its Close button and scrolls', async ({ page }, info) => {
  const box = await openLongCodexEntry(page);
  await page.screenshot({ path: info.outputPath('1-top.png'), animations: 'disabled' });
  await expect(box.getByRole('button', { name: 'Close' })).toBeInViewport({ ratio: 1 });
  await box.hover();
  await page.mouse.wheel(0, 9000);
  await expect(box.getByRole('link', { name: 'View in Codex' })).toBeInViewport({ ratio: 1 });
  await page.screenshot({ path: info.outputPath('2-scrolled.png'), animations: 'disabled' });
});
