import { expect, test } from '@playwright/test';

import { openLongCodexEntry } from './support/longCodexEntry';

// Regression for #6245. A Codex entry longer than the window ran off its top and bottom, with
// the Close button out of reach and no way to scroll.
test('a long Codex entry stays inside the window', { tag: '@regression' }, async ({ page }) => {
  const box = await openLongCodexEntry(page);
  await expect(box.getByRole('button', { name: 'Close' })).toBeInViewport({ ratio: 1 });
  const last = box.getByRole('link', { name: 'View in Codex' });
  await box.hover();
  await page.mouse.wheel(0, 9000);
  await expect(last).toBeInViewport({ ratio: 1 });
});
