import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Pictures of a page that reads the server every five seconds, while no request gets
 * through, as during a restart of the server. The invitation is made up. The page, the
 * header and the query client are the built ones, and the browser itself drops the requests.
 */

const INVITATION = {
  id: 1,
  ritual_name: 'Rite of Washing',
  initiator_name: 'Mira',
  proposed_terms: '',
  expires_at: '2099-01-01T00:00:00Z',
};
const WRONG = 'Something went wrong';

test('a page keeps what it shows, and says so when it has nothing', async ({ page }, testInfo) => {
  let cut = false;
  let dropped = 0;
  await mockRestRoutes(page);
  await page.route('**/api/magic/rituals/sessions/**', (route) =>
    route.fulfill({ json: [INVITATION] })
  );
  await page.route('**/api/**', async (route) => {
    if (!cut) return route.fallback();
    if (route.request().url().includes('/rituals/sessions/')) dropped += 1;
    return route.abort('connectionrefused');
  });

  await page.goto('/rituals/sessions/inbox');
  await expect(page.getByTestId('inbox-row')).toContainText('Rite of Washing');

  // Every try of a poll fails: the first one and its two repeats.
  cut = true;
  await expect.poll(() => dropped, { timeout: 30_000 }).toBeGreaterThanOrEqual(6);
  await expect(page.getByTestId('inbox-row')).toContainText('Rite of Washing');
  await expect(page.getByText(WRONG)).toBeHidden();
  await page.screenshot({ path: testInfo.outputPath('cut-off-with-a-page-open.png') });

  // A page opened while only this read fails has nothing to show. The header stays.
  cut = false;
  await page.unroute('**/api/magic/rituals/sessions/**');
  await page.route('**/api/magic/rituals/sessions/**', (route) => route.abort('connectionrefused'));
  await page.reload();
  await expect(page.getByText(WRONG)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole('banner')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Ritual Invitations' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('nothing-to-show.png') });
});
