import { test, expect, type Page } from '@playwright/test';

/**
 * The cast card warns before a cast that costs more anima than she has (#5397).
 *
 * Run against a live server, after
 * `integration_tests.live_seeds.seed_soulfray_shortfall_spec(username='e2e_test_account')` has
 * run on its database: `just shot --spec e2e/evidence/soulfray-shortfall-5397.spec.ts`.
 *
 * Expected, written from the issue before running: Vesper Shade has 3 anima and Veil of Dusk
 * costs 4, so the cast takes her 1 anima below zero. Picking Veil of Dusk shows one gate that
 * reads "This costs 1 more anima than you have, so it will leave you in Fraying." The Cast
 * button is disabled until she ticks the box beside it, and ticking enables it. The spec does
 * not cast, so it can run again on the same database.
 */

const SCENE_NAME = 'Shadows in the Hall';
const TECHNIQUE = 'Veil of Dusk';

async function logIn(page: Page) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill('e2e_test_account');
  await page.getByPlaceholder('Password').fill('TestPass123!');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

async function sceneId(page: Page): Promise<number> {
  const res = await page.request.get(`/api/scenes/?search=${encodeURIComponent(SCENE_NAME)}`);
  expect(res.ok()).toBe(true);
  const body = (await res.json()) as { results?: { id: number; name: string }[] };
  const scene = (body.results ?? []).find((row) => row.name === SCENE_NAME);
  expect(scene, `${SCENE_NAME} is running`).toBeTruthy();
  return scene!.id;
}

for (const theme of ['light', 'dark'] as const) {
  test(`the cast card names the stage and waits for her in the ${theme} theme`, async ({
    browser,
  }, testInfo) => {
    test.setTimeout(120_000);
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      colorScheme: theme,
    });
    await context.addInitScript((value) => {
      window.localStorage.setItem('theme', value);
    }, theme);
    const page = await context.newPage();
    await logIn(page);
    const id = await sceneId(page);

    await page.goto(`/scenes/${id}`);
    await page.locator('button:has(svg.lucide-swords)').click();
    await page.getByRole('button', { name: /Cast/ }).click();
    await page
      .locator('#cast-section')
      .getByRole('button', { name: new RegExp(TECHNIQUE) })
      .first()
      .click();

    const gate = page.getByTestId('cast-shortfall-gate');
    await expect(gate).toBeVisible({ timeout: 15000 });
    await expect(gate).toContainText(
      'This costs 1 more anima than you have, so it will leave you in Fraying.'
    );

    const cast = page.getByRole('button', { name: new RegExp(`^Cast ${TECHNIQUE}`) });
    await expect(cast).toBeDisabled();
    await page.screenshot({ path: testInfo.outputPath(`card-waiting-${theme}.png`) });

    await page.getByTestId('cast-shortfall-checkbox').click();
    await expect(cast).toBeEnabled();
    await page.screenshot({ path: testInfo.outputPath(`card-accepted-${theme}.png`) });
    await context.close();
  });
}
