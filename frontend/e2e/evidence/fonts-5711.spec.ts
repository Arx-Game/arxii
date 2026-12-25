import { readFileSync } from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

import { expect, test, type Locator, type Page } from '@playwright/test';

import { mockRestRoutes, pushForeignPose, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5711: the client's own fonts, on the production build with the API
 * answered here. The front page on a phone, every address the built client asks for, a
 * player's Display settings across a reload, and the look of one staff admin preview.
 */
const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const SERIF = /^"Brygada 1918"/;
const SANS = /^"Sofia Sans Semi Condensed"/;
const POSE = 'Nyx turns the signet ring once on her finger, and does not answer at once.';

/** A signed-out visitor, in a month with a scene count as long as it is likely to get. */
async function mockFrontPage(page: Page): Promise<void> {
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/user/') {
      await route.fulfill({ status: 200, body: '' });
    } else if (url.pathname === '/api/scenes/') {
      await route.fulfill({ json: { count: 1248, next: null, previous: null, results: [] } });
    } else if (url.pathname === '/api/scenes/spotlight/') {
      await route.fulfill({ json: { in_progress: [], recent: [] } });
    } else {
      await route.fulfill({ json: [] });
    }
  });
}

/** How many rows of text an element is drawn on. */
const rows = (line: Locator) =>
  line.evaluate((node) => {
    const range = document.createRange();
    range.selectNodeContents(node);
    return new Set([...range.getClientRects()].map((rect) => Math.round(rect.top))).size;
  });

for (const [width, expectedRows] of [
  [390, 1],
  [360, 1],
  // The words alone are wider than this screen, so they take a second row.
  [320, 2],
]) {
  test(`front page at ${width} px: the scene count is whole`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 844 });
    await mockFrontPage(page);
    await page.goto('/');
    const line = page.locator('.gatefold-hero-plays');
    await expect(line).toContainText('1248 public scenes concluded this month');
    await page.evaluate(() => document.fonts.ready);
    const { left, right } = await line.evaluate((node) => {
      const range = document.createRange();
      range.selectNodeContents(node);
      const text = range.getBoundingClientRect();
      return { left: text.left, right: text.right };
    });
    expect(left, 'the line starts inside the screen').toBeGreaterThanOrEqual(0);
    expect(right, 'the line ends inside the screen').toBeLessThanOrEqual(width);
    expect(await rows(line)).toBe(expectedRows);
    await page.screenshot({ path: testInfo.outputPath(`front-${width}.png`) });
  });
}

test('the built client asks no other server for anything', async ({ page, baseURL }, testInfo) => {
  const asked: string[] = [];
  page.on('request', (request) => asked.push(request.url()));
  await mockFrontPage(page);
  for (const address of ['/', '/login', '/roster']) {
    await page.goto(address);
    await page.waitForLoadState('networkidle');
    await page.evaluate(() => document.fonts.ready);
  }
  const elsewhere = asked.filter((url) => /^https?:/.test(url) && !url.startsWith(baseURL ?? ''));
  const fonts = [...new Set(asked.filter((url) => url.endsWith('.woff2')))];
  await testInfo.attach('network.txt', { body: asked.join('\n'), contentType: 'text/plain' });
  console.log(`${asked.length} requests, ${elsewhere.length} to another server`);
  console.log(fonts.join('\n'));
  expect(elsewhere).toEqual([]);
  expect(fonts.length).toBeGreaterThan(0);
  await page.goto('/');
  await page.screenshot({ path: testInfo.outputPath('front-desktop.png') });
});

/** Opens the game, delivers one pose, and returns the line it is drawn on. */
async function readAPose(page: Page): Promise<Locator> {
  const [connection] = await reachReadySession(page);
  pushForeignPose(connection, { content: POSE });
  const pose = page.getByTestId('pose-unit').getByText(POSE);
  await expect(pose).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  return pose;
}

const fontOf = (line: Locator) =>
  line.evaluate((node) => {
    const style = getComputedStyle(node);
    return { family: style.fontFamily, size: style.fontSize };
  });

test('a player who picks the sans font still has it after a reload', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockRestRoutes(page);
  const settings = page.locator('details', { hasText: 'Display settings' });
  const choice = settings.getByLabel('Prose font');

  const first = await readAPose(page);
  expect(await fontOf(first)).toEqual({ family: expect.stringMatching(SERIF), size: '16px' });
  await settings.locator('summary').click();
  await expect(choice).toHaveValue('serif');
  await page.screenshot({ path: testInfo.outputPath('display-1-default.png') });

  await choice.selectOption('sans');
  expect((await fontOf(first)).family).toMatch(SANS);
  await page.screenshot({ path: testInfo.outputPath('display-2-sans-chosen.png') });

  // Opening the address again loads the whole page anew.
  const second = await readAPose(page);
  expect((await fontOf(second)).family).toMatch(SANS);
  await settings.locator('summary').click();
  await expect(choice).toHaveValue('sans');
  await page.screenshot({ path: testInfo.outputPath('display-3-after-reload.png') });
});

test('a sans choice saved before this change is kept', async ({ page }) => {
  // The row the client before this change stored for account 1 when its player used the settings.
  await page.addInitScript(() =>
    window.localStorage.setItem(
      'arx:play-preferences:v2:account:1',
      JSON.stringify({ proseSize: 14, proseFamily: 'sans', limitMeasure: false, measure: 90 })
    )
  );
  await mockRestRoutes(page);
  const pose = await readAPose(page);
  expect(await fontOf(pose)).toEqual({ family: expect.stringMatching(SANS), size: '14px' });
});

test('a staff admin preview is set in Georgia and loads no font', async ({ page }, testInfo) => {
  // Django renders this page, so the browser is given the template's own stylesheet and
  // made-up text in the classes the template uses.
  const template = readFileSync(
    path.join(REPO_ROOT, 'src/web/templates/admin/upbringing_builder/_preview.html'),
    'utf8'
  );
  const style = template.match(/<style>[\s\S]*?<\/style>/)?.[0] ?? '';
  const asked: string[] = [];
  page.on('request', (request) => asked.push(request.url()));
  await page.setViewportSize({ width: 900, height: 700 });
  await page.setContent(`<!doctype html>${style}
    <p class="cg-label">Preview, read only</p>
    <h1>Lamplighter's Ward</h1>
    <p class="cg-frame">You grew up in the row of houses behind the lamp works.</p>
    <section class="cg-question">
      <p class="cg-label">Question 1</p>
      <h2>Who taught you to read the wicks?</h2>
      <div class="cg-stance-row">
        <div class="cg-entry-row"><strong>An aunt</strong><span>2 pts</span></div>
        <p>She kept the last lamp on the hill.</p>
      </div>
    </section>`);
  for (const part of ['h1', 'h2', '.cg-frame', '.cg-label >> nth=0']) {
    const family = (await fontOf(page.locator(part))).family;
    expect(family, part).toBe('Georgia, serif');
  }
  expect(template).not.toContain('fonts.googleapis.com');
  expect(asked).toEqual([]);
  await page.screenshot({ path: testInfo.outputPath('admin-preview.png') });
});
