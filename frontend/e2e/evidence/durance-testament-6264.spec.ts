import { expect, test } from '@playwright/test';

import { CHARACTER, mockRestRoutes } from '../support/gameHarness';

/** Regression for #6264: an invitation to a Durance rite has a box for the testament. */

const TESTAMENT = 'I came up from the river and I will not go back.';

for (const [name, size] of [
  ['desktop', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 664 }],
] as const) {
  test(`answering a Durance invitation at ${name} width`, async ({ page }, info) => {
    await mockRestRoutes(page);
    await page.route('**/api/magic/rituals/sessions/7/', (route) =>
      route.fulfill({
        json: {
          id: 7,
          ritual: 3,
          ritual_name: 'Ritual of the Durance: Registration',
          participation_rule: 'INDUCTION',
          initiator_id: 41,
          initiator_name: 'Ysmay Orrin',
          proposed_terms: '',
          session_kwargs: {},
          session_references: [],
          terms: [],
          participant_fields: [
            {
              name: 'testament',
              type: 'textarea',
              label: 'Testament',
              applies_to: 'candidate_only',
            },
          ],
          participants: [
            { character_sheet_id: 41, character_name: 'Ysmay Orrin', state: 'ACCEPTED' },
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
      route.fulfill({ json: {} })
    );
    await page.setViewportSize(size);
    await page.goto('/rituals/sessions/7');
    await page.getByTestId('respond-button').click();
    await page.getByLabel('Testament').fill(TESTAMENT);
    await expect(page.getByText('Choices (required to accept):')).toHaveCount(0);
    await page.screenshot({
      animations: 'disabled',
      path: info.outputPath(`the-testament-box-${name}.png`),
    });

    const sent = page.waitForRequest('**/api/magic/rituals/sessions/7/accept/');
    await page.getByTestId('accept-button').click();
    expect((await sent).postDataJSON().participant_kwargs).toEqual({
      testament: TESTAMENT,
    });
  });
}
