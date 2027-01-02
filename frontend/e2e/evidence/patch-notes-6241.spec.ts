import { test, expect, type Page, type TestInfo } from '@playwright/test';

/**
 * Review evidence for #6241 on the production bundle: the patch notes page as a visitor
 * reads it on a desktop and on a phone, the page before any notes exist, and the page when
 * they cannot be read. `/api/**` is answered by fixtures shaped like the server's answers;
 * the notes are stand-ins, not text for the game.
 */
const shoot = (page: Page, info: TestInfo, name: string) =>
  page.screenshot({ path: info.outputPath(name), animations: 'disabled' });

const NOTES = [
  {
    version: 'v0.3.0',
    published_at: '2027-01-09T12:00:00Z',
    text: '## PLACEHOLDER heading\n\nPLACEHOLDER paragraph about a change.\n\n- PLACEHOLDER first item\n- PLACEHOLDER second item with **bold** words',
  },
  { version: 'v0.2.0', published_at: '2027-01-05T12:00:00Z', text: 'PLACEHOLDER older notes.' },
];

async function answer(page: Page, notes: object) {
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === '/api/user/') return route.fulfill({ status: 200, body: '' });
    if (pathname === '/api/patch-notes/') return route.fulfill(notes);
    return route.fulfill({ json: [] });
  });
  await page.goto('/patch-notes');
}

for (const [name, width] of [
  ['desktop', 1280],
  ['phone', 390],
] as const) {
  test(`a visitor reads the newest version first on a ${name}`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 800 });
    await answer(page, { json: NOTES });
    await expect(page.getByRole('heading', { level: 2 })).toHaveText(['v0.3.0', 'v0.2.0']);
    await expect(page.getByRole('heading', { level: 3 })).toHaveText('PLACEHOLDER heading');
    await expect(page.getByRole('article').getByRole('listitem').first()).toHaveCSS(
      'list-style-type',
      'disc'
    );
    await shoot(page, info, `01-notes-${name}.png`);
  });
}

test('the page before any version has notes', async ({ page }, info) => {
  await answer(page, { json: [] });
  await expect(page.getByText('No patch notes yet.')).toBeVisible();
  await shoot(page, info, '02-no-notes.png');
});

test('the page when the notes cannot be read', async ({ page }, info) => {
  await answer(page, { status: 503, json: { detail: 'Patch notes are not available right now.' } });
  await expect(page.getByRole('alert')).toHaveText('Patch notes did not load.', {
    timeout: 20_000,
  });
  await shoot(page, info, '03-not-loaded.png');
});
