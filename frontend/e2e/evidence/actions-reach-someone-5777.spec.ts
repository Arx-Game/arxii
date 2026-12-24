import { expect, test, type Page, type TestInfo } from '@playwright/test';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Pictures of what #5777 changes on the game page, each from made-up fixtures:
 *
 * - An action boosted with a technique asks who it is done to, and its card names both.
 * - An action picked from the composer's list asks the same before it is attached.
 */

const NOBODY = {
  challenge_instance_id: null,
  approach_id: null,
  technique_id: null,
  registry_key: null,
};

function action(display_name: string, ref: Record<string, unknown>, more: object = {}) {
  return {
    backend: ref.backend,
    display_name,
    description: '',
    check_card: null,
    prerequisite_met: true,
    prerequisite_reasons: [],
    check_type: { id: 1, name: 'Presence' },
    action_template: null,
    ref: { ...NOBODY, ...ref },
    target_spec: null,
    enhancements: [],
    ...more,
  };
}

function social(name: string, id: number, enhancements: object[] = []) {
  return action(
    name,
    { backend: 'registry', registry_key: name.toLowerCase() },
    {
      action_template: { id, name, default_delivery: 'pose' },
      target_spec: { kind: 'persona', cardinality: 'single' },
      enhancements,
    }
  );
}

const ACTIONS = [
  social('Intimidate', 1, [
    { technique_id: 9, technique_name: 'Silver Tongue', effective_cost: 2, soulfray_warning: null },
  ]),
  social('Flirt', 2),
  action('Force it open', {
    backend: 'world_interaction',
    application_id: 5,
    target_object_id: 61,
  }),
];

test.beforeEach(async ({ page }) => {
  await mockRestRoutes(page);
  await page.route('**/api/actions/characters/18/available/**', (route) =>
    route.fulfill({ json: { count: 3, next: null, previous: null, results: ACTIONS } })
  );
  await page.route('**/api/actions/characters/18/people-here/', (route) =>
    route.fulfill({
      json: [
        { persona_id: 99, name: 'Nyx' },
        { persona_id: 100, name: 'Orrin Vale' },
      ],
    })
  );
  await page.route('**/api/action-requests/castable-techniques/**', (route) =>
    route.fulfill({ json: [] })
  );
  await page.setViewportSize({ width: 1280, height: 900 });
  await reachReadySession(page);
});

/** A picture with the popovers at rest, not halfway through opening. */
async function shot(page: Page, testInfo: TestInfo, name: string) {
  await page.screenshot({ path: testInfo.outputPath(name), animations: 'disabled' });
}

function picker(page: Page) {
  return page.locator('[data-radix-popper-content-wrapper]').filter({ hasText: 'Select target' });
}

test('a boosted action asks for its target', async ({ page }, testInfo) => {
  await page.locator('.play-action-fab button').first().click();
  await page.getByTitle('Show enhancements').click();
  await page.getByRole('button', { name: /Silver Tongue/ }).click();
  await expect(picker(page).getByRole('button', { name: 'Orrin Vale' })).toBeVisible();
  await shot(page, testInfo, '1-who-the-boost-is-for.png');

  await picker(page).getByRole('button', { name: 'Orrin Vale' }).click();
  const card = page.getByTestId('action-set-up');
  await expect(card.getByText('Technique: Silver Tongue')).toBeVisible();
  await expect(card.getByText('Target: Orrin Vale')).toBeVisible();
  await shot(page, testInfo, '2-the-card-names-both.png');
});

test("the composer's list asks for the target", async ({ page }, testInfo) => {
  await page.getByRole('button', { name: 'Attach action' }).click();
  const list = page.locator('[data-radix-popper-content-wrapper]');
  await expect(list.getByRole('button', { name: 'Flirt' })).toBeVisible();
  await expect(list.getByText('Force it open')).toHaveCount(0);
  await shot(page, testInfo, '3-what-a-line-can-carry.png');

  await list.getByRole('button', { name: 'Flirt' }).click();
  await picker(page).getByRole('button', { name: 'Orrin Vale' }).click();
  await expect(page.getByRole('button', { name: 'Detach action' })).toContainText('Orrin Vale');
  await shot(page, testInfo, '4-attached-to-somebody.png');
});
