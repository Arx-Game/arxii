import { expect, test } from '@playwright/test';

import { CRADLE, mockCg } from './evidence/fixtures/cgLineage';

// Regression for #6211. In a window too short for the whole list the Selections panel got
// a second, sideways scrollbar, which cut off the ends of the lines.
test(
  'the Selections panel fits beside its own scrollbar',
  { tag: '@regression' },
  async ({ page }) => {
    await page.setViewportSize({ width: 1456, height: 320 });
    const draft = (await mockCg(page, CRADLE)) as unknown as {
      current_stage: number;
      draft_data: Record<string, unknown>;
    };
    draft.current_stage = 7;
    draft.draft_data.first_name = 'Testcharactertwentyseven';
    await page.goto('/characters/create');
    const panel = page.locator('.interview .chapter > aside');
    await expect(panel.locator('.record-rail .row').first()).toBeVisible();
    const room = await panel.evaluate((box) => ({
      tall: box.scrollHeight - box.clientHeight,
      wide: box.scrollWidth - box.clientWidth,
    }));
    expect(room.tall).toBeGreaterThan(0);
    expect(room.wide).toBe(0);
  }
);
