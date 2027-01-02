import { expect, test } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/** Regression for #6271: a Durance rite is answered over the room, and the room stays. */

const TESTAMENT = 'I came up from the river and I will not go back.';
const RITE = 'Ritual of the Durance: Registration';
const SUMMARY = { id: 7, ritual: 3, ritual_name: RITE, initiator_name: 'Hall Trainer' };

test('answering a Durance invitation from the room', async ({ page }, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/magic/rituals/sessions/?character=*', (route) =>
    route.fulfill({ json: [SUMMARY] })
  );
  await page.route('**/api/magic/rituals/sessions/7/', (route) =>
    route.fulfill({
      json: {
        ...SUMMARY,
        participation_rule: 'INDUCTION',
        initiator_id: 41,
        proposed_terms: '',
        session_kwargs: {},
        session_references: [],
        terms: [],
        participant_fields: [
          { name: 'testament', type: 'textarea', label: 'Testament', applies_to: 'candidate_only' },
        ],
        participants: [
          { character_sheet_id: 41, character_name: 'Hall Trainer', state: 'ACCEPTED' },
          {
            character_sheet_id: CHARACTER.character_id,
            character_name: CHARACTER.name,
            state: 'INVITED',
          },
        ],
      },
    })
  );
  await page.route('**/api/magic/rituals/sessions/7/accept/', (route) =>
    route.fulfill({ json: { fired: true } })
  );
  await page.route('**/api/progression/durance/status/**', (route) =>
    route.fulfill({ json: { site_present: true, eligible_paths: [], unlock_gate: null } })
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  await reachReadySession(page, { scene: false });

  await expect(page.getByRole('button', { name: 'Convene the Durance' })).toBeVisible();
  await page.screenshot({
    animations: 'disabled',
    path: info.outputPath('the-rites-in-the-room-panel.png'),
  });

  await page.getByRole('button', { name: RITE }).click();
  await page.getByLabel('Testament').fill(TESTAMENT);
  await page.screenshot({
    animations: 'disabled',
    path: info.outputPath('the-testament-over-the-room.png'),
  });

  const sent = page.waitForRequest('**/api/magic/rituals/sessions/7/accept/');
  await page.getByTestId('accept-button').click();
  expect((await sent).postDataJSON().participant_kwargs).toEqual({ testament: TESTAMENT });
  await expect(page.getByLabel('Testament')).toHaveCount(0);
  expect(new URL(page.url()).pathname).toBe('/game');
});
