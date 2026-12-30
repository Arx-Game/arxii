import { expect, test } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { listOf } from '../support/sheetHarness';

/** Pictures for #6119, against made-up rows. Regression for #6119. */

test('01 a job that is over stays in Stories until it is paid', async ({ page }, info) => {
  const run = {
    instance_id: 7,
    template_name: 'Lorem Job',
    status: 'resolved',
    current_node_key: null,
    is_contract_holder: true,
    deeds: [],
    summary: '',
    epilogue: '',
    current_node_flavor: '',
    compass_rooms: [],
    compass_anywhere: false,
    pending_invites: [],
    participant_count: 1,
    tale: null,
    can_tell_tale: false,
    last_unseen_count: 0,
    report_to: ['Lorem in Ipsum Square'],
  };
  await mockRestRoutes(page);
  await page.route('**/api/missions/journal/', (route) => route.fulfill({ json: listOf([run]) }));
  await page.route('**/api/missions/journal/7/report/**', (route) =>
    route.fulfill({
      json: {
        id: 7,
        status: 'complete',
        style: 'accurate',
        embellish_success: null,
        dodge_success: null,
        money: 25,
      },
    })
  );
  await reachReadySession(page);
  await page.getByRole('button', { name: 'Stories', exact: true }).click();
  await expect(page.getByTestId('story-unpaid-7')).toContainText(
    'Report it to Lorem in Ipsum Square'
  );
  await page.screenshot({ path: info.outputPath('01-unpaid-job.png'), animations: 'disabled' });
  await page.getByRole('button', { name: 'Report in' }).click();
  await page.getByRole('button', { name: 'Report', exact: true }).click();
  await expect(page.getByText('Reported. You are paid 2s 5c.')).toBeVisible();
  await page.screenshot({ path: info.outputPath('02-paid.png'), animations: 'disabled' });
});
