import { expect, test } from '@playwright/test';

import { MINE, SHEET, openSection } from '../support/sheetHarness';

/**
 * Review evidence for #6102: the card on the sheet's aura gives the resonance's own short text
 * and stays while the swirl moves on, and an affinity's name beside the aura opens its write-up.
 * The production build, with prepared data.
 */

const color = (name: string, affinity_name: string, color_hex: string, percent: number) => ({
  name,
  affinity_name,
  color_hex,
  percent,
  strength: 0,
  strength_name: '',
});

const PICTURE = {
  colors: [color('Audax', 'Primal', '#D23B2A', 50), color('Insidia', 'Abyssal', '#3A6FD8', 50)],
  strengths: 3,
  soulfray_stage: 0,
  soulfray_stages: 0,
  soulfray_name: '',
};

const long = (name: string) =>
  [1, 2, 3]
    .map((n) => `PLACEHOLDER ${name} paragraph ${n}. ${'A long line of the write-up. '.repeat(9)}`)
    .join('\n\n');

const ANSWERS = {
  [`/api/character-sheets/${MINE.character_id}/`]: {
    ...SHEET,
    magic: { ...SHEET.magic, aura: { ...SHEET.magic.aura, picture: PICTURE } },
  },
  '/api/magic/affinities/': [
    { id: 2, name: 'Primal', description: long('Primal') },
    { id: 3, name: 'Abyssal', description: long('Abyssal') },
  ],
  '/api/magic/resonances/': [
    { id: 1, name: 'Audax', description: 'PLACEHOLDER Audax in a line or two.' },
    { id: 2, name: 'Insidia', description: 'PLACEHOLDER Insidia in a line or two.' },
  ],
};

test('the card holds still while the aura swirls on', async ({ page }, testInfo) => {
  await openSection(page, 'Magic', ANSWERS);
  const canvas = page.getByTestId('aura-picture').locator('canvas');
  await canvas.scrollIntoViewIfNeeded();
  const box = (await canvas.boundingBox())!;
  /** Which of the two colours is drawn where the mouse rests: red is Audax. */
  const drawn = () =>
    canvas.evaluate((element: HTMLCanvasElement) => {
      const [red, , blue] = element
        .getContext('2d')!
        .getImageData(element.width * 0.62, element.height * 0.5, 1, 1).data;
      return red > blue ? 'Audax' : 'Insidia';
    });

  await page.mouse.move(box.x + box.width * 0.62, box.y + box.height * 0.5);
  const card = page.getByTestId('aura-card');
  await expect(card).toBeVisible();
  const words = (await card.textContent())!;
  const name = words.startsWith('Audax') ? 'Audax' : 'Insidia';
  expect(words).toContain(`PLACEHOLDER ${name} in a line or two.`);
  expect(words).not.toContain('paragraph');
  await page.screenshot({ path: testInfo.outputPath('1-pointed.png') });

  await expect.poll(drawn, { timeout: 25_000 }).not.toBe(name);
  await expect(card).toHaveText(words);
  await page.screenshot({ path: testInfo.outputPath('2-the-swirl-moved-on.png') });
});

test("an affinity's name opens its write-up", async ({ page }, testInfo) => {
  await openSection(page, 'Magic', ANSWERS);
  await page.getByTestId('sheet-aura-sentence').getByRole('button', { name: 'primal' }).click();
  await expect(page.getByRole('dialog', { name: 'Primal' })).toContainText('Primal paragraph 3.');
  await page.screenshot({ path: testInfo.outputPath('primal.png'), animations: 'disabled' });

  await page.keyboard.press('Escape');
  await page.setViewportSize({ width: 390, height: 740 });
  await page.getByTestId('sheet-aura-sentence').getByRole('button', { name: 'primal' }).click();
  await expect(page.getByRole('dialog', { name: 'Primal' })).toBeInViewport();
  await page.screenshot({ path: testInfo.outputPath('primal-phone.png'), animations: 'disabled' });
});

test('an unsettled aura keeps its words, and a blank resonance gives its name', async ({
  page,
}, testInfo) => {
  await openSection(page, 'Magic', {
    ...ANSWERS,
    '/api/magic/resonances/': [],
    '/api/magic/character-auras/': [
      {
        id: 42,
        character: SHEET.id,
        shares: [],
        dominant_affinity: 'Primal',
        dominant_affinity_display: 'Primal',
        unsettled: true,
        unsettled_line: 'PLACEHOLDER unsettled line.',
        unsettled_affinity_name: 'Abyssal',
        picture: PICTURE,
        glimpse_state: 'NOT_STARTED',
        updated_at: '2026-12-30T00:00:00Z',
      },
    ],
  });
  await expect(page.getByTestId('sheet-aura-unsettled')).toHaveText('PLACEHOLDER unsettled line.');
  const words = page.getByTestId('sheet-aura-sentence');
  await expect(words.getByRole('button', { name: 'primal' })).toBeVisible();

  await expect(page.getByRole('img', { name: 'Aura' })).toBeVisible();
  const canvas = page.getByTestId('aura-picture').locator('canvas');
  await canvas.scrollIntoViewIfNeeded();
  const box = (await canvas.boundingBox())!;
  await page.mouse.move(box.x + box.width * 0.62, box.y + box.height * 0.5);
  await expect(page.getByTestId('aura-card')).toHaveText(/^(Audax\s*Primal|Insidia\s*Abyssal)$/);
  await page.screenshot({ path: testInfo.outputPath('unsettled-and-blank.png') });
});
