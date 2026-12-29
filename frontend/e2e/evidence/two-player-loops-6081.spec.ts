import { expect, test, type Page } from '@playwright/test';

import { makeTie, STREAM } from '../../src/relationships/components/__tests__/fixtures';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { ENTRY_ID, SHEET_ID, listOf, open as openSheet } from '../support/sheetHarness';
import { CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';

/**
 * Pictures for #6081, against made-up rows. Regression for #6081: what the open page says once
 * staff approve the character, once the other person performs the ritual, when a treatment is
 * offered, and which journal entries can pay for a tier.
 */

const comeBack = (page: Page) =>
  page.evaluate(() => window.dispatchEvent(new Event('visibilitychange')));

test('01 the open page says staff approved the character', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  let approved = false;
  const draft = await mockCg(page, CRADLE);
  Object.assign(draft, { current_stage: 1, draft_data: { first_name: 'Ilsavet' } });
  await page.route(`**/api/character-creation/drafts/${DRAFT_ID}/application/`, (route) =>
    approved
      ? route.fulfill({ status: 404, json: { detail: 'Not found.' } })
      : route.fulfill({ json: { id: 3, status: 'in_review', comments: [] } })
  );
  await page.route('**/api/character-creation/drafts/', (route) =>
    route.fulfill({ json: approved ? [] : [draft] })
  );
  await page.goto('/characters/create');
  await expect(page.getByRole('status', { name: 'Editing' })).toBeVisible();
  approved = true;
  await comeBack(page);
  await expect(page.getByText('Ilsavet approved.')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Return to the Hall' })).toBeVisible();
  await page.screenshot({ path: info.outputPath('01-approved.png') });
});

test('02 the partner sees that the ritual is over', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await mockRestRoutes(page);
  let performed = false;
  await page.route('**/api/magic/rituals/sessions/5/', (route) =>
    performed
      ? route.fulfill({ status: 404, json: { detail: 'Not found.' } })
      : route.fulfill({
          json: {
            id: 5,
            ritual_name: 'Rite of the Soul Tether',
            participation_rule: 'BILATERAL',
            initiator_id: 99,
            initiator_name: 'Nyx',
            proposed_terms: '',
            session_kwargs: {},
            expires_at: '2027-01-05T00:00:00Z',
            created_at: '2026-12-29T00:00:00Z',
            participants: [],
            session_references: [],
            participant_fields: [],
            terms: [],
            anima_requirement: 0,
            anima_pool_total: 0,
          },
        })
  );
  await page.goto('/rituals/sessions/5');
  await expect(page.getByTestId('session-ritual-name')).toBeVisible();
  performed = true;
  await expect(page.getByText('This ritual has been performed or called off.')).toBeVisible({
    timeout: 15_000,
  });
  // An old link or a reload finds the session already gone.
  await page.reload();
  await expect(page.getByText('This ritual has been performed or called off.')).toBeVisible();
  await page.screenshot({ path: info.outputPath('02-ritual-over.png') });
});

test('03 a treatment asks yes or no', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockRestRoutes(page);
  await page.route('**/api/action-requests/?*', (route) =>
    route.fulfill({
      json: listOf([
        {
          id: 4,
          scene: 1,
          status: 'pending',
          action_key: 'treat_condition',
          action_name: 'Tend Lingering Ache',
          technique_name: null,
          initiator_name: 'Nyx',
          initiator_persona: { id: 99, name: 'Nyx' },
          ritual_partner_effect: '',
        },
      ]),
    })
  );
  await reachReadySession(page);
  const answers = page.getByTestId('consent-actions').first();
  await expect(answers.getByRole('button')).toHaveText(['Deny', 'Deny & block', 'Accept']);
  await expect(answers.getByRole('combobox')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('03-treatment.png') });
});

test('04 only an unused entry is offered for the next tier', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const mine = { author: SHEET_ID, is_public: false, body: '', tags: [] };
  await openSheet(page, `/characters/${ENTRY_ID}/ties/77`, {
    '/api/relationships/relationships/77/': makeTie({ source: SHEET_ID }),
    '/api/relationships/relationships/77/stream/': STREAM,
    '/api/journals/entries/': listOf([
      { ...mine, id: 501, title: 'What I did not say to Corvin' },
      { ...mine, id: 510, title: 'A fresh page' },
    ]),
  });
  await expect(page.getByRole('button', { name: 'A fresh page' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'What I did not say to Corvin' })).toHaveCount(0);
  await page.getByText('Advance Relationship Tier').scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('04-tier.png') });

  await openSheet(page, `/characters/${ENTRY_ID}/ties/77`, {
    '/api/relationships/relationships/77/': makeTie({ source: SHEET_ID }),
    '/api/relationships/relationships/77/stream/': STREAM,
    '/api/journals/entries/': listOf([{ ...mine, id: 501, title: 'What I did not say to Corvin' }]),
  });
  await expect(page.getByText('Write a journal entry about Corvin Ashe first.')).toBeVisible();
  await page.getByText('Advance Relationship Tier').scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('05-no-entry.png') });
});
