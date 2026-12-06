/**
 * IdentityStage Component Tests
 *
 * Tests for the name line and the concept and quote fields. The Background is Final
 * Touches' (#5178): this stage neither shows nor saves it. The stage offers no cards:
 * the personality cards it once listed are picked on Final Touches (#5381).
 */

import { act, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { getDraftOffers, updateDraft } from '../../api';
import { IdentityStage } from '../../components/IdentityStage';
import {
  mockCGExplanations,
  mockDraftWithFamily,
  mockCompleteDraft,
  createMockDraft,
} from '../fixtures';
import {
  renderWithCharacterCreationProviders,
  createTestQueryClient,
  seedQueryData,
} from '../testUtils';
import { characterCreationKeys } from '../../queries';

// Mock the API module
vi.mock('../../api', () => ({
  updateDraft: vi.fn(),
  getCGExplanations: vi.fn(),
  getWorshippedBeings: vi.fn().mockResolvedValue([]),
  getDraftOffers: vi.fn().mockResolvedValue({ offers: [], terms: [], glimpse_cards: [] }),
}));
describe('IdentityStage', () => {
  describe('Character Name Section', () => {
    // The first name is asked on the Origin leaf (#4874, ruled 2026-10-19); this stage
    // shows how the name renders and asks for nothing.
    // The name wears the family's particle, as Lineage prints it (#5369).
    it('shows the name as a line, never as a field', () => {
      const queryClient = createTestQueryClient();

      renderWithCharacterCreationProviders(<IdentityStage draft={mockCompleteDraft} />, {
        queryClient,
      });

      expect(screen.queryByLabelText(/first name/i)).toBeNull();
      expect(screen.getByTestId('identity-name')).toHaveTextContent('Testchar du Valardin');
    });

    it('displays full name preview with family name', () => {
      const queryClient = createTestQueryClient();

      renderWithCharacterCreationProviders(<IdentityStage draft={mockCompleteDraft} />, {
        queryClient,
      });

      // The preview moved from an inline "Full name:" paragraph to the record
      // rail's "Name" row (#3630); the rail lists chosen values only.
      expect(screen.getByText('Name', { selector: 'dt' })).toBeInTheDocument();
      expect(screen.getAllByText('Testchar du Valardin').length).toBeGreaterThan(0);
    });

    it('shows only first name when no family', () => {
      const queryClient = createTestQueryClient();
      const orphanDraft = createMockDraft({
        ...mockCompleteDraft,
        family: null,
      });

      renderWithCharacterCreationProviders(<IdentityStage draft={orphanDraft} />, { queryClient });

      expect(screen.getByTestId('identity-name')).toHaveTextContent('Testchar');
    });

    it('says where the name is asked when there is none yet', () => {
      const queryClient = createTestQueryClient();

      renderWithCharacterCreationProviders(<IdentityStage draft={mockDraftWithFamily} />, {
        queryClient,
      });

      expect(screen.getByTestId('identity-name')).toHaveTextContent(
        'No first name yet; it is asked on the first page.'
      );
      expect(screen.queryByText('Name', { selector: 'dt' })).toBeNull();
    });
  });

  it('has no personality field (#3621)', () => {
    const queryClient = createTestQueryClient();

    renderWithCharacterCreationProviders(<IdentityStage draft={mockCompleteDraft} />, {
      queryClient,
    });

    expect(screen.queryByLabelText(/personality/i)).toBeNull();
  });

  it('saves the concept and the quote and never a background, so it cannot overwrite the one written on Final Touches (#5178)', async () => {
    const user = userEvent.setup();
    vi.mocked(updateDraft).mockResolvedValue(mockCompleteDraft);
    let leave: (() => Promise<boolean>) | null = null;
    const draft = createMockDraft({
      draft_data: { concept: 'A pilot', quote: '', background: 'Written on Final Touches.' },
    });
    renderWithCharacterCreationProviders(
      <IdentityStage
        draft={draft}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />,
      { queryClient: createTestQueryClient() }
    );
    expect(screen.queryByLabelText(/background/i)).toBeNull();
    await user.type(screen.getByLabelText(/character concept/i), ' of the lower river');
    await act(async () => {
      await leave!();
    });
    expect(updateDraft).toHaveBeenCalledTimes(1);
    const sent = vi.mocked(updateDraft).mock.calls[0][1].draft_data ?? {};
    expect(sent).toEqual({ concept: 'A pilot of the lower river', quote: '' });
    expect(sent).not.toHaveProperty('background');
  });

  describe('Concept Section', () => {
    it('displays concept input field', () => {
      const queryClient = createTestQueryClient();

      renderWithCharacterCreationProviders(<IdentityStage draft={mockDraftWithFamily} />, {
        queryClient,
      });

      expect(screen.getByLabelText(/character concept/i)).toBeInTheDocument();
    });

    it('shows current concept value', () => {
      const queryClient = createTestQueryClient();

      renderWithCharacterCreationProviders(<IdentityStage draft={mockCompleteDraft} />, {
        queryClient,
      });

      const input = screen.getByLabelText(/character concept/i) as HTMLInputElement;
      expect(input.value).toBe('A warrior seeking redemption.');
    });
  });

  describe('Quote Section', () => {
    it('displays quote input field', () => {
      const queryClient = createTestQueryClient();

      renderWithCharacterCreationProviders(<IdentityStage draft={mockDraftWithFamily} />, {
        queryClient,
      });

      expect(screen.getByLabelText(/character quote/i)).toBeInTheDocument();
    });

    it('shows current quote value', () => {
      const queryClient = createTestQueryClient();

      renderWithCharacterCreationProviders(<IdentityStage draft={mockCompleteDraft} />, {
        queryClient,
      });

      const input = screen.getByLabelText(/character quote/i) as HTMLInputElement;
      expect(input.value).toBe('The dawn comes for all.');
    });
  });

  describe('Page Header', () => {
    it('displays stage title and description', () => {
      const queryClient = createTestQueryClient();
      seedQueryData(queryClient, characterCreationKeys.explanations(), mockCGExplanations);

      renderWithCharacterCreationProviders(<IdentityStage draft={mockDraftWithFamily} />, {
        queryClient,
      });

      expect(screen.getByText('Identity')).toBeInTheDocument();
      expect(screen.getByText(/define your character.*s name and story/i)).toBeInTheDocument();
    });
  });

  it('offers no cards: the personality cards are picked on Final Touches (#5381)', async () => {
    renderWithCharacterCreationProviders(<IdentityStage draft={mockCompleteDraft} />, {
      queryClient: createTestQueryClient(),
    });
    // Worship follows the quote directly, with no Personality block between them.
    expect(await screen.findByRole('heading', { name: 'Worship' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Personality' })).toBeNull();
    // The server answers the Identity chapter with a 400 now; the stage never asks for it.
    expect(getDraftOffers).not.toHaveBeenCalled();
  });

  describe('Folio markup', () => {
    it('renders the writing fields on the field idiom and the name as a line and in the rail', () => {
      const queryClient = createTestQueryClient();
      const draft = createMockDraft({ draft_data: { first_name: 'Sharlotte' } });

      renderWithCharacterCreationProviders(<IdentityStage draft={draft} />, { queryClient });

      // Sentence case (#3630): interface chrome is plain, and only the first
      // word is capitalised. The other blocks in this file query the same
      // labels case-insensitively, so they are unaffected.
      for (const label of ['Character concept', 'Character quote']) {
        expect(screen.getByLabelText(label).closest('.field')).not.toBeNull();
      }
      // The first name is asked on the Origin leaf (#4874); here it is a line, not a field.
      expect(screen.queryByLabelText('First name')).toBeNull();
      expect(screen.getByTestId('identity-name')).toHaveTextContent('Sharlotte');
      expect(screen.getByRole('heading', { name: 'CG selections' })).toBeInTheDocument();
      expect(screen.getAllByText('Sharlotte').length).toBeGreaterThan(0);
    });
  });
});
