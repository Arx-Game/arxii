import { Route, Routes } from 'react-router-dom';
import { screen } from '@testing-library/react';
import { vi } from 'vitest';

import type { DraftApplicationDetail } from '@/character-creation/types';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { StaffApplicationDetailPage } from './StaffApplicationDetailPage';

const application: DraftApplicationDetail = {
  id: 1,
  draft: 2,
  draft_name: 'Aldric',
  player_name: 'playerone',
  status: 'in_review',
  submitted_at: '2026-01-01T00:00:00Z',
  reviewer: null,
  reviewer_name: null,
  reviewed_at: null,
  submission_notes: '',
  expires_at: null,
  comments: [],
  draft_summary: {
    id: 2,
    first_name: 'Aldric',
    description: '',
    background: '',
    species: null,
    area: null,
    beginnings: null,
    family: null,
    gender: null,
    age: null,
    stage_completion: {},
    path: 'Path of Steel',
    tradition: 'The Old Way',
    gift: 'Gift of Embers',
    techniques: ['Kindle', 'Flare'],
    stats: { wits: 2, strength: 3 },
    skills: [{ name: 'Melee', value: 20 }],
    cards: [
      { name: 'Night Owl', rank: 1 },
      { name: 'Wealthy', rank: 2 },
    ],
  },
};

let approveError: Error | null = null;
let revisionsSentAt = 0;
vi.mock('@/staff/queries', () => {
  const mutation = () => ({ mutate: vi.fn(), isPending: false, isError: false, submittedAt: 0 });
  return {
    useApplicationDetail: () => ({ data: application, isLoading: false }),
    useWaitingApplicationCount: () => 0,
    useAddStaffComment: mutation,
    useApproveApplication: () => ({
      ...mutation(),
      isError: approveError !== null,
      error: approveError,
      submittedAt: 1,
    }),
    useRequestRevisions: () => ({ ...mutation(), submittedAt: revisionsSentAt }),
    useClaimApplication: mutation,
    useDenyApplication: mutation,
  };
});

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/staff/applications/:id" element={<StaffApplicationDetailPage />} />
    </Routes>,
    { initialEntries: ['/staff/applications/1'] }
  );
}

describe('StaffApplicationDetailPage', () => {
  beforeEach(() => {
    approveError = null;
    revisionsSentAt = 0;
  });

  it('shows why the server refused to approve (#5773)', () => {
    approveError = new Error('Cannot finalize: incomplete stages: Lineage');
    renderPage();
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Cannot finalize: incomplete stages: Lineage'
    );
  });

  it('drops the refusal once a later action went through (#5773)', () => {
    approveError = new Error('Cannot finalize: incomplete stages: Lineage');
    revisionsSentAt = 2;
    renderPage();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('shows the Path, magic, stats, skills and cards (#5746)', () => {
    renderWithProviders(
      <Routes>
        <Route path="/staff/applications/:id" element={<StaffApplicationDetailPage />} />
      </Routes>,
      { initialEntries: ['/staff/applications/1'] }
    );

    expect(screen.getByRole('link', { name: 'Aldric' })).toHaveAttribute(
      'href',
      '/characters/create/sheet?draft=2'
    );
    for (const text of [
      'Path of Steel',
      'The Old Way',
      'Gift of Embers',
      'Kindle, Flare',
      'Strength 3, Wits 2',
      'Melee 20',
      'Night Owl, Wealthy (rank 2)',
    ]) {
      expect(screen.getByText(text)).toBeInTheDocument();
    }
  });
});
