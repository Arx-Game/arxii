import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes, NYX, pushLine, reachReadySession } from '../support/gameHarness';

/** Pictures for #6111: what a new player met on a phone, and a mute where no scene is running. */

const PHONE = { width: 390, height: 844 };
const EMPTY = { count: 0, next: null, previous: null, results: [] };

async function expectNoWiderThanThePhone(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    PHONE.width
  );
}

test('the roster and the scene list fit a phone', async ({ page }, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/roster/rosters/', (route) =>
    route.fulfill({
      json: ['Active', 'Available', 'Inactive', 'Gallery'].map((name, index) => ({
        id: index + 1,
        name,
        description: '',
        available_count: 12,
      })),
    })
  );
  await page.route('**/api/roster/entries/?**', (route) => route.fulfill({ json: EMPTY }));
  await page.route('**/api/scenes/**', (route) => route.fulfill({ json: EMPTY }));
  await page.setViewportSize(PHONE);

  await page.goto('/roster');
  await expect(page.getByPlaceholder('Class')).toBeVisible();
  await page.screenshot({ path: info.outputPath('roster.png') });
  await expectNoWiderThanThePhone(page);

  await page.goto('/scenes');
  await expect(page.getByRole('table')).toBeVisible();
  await page.screenshot({ path: info.outputPath('scenes.png') });
  await expectNoWiderThanThePhone(page);
});

test('the side panel fills a phone, and a muted pose folds with no scene running', async ({
  page,
}, info) => {
  const persona = { id: NYX.persona_id, name: NYX.name, thumbnail_url: '' };
  const words = 'Nyx taps the table until somebody looks.';
  await mockRestRoutes(page);
  await page.route('**/api/interactions/902/', (route) =>
    route.fulfill({ json: { id: 902, persona, content: words, line: words } })
  );
  const [connection] = await reachReadySession(page, { scene: false });
  pushLine(connection, { content: '', line: '', is_muted: true, scene_id: null });

  await expect(page.getByText('Show 1 hidden')).toBeVisible();
  await expect(page.getByTestId('ambient-line')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('muted-with-no-scene.png') });
  await page.getByText('Show 1 hidden').click();
  await expect(page.getByTestId('ambient-line')).toContainText('taps the table');

  await page.setViewportSize(PHONE);
  await page.getByRole('button', { name: 'Sidebar', exact: true }).click();
  const panel = page.getByRole('complementary', { name: 'Play sidebar' });
  await expect.poll(async () => (await panel.boundingBox())!.width).toBeGreaterThan(380);
  await page.screenshot({ path: info.outputPath('side-panel.png') });
});
