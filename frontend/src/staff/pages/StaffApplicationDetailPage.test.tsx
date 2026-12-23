import { Route, Routes } from 'react-router-dom';
import { screen } from '@testing-library/react';
import { vi } from 'vitest';

import * as api from '@/character-creation/api';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { StaffApplicationDetailPage } from './StaffApplicationDetailPage';

vi.mock('@/character-creation/api');

describe('StaffApplicationDetailPage', () => {
  // Regression for #5687: staff approved a character without seeing these three choices.
  it('prints the Path, the tradition and the gift', async () => {
    vi.mocked(api.getApplicationDetail).mockResolvedValue({
      id: 1,
      draft: 9,
      draft_name: 'Wren',
      player_name: 'wren_player',
      status: 'in_review',
      submitted_at: '2026-12-23T12:00:00Z',
      reviewer: 2,
      reviewer_name: 'staffer',
      reviewed_at: '2026-12-23T12:05:00Z',
      submission_notes: '',
      expires_at: null,
      comments: [],
      draft_summary: {
        id: 9,
        first_name: 'Wren',
        description: '',
        background: '',
        species: 'Human',
        area: 'Arx',
        beginnings: 'Caretaker',
        family: null,
        gender: 'Female',
        age: 25,
        path: 'Path of Steel',
        tradition: 'The Vigil',
        gift: 'Shadowcraft',
        stage_completion: {},
      },
    });
    renderWithProviders(
      <Routes>
        <Route path="/staff/applications/:id" element={<StaffApplicationDetailPage />} />
      </Routes>,
      { initialEntries: ['/staff/applications/1'] }
    );

    for (const [label, value] of [
      ['Path', 'Path of Steel'],
      ['Tradition', 'The Vigil'],
      ['Gift', 'Shadowcraft'],
    ]) {
      expect((await screen.findByText(label)).parentElement).toHaveTextContent(`${label}${value}`);
    }
  });
});
