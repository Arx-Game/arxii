/**
 * LineageStage Component Tests
 *
 * The Lineage step is built around the beginning's route (#3617, #4395: the
 * Upbringing pick retired; the route comes with the beginning): its family path
 * (claim a staff-authored family, name a new one, or none), its path-scoped
 * prompts, the kin rows and the life grids.
 */

import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { LineageStage } from '../../components/LineageStage';
import * as api from '../../api';
import {
  mockDraftWithFamily,
  mockDraftWithHeritageNoUpbringing,
  mockDraftWithUpbringing,
  mockEmptyDraft,
  mockFamilyTemplate,
  mockNobleFamily,
  mockNobleFamily2,
  mockStartingArea,
  mockUpbringingConnections,
  mockUpbringingMultiPath,
  mockUpbringingNamed,
  mockUpbringingNamedWithTemplate,
  mockUpbringingOwnFamilyGroup,
  mockUpbringingUnknown,
  mockVacancyKin,
  mockCGExplanations,
  createMockDraft,
} from '../fixtures';
import {
  renderWithCharacterCreationProviders,
  createTestQueryClient,
  seedCharacterCreationQueries,
  seedQueryData,
} from '../testUtils';
import { characterCreationKeys } from '../../queries';
import { Stage } from '../../types';
import type { CharacterDraft, FamilyPath, KinSlot } from '../../types';

// Mock the API module
vi.mock('../../api', () => ({
  // The suggested life (#4867): the grids' load and Start blank hooks read these.
  loadDefaultLife: vi.fn(),
  clearLife: vi.fn(),
  getFamilies: vi.fn(),
  getClaimableTitles: vi.fn().mockResolvedValue([]),
  getHouseClaim: vi.fn().mockResolvedValue(null),
  submitHouseClaim: vi.fn(),
  updateDraft: vi.fn(),
  getTarotCards: vi.fn(),
  getNamingRitualConfig: vi.fn(),
  getCGExplanations: vi.fn(),
  getFamilySlots: vi.fn(),
  // Invented-parents card (#2815)
  getGenders: vi.fn().mockResolvedValue([]),
  getSpecies: vi.fn().mockResolvedValue([]),
  // FamilyPathSection queries vacancies from Task 9 on (#3648).
  getVacancies: vi.fn().mockResolvedValue([]),
  // LineageRecord's CG point tally (#3660).
  getCGPointBudget: vi.fn(),
  // The beats of the life (#4124); an empty pool mounts nothing.
  getDraftBeats: vi.fn().mockResolvedValue([]),
  getDraftOffers: vi.fn().mockResolvedValue({ offers: [] }),
}));

// Pick a Family (#6163) reads the realm's lands. One realm with no land: every house with a
// character to take is then listed under the overview's cards.
vi.mock('@/almanach/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/almanach/api')>()),
  fetchRealms: vi.fn().mockResolvedValue({
    count: 1,
    next: null,
    previous: null,
    results: [{ id: 1, name: 'Arx', formal_name: '', unclaimed_by_tier: {} }],
  }),
  fetchLadder: vi.fn().mockResolvedValue({ rows: [], unclaimed_by_tier: {} }),
}));

describe('LineageStage', () => {
  const mockOnStageSelect = vi.fn();

  beforeEach(() => {
    mockOnStageSelect.mockClear();
    vi.mocked(api.getFamilies).mockResolvedValue([]);
    vi.mocked(api.getTarotCards).mockResolvedValue([]);
    vi.mocked(api.getNamingRitualConfig).mockResolvedValue({
      flavor_text: '',
      codex_entry_id: null,
    });
    vi.mocked(api.getFamilySlots).mockResolvedValue({ head_name: '', slots: [], pools: [] });
    vi.mocked(api.getCGExplanations).mockResolvedValue({});
    vi.mocked(api.getVacancies).mockResolvedValue([]);
    vi.mocked(api.getCGPointBudget).mockResolvedValue({
      id: 1,
      name: 'Standard',
      starting_points: 100,
      xp_conversion_rate: 1,
      is_active: true,
    });
  });

  describe('No Area Selected', () => {
    it('prompts user to select area first', () => {
      const queryClient = createTestQueryClient();

      renderWithCharacterCreationProviders(
        <LineageStage draft={mockEmptyDraft} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      expect(screen.getByText(/no starting realm chosen/i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /go to origin/i })).toBeInTheDocument();
    });

    it('navigates back to Origin stage when button clicked', async () => {
      const user = userEvent.setup();
      const queryClient = createTestQueryClient();

      renderWithCharacterCreationProviders(
        <LineageStage draft={mockEmptyDraft} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      const button = screen.getByRole('button', { name: /go to origin/i });
      await user.click(button);

      expect(mockOnStageSelect).toHaveBeenCalledWith(Stage.ORIGIN);
    });
  });

  describe('No Beginnings Selected', () => {
    it('prompts user to select a beginnings option first', () => {
      const queryClient = createTestQueryClient();
      const draft = createMockDraft({ ...mockEmptyDraft, selected_area: mockStartingArea });

      renderWithCharacterCreationProviders(
        <LineageStage draft={draft} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      expect(screen.getByText(/no beginning chosen/i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /go to heritage/i })).toBeInTheDocument();
    });

    it('navigates back to Heritage stage when button clicked', async () => {
      const user = userEvent.setup();
      const queryClient = createTestQueryClient();
      const draft = createMockDraft({ ...mockEmptyDraft, selected_area: mockStartingArea });

      renderWithCharacterCreationProviders(
        <LineageStage draft={draft} onStageSelect={mockOnStageSelect} />,
        { queryClient }
      );

      const button = screen.getByRole('button', { name: /go to heritage/i });
      await user.click(button);

      expect(mockOnStageSelect).toHaveBeenCalledWith(Stage.HERITAGE);
    });
  });

  describe('The route comes with the beginning (#4395)', () => {
    it('names the staff gap when the beginning has no route, and still mounts the life', async () => {
      // Every call, not once: the suggested life's load (#4867) refetches the beats.
      vi.mocked(api.getDraftBeats).mockResolvedValue([
        {
          beat_id: 1,
          name: 'The household',
          prompt: 'Placeholder prompt.',
          life_stage: 'childhood',
          selection: 'one_of',
          taken: false,
          unknown: false,
          line: '',
          answer_offer_ids: [],
          allowance: 1,
          allowance_is_points: false,
        },
      ]);
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(
        <LineageStage draft={mockDraftWithHeritageNoUpbringing} onStageSelect={vi.fn()} />,
        { queryClient }
      );

      expect(
        await screen.findByText(/no family paths for this beginning yet/i)
      ).toBeInTheDocument();
      expect(await screen.findByRole('article', { name: 'The household' })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /select/i })).toBeNull();
    });
  });

  describe('The right-hand panel (#5148)', () => {
    it('is the same Selections panel as every other stage, with the life listed under it', async () => {
      const draft: CharacterDraft = {
        ...mockDraftWithHeritageNoUpbringing,
        current_stage: Stage.LINEAGE,
        cg_points_spent: 20,
        cg_points_remaining: 80,
      };
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient: createTestQueryClient(),
      });
      const panel = screen.getByRole('complementary', { name: /notes/i });
      expect(within(panel).getByRole('heading', { name: 'Selections' })).toBeInTheDocument();
      const rows = Array.from(panel.querySelectorAll('.record-rail .row')).map((row) => [
        row.querySelector('dt')?.textContent,
        row.querySelector('dd')?.textContent,
      ]);
      // The one record every stage shows (#5199); the draft has no first name, so no Name row.
      expect(rows).toEqual([
        ['Origin', draft.selected_area!.name],
        ['Beginning', draft.selected_beginnings!.name],
        ['Species', draft.selected_species?.name ?? 'not yet chosen'],
        ['Gender', draft.selected_gender?.display_name ?? 'not yet chosen'],
        ['Family', 'not yet chosen'],
        ['Path', 'not yet chosen'],
        ['Tradition', 'not yet chosen'],
        ['CG points', '20 of 100 spent'],
      ]);
      // The life's choices come after it, in the same panel, and print no purse.
      const choices = await within(panel).findByRole('region', { name: 'Life So Far' });
      expect(panel.querySelector('.record-rail')!.compareDocumentPosition(choices)).toBe(
        Node.DOCUMENT_POSITION_FOLLOWING
      );
      expect(panel).not.toHaveTextContent(/Starting|Remaining|Gained/);
      expect(screen.getAllByRole('complementary')).toHaveLength(1);
    });
  });

  describe('Family path section', () => {
    it('auto-applies a single-path upbringing and shows the family-name input on the named path', async () => {
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: mockUpbringingNamed,
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      expect(await screen.findByLabelText(/family name/i)).toBeInTheDocument();
      expect(screen.queryByRole('radio')).not.toBeInTheDocument();
    });

    it('a joined house shows its places, with the way back to Pick a Family (#6163)', async () => {
      vi.mocked(api.getFamilies).mockResolvedValue([mockNobleFamily, mockNobleFamily2]);
      vi.mocked(api.getFamilySlots).mockResolvedValue({
        head_name: '',
        slots: [
          {
            id: 1,
            name: 'Heir',
            name_locked: false,
            description: 'The eldest child.',
            age_min: null,
            age_max: null,
            allowed_genders: [],
            family: mockNobleFamily.id,
            head_relation: null,
          },
        ],
        pools: [],
      });
      const draft = createMockDraft({
        ...mockDraftWithUpbringing,
        family: mockNobleFamily,
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      await waitFor(() => {
        expect(api.getFamilies).toHaveBeenCalledWith(mockStartingArea.id, [2]);
      });
      expect(await screen.findByTestId('family-name-preview')).toHaveTextContent('Valardin');
      expect(await screen.findByText('Place in the family')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Heir/ })).toBeInTheDocument();
      // The other houses wait on the overview, one click back.
      expect(screen.getByRole('button', { name: 'Pick a Family' })).toBeInTheDocument();
      expect(screen.queryByText(/Velenosa/)).not.toBeInTheDocument();
    });

    it('offers the way back to a house the player defined (#5773)', async () => {
      vi.mocked(api.getFamilies).mockResolvedValue([mockNobleFamily]);
      vi.mocked(api.getHouseClaim).mockResolvedValueOnce({
        house_name: 'Thornwood',
        status: 'approved',
      } as never);
      vi.mocked(api.updateDraft).mockClear();
      const draft = createMockDraft({ ...mockDraftWithUpbringing, family: mockNobleFamily });
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient: createTestQueryClient(),
      });
      await userEvent.click(await screen.findByRole('button', { name: 'House Thornwood' }));
      expect(api.updateDraft).toHaveBeenCalledWith(expect.anything(), { family_id: null });
    });

    // Regression for #6142. A click on a house card hid "Define a house", and nothing
    // on the page cleared the pick for a player who had filed no house of their own.
    it('keeps a way back to the houses once a house is joined (#6142)', async () => {
      vi.mocked(api.getFamilies).mockResolvedValue([mockNobleFamily]);
      vi.mocked(api.updateDraft).mockClear();
      const draft = createMockDraft({ ...mockDraftWithUpbringing, family: mockNobleFamily });
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient: createTestQueryClient(),
      });
      await userEvent.click(await screen.findByRole('button', { name: 'Pick a Family' }));
      expect(api.updateDraft).toHaveBeenCalledWith(expect.anything(), { family_id: null });
    });

    it('keeps the way back to the overview after staff refused the house', async () => {
      vi.mocked(api.getFamilies).mockResolvedValue([mockNobleFamily]);
      vi.mocked(api.getHouseClaim).mockResolvedValueOnce({
        house_name: 'Thornwood',
        status: 'rejected',
      } as never);
      const draft = createMockDraft({ ...mockDraftWithUpbringing, family: mockNobleFamily });
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient: createTestQueryClient(),
      });
      expect(await screen.findByTestId('family-name-preview')).toHaveTextContent('Valardin');
      await waitFor(() => expect(api.getHouseClaim).toHaveBeenCalled());
      // The refused house's name is not offered: the button goes to the overview.
      expect(await screen.findByRole('button', { name: 'Pick a Family' })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'House Thornwood' })).not.toBeInTheDocument();
    });

    describe('the open seats of an established family (#5130)', () => {
      const seat = (over: Partial<KinSlot>): KinSlot => ({
        id: 1,
        name: 'Kathryn',
        name_locked: true,
        description: '',
        age_min: null,
        age_max: null,
        allowed_genders: [],
        family: mockNobleFamily.id,
        head_relation: null,
        ...over,
      });

      function renderSeats(slots: KinSlot[], draftOver: Partial<CharacterDraft> = {}) {
        vi.mocked(api.getFamilies).mockResolvedValue([mockNobleFamily]);
        vi.mocked(api.getFamilySlots).mockResolvedValue({
          head_name: 'Alarysa',
          slots,
          pools: [
            {
              id: 9,
              family: mockNobleFamily.id,
              description: 'A cousin of the line',
              count_remaining: 3,
              age_min: null,
              age_max: null,
              allowed_genders: [],
              parent_names: [],
            },
          ],
        });
        const draft = createMockDraft({
          ...mockDraftWithUpbringing,
          family: mockNobleFamily,
          ...draftOver,
        });
        renderWithCharacterCreationProviders(
          <LineageStage draft={draft} onStageSelect={vi.fn()} />,
          { queryClient: createTestQueryClient() }
        );
        return draft;
      }

      it('offers only seats: no card for joining without one', async () => {
        renderSeats([seat({})]);
        expect(await screen.findByRole('button', { name: /Kathryn/ })).toBeInTheDocument();
        expect(
          screen.getByRole('button', { name: /A cousin of the line \(3 left\)/ })
        ).toBeVisible();
        expect(screen.queryByText(/no specific position/i)).not.toBeInTheDocument();
        // A seat's parents are the ones staff wrote; none are asked for here.
        expect(screen.queryByText('Parents (optional)')).not.toBeInTheDocument();
      });

      it('says what the seat is to the head of the house', async () => {
        renderSeats([
          seat({ id: 1, name: 'Kathryn', head_relation: 'child' }),
          seat({ id: 2, name: 'Alarysa', head_relation: 'self' }),
          seat({ id: 3, name: 'Tobren', head_relation: 'niece/nephew' }),
          seat({ id: 4, name: 'Marrow', head_relation: null }),
          seat({ id: 5, name: 'Isolde', head_relation: 'kin' }),
        ]);
        const kathryn = await screen.findByRole('button', { name: /Kathryn/ });
        expect(kathryn).toHaveTextContent('Child of Alarysa');
        expect(screen.getByRole('button', { name: /^Alarysa/ })).toHaveTextContent('Head of house');
        expect(screen.getByRole('button', { name: /Tobren/ })).toHaveTextContent(
          'Niece or nephew of Alarysa'
        );
        // Kin at a remove the walk has no word for reads as kin.
        expect(screen.getByRole('button', { name: /Isolde/ })).toHaveTextContent('Kin of Alarysa');
        // No relation on record and no description: the card prints its name alone.
        expect(screen.getByRole('button', { name: /Marrow/ })).toHaveTextContent(/^Marrow$/);
        expect(screen.queryByText(/pre-authored/i)).not.toBeInTheDocument();
      });

      it('marks only a name the player may change', async () => {
        renderSeats([
          seat({ id: 1, name: 'Kathryn', name_locked: true }),
          seat({ id: 2, name: 'Tobren', name_locked: false }),
          seat({ id: 3, name: '', name_locked: false }),
        ]);
        expect(await screen.findByRole('button', { name: /Kathryn/ })).toHaveTextContent(
          /^Kathryn$/
        );
        expect(screen.getByRole('button', { name: /Tobren/ })).toHaveTextContent(/^Tobren\*$/);
        expect(screen.getByRole('button', { name: /An open seat$/ })).toBeInTheDocument();
        expect(screen.queryByText(/name set/i)).not.toBeInTheDocument();
      });

      it('picks a seat', async () => {
        const draft = renderSeats([seat({ id: 7 })]);
        vi.mocked(api.updateDraft).mockClear();
        await userEvent.click(await screen.findByRole('button', { name: /Kathryn/ }));
        expect(api.updateDraft).toHaveBeenCalledWith(draft.id, {
          claimed_kin_slot_id: 7,
          claimed_kin_pool_id: null,
        });
      });

      it.each([
        'That position was already claimed.',
        'That opening has been filled.',
        'Another application is defining that house.',
      ])('prints the server line for a pick another application took: %s (#6162)', async (line) => {
        renderSeats([seat({ id: 7 })], {
          claimed_kin_slot: 7,
          stage_errors: { [Stage.LINEAGE]: [line] },
        });
        expect(await screen.findByText(line)).toBeInTheDocument();
      });

      it('shows the held seat as pressed, and pressing it again lets it go', async () => {
        const draft = renderSeats([seat({ id: 7 })], { claimed_kin_slot: 7 });
        vi.mocked(api.updateDraft).mockClear();
        const held = await screen.findByRole('button', { name: /Kathryn/ });
        expect(held).toHaveAttribute('aria-pressed', 'true');
        await userEvent.click(held);
        expect(api.updateDraft).toHaveBeenCalledWith(draft.id, {
          claimed_kin_slot_id: null,
          claimed_kin_pool_id: null,
        });
      });
    });

    it('a family with no seat to take is not offered, unless the draft already holds it', async () => {
      const full = { ...mockNobleFamily2, has_open_seat: false, available_characters: 0 };
      vi.mocked(api.getFamilies).mockResolvedValue([mockNobleFamily, full]);
      const draft = createMockDraft({ ...mockDraftWithUpbringing, family_path: 'claimed' });
      const view = renderWithCharacterCreationProviders(
        <LineageStage draft={draft} onStageSelect={vi.fn()} />,
        { queryClient: createTestQueryClient() }
      );
      // The realm has no land here, so the houses are listed under the overview's cards.
      expect(await screen.findByRole('button', { name: 'Join House Valardin' })).toBeVisible();
      expect(screen.queryByText(/Velenosa/)).not.toBeInTheDocument();
      view.unmount();

      const holding = createMockDraft({
        ...mockDraftWithUpbringing,
        family_path: 'claimed',
        family: full,
      });
      renderWithCharacterCreationProviders(
        <LineageStage draft={holding} onStageSelect={vi.fn()} />,
        { queryClient: createTestQueryClient() }
      );
      expect(await screen.findByTestId('family-name-preview')).toHaveTextContent('Velenosa');
    });

    it("a house's name carries its line of introduction and opens the house's page (#5106)", async () => {
      vi.mocked(api.getFamilies).mockResolvedValue([mockNobleFamily, mockNobleFamily2]);
      vi.mocked(api.getFamilySlots).mockResolvedValue({ head_name: '', slots: [], pools: [] });
      const onUpdate = vi.mocked(api.updateDraft);
      onUpdate.mockClear();
      const draft = createMockDraft({ ...mockDraftWithUpbringing, family_path: 'claimed' });
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient: createTestQueryClient(),
      });

      // Its name is a link to its words, as on the overview's cards (#6163).
      await userEvent.click(await screen.findByRole('button', { name: 'House Valardin' }));
      expect(screen.getByText(mockNobleFamily.description)).toBeInTheDocument();
      const links = screen.getAllByRole('link', { name: 'House page' });
      expect(links[0]).toHaveAttribute('href', `/families/${mockNobleFamily.id}`);
      expect(links[0]).toHaveAttribute('target', '_blank');
      // Following the link reads about the house; it does not pick it.
      links[0].addEventListener('click', (event) => event.preventDefault());
      await userEvent.click(links[0]);
      expect(onUpdate).not.toHaveBeenCalled();
    });

    it('claim path shows a kin vacancy card instead of the kin-slot picker when kin vacancies are offered', async () => {
      vi.mocked(api.getVacancies).mockResolvedValue([mockVacancyKin]);
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(
        <LineageStage draft={mockDraftWithFamily} onStageSelect={vi.fn()} />,
        { queryClient }
      );

      expect(await screen.findByText(mockVacancyKin.name)).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', { name: new RegExp(mockVacancyKin.name) }));

      expect(api.updateDraft).toHaveBeenCalledWith(mockDraftWithFamily.id, {
        selected_vacancy_id: mockVacancyKin.id,
      });
    });

    it('none path shows the tarot naming ritual', async () => {
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: mockUpbringingUnknown,
      });
      const queryClient = createTestQueryClient();
      // Pre-seed the tarot queries so the ritual mounts already-loaded: its
      // loading placeholder carries the same "Naming Ritual" heading as the
      // loaded state, so an async mock resolution races the assertion here.
      seedQueryData(queryClient, characterCreationKeys.tarotCards(), []);
      seedQueryData(queryClient, characterCreationKeys.namingRitualConfig(), {
        flavor_text: '',
        codex_entry_id: null,
      });
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      expect(screen.getByText('Naming Ritual')).toBeInTheDocument();
      // A route that offers no family has nothing to choose under a family heading (#5331).
      expect(screen.queryByRole('heading', { name: 'Family' })).not.toBeInTheDocument();
    });

    it('shows a path picker for a multi-path upbringing and PATCHes family_path on pick', async () => {
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: mockUpbringingMultiPath,
        family_path: 'claimed',
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      const namedRadio = await screen.findByRole('radio', { name: 'A new family' });
      await userEvent.click(namedRadio);

      expect(api.updateDraft).toHaveBeenCalledWith(draft.id, { family_path: 'named' });
    });

    it('offers an established family or your own, with your own open by default (#4024)', async () => {
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: mockUpbringingMultiPath,
        family_path: '',
      });
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient: createTestQueryClient(),
      });

      expect(await screen.findByRole('radio', { name: 'A new family' })).toBeChecked();
      expect(screen.getByRole('radio', { name: 'An established family' })).not.toBeChecked();
      expect(screen.getByLabelText('Family name')).toBeInTheDocument();
    });
  });

  describe('A commoner family is one click and a name', () => {
    const commoner = {
      ...mockUpbringingNamedWithTemplate,
      allows_no_family: true,
      family_templates: [
        {
          ...mockUpbringingNamedWithTemplate.family_templates[0],
          kind_name: 'Commoner',
          charter_questions: [],
          served_house_choices: [],
        },
      ],
    };

    const renderCommoner = (draftData: Record<string, unknown> = {}) =>
      renderWithCharacterCreationProviders(
        <LineageStage
          draft={createMockDraft({
            ...mockDraftWithHeritageNoUpbringing,
            selected_origin_template: commoner,
            family_path: 'named',
            draft_data: draftData,
          })}
          onStageSelect={vi.fn()}
        />,
        { queryClient: createTestQueryClient() }
      );

    // Regression for #6083.
    it('says what kind of family it is and folds away the optional parents', async () => {
      renderCommoner();
      expect(await screen.findByRole('radio', { name: 'A new commoner family' })).toBeChecked();
      expect(screen.getByLabelText('Family name')).toBeVisible();
      expect(screen.getByText('Parents (optional)').closest('details')).not.toHaveAttribute('open');
    });

    // Regression for #6083.
    it('opens the parents when one is already named', async () => {
      renderCommoner({ line_parent_name: 'Lorem' });
      expect((await screen.findByText('Parents (optional)')).closest('details')).toHaveAttribute(
        'open'
      );
    });
  });

  describe('Parentage (#4024)', () => {
    const noParents = {
      ...mockUpbringingUnknown,
      id: 190,
      name: 'Raised in the Cradle',
      parentage: 'unknown' as const,
      parentage_note: 'The Tree leaves no mother and no father.',
    };
    const adoptive = {
      ...mockUpbringingMultiPath,
      id: 191,
      name: 'Taken In',
      parentage: 'adoptive' as const,
      parentage_note: 'A family took you from the Cradle and made you theirs.',
    };

    function renderWith(
      template: typeof noParents | typeof adoptive,
      family_path: FamilyPath | '' = ''
    ) {
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: template,
        family_path,
      });
      const queryClient = createTestQueryClient();
      seedQueryData(queryClient, characterCreationKeys.tarotCards(), []);
      seedQueryData(queryClient, characterCreationKeys.namingRitualConfig(), {
        flavor_text: '',
        codex_entry_id: null,
      });
      seedQueryData(queryClient, characterCreationKeys.explanations(), {
        ...mockCGExplanations,
        tarot_no_parents_intro: 'With no known parents, the tarot gives you a name.',
        adoptive_family_heading: 'Adoptive family',
      });
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });
    }

    it('no known parents: the note and the explained tarot ritual, and no family or parents', async () => {
      renderWith(noParents);
      expect(await screen.findByText(noParents.parentage_note)).toBeInTheDocument();
      // The note reads under its beginning's name, at body size (#5102).
      const note = screen.getByText(noParents.parentage_note).closest('section')!;
      const heading = within(note).getByRole('heading', { level: 2 });
      expect(heading.textContent).not.toBe('');
      expect(note).toHaveAccessibleName(heading.textContent!);
      expect(note.querySelector('.text-sm')).toBeNull();
      expect(
        screen.getByText('With no known parents, the tarot gives you a name.')
      ).toBeInTheDocument();
      expect(screen.getByText('Naming Ritual')).toBeInTheDocument();
      expect(screen.queryByRole('heading', { name: /your family/i })).not.toBeInTheDocument();
      expect(screen.queryByText('Parents (optional)')).not.toBeInTheDocument();
    });

    it('adoptive: the note, the adoptive heading, and adoptive parents', async () => {
      renderWith(adoptive);
      expect(await screen.findByText(adoptive.parentage_note)).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Adoptive family' })).toBeInTheDocument();
      expect(screen.getByText('Adoptive parents (optional)')).toBeInTheDocument();
      expect(screen.queryByText(/Tree of Souls/)).not.toBeInTheDocument();
      // Adoptive parents pass nothing by blood: no species line, no heredity picker.
      expect(screen.queryByText(/same species/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/opens that line/i)).not.toBeInTheDocument();
      expect(
        screen.queryByRole('combobox', { name: /other parent species/i })
      ).not.toBeInTheDocument();
    });

    it('known parents: no note, the ordinary heading and parents', async () => {
      renderWith({ ...adoptive, parentage: 'known' as never, parentage_note: '' } as never);
      expect(await screen.findByRole('heading', { name: /your family/i })).toBeInTheDocument();
      expect(screen.getByText('Parents (optional)')).toBeInTheDocument();
      // #4870: each named parent carries a fate, alive until said otherwise.
      expect(screen.getByRole('combobox', { name: 'Line parent fate' })).toHaveTextContent('Alive');
      expect(screen.getByRole('combobox', { name: 'Other parent fate' })).toHaveTextContent(
        'Alive'
      );
    });
  });

  describe('Prompts', () => {
    it('a write-in prompt PATCHes draft_data.origin_slots', async () => {
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: mockUpbringingNamed,
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      const textarea = await screen.findByLabelText(
        /what trade did your adoptive family practice/i
      );
      await userEvent.type(textarea, 'W');

      await waitFor(() => {
        expect(api.updateDraft).toHaveBeenCalledWith(draft.id, {
          draft_data: { origin_slots: { '201': 'W' } },
        });
      });
    });

    it('pick-list buttons PATCH draft_data.origin_choices and price by the family influence', async () => {
      const influentialFamily = { ...mockNobleFamily, influence: 3 };
      vi.mocked(api.getFamilies).mockResolvedValue([influentialFamily]);
      const draft = createMockDraft({
        ...mockDraftWithUpbringing,
        family: influentialFamily,
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      // Optional and unanswered: starts folded behind an "Add:" button (#3660).
      await userEvent.click(
        await screen.findByRole('button', { name: 'Add: What favor does the house show you?' })
      );

      // Flat-cost choice: unaffected by influence.
      expect(await screen.findByText('2 pts')).toBeInTheDocument();
      // Per-influence choice: cost_per_influence (1) x influence (3).
      expect(screen.getByText('3 pts')).toBeInTheDocument();

      await userEvent.click(screen.getByText("A seat at the house's table"));

      expect(api.updateDraft).toHaveBeenCalledWith(draft.id, {
        draft_data: { origin_choices: { '202': 302 } },
      });
    });

    it('clicking an already-picked pick-list choice PATCHes origin_choices with null', async () => {
      const draft = createMockDraft({
        ...mockDraftWithUpbringing,
        family: mockNobleFamily,
        draft_data: { origin_choices: { '202': 302 } },
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      await userEvent.click(await screen.findByText("A seat at the house's table"));

      expect(api.updateDraft).toHaveBeenCalledWith(draft.id, {
        draft_data: { origin_choices: { '202': null } },
      });
    });

    it('hides a prompt scoped to the claimed path when on the named path', async () => {
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: mockUpbringingMultiPath,
        family_path: 'named',
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      // Optional and unanswered: shown folded behind its "Add:" button (#3660).
      expect(
        await screen.findByRole('button', { name: 'Add: Describe your childhood home.' })
      ).toBeInTheDocument();
      expect(screen.queryByText(/What does the house expect of you\?/)).not.toBeInTheDocument();
    });

    it('renders a path-scoped prompt after the Family heading', async () => {
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: mockUpbringingMultiPath,
        family_path: 'claimed',
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      const heading = await screen.findByRole('heading', { name: 'Family' });
      // Optional and unanswered: shown folded behind its "Add:" button (#3660).
      const prompt = await screen.findByRole('button', {
        name: 'Add: What does the house expect of you?',
      });
      expect(
        heading.compareDocumentPosition(prompt) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
    });
  });

  describe('Lineage questions by kind (#3660)', () => {
    it('renders a group question, hides follow-ups until answered, and branches off an answer', async () => {
      const user = userEvent.setup();
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: mockUpbringingConnections,
        family_path: 'none',
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      expect(await screen.findByText('Which Humble house kept you')).toBeInTheDocument();
      expect(screen.getByText('House Orisant')).toBeInTheDocument();
      expect(screen.queryByText('Who in the house looked after you')).not.toBeInTheDocument();

      await user.click(screen.getByText('House Orisant'));

      expect(api.updateDraft).toHaveBeenLastCalledWith(
        draft.id,
        expect.objectContaining({
          draft_data: expect.objectContaining({ origin_anchors: { '401': 9001 } }),
        })
      );
    });

    it('shows the person question once the group is chosen and the branch only for the ticked answer', async () => {
      const baseDraft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: mockUpbringingConnections,
        family_path: 'none',
        draft_data: { origin_anchors: { '401': 9001 }, origin_choices: { '401': 501 } },
      });
      const queryClient = createTestQueryClient();
      const { unmount } = renderWithCharacterCreationProviders(
        <LineageStage draft={baseDraft} onStageSelect={vi.fn()} />,
        { queryClient }
      );

      expect(await screen.findByText('Who in the house looked after you')).toBeInTheDocument();
      expect(
        screen.queryByText('Did your courier runs bring you to the Rouault')
      ).not.toBeInTheDocument();
      unmount();

      const branchedDraft = createMockDraft({
        ...baseDraft,
        draft_data: { origin_anchors: { '401': 9001 }, origin_choices: { '401': 502 } },
      });
      const branchedQueryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(
        <LineageStage draft={branchedDraft} onStageSelect={vi.fn()} />,
        { queryClient: branchedQueryClient }
      );

      expect(
        await screen.findByText('Did your courier runs bring you to the Rouault')
      ).toBeInTheDocument();
    });

    it('renders an own-family group question as a fact when derived_anchors resolves it', async () => {
      const draft = createMockDraft({
        ...mockDraftWithFamily,
        selected_origin_template: mockUpbringingOwnFamilyGroup,
        derived_anchors: { '405': { id: 9010, name: 'House Ostrean', influence: 5 } },
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      expect(await screen.findByText('What did your house expect of you')).toBeInTheDocument();
      expect(screen.getByText('House Ostrean')).toBeInTheDocument();
    });

    it('shows the missing-group hint when an own-family question has nothing to resolve to', async () => {
      const draft = createMockDraft({
        ...mockDraftWithFamily,
        selected_origin_template: mockUpbringingOwnFamilyGroup,
        derived_anchors: { '405': null },
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      expect(
        await screen.findByText('No group was found for your family yet. Tell staff.')
      ).toBeInTheDocument();
    });
  });

  describe('The foot of the stage (#5201)', () => {
    it('ends on the life: no box repeats the route, its answers or the CG points', async () => {
      const draft = createMockDraft({
        ...mockDraftWithUpbringing,
        family: mockNobleFamily,
        draft_data: { origin_choices: { '202': 301 } },
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      // The answer's own price is on the answer; the record line that priced it again is not.
      expect(await screen.findByText('2 pts')).toBeInTheDocument();
      expect(screen.queryByTestId('lineage-record')).toBeNull();
      expect(screen.queryByText('A private tutor · 2 pts')).toBeNull();
      expect(screen.queryByText(/^CG points: \d+ of \d+$/)).toBeNull();
    });
  });

  describe('Family Template (name path)', () => {
    it('clicking a Family Template aspect option PATCHes family_facet_picks', async () => {
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: mockUpbringingNamedWithTemplate,
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      const charge = mockFamilyTemplate.charter_questions[0];
      expect(await screen.findByText(charge.prompt)).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', { name: /Granaries/ }));

      expect(api.updateDraft).toHaveBeenCalledWith(draft.id, {
        draft_data: { family_facet_picks: { [charge.id]: [charge.options[0].id] } },
      });
    });

    it("a pick on the Family Template's patron question PATCHes the god, not an option (#5110)", async () => {
      const charge = mockFamilyTemplate.charter_questions[0];
      const patronQuestion = {
        ...charge,
        id: 990,
        name: 'Patron',
        prompt: 'Whom does the family stand behind?',
        sets_patron: true,
        options: [
          { ...charge.options[0], id: 31, name: 'Calyx', being_id: 31, being_name: 'Calyx' },
        ],
      };
      const withPatron = {
        ...mockUpbringingNamedWithTemplate,
        family_templates: [{ ...mockFamilyTemplate, charter_questions: [charge, patronQuestion] }],
      };
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: withPatron,
      });
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient: createTestQueryClient(),
      });

      expect(await screen.findByText(patronQuestion.prompt)).toBeInTheDocument();
      vi.mocked(api.updateDraft).mockClear();
      await userEvent.click(screen.getByRole('button', { name: /Calyx/ }));

      expect(api.updateDraft).toHaveBeenCalledWith(draft.id, {
        draft_data: { family_patron_being_id: 31 },
      });
    });

    it('offers a Family Template choice row when the Upbringing offers more than one, and PATCHes on pick', async () => {
      const secondTemplate = { ...mockFamilyTemplate, id: 402, name: 'Alternate Trust' };
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: {
          ...mockUpbringingNamedWithTemplate,
          family_templates: [mockFamilyTemplate, secondTemplate],
        },
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      const option = await screen.findByRole('button', { name: mockFamilyTemplate.name });
      expect(screen.getByRole('button', { name: secondTemplate.name })).toBeInTheDocument();
      await userEvent.click(option);

      expect(api.updateDraft).toHaveBeenCalledWith(draft.id, {
        draft_data: { family_template_id: mockFamilyTemplate.id },
      });
    });

    it('choosing an already-chosen Family Template again PATCHes family_template_id with null', async () => {
      const secondTemplate = { ...mockFamilyTemplate, id: 402, name: 'Alternate Trust' };
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: {
          ...mockUpbringingNamedWithTemplate,
          family_templates: [mockFamilyTemplate, secondTemplate],
        },
        draft_data: { family_template_id: mockFamilyTemplate.id },
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      const option = await screen.findByRole('button', { name: mockFamilyTemplate.name });
      // The picked template's description reads under the row (#4202).
      expect(
        screen.getByText('A staff-authored template for houses answering to the Regency.')
      ).toBeInTheDocument();
      await userEvent.click(option);

      expect(api.updateDraft).toHaveBeenCalledWith(draft.id, {
        draft_data: { family_template_id: null },
      });
    });

    it('choosing a served house option PATCHes served_house_id', async () => {
      const draft = createMockDraft({
        ...mockDraftWithHeritageNoUpbringing,
        selected_origin_template: mockUpbringingNamedWithTemplate,
      });
      const queryClient = createTestQueryClient();
      renderWithCharacterCreationProviders(<LineageStage draft={draft} onStageSelect={vi.fn()} />, {
        queryClient,
      });

      const houseChoice = mockFamilyTemplate.served_house_choices[0];
      await userEvent.click(await screen.findByRole('button', { name: houseChoice.name }));

      expect(api.updateDraft).toHaveBeenCalledWith(draft.id, {
        served_house_id: houseChoice.id,
      });
    });
  });

  describe('Page Header', () => {
    it('titles the chapter leaf with the authored Lineage copy', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, { explanations: mockCGExplanations });

      renderWithCharacterCreationProviders(
        <LineageStage
          draft={mockDraftWithHeritageNoUpbringing}
          onStageSelect={mockOnStageSelect}
        />,
        { queryClient }
      );

      expect(screen.getByRole('heading', { name: 'Lineage' })).toBeInTheDocument();
      expect(screen.getByText("Choose your character's family.")).toBeInTheDocument();
    });
  });
});
