/**
 * HeritageStage Component Tests
 *
 * Tests for heritage selection, species, gender, pronouns, and age.
 */

import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { HeritageStage } from '../../components/HeritageStage';
import {
  mockBeginnings,
  mockBeginningsUnknownFamily,
  mockCGExplanations,
  mockDraftWithArea,
  mockDraftWithHeritage,
  mockEmptyDraft,
  mockStartingArea,
  mockSpeciesHuman,
  mockSpeciesElf,
  mockNobleFamily,
  mockNobleFamily2,
  mockCommonerFamily,
} from '../fixtures';
import {
  renderWithCharacterCreationProviders,
  createTestQueryClient,
  seedQueryData,
} from '../testUtils';
import { updateDraft } from '../../api';
import { characterCreationKeys } from '../../queries';
import { Stage } from '../../types';

// Mock the API module
vi.mock('../../api', () => ({
  getBeginnings: vi.fn(),
  getGenders: vi.fn(),
  getSpecies: vi.fn(),
  getCGPointBudget: vi.fn(),
  getFamiliesWithOpenKinSlots: vi.fn(),
  updateDraft: vi.fn(),
  getCGExplanations: vi.fn(),
  getBeginningsPerspectives: vi.fn(),
}));

// Mock CG Point Budget data
const mockCGBudget = {
  id: 1,
  name: 'Default Budget',
  starting_points: 100,
  is_active: true,
};

// Mock Species list
const mockSpeciesList = [mockSpeciesHuman, mockSpeciesElf];

// Mock Families list (for family selection)
const mockFamilies = [mockNobleFamily, mockNobleFamily2, mockCommonerFamily];

// Mock Beginnings list
const mockBeginningsList = [mockBeginnings, mockBeginningsUnknownFamily];

// Mock Genders list
const mockGenders = [
  { id: 1, key: 'male', display_name: 'Male' },
  { id: 2, key: 'female', display_name: 'Female' },
  { id: 3, key: 'non-binary', display_name: 'Non-binary' },
];

describe('HeritageStage', () => {
  const mockOnStageSelect = vi.fn();

  // Helper function to seed all required query data for HeritageStage
  function seedHeritageStageData(queryClient: ReturnType<typeof createTestQueryClient>) {
    seedQueryData(queryClient, characterCreationKeys.cgBudget(), mockCGBudget);
    seedQueryData(
      queryClient,
      characterCreationKeys.beginnings(mockStartingArea.id),
      mockBeginningsList
    );
    seedQueryData(queryClient, characterCreationKeys.species(), mockSpeciesList);
    seedQueryData(
      queryClient,
      characterCreationKeys.familiesWithOpenKinSlots(mockStartingArea.id),
      mockFamilies
    );
    seedQueryData(queryClient, characterCreationKeys.genders(), mockGenders);
    seedQueryData(queryClient, characterCreationKeys.explanations(), mockCGExplanations);
  }

  beforeEach(() => {
    mockOnStageSelect.mockClear();
  });

  describe('No Area Selected', () => {
    it('prompts user to select area first', () => {
      const queryClient = createTestQueryClient();

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockEmptyDraft} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      expect(screen.getByText(/no starting realm chosen/i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /go to origin/i })).toBeInTheDocument();
    });

    it('navigates back to Origin stage when button clicked', async () => {
      const user = userEvent.setup();
      const queryClient = createTestQueryClient();

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockEmptyDraft} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      const button = screen.getByRole('button', { name: /go to origin/i });
      await user.click(button);

      expect(mockOnStageSelect).toHaveBeenCalledWith(Stage.ORIGIN);
    });
  });

  describe('Beginnings Selection', () => {
    it('shows normal upbringing option', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithArea} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      await waitFor(() => {
        // Name appears in both the card and the detail panel
        expect(screen.getAllByText('Normal Upbringing').length).toBeGreaterThanOrEqual(1);
      });
    });

    it('shows sleeper beginnings option when available', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithArea} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      await waitFor(() => {
        expect(screen.getByText('Sleeper')).toBeInTheDocument();
      });

      expect(
        screen.getByText(/awakened from magical slumber with no memory of origins/i)
      ).toBeInTheDocument();
    });

    it('highlights selected beginnings', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithHeritage} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      await waitFor(() => {
        // "Sleeper" appears both as the entry name and in the record rail;
        // target the entry (folio markup marks the chosen entry `li.chosen`).
        const cards = screen.getAllByText('Sleeper');
        const beginningsEntry = cards
          .map((el) => el.closest('li'))
          .find((el) => el?.classList.contains('chosen'));
        expect(beginningsEntry).toBeTruthy();
      });
    });

    it('shows species section only after beginnings selected', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);
      // Draft without selected_beginnings
      const draftNoBeginnings = {
        ...mockDraftWithArea,
        selected_beginnings: null,
      };

      renderWithCharacterCreationProviders(
        <HeritageStage draft={draftNoBeginnings} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      await waitFor(() => {
        // The record rail also carries a "Beginnings" row label, so target
        // the section heading specifically (folio markup).
        expect(screen.getByRole('heading', { name: 'Beginnings' })).toBeInTheDocument();
      });

      // Species section should not appear until beginnings is selected. The
      // record rail always carries a "Species" row label, so target the
      // section heading specifically.
      expect(screen.queryByRole('heading', { name: 'Species' })).not.toBeInTheDocument();
    });
  });

  // Owner ruling 2026-11-18 (#5204): "A list of one arrives open with its description and
  // takes one click. Nothing is chosen for the player."
  describe('a list of one arrives open', () => {
    async function openEntries(
      draft: typeof mockDraftWithArea,
      seed: (queryClient: ReturnType<typeof createTestQueryClient>) => void,
      listName: string
    ) {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);
      seed(queryClient);
      const view = renderWithCharacterCreationProviders(
        <HeritageStage draft={draft} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );
      const list = await screen.findByRole('list', { name: listName });
      const found = {
        open: list.querySelectorAll('details[open]').length,
        chosen: list.querySelectorAll('li.chosen').length,
      };
      view.unmount();
      return found;
    }

    it('opens the one beginning and chooses nothing; two beginnings stay closed', async () => {
      const draft = { ...mockDraftWithArea, selected_beginnings: null };
      expect(await openEntries(draft, () => {}, 'Beginnings')).toEqual({ open: 0, chosen: 0 });
      const oneBeginning = (queryClient: ReturnType<typeof createTestQueryClient>) =>
        seedQueryData(queryClient, characterCreationKeys.beginnings(mockStartingArea.id), [
          mockBeginnings,
        ]);
      expect(await openEntries(draft, oneBeginning, 'Beginnings')).toEqual({ open: 1, chosen: 0 });
    });

    it('opens the one kind under a parent species; two kinds stay closed', async () => {
      const kind = (id: number, name: string) => ({
        ...mockSpeciesElf,
        id,
        name,
        parent: 50,
        parent_name: 'Fey',
      });
      const withKinds = (queryClient: ReturnType<typeof createTestQueryClient>) =>
        seedQueryData(queryClient, characterCreationKeys.species(), [
          mockSpeciesHuman,
          kind(51, 'Sidhe'),
          kind(52, 'Pooka'),
        ]);
      const allowing = (ids: number[]) => ({
        ...mockDraftWithArea,
        selected_beginnings: { ...mockBeginnings, allowed_species_ids: [1, ...ids] },
      });
      expect(await openEntries(allowing([51, 52]), withKinds, 'Fey kinds')).toEqual({
        open: 0,
        chosen: 0,
      });
      expect(await openEntries(allowing([51]), withKinds, 'Fey kinds')).toEqual({
        open: 1,
        chosen: 0,
      });
    });

    it('opens the one species and chooses nothing; two species stay closed', async () => {
      expect(await openEntries(mockDraftWithArea, () => {}, 'Species')).toEqual({
        open: 0,
        chosen: 0,
      });
      const oneSpecies = {
        ...mockDraftWithArea,
        selected_beginnings: { ...mockBeginnings, allowed_species_ids: [1] },
      };
      expect(await openEntries(oneSpecies, () => {}, 'Species')).toEqual({ open: 1, chosen: 0 });
    });
  });

  describe('Species Selection', () => {
    it('shows species cards', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithArea} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      await waitFor(() => {
        expect(screen.getByRole('heading', { name: 'Species' })).toBeInTheDocument();
      });

      // Should show species cards
      expect(screen.getByText('Human')).toBeInTheDocument();
      expect(screen.getByText('Elf')).toBeInTheDocument();
    });

    it('shows loading state while fetching species', () => {
      const queryClient = createTestQueryClient();
      // Seed CG budget and families but not species - should show loading
      seedQueryData(queryClient, characterCreationKeys.cgBudget(), mockCGBudget);
      seedQueryData(
        queryClient,
        characterCreationKeys.familiesWithOpenKinSlots(mockStartingArea.id),
        mockFamilies
      );

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithArea} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      // Loading state: the folio stage gates its whole body behind one
      // ledger line while any of beginnings/species/genders is loading,
      // rather than a per-section skeleton.
      expect(screen.getByText(/loading heritage/i)).toBeInTheDocument();
    });
  });

  describe('Gender Selection', () => {
    it('shows all gender options', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithArea} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      await waitFor(() => {
        expect(screen.getByRole('button', { name: 'Male' })).toBeInTheDocument();
      });

      expect(screen.getByRole('button', { name: 'Female' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Non-binary' })).toBeInTheDocument();
    });

    it('highlights currently selected gender', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithHeritage} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      await waitFor(() => {
        const femaleButton = screen.getByRole('button', { name: 'Female' });
        // ChoiceRow marks the pressed option via aria-pressed (folio markup).
        expect(femaleButton).toHaveAttribute('aria-pressed', 'true');
      });
    });
  });

  describe('Perspectives Panel', () => {
    it('shows the beginnings perspective opinion for the selected beginning', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);
      seedQueryData(queryClient, characterCreationKeys.beginningsPerspectives(mockBeginnings.id), [
        {
          entry_id: 1,
          name: 'Duskborn Doorways',
          summary: 'They talk to doors.',
          lore_content: 'Every Duskborn home has a second door no guest may use.',
          subject_name: 'The Duskborn',
        },
      ]);

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithArea} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      await waitFor(() => {
        // The detail panel renders in both the desktop and mobile layout.
        expect(screen.getAllByText('On The Duskborn').length).toBeGreaterThanOrEqual(1);
      });
      expect(
        screen.getAllByText('Every Duskborn home has a second door no guest may use.').length
      ).toBeGreaterThanOrEqual(1);
    });

    it('does not show a Perspectives heading when the endpoint returns none', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);
      seedQueryData(
        queryClient,
        characterCreationKeys.beginningsPerspectives(mockBeginnings.id),
        []
      );

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithArea} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      await waitFor(() => {
        expect(screen.getAllByText('Normal Upbringing').length).toBeGreaterThanOrEqual(1);
      });
      expect(screen.queryByText('Perspectives')).not.toBeInTheDocument();
    });
  });

  describe('Page Header', () => {
    it('displays stage title and description', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithArea} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      expect(screen.getByText('Heritage')).toBeInTheDocument();
      expect(
        screen.getByText(/define your character's beginnings, species, and identity/i)
      ).toBeInTheDocument();
    });
  });

  describe('Folio markup', () => {
    it('heads a beginning with its station and reads its cost at the foot, beside the codex link', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);
      seedQueryData(queryClient, characterCreationKeys.beginnings(mockStartingArea.id), [
        {
          ...mockBeginnings,
          name: 'Umbral Nobility',
          station: 'Noble Born in the Shadow of Umbros',
          cg_point_cost: 0,
          codex_entry_ids: [7],
        },
      ]);
      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithArea} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );
      const list = await screen.findByRole('list', { name: 'Beginnings' });
      const summary = within(list).getByText('Umbral Nobility').closest('summary') as HTMLElement;
      // The closed row reads the station, and no cost.
      expect(within(summary).getByText('Noble Born in the Shadow of Umbros')).toBeInTheDocument();
      expect(within(summary).queryByText(/no cost/i)).toBeNull();
      // The cost sits on the codex line in the body, once.
      const codexLine = within(list).getByText('Codex: Umbral Nobility').closest('p');
      expect(codexLine).toHaveTextContent(/Codex: Umbral Nobility No cost/);
      expect(within(list).getAllByText(/no cost/i)).toHaveLength(1);
      expect(screen.queryByText(/hover/i)).not.toBeInTheDocument();
    });

    it("links a beginning's name to its codex entry only when one exists", async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);
      const beginningWithCodex = {
        ...mockBeginnings,
        id: 10,
        name: 'Duskborn Rite',
        codex_entry_ids: [7],
      };
      const beginningWithoutCodex = {
        ...mockBeginningsUnknownFamily,
        id: 11,
        codex_entry_ids: [],
      };
      seedQueryData(queryClient, characterCreationKeys.beginnings(mockStartingArea.id), [
        beginningWithCodex,
        beginningWithoutCodex,
      ]);

      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithArea} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      const list = await screen.findByRole('list', { name: 'Beginnings' });
      expect(within(list).getByText('Codex: Duskborn Rite')).toBeInTheDocument();
      // Only the entry with a codex entry id gets a "Codex:" link, drawn solid.
      expect(within(list).getAllByText(/^Codex:/).length).toBe(1);
      expect(within(list).getByText('Codex: Duskborn Rite')).toHaveClass('decoration-solid');
    });

    it('lists the chosen values in the rail and offers gender as a pressed row', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);
      renderWithCharacterCreationProviders(
        <HeritageStage draft={mockDraftWithHeritage} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );
      const rail = await screen.findByRole('heading', { name: 'Selections' });
      expect(rail).toBeInTheDocument();
      expect(screen.getByRole('group', { name: 'Gender' })).toBeInTheDocument();
    });

    // #5207: every species carried "Available", which marks the default. A species row now
    // carries a word only for the exception.
    it('tags a species only when the draft is overspent', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);
      const view = renderWithCharacterCreationProviders(
        <HeritageStage
          draft={{ ...mockDraftWithHeritage, selected_species: null, cg_points_remaining: 40 }}
          onStageSelect={mockOnStageSelect}
        />,
        { queryClient }
      );
      await screen.findByRole('heading', { name: 'Selections' });
      expect(screen.queryByText('Available')).not.toBeInTheDocument();
      expect(screen.queryByText('CG points overspent')).not.toBeInTheDocument();
      view.unmount();

      renderWithCharacterCreationProviders(
        <HeritageStage
          draft={{ ...mockDraftWithHeritage, selected_species: null, cg_points_remaining: -5 }}
          onStageSelect={mockOnStageSelect}
        />,
        { queryClient }
      );
      await screen.findByRole('heading', { name: 'Selections' });
      expect((await screen.findAllByText('CG points overspent')).length).toBeGreaterThan(0);
      expect(screen.queryByText('Available')).not.toBeInTheDocument();
    });

    // #5197: a beginning with no route written yet stays in the list, marked.
    it('marks a beginning with nothing behind it Not Yet Implemented', async () => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);
      const [first, ...rest] = mockBeginningsList;
      seedQueryData(queryClient, characterCreationKeys.beginnings(mockStartingArea.id), [
        { ...first, not_yet_implemented: true },
        ...rest,
      ]);
      renderWithCharacterCreationProviders(
        <HeritageStage
          draft={{ ...mockDraftWithHeritage, selected_beginnings: null }}
          onStageSelect={mockOnStageSelect}
        />,
        { queryClient }
      );

      const list = await screen.findByRole('list', { name: 'Beginnings' });
      const marks = within(list).getAllByText('Not Yet Implemented');
      expect(marks).toHaveLength(1);
      expect(marks[0].closest('li')).toHaveTextContent(first.name);
      // Still selectable: the mark is cosmetic.
      for (const door of within(list).getAllByRole('button', { name: `Select ${first.name}` })) {
        expect(door).toBeEnabled();
      }
    });
  });

  describe('Switching Beginnings', () => {
    /** Regression for #6217. A species the new Beginning allows was cleared with the old one. */
    it.each([
      ['keeps a species and its base the new Beginning allows', [1, 2], [1], 2, 1],
      ['clears a base the new Beginning does not allow', [1, 2], [], 2, null],
      ['clears a species the new Beginning does not allow', [1], [1], null, null],
    ])('%s', async (_, allowed_species_ids, allowed_base_species_ids, species, base) => {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);
      const next = {
        ...mockBeginningsUnknownFamily,
        allowed_species_ids,
        allowed_base_species_ids,
      };
      seedQueryData(queryClient, characterCreationKeys.beginnings(mockStartingArea.id), [
        mockBeginnings,
        next,
      ]);
      renderWithCharacterCreationProviders(
        <HeritageStage
          draft={{
            ...mockDraftWithHeritage,
            selected_beginnings: mockBeginnings,
            selected_species: mockSpeciesElf,
            selected_base_species: mockSpeciesHuman,
          }}
          onStageSelect={mockOnStageSelect}
        />,
        { queryClient }
      );

      const list = await screen.findByRole('list', { name: 'Beginnings' });
      await userEvent.click(
        within(list).getAllByRole('button', { name: `Select ${next.name}` })[0]
      );

      await waitFor(() =>
        expect(vi.mocked(updateDraft)).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            selected_beginnings_id: next.id,
            selected_species_id: species,
            selected_base_species_id: base,
          })
        )
      );
    });
  });

  describe('Life Before Undeath (#5612)', () => {
    const vampire = {
      ...mockSpeciesElf,
      id: 90,
      name: 'Vampire',
      is_layered: true,
      base_from_parent: false,
    };
    const dhampir = { ...vampire, id: 91, name: 'Dhampir', base_from_parent: true };
    const peerage = {
      ...mockBeginningsUnknownFamily,
      allowed_species_ids: [vampire.id, dhampir.id],
      allowed_base_species_ids: [mockSpeciesHuman.id],
    };

    function renderWith(species: typeof vampire) {
      const queryClient = createTestQueryClient();
      seedHeritageStageData(queryClient);
      seedQueryData(queryClient, characterCreationKeys.species(), [
        ...mockSpeciesList,
        vampire,
        dhampir,
      ]);
      seedQueryData(queryClient, characterCreationKeys.beginnings(mockStartingArea.id), [peerage]);
      const draft = {
        ...mockDraftWithHeritage,
        selected_beginnings: peerage,
        selected_species: species,
      };
      renderWithCharacterCreationProviders(
        <HeritageStage draft={draft} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );
    }

    it('asks a vampire for the species they were, from the beginning list only', async () => {
      renderWith(vampire);
      const list = await screen.findByRole('list', { name: 'Life Before Undeath' });
      expect(within(list).getByText('Human')).toBeInTheDocument();
      expect(within(list).queryByText('Elf')).not.toBeInTheDocument();
    });

    it('does not ask a dhampir, whose vampire parent decides it', async () => {
      renderWith(dhampir);
      await screen.findByRole('list', { name: 'Species' });
      expect(screen.queryByRole('list', { name: 'Life Before Undeath' })).not.toBeInTheDocument();
    });
  });
});
