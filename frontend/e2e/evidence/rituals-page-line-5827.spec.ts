import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Picture for #5827: the Rituals page after a ritual for one person, with the server's own
 * line. The ritual and the line are made up; what the real server sends is asserted in
 * `test_threads_and_rituals_journeys.py`.
 */

const RITUAL = {
  id: 1,
  name: 'Rite of Washing',
  description: 'A made-up rite.',
  narrative_prose: '',
  execution_kind: 'CEREMONY',
  participation_rule: 'SINGLE_ACTOR',
  client_hosted: false,
  input_schema: null,
};

test('the server line after a ritual for one person', async ({ page }, testInfo) => {
  await mockRestRoutes(page);
  const list = { json: { count: 1, next: null, previous: null, results: [RITUAL] } };
  await page.route('**/api/magic/rituals/?*', (route) => route.fulfill(list));
  await page.route('**/api/magic/rituals/', (route) => route.fulfill(list));
  await page.route('**/api/magic/rituals/perform/**', (route) =>
    route.fulfill({
      json: { ritual_id: 1, execution_kind: 'CEREMONY', message: 'You begin Rite of Washing.' },
    })
  );

  await page.goto('/rituals');
  await page.getByRole('button', { name: 'Perform' }).click();
  await page.getByTestId('ritual-perform-button').click();

  await expect(page.getByText('You begin Rite of Washing.')).toBeVisible();
  await expect(page.getByRole('dialog')).toBeHidden();
  await page.screenshot({ path: testInfo.outputPath('rituals-page-line.png') });
});
