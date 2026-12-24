import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { RosterListPage } from './RosterListPage';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { vi } from 'vitest';

// Mock the queries
vi.mock('../queries', () => ({
  useRostersQuery: () => ({
    data: [{ id: 1, name: 'Test Roster' }],
    isLoading: false,
  }),
  useRosterEntriesQuery: () => ({
    data: {
      results: [],
      previous: null,
      next: null,
    },
    isLoading: false,
  }),
}));

vi.mock('@/realms/queries', () => ({
  useRealms: () => ({
    data: [
      { id: 1, name: 'Umbros', slug: 'umbros', formal_name: '', theme: 'umbros', first_motto: '' },
    ],
    isLoading: false,
  }),
}));

vi.mock('@/character-creation/queries', () => ({
  useCGExplanations: () => ({
    data: {
      roster_lore_intro: 'Every character on this roster is one of the Gifted.',
    },
  }),
}));

describe('RosterListPage', () => {
  it('should render gender filter select without throwing errors', () => {
    // This test verifies that the component renders without the Select.Item empty value error
    // The error would occur during rendering, not during user interaction
    renderWithProviders(<RosterListPage />);

    // If we got this far without throwing, the fix worked
    expect(screen.getAllByRole('combobox').length).toBeGreaterThan(0);
  });

  it('should not throw error after fixing empty string value', () => {
    // This should not throw any errors now that we use '__any__' instead of empty string
    expect(() => {
      renderWithProviders(<RosterListPage />);
    }).not.toThrow();
  });

  // Regression for #5788. "Other" was offered, and no gender of that key exists.
  it('offers the genders a new database holds', async () => {
    renderWithProviders(<RosterListPage />);
    await userEvent.click(screen.getAllByRole('combobox')[0]);
    const choices = screen.getAllByRole('option').map((option) => option.textContent);
    expect(choices).toEqual(['Any', 'Male', 'Female', 'Non-Binary']);
  });

  it('renders the lore intro banner', () => {
    renderWithProviders(<RosterListPage />);
    expect(
      screen.getByText('Every character on this roster is one of the Gifted.')
    ).toBeInTheDocument();
  });
});
