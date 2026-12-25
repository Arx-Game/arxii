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

vi.mock('@/staff/queries', () => {
  const mutation = () => ({ mutate: vi.fn(), isPending: false });
  return {
    useApplicationDetail: () => ({ data: application, isLoading: false }),
    useAddStaffComment: mutation,
    useApproveApplication: mutation,
    useClaimApplication: mutation,
    useDenyApplication: mutation,
    useRequestRevisions: mutation,
  };
});

describe('StaffApplicationDetailPage', () => {
  it('shows the Path, magic, stats, skills and cards (#5746)', () => {
    renderWithProviders(
      <Routes>
        <Route path="/staff/applications/:id" element={<StaffApplicationDetailPage />} />
      </Routes>,
      { initialEntries: ['/staff/applications/1'] }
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
