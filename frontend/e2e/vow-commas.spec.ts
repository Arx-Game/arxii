import { expect, test } from '@playwright/test';

import { ENTRY_ID, SHEET, SHEET_ID, open } from './support/sheetHarness';

// Regression for #6245. A line could break between the name of a vow and its comma, and the
// next line then began with the comma.
test('no line of vows begins with a comma', { tag: '@regression' }, async ({ page }, info) => {
  const names = Array.from({ length: 28 }, (_, i) => `Vow ${'n'.repeat(i % 9)}${i}`);
  await open(page, `/characters/${ENTRY_ID}`, {
    [`/api/character-sheets/${SHEET_ID}/`]: {
      ...SHEET,
      combat_style: {
        id: 1,
        name: 'A made-up dance',
        description: 'A made-up description.',
        defense_style: 'evasion',
        defense_style_display: 'Evasion',
        armor_share_tenths: 3,
        hit_stat_name: 'agility',
        weapon_kinds: [],
        armor_kinds: [],
        vows: names.map((name, i) => ({ id: 100 + i, name })),
        skill_name: 'A made-up dance',
        skill_value: 10,
        tradition_name: null,
      },
    },
  });
  const first = page.getByRole('button', { name: names[0], exact: true });
  await first.scrollIntoViewIfNeeded();
  // Every width breaks the lines somewhere else, so one of them meets the fault.
  let stray = 0;
  for (let width = 700; width <= 1000; width += 20) {
    await page.setViewportSize({ width, height: 900 });
    stray += await first.evaluate((button) => {
      const list = button.closest('dd') ?? button.parentElement!.parentElement!;
      const texts = document.createTreeWalker(list, NodeFilter.SHOW_TEXT);
      let count = 0;
      let nameBottom = 0;
      while (texts.nextNode()) {
        const range = document.createRange();
        range.setStart(texts.currentNode, 0);
        range.setEnd(texts.currentNode, 1);
        const at = range.getBoundingClientRect();
        if (texts.currentNode.textContent!.startsWith(',')) {
          if (at.top >= nameBottom) count += 1;
        } else if (at.height) {
          nameBottom = at.bottom;
        }
      }
      return count;
    });
  }
  await page.screenshot({ path: info.outputPath('vows.png'), animations: 'disabled' });
  expect(stray).toBe(0);
});
