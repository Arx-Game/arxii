/**
 * Tests for ScenarioCard (#3565) - the mission scenario card on the scene page.
 *
 * Mocks:
 * - ../../queries (useSceneScenarioQuery) - the scenario payload itself
 * - @/missions/components/GroupBeatCard - stubbed to a marker so this test
 *   doesn't need to reproduce the group-beat card's own fetching/polling.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render as renderBare, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactElement, ReactNode } from 'react';
import { Provider } from 'react-redux';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { missionKeys, type EndedMission } from '@/missions/queries';
import { store } from '@/store/store';
import type { SceneDetail, SceneScenarioPayload } from '../../types';

const useSceneScenarioQuery = vi.fn();
vi.mock('../../queries', () => ({
  useSceneScenarioQuery: (sceneId: string, enabled: boolean) =>
    useSceneScenarioQuery(sceneId, enabled),
}));

vi.mock('@/missions/components/GroupBeatCard', () => ({
  GroupBeatCard: ({ instanceId, roomKey }: { instanceId: number; roomKey: string }) => (
    <div data-testid="group-beat-card-stub">
      instance:{instanceId} room:{roomKey}
    </div>
  ),
}));

import { ScenarioCard } from '../ScenarioCard';

let queryClient: QueryClient;

function wrapper({ children }: { children: ReactNode }) {
  return (
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    </Provider>
  );
}

const render = (ui: ReactElement) => renderBare(ui, { wrapper });

function buildScene(overrides: Partial<SceneDetail> = {}): SceneDetail {
  return {
    id: 7,
    name: 'Test Scene',
    description: '',
    date_started: '2026-09-01T00:00:00Z',
    location: null,
    participants: [],
    is_active: true,
    is_owner: false,
    viewer_can_gm: false,
    positions: [],
    position_adjacency: [],
    persona_positions: [],
    active_round: null,
    position_nodes: [],
    position_edges: [],
    running_beat: null,
    declared_risk: null,
    clock: null,
    art_url: null,
    ...overrides,
  };
}

function buildPayload(overrides: Partial<SceneScenarioPayload> = {}): SceneScenarioPayload {
  return {
    instance_id: 55,
    is_paused: false,
    viewer_is_participant: true,
    group_beat: null,
    gm: null,
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
});

describe('ScenarioCard', () => {
  it('renders nothing when there is no running scenario instance', () => {
    useSceneScenarioQuery.mockReturnValue({ data: buildPayload({ instance_id: null }) });
    const { container } = render(<ScenarioCard scene={buildScene()} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders nothing when the viewer is not a participant', () => {
    useSceneScenarioQuery.mockReturnValue({
      data: buildPayload({ viewer_is_participant: false }),
    });
    const { container } = render(<ScenarioCard scene={buildScene()} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders nothing when the query returns null (denied or no scene)', () => {
    useSceneScenarioQuery.mockReturnValue({ data: null });
    const { container } = render(<ScenarioCard scene={buildScene()} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders the paused notice while a fight has the scenario paused', () => {
    useSceneScenarioQuery.mockReturnValue({ data: buildPayload({ is_paused: true }) });
    render(<ScenarioCard scene={buildScene()} />);
    expect(screen.getByTestId('scenario-card-paused')).toHaveTextContent(
      'A fight is underway. The scenario continues when it ends.'
    );
  });

  it('renders GroupBeatCard with the running instance for a participant', () => {
    useSceneScenarioQuery.mockReturnValue({ data: buildPayload({ instance_id: 55 }) });
    render(<ScenarioCard scene={buildScene({ id: 7 })} />);
    expect(screen.getByTestId('group-beat-card-stub')).toHaveTextContent(
      'instance:55 room:scene-7'
    );
  });

  it('Regression for #5686: an ending stays after the run is gone, until Continue', async () => {
    useSceneScenarioQuery.mockReturnValue({ data: buildPayload({ instance_id: 55 }) });
    const { rerender } = render(<ScenarioCard scene={buildScene()} />);
    const ending: EndedMission = {
      instanceId: 55,
      templateName: 'PLACEHOLDER The Weir',
      result: {
        instance_id: 55,
        outcome_name: null,
        story_text: 'PLACEHOLDER the water lets go.',
        is_terminal: true,
        next_beat: null,
        epilogue: 'PLACEHOLDER the weir is mended.',
        invocation: null,
        check_line: null,
      },
    };
    queryClient.setQueryData(missionKeys.endedFor(null), [ending]);

    // The server names no running scenario once this one has ended.
    useSceneScenarioQuery.mockReturnValue({
      data: buildPayload({ instance_id: null, viewer_is_participant: false }),
    });
    rerender(<ScenarioCard scene={buildScene()} />);
    expect(screen.getByTestId('scenario-card')).toHaveTextContent(
      'PLACEHOLDER the weir is mended.'
    );

    await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
    expect(screen.queryByTestId('scenario-card')).not.toBeInTheDocument();
  });
});
