import { expect, test } from '@playwright/test';

import { ENTRY_ID, open, SHEET, SHEET_ID } from '../support/sheetHarness';

/**
 * Review evidence for #6286, on the production bundle with prepared data: the sentence of how
 * a character looks, on the character page and on the waiting sheet. The values are ones on
 * live sheets; each row also carries the player's own words, which the sentence leaves out.
 */

const DRAFT_ID = 7;

const LOOKS = [
  {
    gender: 'Female',
    height: 'Very Tall',
    build: 'Lean',
    traits: {
      'Hair Color': 'Platinum Blonde',
      'Eye Color': 'Light Blue',
      'Skin Tone': 'Fair',
      Ears: 'Pointed',
    },
    sentence:
      'A very tall, lean woman with platinum blonde hair, light blue eyes, fair skin, and pointed ears.',
  },
  {
    gender: 'Male',
    height: 'Average',
    build: 'Average',
    traits: {
      'Hair Color': 'Black',
      'Hair Style': 'Loose',
      'Eye Color': 'Green',
      'Skin Tone': 'Olive',
    },
    sentence:
      'A man of average height and build with loose black hair, green eyes, and olive skin.',
  },
  {
    gender: 'Non-Binary',
    height: 'Average',
    build: 'Lean',
    traits: {
      'Hair Color': 'Golden',
      'Hair Style': 'Braided',
      'Eye Color': 'Gold',
      'Skin Tone': 'Tan',
      Ears: 'Fin',
      Fangs: 'Yes',
      Claws: 'Yes',
      Tail: 'Lizard',
      'Facial Markings': 'Cheek Pattern',
    },
    sentence:
      'A lean person of average height with braided golden hair, gold eyes, tan skin, fin ears, fangs, claws, a lizard tail, and a cheek pattern.',
  },
];

for (const [size, width] of [
  ['desktop', 1280],
  ['phone', 390],
] as const) {
  for (const { gender, height, build, traits, sentence } of LOOKS) {
    test(`${gender}, ${size}`, async ({ page }, info) => {
      await page.setViewportSize({ width, height: 900 });
      const sheet = {
        ...SHEET,
        identity: { ...SHEET.identity, gender: { id: 1, name: gender } },
        appearance: {
          ...SHEET.appearance,
          height_band: height,
          build: { id: 1, name: build },
          form_traits: Object.entries(traits).map(([trait, plain]) => ({
            trait,
            value: `${plain} (in the player's own words)`,
            plain,
            pattern: '',
            colors: [],
            eye: false,
          })),
        },
      };
      const answers = {
        [`/api/character-sheets/${SHEET_ID}/`]: sheet,
        [`/api/character-creation/drafts/${DRAFT_ID}/sheet/`]: {
          ...sheet,
          id: null,
          awaiting: { status: 'in_review', status_label: 'In Review' },
          purse: { balance: 0 },
          carried: [],
          xp_ledger: { earned: 0, spent: 0, locked: 0 },
          languages: [],
        },
      };
      const pages = [
        ['character-page', `/characters/${ENTRY_ID}`],
        ['waiting-sheet', `/characters/create/sheet?draft=${DRAFT_ID}`],
      ];
      for (const [name, url] of pages) {
        await open(page, url, answers);
        const line = page.locator('.refsheet-plate-soft').last();
        await expect(line).toHaveText(sentence);
        console.log(`${name}, ${size}: ${await line.textContent()}`);
        await line.scrollIntoViewIfNeeded();
        await page.screenshot({ path: info.outputPath(`${name}.png`), animations: 'disabled' });
      }
      // The player's own words are still on the Physical page.
      await page.getByRole('button', { name: 'Physical', exact: true }).click();
      await expect(page.getByText("(in the player's own words)").first()).toBeVisible();
    });
  }
}
