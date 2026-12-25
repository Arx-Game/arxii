import { test, expect, type Page, type Response } from '@playwright/test';

/**
 * Tying facets to a resonance (#5021), against a live server (no mocked /api/**).
 *
 * Needs the rows `integration_tests.live_seeds.seed_motif_facet_spec` writes for
 * e2e_test_account (the real-test workflow runs it after the server starts): the
 * character "Wren Facetbinder", played by that account and holding Moonsilver; the
 * facets Wolf, Silk and Moon; and the account's creation draft at the Gift stage with
 * Moonsilver as its gift resonance (the stage asks for no motif or facets, #5204). Runs
 * with `--config e2e.backend.config.ts`.
 *
 * Each test reads what it saved back from a fresh page load, so a write the page shows
 * but the server never kept fails here.
 */

const CHARACTER = 'Wren Facetbinder';

async function logIn(page: Page) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill('e2e_test_account');
  await page.getByPlaceholder('Password').fill('TestPass123!');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

/** Every API answer that came back 404 while the page was open. */
function watchNotFound(page: Page): string[] {
  const missing: string[] = [];
  page.on('response', (response: Response) => {
    if (response.status() === 404 && new URL(response.url()).pathname.startsWith('/api/')) {
      missing.push(response.url());
    }
  });
  return missing;
}

async function pickFacet(page: Page, scope: ReturnType<Page['getByTestId']>, name: string) {
  await scope.getByRole('button', { name: '+ Add facet' }).click();
  await page.getByRole('combobox', { name: 'Add facet' }).fill(name);
  await page.getByRole('option', { name, exact: true }).click();
}

async function openSpellbook(page: Page) {
  const entries = await page.request.get('/api/roster/entries/mine/');
  expect(entries.ok()).toBe(true);
  const mine = (await entries.json()) as { id: number; name: string }[];
  const entry = mine.find((row) => row.name === CHARACTER);
  expect(entry, `${CHARACTER} is one of the account's characters`).toBeTruthy();
  await page.goto(`/characters/${entry!.id}`);
  await page.getByRole('button', { name: 'Magic', exact: true }).click();
  const panel = page.getByTestId('motif-facet-panel');
  await expect(panel).toBeVisible({ timeout: 15000 });
  return panel;
}

test.describe('tying facets to a resonance', () => {
  test('the Spellbook Facets panel ties and unties a facet, and a reload keeps it', async ({
    page,
  }) => {
    await logIn(page);
    let panel = await openSpellbook(page);
    await expect(panel.getByText('Moonsilver')).toBeVisible();
    await expect(panel.getByTestId('motif-facet-chip')).toHaveCount(0);

    const tied = page.waitForResponse(
      (r) =>
        r.url().includes('/api/magic/motif-styles/bind-facet/') && r.request().method() === 'POST'
    );
    await pickFacet(page, panel, 'Wolf');
    expect((await tied).status()).toBe(200);
    await expect(panel.getByTestId('motif-facet-chip')).toHaveText(['Wolf']);

    // Read it back from the server, not from the page's own cache.
    await page.reload();
    panel = await openSpellbook(page);
    await expect(panel.getByTestId('motif-facet-chip')).toHaveText(['Wolf']);
    await page.screenshot({
      path: test.info().outputPath('spellbook-wolf-tied.png'),
      fullPage: true,
    });

    const untied = page.waitForResponse(
      (r) =>
        r.url().includes('/api/magic/motif-styles/unbind-facet/') && r.request().method() === 'POST'
    );
    await panel.getByRole('button', { name: 'Untie Wolf' }).click();
    expect((await untied).status()).toBe(200);
    await expect(panel.getByTestId('motif-facet-chip')).toHaveCount(0);

    await page.reload();
    panel = await openSpellbook(page);
    await expect(panel.getByTestId('motif-facet-chip')).toHaveCount(0);
    await page.screenshot({
      path: test.info().outputPath('spellbook-wolf-untied.png'),
      fullPage: true,
    });
  });

  // #5204: the motif and its facets are defined after creation, on the Spellbook above.
  test('the creation Gift stage asks for no motif and no facets, and for nothing that is gone', async ({
    page,
  }) => {
    await logIn(page);
    const missing = watchNotFound(page);

    await page.goto('/characters/create');
    await expect(page.locator('#glimpse-heading')).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId('gift-facets-field')).toHaveCount(0);
    await expect(page.locator('#motif')).toHaveCount(0);
    await expect(page.locator('.chapter-column').getByText(/motif|facet/i)).toHaveCount(0);
    await page.screenshot({
      path: test.info().outputPath('creation-no-motif.png'),
      fullPage: true,
    });

    // The removed resonance-associations call (and anything else) never 404ed.
    // The page asks whether staff are reviewing the draft (#5773); 404 there means no.
    const review = /^\/api\/character-creation\/drafts\/\d+\/application\/$/;
    expect(missing.filter((url) => !review.test(new URL(url).pathname))).toEqual([]);
  });
});
