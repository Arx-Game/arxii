/**
 * SkillsSection Component Tests
 *
 * Mounts SkillsSection directly (AttributesStage.test.tsx only exercises it
 * indirectly via mockEmptyDraft, which has no selected_path and so never
 * actually renders it). Covers: the purse in the frame's ledger head, a
 * skill row's labelled value, the debounced save on a raise click, and the
 * specialization accordion trigger's restyled class.
 */

import { act, fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';
import { SkillsSection } from '../components/SkillsSection';
import type { CharacterDraft } from '../types';
import { mockEmptyDraft, mockPath } from './fixtures';

const createTestQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });

const mockUpdateDraftMutate = vi.fn();
let mockSuggestions: Array<{
  skill_id: number;
  skill_name: string;
  suggested_value: number;
}> = [];
let mockCopy: Record<string, string> | undefined;
vi.mock('../queries', () => ({
  useSkills: () => ({
    data: [
      {
        id: 1,
        name: 'Blades',
        category: 'combat',
        category_display: 'Combat',
        description: '',
        tooltip: '',
        display_order: 1,
        is_active: true,
        specializations: [
          {
            id: 10,
            name: 'Fencing',
            description: '',
            tooltip: '',
            display_order: 1,
            is_active: true,
            parent_skill_id: 1,
            parent_skill_name: 'Blades',
          },
        ],
      },
      {
        id: 2,
        name: 'Stealth',
        category: 'subterfuge',
        category_display: 'Subterfuge',
        description: '',
        tooltip: '',
        display_order: 2,
        is_active: true,
        specializations: [],
      },
      {
        id: 3,
        name: 'Occult',
        category: 'magic',
        category_display: 'Magic',
        description: '',
        tooltip: '',
        display_order: 3,
        is_active: true,
        specializations: [
          {
            id: 30,
            name: 'Wards',
            description: '',
            tooltip: '',
            display_order: 1,
            is_active: true,
            parent_skill_id: 3,
            parent_skill_name: 'Occult',
          },
        ],
      },
      {
        id: 4,
        name: 'Ritualism',
        category: 'magic',
        category_display: 'Magic',
        description: '',
        tooltip: '',
        display_order: 4,
        is_active: true,
        specializations: [],
      },
    ],
    isLoading: false,
    error: null,
  }),
  useSkillPointBudget: () => ({
    data: {
      id: 1,
      path_points: 40,
      free_points: 20,
      total_points: 60,
      points_per_tier: 10,
      specialization_unlock_threshold: 20,
      max_skill_value: 30,
      max_specialization_value: 20,
    },
    isLoading: false,
    error: null,
  }),
  usePathSkillSuggestions: () => ({ data: mockSuggestions, isLoading: false, error: null }),
  useCGExplanations: () => ({ data: mockCopy, isLoading: false }),
  useUpdateDraft: () => ({ mutate: mockUpdateDraftMutate, isLoading: false }),
}));

describe('SkillsSection', () => {
  beforeEach(() => {
    mockSuggestions = [];
    mockCopy = undefined;
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.clearAllMocks();
    vi.useRealTimers();
  });

  const renderSkillsSection = (draft: CharacterDraft) => {
    const queryClient = createTestQueryClient();
    return render(
      <QueryClientProvider client={queryClient}>
        <SkillsSection draft={draft} />
      </QueryClientProvider>
    );
  };

  const draft: CharacterDraft = {
    ...mockEmptyDraft,
    selected_path: mockPath,
    draft_data: { skills: { '1': 20 } },
  };

  // #5223, owner ruling 2026-11-20: "'Skill points remaining:' just becomes the number
  // with no header, 50/110". The figure is points spent over the total.
  it("shows the points spent over the total, with no words, in the frame's ledger head", () => {
    renderSkillsSection(draft);

    const ledger = document.querySelector('.instr-ledger.head');
    expect(ledger).toHaveTextContent('20/60');
    expect(screen.queryByText(/skill points remaining/i)).not.toBeInTheDocument();
  });

  it("states the ledger head's left text as the server's specialization threshold", () => {
    renderSkillsSection(draft);

    expect(screen.getByText('Specializations open at 20 in a skill')).toBeInTheDocument();
    expect(screen.queryByText(/steps of ten/i)).not.toBeInTheDocument();
  });

  it('reports the points spent and the total for the side panel', () => {
    const onPointsChange = vi.fn();
    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <SkillsSection draft={draft} onPointsChange={onPointsChange} />
      </QueryClientProvider>
    );

    expect(onPointsChange).toHaveBeenLastCalledWith(20, 60);

    fireEvent.click(screen.getByRole('button', { name: /raise stealth/i }));
    expect(onPointsChange).toHaveBeenLastCalledWith(30, 60);
  });

  it('gives the raise button a reason when the skill is at its cap', () => {
    const atCapDraft: CharacterDraft = {
      ...mockEmptyDraft,
      selected_path: mockPath,
      draft_data: { skills: { '1': 30 } },
    };
    renderSkillsSection(atCapDraft);

    expect(screen.getByRole('button', { name: /raise blades/i })).toHaveAttribute(
      'title',
      'Already at 30'
    );
  });

  it('gives the raise button a reason when the purse is empty', () => {
    const emptyPurseDraft: CharacterDraft = {
      ...mockEmptyDraft,
      selected_path: mockPath,
      draft_data: { skills: { '1': 25, '2': 30 } },
    };
    renderSkillsSection(emptyPurseDraft);

    expect(screen.getByRole('button', { name: /raise blades/i })).toHaveAttribute(
      'title',
      'No skill points remain'
    );
  });

  it("labels each skill row's value with the skill name", () => {
    renderSkillsSection(draft);

    expect(screen.getByLabelText('Blades')).toHaveTextContent('20');
    expect(screen.getByLabelText('Stealth')).toHaveTextContent('0');
  });

  it('saves a raised skill value after the debounce', () => {
    renderSkillsSection(draft);

    fireEvent.click(screen.getByRole('button', { name: /raise stealth/i }));
    act(() => {
      vi.runAllTimers();
    });

    expect(mockUpdateDraftMutate).toHaveBeenCalledWith(
      expect.objectContaining({
        draftId: draft.id,
        data: expect.objectContaining({
          draft_data: expect.objectContaining({
            skills: expect.objectContaining({ '2': 10 }),
          }),
        }),
      })
    );
  });

  it('gives the specialization accordion trigger the quiet-link style', () => {
    renderSkillsSection(draft);

    expect(screen.getByRole('button', { name: /specializations/i })).toHaveClass('quiet-link');
  });

  // #5206, call 14: the opening speaks of the path's suggestions, so it waits for some.
  it('shows a locked specialization with the points it requires and no way to raise it', () => {
    renderSkillsSection({ ...mockEmptyDraft, selected_path: mockPath, draft_data: {} });
    fireEvent.click(screen.getByRole('button', { name: /specializations/i }));
    expect(screen.getByText('Requires 20+ points in Blades')).toBeInTheDocument();
    expect(screen.getByText('Fencing')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Raise Fencing' })).toBeDisabled();
  });

  describe('the path suggestions line', () => {
    it('is absent while the path has no suggestions', () => {
      mockCopy = { path_skills_desc: 'Your path suggests these.' };
      renderSkillsSection(draft);
      expect(screen.queryByText('Your path suggests these.')).not.toBeInTheDocument();
    });

    it('prints once the path has suggestions', () => {
      mockCopy = { path_skills_desc: 'Your path suggests these.' };
      mockSuggestions = [{ skill_id: 1, skill_name: 'Blades', suggested_value: 20 }];
      renderSkillsSection(draft);
      expect(screen.getByText('Your path suggests these.')).toBeInTheDocument();
    });
  });

  describe('Magic skills (#4457)', () => {
    const lastSavedSkills = () => {
      const call = mockUpdateDraftMutate.mock.calls.at(-1);
      return call?.[0].data.draft_data.skills as Record<string, number>;
    };

    it('offers no stepper for a Magic skill', () => {
      renderSkillsSection(draft);

      expect(screen.queryByRole('button', { name: /raise occult/i })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /lower occult/i })).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: /raise stealth/i })).toBeInTheDocument();
    });

    it('lists each Magic skill at its training allocation, read-only (#4659)', () => {
      renderSkillsSection({
        ...draft,
        magic_training: {
          ...mockEmptyDraft.magic_training,
          total: 40,
          required_spend: 40,
          allocated: 40,
          skills: [
            { id: 3, name: 'Occult', value: 30, base: 0, max: 30 },
            { id: 4, name: 'Ritualism', value: 10, base: 0, max: 30 },
          ],
        },
      });

      expect(screen.getByText('From Tradition training')).toBeInTheDocument();
      expect(screen.getByLabelText('Occult')).toHaveTextContent('30');
      expect(screen.getByLabelText('Ritualism')).toHaveTextContent('10');
      expect(screen.queryByText(/magic skills start untrained/i)).not.toBeInTheDocument();
    });

    it('says the Magic skills start untrained when nothing is allocated', () => {
      renderSkillsSection(draft);

      expect(
        screen.getByText(
          'Magic skills start untrained. Use and weekly training raise them. A mentor or an Academy course makes that faster.'
        )
      ).toBeInTheDocument();
      expect(screen.queryByLabelText('Occult')).not.toBeInTheDocument();
      expect(screen.queryByText('From Tradition training')).not.toBeInTheDocument();
    });

    // #5394: the Path's skill starts at 10 with nothing spent on it, so the group lists
    // it and neither calls the Magic skills untrained nor credits training.
    it("lists the Path's skill at 10 when no training is spent", () => {
      renderSkillsSection({
        ...draft,
        magic_training: {
          ...mockEmptyDraft.magic_training,
          skills: [
            { id: 3, name: 'Occult', value: 0, base: 10, max: 30 },
            { id: 4, name: 'Ritualism', value: 0, base: 0, max: 30 },
          ],
        },
      });

      expect(screen.getByLabelText('Occult')).toHaveTextContent('10');
      expect(screen.getByLabelText('Ritualism')).toHaveTextContent('0');
      expect(screen.queryByText(/magic skills start untrained/i)).not.toBeInTheDocument();
      expect(screen.queryByText('From Tradition training')).not.toBeInTheDocument();
    });

    it("adds the training spent on the Path's skill to its 10", () => {
      renderSkillsSection({
        ...draft,
        magic_training: {
          ...mockEmptyDraft.magic_training,
          total: 10,
          required_spend: 10,
          allocated: 10,
          skills: [{ id: 3, name: 'Occult', value: 10, base: 10, max: 30 }],
        },
      });

      expect(screen.getByLabelText('Occult')).toHaveTextContent('20');
      expect(screen.getByText('From Tradition training')).toBeInTheDocument();
    });

    it('reads both lines from the explanation copy when staff wrote them', () => {
      mockCopy = {
        skills_magic_granted_heading: 'Schooling',
        skills_magic_granted_none: 'Nothing yet.',
      };
      const { unmount } = renderSkillsSection({
        ...draft,
        magic_training: {
          ...mockEmptyDraft.magic_training,
          total: 40,
          required_spend: 40,
          allocated: 40,
          skills: [
            { id: 3, name: 'Occult', value: 30, base: 0, max: 30 },
            { id: 4, name: 'Ritualism', value: 10, base: 0, max: 30 },
          ],
        },
      });
      expect(screen.getByText('Schooling')).toBeInTheDocument();
      unmount();

      renderSkillsSection(draft);
      expect(screen.getByText('Nothing yet.')).toBeInTheDocument();
    });

    it('does not apply a path suggestion that names a Magic skill', () => {
      mockSuggestions = [
        { skill_id: 1, skill_name: 'Blades', suggested_value: 20 },
        { skill_id: 3, skill_name: 'Occult', suggested_value: 20 },
      ];
      renderSkillsSection({ ...draft, draft_data: {} });

      expect(screen.getByLabelText('Blades')).toHaveTextContent('20');
      expect(screen.getByText(/suggested skills: Blades 20\./)).toBeInTheDocument();
      expect(screen.queryByText(/Occult 20/)).not.toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: /raise stealth/i }));
      act(() => {
        vi.runAllTimers();
      });
      expect(lastSavedSkills()).toEqual({ '1': 20, '2': 10 });
    });

    it("drops points in a Magic skill's specialization out of the next save", () => {
      const legacy: CharacterDraft = {
        ...draft,
        draft_data: { skills: { '1': 20, '3': 20 }, specializations: { '10': 10, '30': 10 } },
      };
      renderSkillsSection(legacy);

      // 20 on Blades + 10 on Fencing; the Magic skill and its specialization are free.
      expect(screen.getByText('30')).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: /raise stealth/i }));
      act(() => {
        vi.runAllTimers();
      });
      expect(mockUpdateDraftMutate.mock.calls.at(-1)?.[0].data.draft_data.specializations).toEqual({
        '10': 10,
      });
    });

    it('drops Magic points loaded from the draft out of the next save', () => {
      const legacy: CharacterDraft = {
        ...draft,
        draft_data: { skills: { '1': 20, '3': 20 } },
      };
      renderSkillsSection(legacy);

      // The purse counts only the 20 spent on Blades, not the 20 in Occult.
      expect(document.querySelector('.instr-ledger.head')).toHaveTextContent('20/60');

      fireEvent.click(screen.getByRole('button', { name: /raise stealth/i }));
      act(() => {
        vi.runAllTimers();
      });
      expect(lastSavedSkills()).toEqual({ '1': 20, '2': 10 });
    });
  });
});
