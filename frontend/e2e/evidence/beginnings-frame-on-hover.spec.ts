import { devices, expect, test, type Page } from '@playwright/test';

import { AREA, CRADLE, mockCg } from './fixtures/cgLineage';

/**
 * Pictures for #6208, the Beginnings list: the frame shows over a row on mouseover and leaves the
 * opened entry, and a click on the opened text closes it. The production build with
 * made-up answers.
 */

const FRAME = 'Lorem ipsum dolor sit amet, the frame of this beginning. '.repeat(4).trim();
const LONG = Array.from(
  { length: 14 },
  (_, i) => `Part ${i + 1}. ${'Lorem ipsum dolor sit amet. '.repeat(18)}`
).join('\n\n');

async function openHeritage(page: Page) {
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  const base = draft.selected_beginnings as Record<string, unknown>;
  draft.current_stage = 2;
  draft.selected_beginnings = null;
  const rows = ['First', 'Second', 'Third'].map((name, i) => ({
    ...base,
    id: 900 + i,
    name,
    description: LONG,
    frame: name === 'Third' ? '' : FRAME,
  }));
  await page.route('**/api/character-creation/beginnings/?*', (route) =>
    route.fulfill({ json: rows })
  );
  await page.goto('/characters/create');
  await expect(row(page, 'Second')).toBeVisible();
}

const row = (page: Page, name: string) =>
  page.getByRole('list', { name: 'Beginnings' }).locator('summary', { hasText: name });
const entry = (page: Page, name: string) => row(page, name).locator('..');
const card = (page: Page) => page.locator('.entry-preview-card');

test.describe('a desktop', () => {
  // The shared config gives every page a touch screen, which has no mouseover.
  test.use({ hasTouch: false });

  test('the frame shows on mouseover and a click on the text closes the entry', async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openHeritage(page);

    await row(page, 'Second').hover();
    await expect(card(page)).toHaveText(FRAME);
    await expect(card(page)).toHaveCSS('opacity', '1');
    await page.screenshot({ path: testInfo.outputPath('mouseover.png') });

    // The card does not hold the mouse: the row above takes it, and a row with no frame has none.
    await row(page, 'First').hover();
    await expect(card(page)).toHaveCount(1);
    await row(page, 'Third').hover();
    await expect(card(page)).toHaveCount(0);

    await row(page, 'Second').locator('.entry-name').click();
    await expect(entry(page, 'Second')).toHaveAttribute('open', '');
    const inBody = entry(page, 'Second').locator('.entry-preview');
    expect((await inBody.boundingBox())!.height).toBeLessThanOrEqual(1);

    // Deep in the text: a selection keeps it open, a plain click closes it and shows its row.
    const deep = entry(page, 'Second').locator('.entry-prose > p', { hasText: 'Part 12.' });
    await deep.scrollIntoViewIfNeeded();
    await expect(row(page, 'Second')).not.toBeInViewport();
    await page.screenshot({ path: testInfo.outputPath('deep-in-the-text.png') });
    const box = (await deep.boundingBox())!;
    await page.mouse.move(box.x + 10, box.y + 15);
    await page.mouse.down();
    await page.mouse.move(box.x + 200, box.y + 15);
    await page.mouse.up();
    await expect(entry(page, 'Second')).toHaveAttribute('open', '');
    // A double-click selects a word and keeps it open.
    await deep.dblclick({ position: { x: 20, y: 60 } });
    await page.waitForTimeout(400);
    await expect(entry(page, 'Second')).toHaveAttribute('open', '');
    await deep.click({ position: { x: 20, y: 60 } });
    await expect(entry(page, 'Second')).not.toHaveAttribute('open');
    await expect(row(page, 'Second')).toBeInViewport({ ratio: 1 });
    await page.mouse.move(5, 5);
    await page.screenshot({ path: testInfo.outputPath('closed-again.png') });
  });
});

test('a click on the text closes an origin too', async ({ page }) => {
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  draft.current_stage = 1;
  await page.route('**/api/character-creation/starting-areas/', (route) =>
    route.fulfill({ json: [{ ...AREA, description: LONG }] })
  );
  await page.goto('/characters/create');
  const origin = page.getByRole('list', { name: 'Starting realms' }).locator('details.entry');
  await expect(origin).toHaveAttribute('open', '');
  await origin.locator('.entry-prose > p', { hasText: 'Part 12.' }).click();
  await expect(origin).not.toHaveAttribute('open');
  await expect(origin.locator('summary')).toBeInViewport({ ratio: 1 });
});

test.describe('a phone', () => {
  const { viewport, userAgent, isMobile, hasTouch } = devices['Pixel 7'];
  test.use({ viewport, userAgent, isMobile, hasTouch });

  test('reads the frame at the head of the opened entry', async ({ page }, testInfo) => {
    await openHeritage(page);
    await row(page, 'Second').locator('.entry-name').tap();
    const frame = entry(page, 'Second').locator('.entry-preview');
    await expect(frame).toHaveText(FRAME);
    // The tap puts the focus on the row, which must not open the card as well.
    await page.waitForTimeout(400);
    await expect(card(page)).toBeHidden();
    expect((await frame.boundingBox())!.height).toBeGreaterThan(40);
    await page.screenshot({ path: testInfo.outputPath('phone.png') });
    await frame.tap();
    await expect(entry(page, 'Second')).not.toHaveAttribute('open');

    // Closed from deep in the text, the row comes back clear of the sticky Contents bar.
    await row(page, 'Second').locator('.entry-name').tap();
    const deep = entry(page, 'Second').locator('.entry-prose > p', { hasText: 'Part 12.' });
    await deep.scrollIntoViewIfNeeded();
    await deep.tap();
    await expect(entry(page, 'Second')).not.toHaveAttribute('open');
    const bar = (await page.locator('.toc-fold').boundingBox())!;
    const name = (await row(page, 'Second').locator('.entry-name').boundingBox())!;
    expect(name.y).toBeGreaterThanOrEqual(bar.y + bar.height);
    await page.screenshot({ path: testInfo.outputPath('phone-closed-again.png') });
  });
});
