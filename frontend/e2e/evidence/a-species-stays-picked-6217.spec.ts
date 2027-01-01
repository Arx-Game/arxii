import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect, type Route } from '@playwright/test';
import { CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';

/**
 * Review evidence for #6217, on the production bundle with every `/api/**` call
 * answered by fixtures. A vampire who was human in life switches Beginning: both picks
 * stay where the new Beginning allows them, and each goes where it does not.
 */
const here = path.dirname(fileURLToPath(import.meta.url));
const shot = (name: string) =>
  path.join(here, '..', '..', 'test-results', 'species-stays-6217', name);

const species = (id: number, name: string, isLayered = false) => ({
  id,
  name,
  description: '',
  parent: null,
  parent_name: null,
  stat_bonuses: {},
  codex_entry_id: null,
  is_layered: isLayered,
  base_from_parent: false,
});
const HUMAN = species(1, 'Human');
const VAMPIRE = species(2, 'Vampire', true);
const SPECIES = [HUMAN, VAMPIRE];

const beginning = (id: number, name: string, allowed: number[], bases: number[]) => ({
  id,
  name,
  description: '',
  art_image: null,
  allowed_species_ids: allowed,
  allowed_base_species_ids: bases,
  grants_species_languages: true,
  cg_point_cost: 0,
  codex_entry_ids: [],
  heritage: null,
});
const START = beginning(1, 'Takes both', [1, 2], [1]);
const BEGINNINGS = [
  START,
  beginning(2, 'Also takes both', [1, 2], [1]),
  beginning(3, 'Vampires, never human', [1, 2], []),
  beginning(4, 'Humans only', [1], [1]),
];

test('switching Beginning keeps the picks the new one allows (#6217)', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const draft = await mockCg(page, CRADLE);
  const state = draft as unknown as Record<string, unknown>;
  const reset = () =>
    Object.assign(state, {
      current_stage: 2,
      selected_beginnings: START,
      selected_species: VAMPIRE,
      selected_base_species: HUMAN,
    });
  reset();
  await page.route('**/api/**', async (route: Route) => {
    const request = route.request();
    const p = new URL(request.url()).pathname;
    if (p === '/api/character-creation/beginnings/') {
      await route.fulfill({ json: BEGINNINGS });
    } else if (p === '/api/character-creation/species/') {
      await route.fulfill({ json: SPECIES });
    } else if (
      p === `/api/character-creation/drafts/${DRAFT_ID}/` &&
      request.method() === 'PATCH'
    ) {
      const sent = request.postDataJSON() as Record<string, number | null>;
      const find = <T extends { id: number }>(rows: T[], key: string) =>
        rows.find((row) => row.id === sent[key]) ?? null;
      state.selected_beginnings = find(BEGINNINGS, 'selected_beginnings_id');
      state.selected_species = find(SPECIES, 'selected_species_id');
      state.selected_base_species = find(SPECIES, 'selected_base_species_id');
      await route.fulfill({ json: state });
    } else {
      await route.fallback();
    }
  });

  const picked = (label: string, name: string) =>
    page
      .getByRole('list', { name: label })
      .getByRole('button', { name: `Selected ${name}` })
      .first();
  const switchTo = async (name: string) => {
    reset();
    await page.goto('/characters/create');
    await expect(page.getByRole('list', { name: 'Life Before Undeath' })).toBeVisible();
    await page
      .getByRole('list', { name: 'Beginnings' })
      .getByRole('button', { name: `Select ${name}` })
      .first()
      .click();
    await expect(page.locator('.record-rail .row', { hasText: 'Beginning' })).toContainText(name);
  };
  const speciesRow = page.locator('.record-rail .row', { hasText: 'Species' });

  await switchTo('Also takes both');
  await expect(speciesRow).toContainText('Vampire');
  await page.screenshot({ path: shot('1-both-kept.png'), fullPage: true });
  await expect(picked('Life Before Undeath', 'Human')).toBeVisible();

  await switchTo('Vampires, never human');
  await expect(speciesRow).toContainText('Vampire');
  await expect(picked('Life Before Undeath', 'Human')).toHaveCount(0);
  await page.screenshot({ path: shot('2-life-cleared.png'), fullPage: true });

  await switchTo('Humans only');
  await expect(speciesRow).toContainText('not yet chosen');
  await page.screenshot({ path: shot('3-species-cleared.png'), fullPage: true });
});
