/** The shared `JournalEntrySummary` builder. */

import type { JournalEntrySummary } from '@/journals/types';

/** A public entry with no responses. */
export function makeJournalEntry(
  overrides: Partial<JournalEntrySummary> = {}
): JournalEntrySummary {
  return {
    id: 1,
    author: 10,
    author_name: 'Ilsavet du Verane',
    title: 'On the matter of the harbor tolls',
    body: 'The tolls are the harbour and the harbour is the city.',
    kind: 'entry',
    is_public: true,
    response_type: null,
    parent: null,
    created_at: '2026-09-17T10:00:00Z',
    edited_at: null,
    tags: [],
    response_count: 0,
    posthumous_override: 'inherit',
    revealed_at: null,
    is_posthumous: false,
    about: null,
    about_persona: null,
    about_name: null,
    author_persona_id: 99,
    ic_timestamp: null,
    ic_timestamp_display: null,
    can_retort: false,
    is_own: false,
    ...overrides,
  };
}
