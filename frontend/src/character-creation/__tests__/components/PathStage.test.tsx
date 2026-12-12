/**
 * PathStage Component Tests (#3630 folio)
 */

import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { PathStage } from '../../components/PathStage';
import { createMockDraft, mockCGExplanations, mockPath } from '../fixtures';
import { renderWithCharacterCreationProviders } from '../testUtils';

const mutate = vi.fn();
const pathsAskedFor = vi.fn();
let mockSuggestions: { skill_id: number; skill_name: string; suggested_value: number }[] = [];
let onlyOnePath = false;
vi.mock('../../queries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../queries')>()),
  usePaths: (...args: unknown[]) => {
    pathsAskedFor(...args);
    if (onlyOnePath) return { data: [mockPath], isLoading: false, error: null };
    return {
      data: [
        mockPath,
        // No gift is written for this one yet (#5197), and staff have not set its
        // statistic (#5394).
        {
          ...mockPath,
          id: 99,
          name: 'Whisper',
          aspects: ['Cunning'],
          stats: [],
          skill: { id: 32, name: 'Susurration' },
          not_yet_implemented: true,
        },
        // A Path with neither a statistic nor a skill.
        { ...mockPath, id: 100, name: 'Unwritten', aspects: [], stats: [], skill: null },
        // A later Path rolls more than one statistic (#5384).
        {
          ...mockPath,
          id: 101,
          name: 'Twofold',
          stats: [
            { id: 12, name: 'composure' },
            { id: 11, name: 'stamina' },
          ],
          skill: null,
        },
      ],
      isLoading: false,
      error: null,
    };
  },
  useCGExplanations: () => ({ data: mockCGExplanations }),
  useUpdateDraft: () => ({ mutate }),
  usePathSkillSuggestions: (pathId: number | undefined) => ({
    data: pathId ? mockSuggestions : undefined,
  }),
}));

describe('PathStage (folio)', () => {
  it('lists paths as entries with their aspects as the tag', () => {
    renderWithCharacterCreationProviders(<PathStage draft={createMockDraft()} />);
    const list = screen.getByRole('list', { name: 'Paths' });
    expect(within(list).getByText(mockPath.name)).toBeInTheDocument();
    expect(within(list).getByText('Cunning')).toBeInTheDocument();
  });

  // Owner ruling 2026-11-18 (#5204): "A list of one arrives open with its description and
  // takes one click. Nothing is chosen for the player."
  it('opens the one path and chooses nothing; four paths stay closed', () => {
    const several = renderWithCharacterCreationProviders(<PathStage draft={createMockDraft()} />);
    const closed = screen.getByRole('list', { name: 'Paths' });
    expect(closed.querySelectorAll('details[open]')).toHaveLength(0);
    several.unmount();

    onlyOnePath = true;
    try {
      renderWithCharacterCreationProviders(<PathStage draft={createMockDraft()} />);
      const list = screen.getByRole('list', { name: 'Paths' });
      expect(list.querySelectorAll('details[open]')).toHaveLength(1);
      expect(list.querySelectorAll('li.chosen')).toHaveLength(0);
      expect(mutate).not.toHaveBeenCalled();
    } finally {
      onlyOnePath = false;
    }
  });

  // #5394: "The Path's stat should show on the Path card, with no minimum" (owner,
  // 2026-12-01); the card names the Path's skill too.
  describe("the Path's statistic and skill on its card", () => {
    const card = (name: string) =>
      within(screen.getByRole('list', { name: 'Paths' }))
        .getByText(name)
        .closest('li') as HTMLElement;
    const profile = (name: string) => card(name).querySelector('.entry-profile');

    it('names the statistic and the skill in the closed entry, with no number', () => {
      renderWithCharacterCreationProviders(
        <PathStage draft={createMockDraft({ selected_path: null })} />
      );
      const lines = profile(mockPath.name) as HTMLElement;
      // In the summary, so it reads while the entry is closed.
      expect(lines.closest('summary')).not.toBeNull();
      expect(lines).toHaveTextContent('StatisticStaminaSkillManifestation');
      expect(lines).not.toHaveTextContent(/\d/);
    });

    it('shows the skill alone while the statistic is not set, with no filler', () => {
      renderWithCharacterCreationProviders(<PathStage draft={createMockDraft()} />);
      expect(profile('Whisper')).toHaveTextContent(/^SkillSusurration$/);
    });

    it('draws nothing for a Path with neither', () => {
      renderWithCharacterCreationProviders(<PathStage draft={createMockDraft()} />);
      expect(profile('Unwritten')).toBeNull();
      expect(card('Unwritten')).not.toHaveTextContent(/statistic|skill|none/i);
    });

    it('lists every statistic of a Path that rolls more than one', () => {
      renderWithCharacterCreationProviders(<PathStage draft={createMockDraft()} />);
      expect(profile('Twofold')).toHaveTextContent(/^StatisticsComposure, Stamina$/);
    });
  });

  it('writes the chosen path from the foot door', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(
      <PathStage draft={createMockDraft({ selected_path: null })} />
    );
    await user.click(screen.getAllByRole('button', { name: 'Select Whisper' }).at(-1)!);
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ data: { selected_path_id: 99 } })
    );
  });

  it('marks the chosen path Selected in its name row and offers Clear (#4022)', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(
      <PathStage draft={createMockDraft({ selected_path: mockPath })} />
    );
    expect(screen.getByRole('button', { name: `Selected ${mockPath.name}` })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    await user.click(screen.getByRole('button', { name: 'Clear' }));
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ data: { selected_path_id: null } })
    );
  });

  // #5197, owner ruling 2026-11-18: a path with no content behind it is not removed. It is
  // marked, and the mark is cosmetic.
  it('marks a path with nothing behind it Not Yet Implemented, and it can still be chosen', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(<PathStage draft={createMockDraft()} />);

    const marks = within(screen.getByRole('list', { name: 'Paths' })).getAllByText(
      'Not Yet Implemented'
    );
    expect(marks).toHaveLength(1);
    expect(marks[0].closest('li')).toHaveTextContent('Whisper');

    // The name row's mark and the foot door share the name; either one chooses.
    await user.click(screen.getAllByRole('button', { name: 'Select Whisper' })[0]);
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ data: expect.objectContaining({ selected_path_id: 99 }) })
    );
  });

  it("asks for the paths under the draft's beginning, whose traditions decide the mark", () => {
    const draft = createMockDraft();
    renderWithCharacterCreationProviders(<PathStage draft={draft} />);

    expect(pathsAskedFor).toHaveBeenCalledWith(draft.selected_beginnings?.id);
  });

  // #5206, call 14: the note promises skill suggestions, so it waits for the path to have some.
  describe('the Paths note', () => {
    afterEach(() => {
      mockSuggestions = [];
    });

    it('is absent before a path is chosen', () => {
      mockSuggestions = [{ skill_id: 1, skill_name: 'Blades', suggested_value: 20 }];
      renderWithCharacterCreationProviders(
        <PathStage draft={createMockDraft({ selected_path: null })} />
      );
      expect(screen.queryByText(/set starting skill suggestions/)).not.toBeInTheDocument();
    });

    it('is absent when the chosen path has no suggestions', () => {
      renderWithCharacterCreationProviders(
        <PathStage draft={createMockDraft({ selected_path: mockPath })} />
      );
      expect(screen.queryByText(/set starting skill suggestions/)).not.toBeInTheDocument();
    });

    it('prints when the chosen path has suggestions', () => {
      mockSuggestions = [{ skill_id: 1, skill_name: 'Blades', suggested_value: 20 }];
      renderWithCharacterCreationProviders(
        <PathStage draft={createMockDraft({ selected_path: mockPath })} />
      );
      expect(screen.getByText(/set starting skill suggestions/)).toBeInTheDocument();
    });

    it('names the stage skills are allocated on, which is not the one after Path (#5331)', () => {
      mockSuggestions = [{ skill_id: 1, skill_name: 'Blades', suggested_value: 20 }];
      renderWithCharacterCreationProviders(
        <PathStage draft={createMockDraft({ selected_path: mockPath })} />
      );
      const note = screen.getByText('Paths').closest('.note') as HTMLElement;
      expect(note).toHaveTextContent(
        'Paths set starting skill suggestions; you freely allocate skills on Attributes & Skills.'
      );
    });
  });
});
