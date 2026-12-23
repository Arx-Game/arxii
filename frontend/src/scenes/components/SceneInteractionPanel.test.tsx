import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Provider } from 'react-redux';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DEFAULT_PLAY_PREFERENCES, savePlayPreferences } from '@/game/playPreferences';
import { store } from '@/store/store';
import { SceneInteractionPanel } from './SceneInteractionPanel';
import type { Interaction } from '../types';
import { makeInteraction } from '@/test/utils/interactionFixtures';
import { makeCheckLine } from '@/test/utils/checkFixtures';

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

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <Provider store={store}>
      <QueryClientProvider client={client}>
        <SceneInteractionPanel sceneId="1" roomName="Room" />
      </QueryClientProvider>
    </Provider>
  );
}

describe('SceneInteractionPanel', () => {
  beforeEach(() => {
    localStorage.clear();
    mockViewerPersonaIds.mockReturnValue(new Set([7]));
    mockInteractions.mockReturnValue([
      makeInteraction({
        content: '<Her own roll>',
        check_lines: [
          makeCheckLine({
            roller_persona_id: 7,
            roller_name: '<Roller 7>',
            difficulty_word: 'Hard',
            rank_gap: 0,
          }),
        ],
        timestamp: '2026-01-01T00:00:01Z',
      }),
      makeInteraction({
        id: 2,
        content: '<Somebody else rolled>',
        check_lines: [
          makeCheckLine({
            outcome_id: 8,
            roller_persona_id: 8,
            roller_name: '<Roller 8>',
            difficulty_word: 'Hard',
            rank_gap: 0,
          }),
        ],
        timestamp: '2026-01-01T00:00:02Z',
      }),
      makeInteraction({ id: 3, content: '<A plain pose>', timestamp: '2026-01-01T00:00:03Z' }),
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
});
