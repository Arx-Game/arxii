import type { Page } from '@playwright/test';

import { CRADLE, mockCg } from '../evidence/fixtures/cgLineage';

const ENTRY = {
  id: 98,
  name: 'A made-up entry',
  summary: 'A made-up summary.',
  is_public: true,
  subject: 1,
  subject_name: 'A made-up subject',
  subject_path: ['A made-up subject'],
  display_order: 0,
  knowledge_status: null,
  lore_content: Array.from({ length: 12 }, () => 'Lorem ipsum dolor sit amet. '.repeat(12)).join(
    '\n\n'
  ),
  mechanics_content: null,
  lore_links: [],
  mechanics_links: [],
  art_url: null,
  perspective_of: null,
};

/** Opens a Codex entry longer than the window, from the species list of creation. */
export async function openLongCodexEntry(page: Page) {
  await page.setViewportSize({ width: 1440, height: 800 });
  const draft = (await mockCg(page, CRADLE)) as unknown as Record<string, unknown>;
  const species = {
    id: 1,
    name: 'Human',
    description: '',
    parent: null,
    parent_name: null,
    stat_bonuses: {},
    codex_entry_id: ENTRY.id,
    is_layered: false,
    base_from_parent: false,
  };
  Object.assign(draft, { current_stage: 2, selected_species: species });
  await page.route('**/api/character-creation/species/**', (route) =>
    route.fulfill({ json: [species] })
  );
  await page.route(`**/api/codex/entries/${ENTRY.id}/**`, (route) =>
    route.fulfill({ json: ENTRY })
  );
  await page.goto('/characters/create');
  await page.getByRole('button', { name: 'Codex: Human' }).first().click();
  const box = page.getByRole('dialog', { name: ENTRY.name });
  await box.getByText(ENTRY.summary).waitFor();
  return box;
}
