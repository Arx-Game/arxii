import { describe, expect, it } from 'vitest';

import type { InboxItem } from './types';
import { detailPath } from './utils';

describe('detailPath', () => {
  // Regression for #5751. The inbox opened a character creation draft with the same number.
  it('opens the review page of a roster application', () => {
    const item: InboxItem = {
      source_type: 'character_application',
      source_pk: 12,
      title: 'Application: Ysmay',
      reporter_summary: 'Applicant: corin',
      created_at: '2026-12-24T10:00:00Z',
      status: 'pending',
      detail_url: '/api/roster/applications/12/',
      sender_context: null,
    };
    expect(detailPath(item)).toBe('/staff/roster-applications/12');
  });
});
