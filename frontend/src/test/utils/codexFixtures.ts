/** The shared `CodexEntryDetail` builder. */

import type { CodexEntryDetail } from '@/codex/types';

/**
 * A known entry with lore and no links; its name follows its id unless a test names it.
 *
 * `CodexTerm` and `CodexModal` fetch the entry as soon as a card with a `codex_entry_id`
 * renders, open or not. A test that renders one seeds `codexKeys.entry(id)` with this, or
 * jsdom sends a real request that fails.
 */
export function makeCodexEntry(overrides: Partial<CodexEntryDetail> = {}): CodexEntryDetail {
  const id = overrides.id ?? 1;
  return {
    id,
    name: `Codex Entry ${id}`,
    summary: 'A lore entry.',
    quote: '',
    companion: null,
    is_public: true,
    is_featured: false,
    featured_order: null,
    subject: 1,
    subject_name: 'Test Subject',
    subject_path: [],
    display_order: 0,
    knowledge_status: 'known',
    known_by: [],
    lore_content: 'Lore content.',
    mechanics_content: null,
    lore_links: [],
    mechanics_links: [],
    learn_threshold: 0,
    research_progress: null,
    art_url: null,
    perspective_of: null,
    also_filed_under: [],
    ...overrides,
  };
}
