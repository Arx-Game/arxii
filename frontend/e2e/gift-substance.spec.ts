import { test, expect, type Page } from '@playwright/test';

/**
 * A gift's substance and Primum (#5018, #5125), against a live server (no mocked /api/**).
 *
 * Needs the rows `integration_tests.live_seeds.seed_gift_substance_spec` writes for
 * e2e_test_account: a shadow caster in an ordinary-lit hall, with the scene "Shadows in the
 * Hall" running there and the account as its GM. Runs with `--config e2e.backend.config.ts`.
 *
 * Calling shadow up costs one shared amount of anima and no resonance. Each step reads back
 * what the server kept: the card's cost comes from the server, and the conjuring and the GM's
 * mark are read again after a fresh load.
 */

const COST = /free, your control covers it|\d+ anima/;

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

async function openCast(page: Page, id: number) {
  await page.goto(`/scenes/${id}`);
  await page.locator('button:has(svg.lucide-swords)').click();
  await page.getByRole('button', { name: /Cast/ }).click();
  await expect(page.getByTestId('gift-conjure-row')).toBeVisible({ timeout: 15000 });
}

test.describe.configure({ mode: 'serial' });

test.describe('a gift substance in a social scene', () => {
  test('the card shows the conjuring and the power it brings', async ({ page }) => {
    await logIn(page);
    const id = await sceneId(page);
    await openCast(page, id);

    const row = page.getByTestId('gift-conjure-row');
    await expect(row.getByRole('button', { name: 'Conjure shadow' })).toBeEnabled();
    await expect(row).toContainText(COST);
    await expect(row).toContainText(/Anima: \d+ · after: \d+/);
    await expect(row).not.toContainText(/resonance/i);

    // Scoped to the cast list: the scene log may hold a line with the same name.
    await page
      .locator('#cast-section')
      .getByRole('button', { name: new RegExp(TECHNIQUE) })
      .first()
      .click();
    const lines = page.getByTestId('surroundings-lines').last();
    await expect(lines).toContainText('Conjures shadow', { timeout: 15000 });
    await expect(lines).toContainText(COST);
    await expect(lines).toContainText('Shadow around you');
    await expect(lines).toContainText('Shadow adds');
    await expect(lines).toContainText(/\+\d+ power/);
    await expect(lines).not.toContainText(/resonance/i);
    await page.screenshot({
      path: test.info().outputPath('01-cast-card-free-conjure.png'),
      fullPage: true,
    });
  });

  test('the scene GM sees Present here in the Stage tab', async ({ page }) => {
    await logIn(page);
    const id = await sceneId(page);
    await page.goto(`/scenes/${id}`);
    await page.getByRole('tab', { name: 'Stage' }).click();
    await page.getByTestId('gm-stage-mode-select').selectOption('present');
    const present = page.getByTestId('gm-stage-present-here');
    await expect(present.getByTestId('gm-stage-substance-select')).toContainText('shadow');
    await present.getByTestId('gm-stage-substance-select').selectOption({ label: 'shadow' });
    const marked = page.waitForResponse(
      (r) => r.url().includes('/dispatch/') && r.request().method() === 'POST'
    );
    await present.getByTestId('gm-stage-mark-present').click();
    expect((await marked).status()).toBe(200);
    await expect(present.getByText('Marked in this scene')).toBeVisible();
    await page.screenshot({
      path: test.info().outputPath('02-gm-present-here.png'),
      fullPage: true,
    });

    // The mark comes off again, so the next test starts in ordinary light.
    const removed = page.waitForResponse(
      (r) => r.url().includes('/dispatch/') && r.request().method() === 'POST'
    );
    await present.getByRole('button', { name: 'Remove' }).click();
    expect((await removed).status()).toBe(200);
    await expect(present.getByText('Marked in this scene')).toHaveCount(0);
  });

  test('calling it up with no technique raises the place and the room keeps it', async ({
    page,
  }) => {
    await logIn(page);
    const id = await sceneId(page);
    await openCast(page, id);

    const called = page.waitForResponse(
      (r) => r.url().includes('/dispatch/') && r.request().method() === 'POST'
    );
    await page.getByRole('button', { name: 'Conjure shadow' }).click();
    const response = await called;
    expect(response.status()).toBe(200);
    expect(((await response.json()) as { message: string }).message).toMatch(
      /^You conjure shadow\. Cost: (free|\d+ anima)\.$/
    );
    await page.screenshot({
      path: test.info().outputPath('03-conjured.png'),
      fullPage: true,
    });

    // Read it back from the server: the place now holds shadow, so a cast conjures nothing
    // and its card lists the place as a source of power.
    await openCast(page, id);
    await page
      .locator('#cast-section')
      .getByRole('button', { name: new RegExp(TECHNIQUE) })
      .first()
      .click();
    const lines = page.getByTestId('surroundings-lines').last();
    await expect(lines).toContainText('Shadow around you', { timeout: 15000 });
    await expect(lines).not.toContainText('Conjures shadow');
  });
});
