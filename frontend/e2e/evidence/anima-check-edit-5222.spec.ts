import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect, type Route } from '@playwright/test';
import { CRADLE, mockCg } from './fixtures/cgLineage';

/**
 * Review evidence for #5222, on the production bundle with every `/api/**` call answered by
 * fixtures shaped like the serializers.
 *
 * The anima ritual's edit dialog picks a statistic and a skill by name (it took three bare
 * id boxes before), offers no Magic skill, and saves them under `check_config` with no
 * `check_type_id`. The server half (the roll follows the new pair) is proven through the
 * real API in `world.magic.tests.test_anima_check_edit` and the journey.
 */
const here = path.dirname(fileURLToPath(import.meta.url));
const shot = (name: string) => path.join(here, '..', '..', 'test-results', 'anima-5222', name);

const stat = (id: number, name: string) => ({
  id,
  name,
  trait_type: 'stat',
  category: 'mental',
  description: '',
});
const skill = (id: number, name: string, category: string) => ({
  id,
  name,
  category,
  category_display: category,
  description: '',
  tooltip: '',
  display_order: id,
  is_active: true,
  specializations: [],
});
const RITUAL = {
  id: 2,
  name: 'Ember Vigil',
  description: 'A personal recovery rite.',
  narrative_prose: 'Ember Vigil is performed to restore anima.',
  execution_kind: 'SCENE_ACTION',
  input_schema: null,
  author_account_id: 1,
  viewer_can_edit: true,
  check_config: { stat: 11, skill: 21, specialization_id: null, target_difficulty_level: 0 },
};

test('the edit dialog picks a statistic and a skill by name and saves them', async ({ page }) => {
  await mockCg(page, CRADLE);
  const patches: Record<string, unknown>[] = [];
  await page.route('**/api/**', async (route: Route) => {
    const p = new URL(route.request().url()).pathname;
    const method = route.request().method();
    if (p === '/api/user/') {
      await route.fulfill({
        json: {
          id: 1,
          username: 'anima-e2e',
          display_name: 'Anima E2E',
          email: '',
          email_verified: true,
          last_login: null,
          can_create_characters: true,
          is_staff: false,
          is_gm: false,
          available_characters: [
            {
              id: 7,
              name: 'Maren',
              portrait_url: null,
              character_type: 'PC',
              roster_status: 'active',
              personas: [],
              last_location: null,
              currently_puppeted_in_session: true,
            },
          ],
          pending_applications: [],
          selected_entry_id: null,
          selected_entry: null,
        },
      });
    } else if (p === '/api/magic/rituals/' && method === 'GET') {
      await route.fulfill({ json: { count: 1, next: null, previous: null, results: [RITUAL] } });
    } else if (p === '/api/magic/rituals/2/' && method === 'PATCH') {
      patches.push(route.request().postDataJSON() as Record<string, unknown>);
      await route.fulfill({ json: RITUAL });
    } else if (p === '/api/magic/rituals/2/') {
      await route.fulfill({ json: RITUAL });
    } else if (p === '/api/magic/anima-ritual/resonances/') {
      const ember = { id: 5, name: 'Ember', affinity_name: 'Primal' };
      const grace = { id: 6, name: 'Grace', affinity_name: 'Celestial' };
      await route.fulfill({
        json: {
          primal: [ember],
          outward: [grace],
          primal_pick: ember,
          outward_pick: grace,
          locked: true,
          attunement: { anima_cost: 2, resonance_cost: 5, ap_cost: 1, check_type_name: null },
        },
      });
    } else if (p === '/api/traits/stat-definitions/') {
      await route.fulfill({ json: [stat(11, 'willpower'), stat(12, 'presence')] });
    } else if (p === '/api/skills/skills/with_specializations/') {
      await route.fulfill({
        json: [
          skill(21, 'Ritualism', 'social'),
          skill(22, 'Persuasion', 'social'),
          skill(23, 'Arcana', 'magic'),
        ],
      });
    } else {
      await route.fallback();
    }
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/rituals');
  await page.getByTestId('ritual-manage-button').click();
  await page.getByTestId('ritual-edit-button').click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  const statSelect = dialog.getByLabel('Statistic');
  const skillSelect = dialog.getByLabel('Skill');
  await expect(statSelect).toHaveValue('11');
  await expect(skillSelect).toHaveValue('21');
  const skillNames = await skillSelect.locator('option').allTextContents();
  expect(skillNames.join('|')).not.toContain('Arcana');
  await dialog.screenshot({ path: shot('dialog-before.png') });
  await statSelect.selectOption('12');
  await skillSelect.selectOption('22');
  await dialog.screenshot({ path: shot('dialog-changed.png') });
  await dialog.getByRole('button', { name: /save/i }).click();
  await expect.poll(() => patches.length).toBe(1);
  const config = patches[0].check_config as Record<string, unknown>;
  expect(config.stat_id).toBe(12);
  expect(config.skill_id).toBe(22);
  expect('check_type_id' in config).toBe(false);
});
