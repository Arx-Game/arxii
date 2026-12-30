/**
 * AttributesStage Component Tests
 *
 * Tests for the attributes allocation stage, including:
 * - Stat rendering (12 stats in 4 categories)
 * - The purse at the head of the frame
 * - Disabled raise-button titles
 * - The margin gloss (pressing a statistic's name)
 * - Value changes (stored 10-50 scale, steps of 10, no conversion)
 */

import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AttributesStage } from '../components/AttributesStage';
import type { CharacterDraft } from '../types';
import { mockEmptyDraft } from './fixtures';

// Create test query client
const createTestQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });

// Mock the query hooks AttributesStage and SkillsSection consume.
const mockUpdateDraftMutate = vi.fn();
vi.mock('../queries', () => ({
  useUpdateDraft: () => ({
    mutate: mockUpdateDraftMutate,
    isLoading: false,
  }),
  useStatDefinitions: () => ({
    data: [
      { id: 1, name: 'strength', description: 'Raw physical power and muscle.' },
      { id: 2, name: 'agility', description: 'Speed, reflexes, and coordination.' },
      { id: 3, name: 'stamina', description: 'Endurance and resistance to harm.' },
      { id: 4, name: 'charm', description: 'Likability and social magnetism.' },
      { id: 5, name: 'presence', description: 'Force of personality and leadership.' },
      { id: 6, name: 'composure', description: 'Grace under pressure and emotional control.' },
      { id: 7, name: 'intellect', description: 'Reasoning and learned knowledge.' },
      { id: 8, name: 'wits', description: 'Quick thinking and situational awareness.' },
      { id: 9, name: 'stability', description: 'Mental resilience and groundedness.' },
      { id: 10, name: 'luck', description: 'Fortune and serendipity.' },
      {
        id: 11,
        name: 'perception',
        description: 'Awareness and reading of people and situations.',
      },
      { id: 12, name: 'willpower', description: 'Mental fortitude and determination.' },
    ],
    isLoading: false,
  }),
  useCGExplanations: () => ({ data: undefined, isLoading: false }),
  // SkillsSection is imported by AttributesStage; mockEmptyDraft has no
  // selected_path so SkillsSection never actually mounts, but the module
  // still needs every hook it consumes to exist.
  useSkills: () => ({ data: undefined, isLoading: false, error: null }),
  useSkillPointBudget: () => ({ data: undefined, isLoading: false, error: null }),
  usePathSkillSuggestions: () => ({ data: undefined, isLoading: false, error: null }),
}));

/** Helper: default stats object with all 12 stats at value 20. */
const defaultStats = () => ({
  strength: 20,
  agility: 20,
  stamina: 20,
  charm: 20,
  presence: 20,
  composure: 20,
  intellect: 20,
  wits: 20,
  stability: 20,
  luck: 20,
  perception: 20,
  willpower: 20,
});

describe('AttributesStage', () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  const renderAttributesStage = (draft: CharacterDraft) => {
    const queryClient = createTestQueryClient();
    return render(
      <QueryClientProvider client={queryClient}>
        <AttributesStage draft={draft} />
      </QueryClientProvider>
    );
  };

  describe('Initial Render', () => {
    it('renders all 12 primary stats', () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        draft_data: { stats: defaultStats() },
      };

      renderAttributesStage(draft);

      expect(screen.getByRole('button', { name: /^strength$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^agility$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^stamina$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^charm$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^presence$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^composure$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^intellect$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^wits$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^stability$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^luck$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^perception$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^willpower$/i })).toBeInTheDocument();
    });

    it('renders category headers', () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        draft_data: { stats: defaultStats() },
      };

      renderAttributesStage(draft);

      expect(screen.getByText('Physical')).toBeInTheDocument();
      expect(screen.getByText('Social')).toBeInTheDocument();
      expect(screen.getByText('Mental')).toBeInTheDocument();
      expect(screen.getByText('Meta')).toBeInTheDocument();
    });

    it('displays stats with default values (20) when no stats set', () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        draft_data: {},
      };

      renderAttributesStage(draft);

      // All stats should display as 20
      const statValues = screen.getAllByText('20');
      expect(statValues.length).toBeGreaterThanOrEqual(12);
    });

    // #5198: the page showed the even spread with no points left while the draft held no
    // statistics, and the stage read "Missing stats" until a button was pressed.
    it('saves the spread it shows when the draft holds no statistics, once', () => {
      const draft: CharacterDraft = { ...mockEmptyDraft, draft_data: {} };

      const view = renderAttributesStage(draft);

      expect(mockUpdateDraftMutate).toHaveBeenCalledTimes(1);
      expect(mockUpdateDraftMutate).toHaveBeenCalledWith({
        draftId: draft.id,
        data: { draft_data: { stats: defaultStats() } },
      });

      // A render before the save answers (the draft still has none) does not save again.
      view.rerender(
        <QueryClientProvider client={createTestQueryClient()}>
          <AttributesStage draft={{ ...draft }} />
        </QueryClientProvider>
      );
      expect(mockUpdateDraftMutate).toHaveBeenCalledTimes(1);
    });

    it('saves nothing on arrival when the draft already holds statistics', () => {
      renderAttributesStage({
        ...mockEmptyDraft,
        draft_data: { stats: { ...defaultStats(), strength: 10, agility: 30 } },
      });

      expect(mockUpdateDraftMutate).not.toHaveBeenCalled();
    });
  });

  describe('Display Values', () => {
    it('displays value 50 directly', () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        stats_points_remaining: 20,
        stats_budget: 290,
        draft_data: {
          stats: {
            ...defaultStats(),
            strength: 50,
          },
        },
      };

      renderAttributesStage(draft);

      expect(screen.getByText('50')).toBeInTheDocument();
    });

    it('displays value 10 directly', () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        stats_points_remaining: 60,
        stats_budget: 290,
        draft_data: {
          stats: {
            ...defaultStats(),
            strength: 10,
          },
        },
      };

      renderAttributesStage(draft);

      expect(screen.getByText('10')).toBeInTheDocument();
    });
  });

  describe('The purse and its instruments', () => {
    it('shows the purse at the head of the frame', () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        draft_data: { stats: defaultStats() },
        stats_points_remaining: 160,
        stats_budget: 400,
      };
      renderAttributesStage(draft);
      expect(screen.getByText(/points remaining/i).closest('.instr-ledger')).toHaveClass('head');
      expect(screen.getByText('160')).toBeInTheDocument();
    });

    it('explains a disabled raise button in its title', () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        draft_data: { stats: { ...defaultStats(), strength: 50 } },
        stats_points_remaining: 0,
        stats_budget: 270,
      };
      renderAttributesStage(draft);
      expect(screen.getByRole('button', { name: /raise strength/i })).toHaveAttribute(
        'title',
        'Already at 50'
      );
      expect(screen.getByRole('button', { name: /raise agility/i })).toHaveAttribute(
        'title',
        'No points remain'
      );
    });

    it('disables raising when less than one point (10) remains', () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        draft_data: { stats: defaultStats() },
        stats_points_remaining: 5,
        stats_budget: 245,
      };
      renderAttributesStage(draft);
      expect(screen.getByRole('button', { name: /raise agility/i })).toBeDisabled();
    });

    // Regression for #6111: fast clicks overspent while the last save was still on its way.
    it('counts the points from the spread on screen, not from the last save', () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        draft_data: { stats: { ...defaultStats(), strength: 30 } },
        stats_points_remaining: 10,
        stats_budget: 250,
      };
      renderAttributesStage(draft);
      expect(screen.getByText('250 of 250 spent')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /raise agility/i })).toBeDisabled();
    });

    it('writes the pressed statistic into the margin', async () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        draft_data: { stats: defaultStats() },
      };
      renderAttributesStage(draft);
      await userEvent.click(screen.getByRole('button', { name: /^strength$/i }));
      const margin = within(screen.getByRole('complementary'));
      expect(margin.getByRole('status')).toHaveTextContent('Raw physical power and muscle.');
    });

    // #5223, owner rulings 2026-11-20.
    it('explains a statistic in the side panel and on hover, never under its row', async () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        draft_data: { stats: defaultStats() },
      };
      const { container } = renderAttributesStage(draft);
      const strength = screen.getByRole('button', { name: /^strength$/i });
      // Hover text, before anything is pressed.
      expect(strength).toHaveAttribute('title', 'Raw physical power and muscle.');

      await userEvent.click(strength);

      // The explanation is on the page once, in the side panel.
      expect(screen.getAllByText(/Raw physical power and muscle\./)).toHaveLength(1);
      expect(
        within(screen.getByRole('complementary')).getByText(/Raw physical power and muscle\./)
      ).toBeInTheDocument();
      expect(container.querySelector('.stat-gloss')).toBeNull();
    });

    it('heads the frame "Min 10, Max 50" and gives the four categories no gloss', () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        draft_data: { stats: defaultStats() },
      };
      renderAttributesStage(draft);

      expect(screen.getByText('Min 10, Max 50')).toBeInTheDocument();
      expect(screen.queryByText(/Twelve statistics/)).not.toBeInTheDocument();
      for (const gloss of ['the body', 'the company', 'the mind', 'the self']) {
        expect(screen.queryByText(gloss)).not.toBeInTheDocument();
      }
    });

    it('names the side panel row "Beginning" and shows no Skills row without a path', () => {
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        draft_data: { stats: defaultStats() },
        stats_points_remaining: 110,
        stats_budget: 350,
      };
      renderAttributesStage(draft);
      const panel = within(screen.getByRole('complementary'));

      expect(panel.getByText('Beginning')).toBeInTheDocument();
      expect(panel.queryByText('Beginnings')).not.toBeInTheDocument();
      expect(panel.getByText('240 of 350 spent')).toBeInTheDocument();
      expect(panel.queryByText('Skills')).not.toBeInTheDocument();
    });
  });

  describe('Stat Modification', () => {
    it('raises a stat by one point, which is 10', async () => {
      const user = userEvent.setup();
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        stats_points_remaining: 50,
        stats_budget: 290,
        draft_data: { stats: defaultStats() },
      };

      renderAttributesStage(draft);

      await user.click(screen.getByRole('button', { name: /raise charm/i }));

      expect(mockUpdateDraftMutate).toHaveBeenCalledWith(
        expect.objectContaining({
          draftId: draft.id,
          data: expect.objectContaining({
            draft_data: expect.objectContaining({
              stats: expect.objectContaining({
                charm: 30,
              }),
            }),
          }),
        })
      );
    });

    it('lowers a stat by one point, which is 10', async () => {
      const user = userEvent.setup();
      const draft: CharacterDraft = {
        ...mockEmptyDraft,
        stats_points_remaining: 40,
        stats_budget: 290,
        draft_data: {
          stats: {
            ...defaultStats(),
            charm: 30,
          },
        },
      };

      renderAttributesStage(draft);

      await user.click(screen.getByRole('button', { name: /lower charm/i }));

      expect(mockUpdateDraftMutate).toHaveBeenCalledWith(
        expect.objectContaining({
          draftId: draft.id,
          data: expect.objectContaining({
            draft_data: expect.objectContaining({
              stats: expect.objectContaining({
                charm: 20,
              }),
            }),
          }),
        })
      );
    });
  });
});
