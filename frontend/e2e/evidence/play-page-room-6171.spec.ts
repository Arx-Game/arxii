import { expect, test, type Page } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { overlapAfterLateLines } from '../support/lateLines';

/** The Play page keeps its lines apart and its controls on the screen, against made-up rows. Regression for #6171. */

async function play(page: Page, routes: Record<string, unknown> = {}) {
  await mockRestRoutes(page, { availableCharacters: [CHARACTER] });
  for (const [path, json] of Object.entries(routes)) {
    await page.route(`**${path}**`, (route) => route.fulfill({ json }));
  }
  await reachReadySession(page);
}

for (const mode of ['chronological', 'threads'] as const) {
  test(`01 a late line does not cover the others, ${mode}`, async ({ page }, info) => {
    const overlap = await overlapAfterLateLines(page, mode);
    await expect.poll(overlap).toBeLessThanOrEqual(1);
    await page.screenshot({ path: info.outputPath(`01-${mode}.png`) });
  });
}

const DOWNTIME = {
  '/api/downtime/next/': {
    downtime: {
      source: 'system',
      starts_at: new Date(Date.now() + 3600_000).toISOString(),
      expected_duration_minutes: 5,
      message: 'Lorem ipsum',
    },
  },
};

for (const [size, width, height] of [
  ['desktop', 1280, 720],
  ['phone', 390, 844],
] as const) {
  test(`02 the page ends at the bottom of the screen under a notice, ${size}`, async ({
    page,
  }, info) => {
    await play(page, DOWNTIME);
    await expect(page.getByText(/Scheduled downtime/)).toBeVisible();
    await page.setViewportSize({ width, height });
    await page.screenshot({ path: info.outputPath(`02-${size}.png`) });
    await page.evaluate(() => document.documentElement.classList.add('dark'));
    await page.screenshot({ path: info.outputPath(`02-${size}-dark.png`), animations: 'disabled' });
    const bottom = await page
      .locator('.play-workspace')
      .evaluate((el) => el.parentElement!.getBoundingClientRect().bottom);
    expect(bottom).toBeLessThanOrEqual(height);
  });
}

test('03 the reflection row is one line until it is opened', async ({ page }, info) => {
  const option = (id: number, label: string) => ({
    kind: 'resonance',
    id,
    label,
    replaces_waiting: id === 2,
  });
  await play(page, {
    '/api/magic/reflectables/': {
      results: [
        option(1, 'Lorem ipsum dolor sit amet, consectetur adipiscing elit'),
        option(2, 'Your Lorem'),
        option(3, 'The Mire you carry for Ipsum'),
      ],
    },
  });
  const row = page.getByTestId('reflecting-on-row');
  await expect(row).toBeVisible();
  await page.screenshot({ path: info.outputPath('03-folded.png') });
  expect((await row.boundingBox())!.height).toBeLessThanOrEqual(48);
  await row.getByText('Reflecting on').click();
  await page.getByRole('button', { name: 'Your Lorem' }).click();
  await row.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('03-open.png') });
  // Its choice is still missing, and the closed row says so, and what posting replaces.
  await row.getByText('Reflecting on').click();
  await expect(page.getByTestId('reflect-incomplete')).toBeVisible();
  await expect(page.getByTestId('reflect-replaces-warning')).toBeVisible();
  await page.screenshot({ path: info.outputPath('03-closed-again.png') });
  await row.getByText('Reflecting on').click();
  await page.getByRole('button', { name: 'Disown' }).click();
  await row.getByText('Reflecting on').click();
  await expect(row.getByText('Your Lorem: Disown')).toBeVisible();
  await page.screenshot({ path: info.outputPath('03-closed-with-choice.png') });
});

test('04 the Worn label leaves the name of the item readable', async ({ page }, info) => {
  const item = { id: 5, display_name: 'Plain Lorem Ipsum Clothes PLACEHOLDER', facets: [] };
  await play(page, {
    '/api/items/inventory/': { count: 1, next: null, previous: null, results: [item] },
    '/api/items/equipped-items/': {
      count: 1,
      next: null,
      previous: null,
      results: [{ id: 1, item_instance: 5 }],
    },
  });
  await page.getByRole('button', { name: 'Items' }).click();
  const worn = page.getByTestId('worn-badge-5');
  await expect(worn).toBeVisible();
  await page.screenshot({ path: info.outputPath('04-worn.png') });
  const name = (await page.getByText(item.display_name).boundingBox())!;
  const badge = (await worn.boundingBox())!;
  expect(badge.x + badge.width).toBeLessThanOrEqual(name.x);
});

test('05 a page still waiting for the account does not look signed out', async ({ page }, info) => {
  await mockRestRoutes(page);
  let answer = () => {};
  const held = new Promise<void>((resolve) => {
    answer = resolve;
  });
  await page.route('**/api/user/', async (route) => {
    await held;
    await route.fallback();
  });
  await page.goto('/profile/mail');
  await expect(page.getByRole('banner')).toBeVisible();
  await page.screenshot({ path: info.outputPath('05-waiting.png') });
  await expect(page.getByRole('main').getByText('Loading…')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Register' })).toHaveCount(0);
  answer();
  await expect(page.getByRole('heading', { name: 'Profile' })).toBeVisible();
});
