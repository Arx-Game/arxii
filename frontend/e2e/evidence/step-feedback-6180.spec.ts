import { expect, test, type Page } from '@playwright/test';

import { COPY, CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';
import { mockRestRoutes } from '../support/gameHarness';

/**
 * Pictures for #6180: the Feedback button at the foot of a creation step, its box, the step
 * while staff read the character, and the staff list with a note from a player who has no
 * character. The production build with made-up answers.
 */

const API = '/api/character-creation';
const FEEDBACK = '/api/player-submissions/feedback/';

async function openIdentity(page: Page, answers: Record<string, unknown> = {}) {
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  draft.current_stage = 9;
  const table = { [`${API}/explanations/`]: COPY, ...answers };
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url());
    return pathname in table ? route.fulfill({ json: table[pathname] }) : route.fallback();
  });
  await page.goto('/characters/create');
  await expect(page.locator('.page-turn')).toBeVisible();
}

test('a note is sent with its step and saves nothing else', async ({ page }, testInfo) => {
  await openIdentity(page, { [FEEDBACK]: { id: 1 } });
  const button = page.getByRole('button', { name: 'Feedback', exact: true });
  await button.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('button.png') });

  const writes: string[] = [];
  page.on('request', (request) => {
    if (request.method() !== 'GET') writes.push(`${request.url()} ${request.postData()}`);
  });
  await button.click();
  await page.getByRole('textbox', { name: 'Feedback' }).fill('Lorem ipsum.');
  await page.keyboard.press('Tab');
  await page.screenshot({ path: testInfo.outputPath('box.png') });
  await page.getByRole('button', { name: 'Submit', exact: true }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(writes).toHaveLength(1);
  expect(writes[0]).toContain(`${FEEDBACK} {"description":"Lorem ipsum.","creation_stage":9}`);
});

test('a note not sent is still there after a reload (#6265)', async ({ page }, testInfo) => {
  await openIdentity(page, { [FEEDBACK]: { id: 1 } });
  const open = () => page.getByRole('button', { name: 'Feedback', exact: true }).click();
  const box = page.getByRole('textbox', { name: 'Feedback' });
  await open();
  await box.fill('Lorem ipsum.');
  await page.reload();
  await open();
  await expect(box).toHaveValue('Lorem ipsum.');
  await page.screenshot({ path: testInfo.outputPath('kept-after-reload.png') });

  await page.getByRole('button', { name: 'Submit', exact: true }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.reload();
  await open();
  await expect(box).toHaveValue('');
});

test('a blank label takes the button away', async ({ page }) => {
  await openIdentity(page, { [`${API}/explanations/`]: { ...COPY, feedback_link: '' } });
  await expect(page.locator('.step-feedback')).toHaveCount(0);
});

test('the box opens while staff read the character', async ({ page }, testInfo) => {
  await openIdentity(page, {
    [`${API}/drafts/${DRAFT_ID}/application/`]: { id: 1, status: 'submitted', comments: [] },
  });
  await expect(page.getByRole('status', { name: 'Editing' })).toBeVisible();
  await page.getByRole('button', { name: 'Feedback', exact: true }).click();
  await expect(page.getByRole('textbox', { name: 'Feedback' })).toBeEnabled();
  await page.screenshot({ path: testInfo.outputPath('while-in-review.png') });
});

test('staff read the step and filter by it', async ({ page }, testInfo) => {
  await mockRestRoutes(page, { staff: true });
  const note = {
    id: 1,
    reporter_account: 2,
    reporter_account_username: 'newcomer',
    reporter_persona: null,
    reporter_persona_name: null,
    description: 'Lorem ipsum.',
    creation_stage: 6,
    location: null,
    created_at: '2026-12-31T12:00:00Z',
    status: 'open',
  };
  await page.route(`**${FEEDBACK}*`, (route) => {
    const step = new URL(route.request().url()).searchParams.get('creation_stage');
    const results = step === null || step === '6' ? [note] : [];
    return route.fulfill({ json: { count: results.length, next: null, previous: null, results } });
  });
  await page.goto('/staff/feedback');
  await expect(page.getByText(/^newcomer · Gift/)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('staff-list.png') });
  await page.getByRole('button', { name: 'Path', exact: true }).click();
  await expect(page.getByText('No feedback found.')).toBeVisible();
});
