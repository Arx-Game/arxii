import { expect, test } from '@playwright/test';

import { overlapAfterLateLines } from './support/lateLines';

// Regression for #6171. A line that belongs above lines already measured left the heights of
// the chronological reader on the wrong rows, and the rows were drawn over each other.
test('a late line leaves the lines of the feed apart', { tag: '@regression' }, async ({ page }) => {
  const overlap = await overlapAfterLateLines(page, 'chronological');
  await expect.poll(overlap).toBeLessThanOrEqual(1);
});
