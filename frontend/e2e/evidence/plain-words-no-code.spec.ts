import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';
import { ENTRY_ID, SHEET, SHEET_ID, listOf, open as openSheet } from '../support/sheetHarness';

/**
 * A claim names how it ended instead of the stored value, and a request that never gets an
 * answer says so in plain words instead of the browser's "Failed to fetch". The mission journal,
 * the treasured subjects and the sheet's origins name things instead of showing stored values.
 */
const CLAIM = {
  id: 7,
  item_name: 'Silver Cup',
  status: 'open',
  status_display: 'Open',
  origin: 'victim_report',
  trace_position: 1,
  trace_complete: true,
  steps: [],
};
const ENDED = {
  ...CLAIM,
  id: 8,
  item_name: 'Signet Ring',
  status: 'recovered_lawful',
  status_display: 'Recovered (Lawful)',
};

for (const [name, size] of [
  ['desktop', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`claims and a lost connection at ${name} width`, async ({ page }, testInfo) => {
    await page.setViewportSize(size);
    await mockRestRoutes(page);
    await page.route('**/api/items/reclamation-claims/', (route) =>
      route.fulfill({ json: { claims: [CLAIM, ENDED] } })
    );
    await page.route('**/api/items/reclamation-claims/claimable/', (route) =>
      route.fulfill({ json: { claimable: [] } })
    );
    await page.route('**/api/items/reclamation-claims/7/take-back/', (route) => route.abort());
    await page.goto('/reclamation');
    await expect(page.getByText('Recovered (Lawful)')).toBeVisible();
    await page.getByRole('button', { name: 'Steal it back' }).click();
    await expect(page.getByText('The game could not be reached. Please try again.')).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`plain-words-${name}.png`) });
  });
}

const JOURNAL = {
  instance_id: 5,
  template_name: 'The Missing Ledger',
  status: 'active',
  current_node_key: 'ledger_vault',
  is_contract_holder: true,
  deeds: [
    { node_key: 'ledger_office', option_id: 1, outcome_name: 'Success', applied_at: '' },
    { node_key: 'ledger_alley', option_id: 2, outcome_name: null, applied_at: '' },
  ],
  summary: 'A clerk lost the ledger.',
  epilogue: '',
  current_node_flavor: 'The vault door stands open.',
  compass_rooms: [],
  compass_anywhere: true,
  pending_invites: [],
  participant_count: 1,
  tale: null,
  can_tell_tale: false,
  last_unseen_count: 0,
};
const ORIGIN = {
  slot_id: 3,
  slot_name: 'The house that raised you',
  slot_prompt: '',
  value: '',
  kind: 'group',
  connection_kind: 'raised_by',
  life_stage: 'at_the_glimpse',
  choice_name: '',
  choice_description: '',
  organization_id: null,
  organization_name: 'The Lamplighters',
  figure_name: '',
};
const TREASURED = {
  id: 4,
  owner: 12,
  subject_kind: 'npc_fate',
  subject_label: 'Old Marta',
  detail: 'She lives.',
  created_at: '2026-12-01T00:00:00Z',
};

test('the mission journal numbers the deeds', async ({ page }, testInfo) => {
  await openSheet(page, '/missions/journal', {
    '/api/missions/journal/': listOf([JOURNAL]),
    '/api/missions/journal/opportunities/': { here: [], nearby: [], your_organizations: [] },
  });
  await expect(page.getByText('Deed 1')).toBeVisible();
  await expect(page.getByText('Deed 2')).toBeVisible();
  await expect(page.getByText('ledger_office')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('plain-words-journal.png'), fullPage: true });
});

test('a treasured subject names its kind', async ({ page }, testInfo) => {
  await openSheet(page, '/profile/boundaries', {
    '/api/boundaries/content-themes/': listOf([]),
    '/api/boundaries/player-boundaries/': listOf([]),
    '/api/boundaries/treasured-subjects/': listOf([TREASURED]),
    '/api/roster/tenures/mine/': [{ id: 12, display_name: 'Ilsavet du Verane' }],
  });
  await page.getByRole('combobox').first().click();
  await page.getByRole('option', { name: 'Ilsavet du Verane' }).click();
  await expect(page.getByText('NPC fate')).toBeVisible();
  await expect(page.getByText('npc_fate')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('plain-words-treasured.png') });
});

test("the sheet names an origin's tie and its time of life", async ({ page }, testInfo) => {
  await openSheet(page, `/characters/${ENTRY_ID}`, {
    [`/api/character-sheets/${SHEET_ID}/`]: {
      ...SHEET,
      story: { ...SHEET.story, origin_slots: [ORIGIN] },
    },
  });
  await expect(page.getByText('Raised by').first()).toBeVisible();
  await expect(page.getByText('At the Glimpse')).toBeVisible();
  await expect(page.getByText('raised_by')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('plain-words-origins.png'), fullPage: true });
});
