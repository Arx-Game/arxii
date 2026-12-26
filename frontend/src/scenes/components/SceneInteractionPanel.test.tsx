import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Provider } from 'react-redux';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DEFAULT_PLAY_PREFERENCES, savePlayPreferences } from '@/game/playPreferences';
import type { ComposerMode } from '@/game/components/CommandInput';
import { store } from '@/store/store';
import { SceneInteractionPanel } from './SceneInteractionPanel';
import type { ThreadPersona } from '../hooks/useThreading';
import type { Interaction } from '../types';
import type { CheckLineData } from '@/checks/types';

const mockInteractions = vi.fn<() => Interaction[]>();
vi.mock('../hooks/useSceneInteractions', () => ({
  useSceneInteractions: () => ({
    allInteractions: mockInteractions(),
    hasNextPage: false,
    fetchNextPage: vi.fn(),
  }),
}));

const mockViewerPersonaIds = vi.fn<() => ReadonlySet<number>>();
vi.mock('@/checks/useViewerPersonaIds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/checks/useViewerPersonaIds')>()),
  useViewerPersonaIds: () => mockViewerPersonaIds(),
}));

vi.mock('./PoseUnitDetailPanel', () => ({
  PoseUnitDetailPanel: () => <div data-testid="mock-detail-panel" />,
}));

function line(rollerPersonaId: number): CheckLineData {
  return {
    outcome_id: rollerPersonaId,
    roller_persona_id: rollerPersonaId,
    roller_name: `<Roller ${rollerPersonaId}>`,
    check_name: '<Check>',
    difficulty_word: 'Hard',
    rank_gap: 0,
    success_level: 1,
    success_level_name: 'Success',
    outcome_label: '<Fine>',
    can_kill: false,
    is_critical: false,
  };
}

function row(id: number, content: string, checkLines: CheckLineData[]): Interaction {
  return {
    id,
    persona: { id: 10, name: 'Alice' },
    content,
    check_lines: checkLines,
    mode: 'pose',
    visibility: 'default',
    timestamp: `2026-01-01T00:00:0${id}Z`,
    scene: 1,
    reactions: [],
    is_favorited: false,
    place: null,
    place_name: null,
    receiver_persona_ids: [],
    target_persona_ids: [],
    action_links: [],
    pose_kind: 'standard',
    endorsee_sheet_id: null,
    endorsable_resonances: [],
    pose_endorsers: [],
    my_pose_endorsement: null,
    entry_endorsers: [],
    entry_endorsed_by_me: false,
  };
}

function renderPanel(onComposerModeChange?: (mode: ComposerMode) => void) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <Provider store={store}>
      <QueryClientProvider client={client}>
        <SceneInteractionPanel
          sceneId="1"
          roomName="Room"
          onComposerModeChange={onComposerModeChange}
        />
      </QueryClientProvider>
    </Provider>
  );
}

const mockRoomPeople = vi.fn<() => ThreadPersona[]>(() => []);
vi.mock('../hooks/useRoomPeople', () => ({ useRoomPeople: () => mockRoomPeople() }));

/** A line Alice, the player, sent to Ben (20), who has written nothing. */
function sentToBen(overrides: Partial<Interaction>): Interaction {
  return { ...row(1, '<A line to Ben>', []), ...overrides };
}

describe('SceneInteractionPanel', () => {
  beforeEach(() => {
    localStorage.clear();
    mockViewerPersonaIds.mockReturnValue(new Set([7]));
    mockInteractions.mockReturnValue([
      row(1, '<Her own roll>', [line(7)]),
      row(2, '<Somebody else rolled>', [line(8)]),
      row(3, '<A plain pose>', []),
    ]);
  });

  afterEach(() => {
    localStorage.clear();
  });

  it('lists other people rolls while the switch is on', () => {
    renderPanel();

    expect(screen.getByText(/<Somebody else rolled>/)).toBeInTheDocument();
  });

  it('drops other people rolls when the switch is off and keeps the rest', () => {
    savePlayPreferences({ ...DEFAULT_PLAY_PREFERENCES, showOthersRolls: false });
    renderPanel();

    expect(screen.queryByText(/<Somebody else rolled>/)).not.toBeInTheDocument();
    expect(screen.getByText(/<Her own roll>/)).toBeInTheDocument();
    expect(screen.getByText(/<A plain pose>/)).toBeInTheDocument();
  });

  it.each([
    ['a whisper', { mode: 'whisper', receiver_persona_ids: [20] }, 'Whisper: Ben'],
    ['a pose', { target_persona_ids: [20] }, 'Ben'],
  ])(
    'Regression for #5759: %s nobody has answered is listed under the person it was sent to',
    async (_what, overrides, name) => {
      mockViewerPersonaIds.mockReturnValue(new Set([10]));
      mockRoomPeople.mockReturnValue([
        { id: 10, name: 'Alice' },
        { id: 20, name: 'Ben' },
      ]);
      mockInteractions.mockReturnValue([sentToBen(overrides as Partial<Interaction>)]);
      const onComposerModeChange = vi.fn();
      renderPanel(onComposerModeChange);

      const list = screen.getByRole('navigation', { name: 'Thread sidebar' });
      const names = within(list)
        .getAllByRole('button')
        .map((button) => button.textContent);
      expect(names).toEqual(['All', name]);

      // The box names the same person.
      await userEvent.click(within(list).getByRole('button', { name }));
      expect(onComposerModeChange).toHaveBeenCalledWith(
        expect.objectContaining({ targets: ['Ben'] })
      );
    }
  );
});
