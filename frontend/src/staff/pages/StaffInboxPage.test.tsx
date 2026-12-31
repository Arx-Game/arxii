import { screen } from '@testing-library/react';
import { vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import * as api from '@/staff/api';
import type { InboxItem, InboxResponse, SubmissionCategory } from '@/staff/types';
import { StaffInboxPage } from './StaffInboxPage';

vi.mock('@/staff/api');

const COUNTS: Record<SubmissionCategory, number> = {
  player_feedback: 0,
  bug_report: 2,
  player_report: 0,
  character_application: 0,
  gm_application: 0,
  system_error: 0,
  petition: 1,
  catalog_suggestion: 1,
  check_proposal: 1,
};

function item(source_type: SubmissionCategory, source_pk: number, title: string): InboxItem {
  return {
    source_type,
    source_pk,
    title,
    reporter_summary: 'Ysmay (Account ysmay)',
    created_at: '2026-12-30T10:00:00Z',
    status: 'open',
    detail_url: `/api/${source_type}/${source_pk}/`,
    sender_context: null,
  };
}

const ROWS = [
  item('bug_report', 4, 'Bug: the door sticks'),
  item('bug_report', 5, 'Bug: the map is blank'),
  item('petition', 7, 'Petition (Other): Fire!'),
  item('catalog_suggestion', 9, 'Catalog Suggestion (Kind): A flood'),
  item('check_proposal', 11, 'Check Proposal: Riverside Tracking'),
];

/** Answers like the server: the rows of the asked categories, the counts of all. */
function serve(categories?: SubmissionCategory[]): Promise<InboxResponse> {
  const results = categories ? ROWS.filter((r) => categories.includes(r.source_type)) : ROWS;
  return Promise.resolve({
    count: results.length,
    next: null,
    previous: null,
    page_size: 50,
    num_pages: 1,
    current_page: 1,
    category_counts: COUNTS,
    results,
  });
}

describe('StaffInboxPage', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(api.getStaffInbox).mockImplementation(serve);
  });

  it('opens a catalog suggestion in the admin, and a check proposal nowhere', async () => {
    renderWithProviders(<StaffInboxPage />, { initialEntries: ['/staff/inbox'] });

    const suggestion = await screen.findByText('Catalog Suggestion (Kind): A flood');
    expect(suggestion.closest('a')).toHaveAttribute(
      'href',
      '/admin/arxii/catalogsuggestion/9/change/'
    );
    // Nothing reviews a check proposal on the web yet, so its row opens nothing.
    expect(screen.getByText('Check Proposal: Riverside Tracking').closest('a')).toBeNull();
  });
});
