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

test('02 a dangerous job is taken in the dialog', async ({ page }, info) => {
  await mockRestRoutes(page);
  const talk = {
    role_id: 3,
    current_rapport: 0,
    closed: false,
    available_offers: [
      { id: 44, label: 'Lorem danger', kind: 'mission', is_final: true, rapport_requirement: 0 },
    ],
  };
  await page.route('**/api/npc-services/interactions/start/', (route) =>
    route.fulfill({ status: 201, json: talk })
  );
  await page.route('**/api/npc-services/interactions/resolve/', (route) =>
    route.fulfill({
      json: route.request().postDataJSON().acknowledge_risk
        ? { ...talk, closed: true, available_offers: [], last_result_message: 'Lorem accepted.' }
        : {
            ...talk,
            risk_warning:
              'This job is dangerous (risk tier 4). At stake:\n  - The usual hazards of work at this tier.',
          },
    })
  );
  await reachReadySession(page, { npcGivers: [{ role_id: 3, name: 'Lorem' }] });
  await page.getByRole('button', { name: 'Talk', exact: true }).click();
  await page.getByRole('button', { name: /Lorem danger/ }).click();
  await expect(page.getByText('This job is dangerous')).toBeVisible();
  await page.screenshot({ path: info.outputPath('01-at-stake.png'), animations: 'disabled' });
  await page.getByRole('button', { name: 'Take the job' }).click();
  await expect(page.getByRole('button', { name: 'Done' })).toBeVisible();
});
