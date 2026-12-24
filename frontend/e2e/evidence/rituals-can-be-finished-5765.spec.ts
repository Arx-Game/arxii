import { expect, test, type Page, type TestInfo } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Pictures for #5765: the Rituals page and the two dialogs that begin a ritual, answered with
 * made-up rows. What the server does with the answers is shown in
 * `src/integration_tests/test_rituals_from_the_web_journeys.py`.
 */

const field = (name: string, type: string, label: string, more: object = {}) => ({
  name,
  type,
  label,
  required: true,
  ...more,
});

const ritual = (id: number, name: string, more: object) => ({
  id,
  name,
  description: '',
  narrative_prose: '',
  execution_kind: 'SERVICE',
  participation_rule: 'FORMATION',
  client_hosted: false,
  begun_on_covenant_page: false,
  input_schema: null,
  ...more,
});

const RITUALS = [
  ritual(1, 'Covenant Formation', {
    description: 'Bind multiple souls in a sworn magical covenant.',
    input_schema: {
      fields: [
        field('name', 'text', 'Covenant name'),
        field('covenant_type', 'select', 'Covenant type', {
          choices: [
            { value: 'durance', label: 'Covenant of the Durance' },
            { value: 'battle', label: 'Covenant of Battle' },
          ],
        }),
        field('battle_binding', 'select', 'Battle binding', {
          show_if: { covenant_type: 'battle' },
          choices: [{ value: 'standing', label: 'Standing' }],
        }),
        field('sworn_objective', 'textarea', 'Sworn objective'),
      ],
      participant_fields: [
        field('chosen_covenant_role', 'covenant_role_picker', 'Chosen covenant role', {
          depends_on: 'covenant_type',
          emits_reference: 'COVENANT_ROLE',
        }),
      ],
    },
  }),
  ritual(2, 'Covenant Induction', {
    description: 'Welcome a new member into an existing covenant.',
    participation_rule: 'INDUCTION',
    begun_on_covenant_page: true,
  }),
  ritual(3, 'Summon Ghostly Tutor', {
    description: 'Call the shade of a teacher.',
    participation_rule: 'SINGLE_ACTOR',
    input_schema: {
      fields: [
        field('tradition_id', 'select', 'Tradition', {
          choices: [{ value: 5, label: 'The Ashen Court' }],
        }),
      ],
      participant_fields: [],
    },
  }),
];

const picture = (page: Page, info: TestInfo, name: string) =>
  page.screenshot({ path: info.outputPath(`${name}.png`) });

const card = (page: Page, name: string) =>
  page
    .getByTestId('known-rituals-section')
    .locator('xpath=./div/div')
    .filter({ has: page.getByText(name, { exact: true }) });

async function pick(page: Page, label: string, option: string) {
  await page.getByRole('combobox', { name: label }).click();
  await page.getByRole('option', { name: option, exact: true }).click();
}

test.beforeEach(async ({ page }) => {
  await mockRestRoutes(page);
  await page.route('**/api/magic/rituals/?*', (route) =>
    route.fulfill({
      json: { count: RITUALS.length, next: null, previous: null, results: RITUALS },
    })
  );
  await page.route('**/api/covenants/roles/**', (route) =>
    route.fulfill({
      json: [
        { id: 31, name: 'Shield', covenant_type: 'battle' },
        { id: 32, name: 'Banner', covenant_type: 'battle' },
      ],
    })
  );
});

for (const [name, size] of [
  ['desktop', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 664 }],
] as const) {
  test(`beginning a ritual at ${name} width`, async ({ page }, info) => {
    await page.setViewportSize(size);
    await page.goto('/rituals');
    await expect(card(page, 'Covenant Induction').getByRole('link')).toHaveText('Covenants');
    await picture(page, info, `the-rituals-page-${name}`);

    await card(page, 'Covenant Formation').getByRole('button', { name: 'Begin Session' }).click();
    await page.getByLabel('Covenant name').fill('The Iron Muster');
    await pick(page, 'Covenant type', 'Covenant of Battle');
    await pick(page, 'Battle binding', 'Standing');
    await page.getByLabel('Sworn objective').fill('Hold the pass.');
    await pick(page, 'Chosen covenant role', 'Banner');
    await picture(page, info, `the-founder-chooses-a-role-${name}`);
    await page.keyboard.press('Escape');

    await card(page, 'Summon Ghostly Tutor').getByRole('button', { name: 'Perform' }).click();
    await pick(page, 'Tradition', 'The Ashen Court');
    await picture(page, info, `a-ritual-for-one-person-${name}`);
  });
}
