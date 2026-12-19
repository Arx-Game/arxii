import { test, expect, type Page } from '@playwright/test';

/**
 * A character with no anima ritual creates one from her sheet's Magic tab (#5210).
 *
 * Run against a live server, after
 * `integration_tests.live_seeds.seed_anima_ritual_create_spec(username='e2e_test_account')` has
 * run on its database: `just shot --spec e2e/evidence/anima-ritual-create-5210.spec.ts`.
 *
 * Expected, written from the approved spec before running: Wren Lanternkeeper's Magic tab shows
 * an "Anima ritual" heading with a "Create anima ritual" button and no ritual. The button opens
 * "Create Anima Ritual" with a name, a description, a statistic, a skill and two resonance
 * pickers (Hollow under what she feels, Ruin under what it does to the other person), and no
 * narrative prose or difficulty. Create stays disabled until the name, description, statistic
 * and skill are filled. After Create the dialog closes and the tab shows her description and the
 * tags willpower, Ritualism, Hollow and Ruin, and the button is gone. The seed takes the ritual
 * away again, so the spec can run twice.
 */

const CHARACTER = 'Wren Lanternkeeper';
const DESCRIPTION = 'Wren keeps a candle lit through the night and speaks her losses to it.';

async function logIn(page: Page) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill('e2e_test_account');
  await page.getByPlaceholder('Password').fill('TestPass123!');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

async function entryId(page: Page): Promise<number> {
  const res = await page.request.get('/api/roster/entries/mine/');
  expect(res.ok()).toBe(true);
  const rows = (await res.json()) as { id: number; name: string }[];
  const row = rows.find((entry) => entry.name === CHARACTER);
  expect(row, `${CHARACTER} is played by the test account`).toBeTruthy();
  return row!.id;
}

test('a character with no anima ritual creates one from the Magic tab', async ({
  page,
}, testInfo) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await logIn(page);
  const id = await entryId(page);

  await page.goto(`/characters/${id}`);
  await page.getByRole('button', { name: 'Magic', exact: true }).click();
  const create = page.getByTestId('spellbook-anima-ritual-create');
  await expect(create).toBeVisible({ timeout: 15000 });
  await expect(page.getByTestId('spellbook-anima-ritual')).toHaveCount(0);
  await create.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('1-no-ritual-yet.png') });

  await page.getByTestId('anima-ritual-create-button').click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByText('Create Anima Ritual')).toBeVisible();
  await expect(dialog.getByTestId('field-narrative-prose')).toHaveCount(0);
  await expect(dialog.getByTestId('field-target-difficulty')).toHaveCount(0);
  const submit = dialog.getByRole('button', { name: 'Create', exact: true });
  await expect(submit).toBeDisabled();
  await dialog.screenshot({ path: testInfo.outputPath('2a-dialog-empty.png') });

  await dialog.getByTestId('field-name').fill('The Lantern Vigil');
  await dialog.getByTestId('field-description').fill(DESCRIPTION);
  await dialog.getByLabel('Statistic').selectOption({ label: 'Willpower' });
  await dialog.getByLabel('Skill').selectOption({ label: 'Ritualism' });
  await dialog.getByRole('button', { name: 'Hollow' }).click();
  await dialog.getByRole('button', { name: 'Ruin' }).click();
  await expect(submit).toBeEnabled();
  await dialog.screenshot({ path: testInfo.outputPath('2-dialog-filled.png') });

  await submit.click();
  await expect(dialog).toHaveCount(0);
  const ritual = page.getByTestId('spellbook-anima-ritual');
  await expect(ritual).toBeVisible({ timeout: 15000 });
  await expect(ritual).toContainText(DESCRIPTION);
  for (const tag of ['willpower', 'Ritualism', 'Hollow', 'Ruin']) {
    await expect(ritual).toContainText(tag);
  }
  await expect(page.getByTestId('anima-ritual-create-button')).toHaveCount(0);
  await ritual.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('3-ritual-created.png') });
});
