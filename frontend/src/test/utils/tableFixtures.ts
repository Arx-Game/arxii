/** The shared `GMTable` builder. */

import type { GMTable } from '@/tables/types';

/** An active table the viewer runs, with two members and one story. */
export function makeGMTable(overrides: Partial<GMTable> = {}): GMTable {
  return {
    id: 1,
    gm: 10,
    gm_username: 'gmUser',
    name: 'Test Table',
    description: '',
    status: 'active',
    created_at: '2026-01-01T00:00:00Z',
    archived_at: null,
    member_count: 2,
    story_count: 1,
    viewer_role: 'gm',
    viewer_memberships: [],
    ...overrides,
  };
}
