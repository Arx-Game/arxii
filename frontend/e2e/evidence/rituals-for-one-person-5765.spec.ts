import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Pictures for #5765: the four rituals one person performs, each with the list its form picks
 * from, answered with made-up rows. What the server lists and does is shown in
 * `src/integration_tests/test_rituals_from_the_web_journeys.py`.
 */

const ritual = (id: number, name: string, field: string, label: string, choices: string[]) => ({
  id,
  name,
  description: '',
  narrative_prose: '',
  execution_kind: 'SERVICE',
  participation_rule: 'SINGLE_ACTOR',
  client_hosted: false,
  begun_on_covenant_page: false,
  input_schema: {
    fields: [
      {
        name: field,
        type: 'select',
        label,
        required: true,
        choices: choices.map((choice, index) => ({ value: index + 1, label: choice })),
      },
    ],
    participant_fields: [],
  },
});

const FORMS = [
  {
    shot: 'falling',
    name: 'Ritual of Falling',
    field: 'target_affinity',
    label: 'Affinity',
    choices: ['Primal'],
  },
  {
    shot: 'ghostly-tutor',
    name: 'Summon Ghostly Tutor',
    field: 'tradition_id',
    label: 'Tradition',
    choices: ['The Ashen Court'],
  },
  {
    shot: 'attunement',
    name: 'Rite of Attunement',
    field: 'item_instance_id',
    label: 'Item',
    choices: ['A river stone', 'A grey ribbon'],
  },
  {
    shot: 'soul-tether-rescue',
    name: 'soul_tether_rescue',
    field: 'sinner_sheet_id',
    label: 'Sinner',
    choices: ['Ysmay'],
  },
];

const card = (page: Page, name: string) =>
  page
    .getByTestId('known-rituals-section')
    .locator('xpath=./div/div')
    .filter({ has: page.getByText(name, { exact: true }) });

test.beforeEach(async ({ page }) => {
  await mockRestRoutes(page);
  const results = FORMS.map((form, index) =>
    ritual(index + 1, form.name, form.field, form.label, form.choices)
  );
  await page.route('**/api/magic/rituals/?*', (route) =>
    route.fulfill({ json: { count: results.length, next: null, previous: null, results } })
  );
});

for (const [width, size] of [
  ['desktop', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 664 }],
] as const) {
  test(`the four lists at ${width} width`, async ({ page }, info) => {
    await page.setViewportSize(size);
    await page.goto('/rituals');
    for (const form of FORMS) {
      await card(page, form.name).getByRole('button', { name: 'Perform' }).click();
      await page.getByRole('combobox', { name: form.label }).click();
      await expect(page.getByRole('option')).toHaveText(form.choices);
      await page.screenshot({ path: info.outputPath(`${form.shot}-list-${width}.png`) });
      await page.getByRole('option', { name: form.choices[0], exact: true }).click();
      await expect(page.getByTestId('ritual-perform-button')).toBeEnabled();
      await page.keyboard.press('Escape');
      await expect(page.getByRole('dialog')).toHaveCount(0);
    }
  });
}
