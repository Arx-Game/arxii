import { expect, test } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { listOf } from '../support/sheetHarness';

/** Pictures for #6119, against made-up rows. Regression for #6119. */

const RUN = {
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

test('01 a job that is over stays in Stories until it is paid', async ({ page }, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/missions/journal/', (route) => route.fulfill({ json: listOf([RUN]) }));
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
  await expect(page.getByTestId('story-unpaid-7')).toContainText('Report to Lorem in Ipsum Square');
  await page.screenshot({ path: info.outputPath('01-unpaid-job.png'), animations: 'disabled' });
  await page.getByRole('button', { name: 'Report in' }).click();
  await page.getByRole('button', { name: 'Report', exact: true }).click();
  await expect(page.getByText('Reported. 2s 5c earned.')).toBeVisible();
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
  await page.getByRole('button', { name: 'Back', exact: true }).click();
  await expect(page.getByText('This job is dangerous')).toHaveCount(0);
  await page.getByRole('button', { name: /Lorem danger/ }).click();
  await page.getByRole('button', { name: 'Take the job' }).click();
  await expect(page.getByRole('button', { name: 'Done' })).toBeVisible();
});

test('03 the notice board says where to go on', async ({ page }, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/missions/boards/**', (route) =>
    route.fulfill(
      route.request().method() === 'POST'
        ? { json: { instance_id: 7 } }
        : { json: listOf([{ template_id: 5, name: 'Lorem Job', summary: '' }]) }
    )
  );
  await reachReadySession(page, {
    objects: [{ dbref: '#9', name: 'a notice board', is_mission_board: true }],
  });
  await page.getByTestId(/^open-board-/).click();
  await page.getByTestId('take-posting-5').click();
  await expect(page.getByText('Taken. Continue under Stories.')).toBeVisible();
  await page.screenshot({ path: info.outputPath('01-board.png'), animations: 'disabled' });
});

test('04 the journal links to the Play page', async ({ page }, info) => {
  await mockRestRoutes(page, { availableCharacters: [CHARACTER] });
  const run = { ...RUN, status: 'active', current_node_key: 'start', report_to: [] };
  await page.route('**/api/missions/journal/', (route) => route.fulfill({ json: listOf([run]) }));
  await reachReadySession(page);
  await page.getByRole('button', { name: 'Stories', exact: true }).click();
  await page.locator('a[href="/missions/journal"]').first().click();
  const link = page.getByRole('link', { name: 'Continue on the Play page' });
  await expect(link).toBeVisible();
  await page.screenshot({ path: info.outputPath('01-journal.png'), animations: 'disabled' });
  await link.click();
  await expect(page).toHaveURL(/\/game$/);
});
