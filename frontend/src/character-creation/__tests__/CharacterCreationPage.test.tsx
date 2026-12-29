/**
 * CharacterCreationPage Integration Tests
 *
 * Tests for the main character creation page, including:
 * - Initial loading states
 * - Draft creation flow
 * - Stage navigation
 * - Permission checks
 */

import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { distinctionKeys } from '@/hooks/useDistinctions';
import {
  canCreateCharacter,
  getDraft,
  getDraftApplication,
  getStartingAreas,
  updateDraft,
} from '../api';
import { CharacterCreationPage } from '../CharacterCreationPage';
import { Stage } from '../types';
import {
  mockCGExplanations,
  mockEmptyDraft,
  mockDraftWithArea,
  mockCompleteDraft,
  mockStartingAreas,
} from './fixtures';
import {
  mockPlayerAccount,
  mockStaffAccount,
  mockRestrictedAccount,
  mockCanCreateYes,
  mockCanCreateNo,
} from './mocks';
import {
  renderWithCharacterCreationProviders,
  createTestQueryClient,
  seedCharacterCreationQueries,
  seedQueryData,
} from './testUtils';

// The Review stage asks which tables the account runs (`useTables`, which throws its
// error into the stage's boundary). Unmocked, that was a real request the test machine
// refuses, and the stage crashed as soon as the refusal came back: the staff test
// passed only while its assertions ran first (#5201 lost that race).
vi.mock('@/tables/api', () => ({
  getTables: vi.fn().mockResolvedValue({ count: 0, next: null, previous: null, results: [] }),
}));

// Mock the API module
vi.mock('../api', () => ({
  canCreateCharacter: vi.fn(),
  getDraft: vi.fn(),
  createDraft: vi.fn(),
  updateDraft: vi.fn(),
  deleteDraft: vi.fn(),
  getStartingAreas: vi.fn(),
  getSpecies: vi.fn(),
  getFamilies: vi.fn(),
  submitDraftForReview: vi.fn(),
  addToRoster: vi.fn(),
  getCGExplanations: vi.fn(),
  // GiftStage's Strength step reads each affinity's description (useAffinities,
  // #5293) whether or not that step is the one currently open.
  getAffinities: vi.fn().mockResolvedValue([]),
  // The Lineage stage's foot (#5146) holds the clear-life mutation.
  clearLife: vi.fn(),
  // GiftStage (#2426 Task 10) calls useResonances() unconditionally at the top
  // of its render (for the always-mounted Gift Resonance step), independent
  // of which funnel step is currently open.
  getResonances: vi.fn().mockResolvedValue([]),
  getFacets: vi.fn().mockResolvedValue([]),
  getNearFacets: vi.fn().mockResolvedValue([]),
  createFacet: vi.fn(),
  // GlimpseSection (#2427) calls useGlimpseTags() unconditionally as part of
  // the always-mounted Glimpse guided flow.
  getGlimpseTags: vi.fn().mockResolvedValue([]),
  // The statistic and skill catalogs the Attributes & Skills stage reads.
  getStatDefinitions: vi.fn().mockResolvedValue([]),
  getSkillsWithSpecializations: vi.fn().mockResolvedValue([]),
  // GiftStage's CG points row calls useCGPointBudget() unconditionally.
  getCGPointBudget: vi.fn().mockResolvedValue({
    id: 1,
    name: 'Standard',
    starting_points: 100,
    xp_conversion_rate: 1,
    is_active: true,
  }),
  // The page asks whether the draft has a live application (#5203: a restart withdraws
  // it), and Review reads the whole character, the markings and the skill budget.
  getDraftApplication: vi.fn().mockResolvedValue(null),
  fetchReviewSheet: vi.fn().mockResolvedValue(null),
  listDraftMarkings: vi.fn().mockResolvedValue([]),
  getSkillPointBudget: vi.fn().mockResolvedValue(null),
}));

describe('CharacterCreationPage', () => {
  // The page asks about the application before it draws a stage (#5773), so a stage's own
  // list is asked for again by then and has to be answered.
  beforeEach(() => {
    vi.mocked(getStartingAreas).mockResolvedValue(mockStartingAreas);
  });

  describe('Loading State', () => {
    it('shows loading spinner initially', () => {
      const queryClient = createTestQueryClient();
      // Don't seed data - queries will be in loading state

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      expect(document.querySelector('.animate-spin')).toBeInTheDocument();
    });
  });

  describe('Cannot Create Character', () => {
    it('shows error message when user cannot create characters', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateNo,
        draft: null,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockRestrictedAccount,
      });

      await waitFor(() => {
        expect(screen.getByText('Cannot Create Character')).toBeInTheDocument();
      });

      expect(
        screen.getByText(/you have reached the maximum number of characters/i)
      ).toBeInTheDocument();
    });

    it('shows return home button when cannot create', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateNo,
        draft: null,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockRestrictedAccount,
      });

      await waitFor(() => {
        expect(screen.getByRole('link', { name: /return home/i })).toBeInTheDocument();
      });
    });
  });

  describe('No Draft - Arrival Plate', () => {
    it('shows the open-the-record door when no draft exists', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: null,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      await waitFor(() => {
        expect(screen.getByRole('button', { name: /^begin$/i })).toBeInTheDocument();
      });
    });

    it('displays the arrival title with no eyebrow', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: null,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      await waitFor(() => {
        expect(
          screen.getByText(/creating a character and starting their story/i)
        ).toBeInTheDocument();
      });

      expect(screen.queryByText(/the durance/i)).not.toBeInTheDocument();
    });
  });

  describe('Existing Draft - Stage Display', () => {
    it('shows the contents rail when draft exists', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: mockEmptyDraft,
        startingAreas: mockStartingAreas,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      await waitFor(() => {
        expect(
          screen.getByRole('navigation', { name: /character creation stages/i })
        ).toBeInTheDocument();
      });

      // The contents rail lists every chapter. Origin's own record rail
      // (Task 4) also has a row labeled "Origin", so scope to the nav.
      const nav = screen.getByRole('navigation', { name: /character creation stages/i });
      expect(within(nav).getByText('Origin')).toBeInTheDocument();
    });

    it("the CG points row carries the budget's conversion on hover, on the stage shown (#5201)", async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: mockEmptyDraft,
        startingAreas: mockStartingAreas,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      // The mocked budget converts one for one.
      await waitFor(() => {
        expect(screen.getByText('CG points').closest('.row')).toHaveAttribute(
          'title',
          'CG points left unspent convert to XP when the character is approved, 1 XP for each point.'
        );
      });
    });

    it('renders the current stage component', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: mockEmptyDraft,
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      await waitFor(() => {
        // Origin stage should be displayed (Stage 1)
        expect(screen.getByText('Where does the story begin?')).toBeInTheDocument();
      });
    });

    it('shows the page-turn doors on a mid-flow chapter', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        // Stage.GIFT: neither Origin nor Review, so the shell's PageTurn renders
        // (those two chapters own their own page-turn from Task 2 onward).
        draft: { ...mockDraftWithArea, current_stage: Stage.GIFT },
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      await waitFor(() => {
        expect(screen.getByRole('button', { name: /^back:/i })).toBeInTheDocument();
      });

      expect(screen.getByRole('button', { name: /^next:/i })).toBeInTheDocument();
      // The Restart door between them is the Lineage stage's alone (#5146).
      expect(screen.queryByRole('button', { name: /^restart: clear/i })).not.toBeInTheDocument();
    });

    // #5199, owner ruling 2026-11-18: Next is held only on Origin, until a realm is
    // chosen. No later stage holds it; an unfinished stage is shown by the stage list.
    it.each([
      ['Heritage', Stage.HERITAGE],
      ['Lineage', Stage.LINEAGE],
      ['Path', Stage.PATH],
      ['Gift', Stage.GIFT],
      ['Attributes & Skills', Stage.ATTRIBUTES],
      ['Appearance', Stage.APPEARANCE],
      ['Identity', Stage.IDENTITY],
      ['Final Touches', Stage.FINAL_TOUCHES],
    ])('leaves Next open on %s with the stage unfinished', async (_label, stage) => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        // Nothing chosen past the realm: every stage here has something left to ask.
        draft: {
          ...mockDraftWithArea,
          current_stage: stage,
          stage_errors: { [stage]: ['Something is still asked here'] },
        },
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      const next = await screen.findByRole('button', { name: /^next:/i });
      expect(next).toBeEnabled();
      expect(next).not.toHaveAttribute('aria-disabled');
    });

    // Origin and Review are the first and last chapters; the shell renders no
    // generic PageTurn for either (each owns its own door, per the brief -
    // Origin/Review get theirs in Task 2). This replaces the old
    // disabled-button-at-the-edges behavior from the stepper/footer design.
    // Origin's own door (Task 4) has no back door (nothing precedes it) and
    // a forward door disabled until a realm is chosen.
    it('renders no page-turn back door on the first chapter (Origin)', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: mockEmptyDraft, // Stage.ORIGIN
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      await waitFor(() => {
        expect(
          screen.getByRole('navigation', { name: /character creation stages/i })
        ).toBeInTheDocument();
      });

      expect(screen.queryByRole('button', { name: /^back:/i })).not.toBeInTheDocument();
      const forwardDoor = screen.getByRole('button', { name: /^next:/i });
      expect(forwardDoor).toHaveAttribute('aria-disabled', 'true');
    });

    it('renders no page-turn forward door on the last chapter (Review)', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: mockCompleteDraft, // Stage.REVIEW
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      await waitFor(() => {
        expect(screen.getByText('Review & Submit')).toBeInTheDocument();
      });

      expect(screen.queryByRole('button', { name: /^next:/i })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /^back:/i })).not.toBeInTheDocument();
    });
  });

  describe('Restarting (#5203)', () => {
    async function openRestart(application: { status: string } | null) {
      vi.mocked(getDraftApplication).mockResolvedValue(application as never);
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: mockCompleteDraft,
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });
      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });
      await userEvent.click(
        await screen.findByRole('button', { name: 'Restart character creation' })
      );
      return screen.findByRole('dialog');
    }

    afterEach(() => {
      vi.mocked(getDraftApplication).mockResolvedValue(null);
    });

    it('says a restart withdraws a submitted application before asking', async () => {
      const dialog = await openRestart({ status: 'submitted' });
      await waitFor(() =>
        expect(dialog).toHaveTextContent(/This withdraws your application, deletes everything/)
      );
    });

    it('says nothing of an application when there is none', async () => {
      const dialog = await openRestart(null);
      // Restart waits for the answer about the application.
      await waitFor(() =>
        expect(within(dialog).getByRole('button', { name: 'Restart' })).toBeEnabled()
      );
      expect(dialog).toHaveTextContent(/^.*This deletes everything you have chosen so far/);
      expect(dialog).not.toHaveTextContent(/withdraws/);
    });
  });

  describe('A character that waits for staff (#5773)', () => {
    async function openAt(stage: Stage, status: string) {
      vi.mocked(getDraftApplication).mockResolvedValue({ status } as never);
      vi.mocked(updateDraft).mockClear();
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: { ...mockCompleteDraft, current_stage: stage },
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });
      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });
      await screen.findByRole('navigation', { name: /character creation stages/i });
    }

    afterEach(() => {
      vi.mocked(getDraftApplication).mockResolvedValue(null);
    });

    it.each([
      ['submitted', 'Submitted for review. To edit, un-submit on Review.'],
      ['in_review', 'Staff are reviewing this character. You can edit it if they send it back.'],
    ])('shows the answers, takes no input and says why while %s', async (status, why) => {
      await openAt(Stage.ORIGIN, status);
      expect(screen.getByRole('status', { name: 'Editing' })).toHaveTextContent(why);
      const name = screen.getByLabelText(/first name/i);
      expect(name).toHaveValue('Testchar');
      expect(name).toBeDisabled();
      // The pages still turn, by the door and by the list, and save nothing else.
      const next = screen.getAllByRole('button', { name: /^next:/i });
      expect(next).toHaveLength(1);
      expect(next[0]).toBeEnabled();
      await userEvent.click(next[0]);
      expect(updateDraft).toHaveBeenCalledTimes(1);
      expect(updateDraft).toHaveBeenCalledWith(mockCompleteDraft.id, {
        current_stage: Stage.HERITAGE,
      });
    });

    it('offers no door that clears the life', async () => {
      await openAt(Stage.LINEAGE, 'submitted');
      expect(screen.getByRole('button', { name: /^next:/i })).toBeEnabled();
      expect(screen.queryByRole('button', { name: /^restart: clear/i })).not.toBeInTheDocument();
    });

    it('takes input again once it is sent back', async () => {
      await openAt(Stage.ORIGIN, 'revisions_requested');
      expect(screen.getByLabelText(/first name/i)).toBeEnabled();
      expect(screen.queryByRole('status', { name: 'Editing' })).not.toBeInTheDocument();
    });

    // Regression for #6081: the page went back to "Submit for Review", then to "Begin".
    it('says it was approved, and leads to the Hall, when staff approve it', async () => {
      await openAt(Stage.ORIGIN, 'in_review');
      // Approval deletes the draft, and its application with it.
      vi.mocked(getDraftApplication).mockResolvedValue(null);
      vi.mocked(getDraft).mockResolvedValue(null);
      vi.mocked(canCreateCharacter).mockResolvedValue(mockCanCreateNo);
      act(() => {
        window.dispatchEvent(new Event('visibilitychange'));
      });

      expect(await screen.findByText('Testchar approved.')).toBeInTheDocument();
      expect(screen.getByRole('link', { name: 'Return to the Hall' })).toHaveAttribute('href', '/');
      expect(screen.queryByRole('button', { name: 'Begin' })).not.toBeInTheDocument();
    });
  });

  describe('Arrival', () => {
    it('opens on the night plate with one door that creates the draft', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: null,
        explanations: mockCGExplanations,
      });
      renderWithCharacterCreationProviders(<CharacterCreationPage />, { queryClient });
      const plate = await screen.findByRole('region', {
        name: /creating a character and starting their story/i,
      });
      expect(plate).toHaveClass('plate-night');
      expect(screen.getByText(mockCGExplanations.arrival_intro)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^begin$/i })).toBeInTheDocument();
      expect(screen.queryByRole('heading', { level: 1 })).toBeNull();
    });
  });

  describe('Gift Stage Dispatch (#2426 Task 10)', () => {
    it('renders GiftStage (not the retired MagicStage) for Stage.GIFT', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: { ...mockEmptyDraft, current_stage: Stage.GIFT },
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });
      // GlimpseSection (#2427) calls useDraftDistinctions(draft.id) unconditionally
      // for its manual distinction-link fallback — seed it so the test doesn't
      // fire a real (failing) network fetch.
      seedQueryData(queryClient, distinctionKeys.draftDistinctions(mockEmptyDraft.id), []);

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      // The funnel's own entry list always renders, independent of any catalog
      // data loading — a reliable signal GiftStage (not the old MagicStage
      // cantrip UI) is what's mounted. The step names are read inside it — the
      // record rail also carries "Tradition" and "Techniques" rows (#3630), so
      // an unscoped query is ambiguous.
      const funnel = await screen.findByRole('list', { name: 'Gift steps' });
      expect(within(funnel).getByText('Tradition')).toBeInTheDocument();
      expect(within(funnel).getByText('Techniques')).toBeInTheDocument();
      // Creation asks for no Anima Check (#5394).
      expect(screen.queryByText('Anima Check')).not.toBeInTheDocument();
    });
  });

  describe('Retired Distinctions Stage (#3675)', () => {
    it('falls through to the default chapter for a stage 4 draft, not the retired stage', async () => {
      const queryClient = createTestQueryClient();
      // Stage 4 no longer exists on the Stage enum (the gap left by the
      // retired Distinctions stage); a lingering draft carrying the old
      // numeric value must not crash or render the deleted stage.
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: { ...mockEmptyDraft, current_stage: 4 as Stage },
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      await waitFor(() => {
        expect(screen.getByText('Where does the story begin?')).toBeInTheDocument();
      });

      expect(screen.queryByText('Your Distinctions')).not.toBeInTheDocument();
      // The fallback chapter is Origin, so its eyebrow reads "Stage 1 of 10" -
      // stageEyebrow's clamp keeps this in agreement with the page's own default-arm
      // fallback rather than a "Stage 0 of 10" mismatch.
      expect(screen.getByText('Stage 1 of 10', { selector: '.chapter-no' })).toBeInTheDocument();
    });

    it("lands Lineage's Next control on Path, the stage that follows it now", async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: { ...mockDraftWithArea, current_stage: Stage.LINEAGE },
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      const nextDoor = await screen.findByRole('button', { name: /^next:/i });
      expect(nextDoor).toHaveTextContent('Path');

      const nav = screen.getByRole('navigation', { name: /character creation stages/i });
      expect(within(nav).queryByText('Distinctions')).not.toBeInTheDocument();
    });
  });

  // #5198: the window kept its scroll position across a stage change, so Next at the foot
  // of a long stage showed the middle of the next one.
  describe('A stage opens at its top', () => {
    it('scrolls the window to the top when the stage changes, and not on a refetch', async () => {
      const scrolledTo: number[] = [];
      const root = document.documentElement;
      Object.defineProperty(root, 'scrollTop', {
        configurable: true,
        get: () => 0,
        set: (value: number) => {
          scrolledTo.push(value);
        },
      });
      try {
        const queryClient = createTestQueryClient();
        const seed = (stage: Stage) =>
          seedCharacterCreationQueries(queryClient, {
            canCreate: mockCanCreateYes,
            draft: { ...mockDraftWithArea, current_stage: stage },
            startingAreas: mockStartingAreas,
            explanations: mockCGExplanations,
          });
        seed(Stage.LINEAGE);

        renderWithCharacterCreationProviders(<CharacterCreationPage />, {
          queryClient,
          account: mockPlayerAccount,
        });

        await screen.findByRole('button', { name: /^next:/i });
        expect(scrolledTo).toEqual([]);

        act(() => seed(Stage.ORIGIN));

        await waitFor(() => expect(scrolledTo).toEqual([0]));

        // The same stage again (a refetch of the draft) leaves the window alone.
        act(() => seed(Stage.ORIGIN));
        expect(scrolledTo).toEqual([0]);
      } finally {
        Reflect.deleteProperty(root, 'scrollTop');
      }
    });
  });

  describe('Staff Features', () => {
    it('staff can see all stages and features', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: mockCompleteDraft,
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockStaffAccount,
      });

      await waitFor(() => {
        // Staff should see the Review stage with Add to Roster button
        expect(screen.getByText('Review & Submit')).toBeInTheDocument();
      });

      // Staff-only button should be visible
      expect(screen.getByRole('button', { name: /add to roster/i })).toBeInTheDocument();
    });
  });

  describe('Page Header', () => {
    it('displays the chapters-of-your-character contents rail', async () => {
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: mockDraftWithArea,
        startingAreas: mockStartingAreas,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      await waitFor(() => {
        expect(
          screen.getByRole('navigation', { name: /character creation stages/i })
        ).toBeInTheDocument();
      });
    });
  });

  describe('A character that was sent back', () => {
    it('shows what staff wrote before anything else on the page', async () => {
      // Regression for #5995. The note was far down the page.
      vi.mocked(getDraftApplication).mockResolvedValue({
        status: 'revisions_requested',
        player_name: 'Alice',
        reviewed_at: '2026-12-27T17:00:01Z',
        comments: [
          {
            id: 1,
            author: 99,
            author_name: 'Keeper',
            text: 'Please give your character a home.',
            comment_type: 'message',
            created_at: '2026-12-27T17:00:00Z',
          },
        ],
      } as never);
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: mockDraftWithArea,
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      const note = await screen.findByText('Please give your character a home.');
      const rail = screen.getByRole('navigation', { name: /character creation stages/i });
      expect(note.compareDocumentPosition(rail) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it('keeps the request at the top until staff read it again, and shows each once', async () => {
      // Regression for #5995. The note was far down, and only here. It also left the top when
      // the player resubmitted and then took the character back to edit.
      const comment = (minute: number, author_name: string | null, text: string) => ({
        id: minute,
        author: null,
        author_name,
        text,
        comment_type: author_name === null ? 'status_change' : 'message',
        created_at: `2026-12-27T17:0${minute}:00Z`,
      });
      vi.mocked(getDraftApplication).mockResolvedValue({
        status: 'revisions_requested',
        player_name: 'Alice',
        reviewed_at: '2026-12-27T17:02:01Z',
        comments: [
          comment(1, 'Keeper', 'An older note.'),
          comment(2, 'Keeper', 'Please give your character a home.'),
          comment(3, null, 'Revisions requested by Keeper.'),
          comment(4, 'Alice', 'She lives by the river now.'),
          comment(5, null, 'Application resubmitted for review.'),
          comment(6, 'Keeper', 'A village is enough.'),
          comment(7, null, 'Player resumed editing.'),
        ],
      } as never);
      const queryClient = createTestQueryClient();
      seedCharacterCreationQueries(queryClient, {
        canCreate: mockCanCreateYes,
        draft: mockCompleteDraft, // Stage.REVIEW
        startingAreas: mockStartingAreas,
        explanations: mockCGExplanations,
      });

      renderWithCharacterCreationProviders(<CharacterCreationPage />, {
        queryClient,
        account: mockPlayerAccount,
      });

      const top = await screen.findByRole('region', { name: 'Staff note' });
      expect(within(top).getByText('Please give your character a home.')).toBeInTheDocument();
      expect(within(top).getByText('A village is enough.')).toBeInTheDocument();
      expect(within(top).queryByText('An older note.')).not.toBeInTheDocument();
      expect(within(top).queryByText('She lives by the river now.')).not.toBeInTheDocument();
      await screen.findByText('Revisions requested by Keeper.');
      expect(screen.getAllByText('Please give your character a home.')).toHaveLength(1);
      expect(screen.getAllByText('A village is enough.')).toHaveLength(1);
    });
  });
});
