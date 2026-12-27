import { expect, test } from '@playwright/test';

import type { components } from '../../src/generated/api';
import { ENTRY_ID, SHEET_ID, open as openSheet } from '../support/sheetHarness';

/**
 * What a pact gives, on the pledge card of a character's own sheet. Every `/api/**` call is
 * answered here with made-up rows.
 */

type Schemas = components['schemas'];

const CARD: Schemas['PledgeCard'] = {
  id: 1,
  character_sheet: SHEET_ID,
  pledge: {
    id: 3,
    being: 8,
    being_name: 'The Lamp',
    name: 'The Long Watch',
    description: 'Keep a light burning.',
    favor_target: 20,
    span_weeks: 2,
    closing_rite_name: 'Rite of the Wick',
    pact_offer: {
      being_name: 'The Lamp',
      offer_name: 'The Lit Hand',
      offer_text: 'Carry my light, and I will carry you.',
      period_weeks: 2,
      commitments: [{ kind: 'favor_earned', amount: 8, notes: '' }],
      promises: ['Let no lamp near you go out.'],
      condition_effects: [],
      stages: [
        { name: 'Sworn', threshold: 1, effects: ['+10 Perception'], is_last: false },
        { name: 'Breached', threshold: 31, effects: [], is_last: true },
      ],
    },
  },
  state: 'ready',
  progress: 20,
  target: 20,
  time_limit: '2027-01-09T12:00:00Z',
  close_attempts: 0,
  retry_available: false,
  favor: 20,
  credits: [],
  terms: {
    being_id: 8,
    being_name: 'The Lamp',
    rate: { base: 100, chosen_bonus: 0, modifiers: 0, worn_bonus: 0, total: 100 },
    lines: [],
    weekly_deed_cap: 8,
  },
  requests: [],
};

for (const width of [1280, 390]) {
  test(`the pact on a pledge says what it gives, at ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await openSheet(page, `/characters/${ENTRY_ID}`, { '/api/worship/pledge-cards/': [CARD] });
    const offer = page.getByTestId('pact-offer');
    await expect(
      offer.getByRole('row', {
        name:
          'Benefits The Lamp becomes your patron and may offer you a powerful technique in a ' +
          'fight. You can name The Lamp when a technique calls a being into the fight. You ' +
          'also get the effects of your current stage, below.',
        exact: true,
      })
    ).toBeVisible();
    await offer.scrollIntoViewIfNeeded();
    await offer.screenshot({ path: info.outputPath(`pact-${width}.png`), animations: 'disabled' });
  });
}
