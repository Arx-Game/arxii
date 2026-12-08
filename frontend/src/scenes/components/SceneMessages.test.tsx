import { render, screen, fireEvent } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Provider } from 'react-redux';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { store } from '@/store/store';
import * as api from '@/evennia_replacements/api';
import { SceneMessages } from './SceneMessages';
import type { Interaction } from '../types';

// Stub PoseUnitDetailPanel to avoid combat query mocks in this test file.
vi.mock('./PoseUnitDetailPanel', () => ({
  PoseUnitDetailPanel: () => <div data-testid="mock-detail-panel" />,
}));

function makeInteraction(overrides: Partial<Interaction> = {}): Interaction {
  return {
    id: 1,
    persona: { id: 10, name: 'Alice' },
    content: 'Hello world',
    check_lines: [],
    mode: 'say',
    visibility: 'default',
    timestamp: '2026-01-01T00:00:00Z',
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
    ...overrides,
  };
}

function Wrapper({ children }: { children: React.ReactNode }) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return (
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    </Provider>
  );
}

describe('SceneMessages', () => {
  // Regression for #5403. Expanding hidden poses asked a URL that does not exist and,
  // had it answered, showed nothing.
  it('shows the muted poses after the hidden divider is clicked', async () => {
    const spy = vi.spyOn(api, 'apiFetch').mockImplementation(async (url) =>
      url === '/api/interactions/5/'
        ? new Response(
            JSON.stringify(
              makeInteraction({
                id: 5,
                content: 'The muted words',
                line: 'Alice says, "The muted words"',
              })
            )
          )
        : new Response('', { status: 404 })
    );
    render(
      <Wrapper>
        <SceneMessages
          sceneId="1"
          filteredInteractions={[
            makeInteraction({ id: 5, content: '', line: 'Alice says, ""', is_muted: true }),
          ]}
        />
      </Wrapper>
    );

    fireEvent.click(screen.getByTestId('muted-divider'));

    expect(await screen.findByText(/The muted words/)).toBeInTheDocument();
    // The row reads as any other does: the speaker in the line.
    expect(screen.getByTestId('pose-body')).toHaveTextContent('Alice says, "The muted words"');
    expect(screen.queryByTestId('muted-divider')).not.toBeInTheDocument();
    spy.mockRestore();
  });

  it('calls onAddTarget when the avatar is double-clicked (#4128: the name is in the line)', () => {
    const onAddTarget = vi.fn();
    const interactions = [
      makeInteraction({ id: 1, persona: { id: 10, name: 'Alice' } }),
      makeInteraction({ id: 2, persona: { id: 20, name: 'Bob' } }),
    ];

    render(
      <Wrapper>
        <SceneMessages sceneId="1" filteredInteractions={interactions} onAddTarget={onAddTarget} />
      </Wrapper>
    );

    const avatars = screen.getAllByTestId('pose-avatar');
    // First line is Alice's
    fireEvent.doubleClick(avatars[0]);

    expect(onAddTarget).toHaveBeenCalledWith('Alice');
  });

  it('renders filtered interactions when provided', () => {
    const interactions = [
      makeInteraction({ id: 1, content: 'First message', persona: { id: 10, name: 'Alice' } }),
      makeInteraction({ id: 2, content: 'Second message', persona: { id: 20, name: 'Bob' } }),
    ];

    render(
      <Wrapper>
        <SceneMessages sceneId="1" filteredInteractions={interactions} />
      </Wrapper>
    );

    expect(screen.getByText(/First message/)).toBeInTheDocument();
    expect(screen.getByText(/Second message/)).toBeInTheDocument();
  });

  it('collapses ACTION rows that are linked to a POSE via action_links', () => {
    // Pose references action ID 99 via action_links.
    const pose = makeInteraction({
      id: 1,
      mode: 'pose',
      content: 'A narrative pose.',
      persona: { id: 10, name: 'Alice' },
      action_links: [
        {
          id: 100,
          ordering: 0,
          action_interaction: {
            id: 99,
            content: '[Strike] using Tidal Fury -- Success',
            mode: 'action',
            timestamp: '2026-01-01T00:00:01Z',
          },
        },
      ],
    });

    // Standalone action with ID 99 — should be collapsed (rendered inside pose chip).
    const action = makeInteraction({
      id: 99,
      mode: 'action',
      content: '[Strike] using Tidal Fury -- Success',
      persona: { id: 10, name: 'Alice' },
      action_links: [],
    });

    // Unrelated action not linked to any pose — should render standalone.
    const standaloneAction = makeInteraction({
      id: 77,
      mode: 'action',
      content: '[Defend] using Shield -- Partial',
      persona: { id: 20, name: 'Bob' },
      action_links: [],
    });

    render(
      <Wrapper>
        <SceneMessages sceneId="1" filteredInteractions={[pose, action, standaloneAction]} />
      </Wrapper>
    );

    // The POSE unit should be rendered (contains its chip inline).
    expect(screen.getByTestId('pose-unit')).toBeInTheDocument();

    // The linked ACTION (id=99) should NOT render as its own standalone row.
    // We check there is exactly one standalone action (Bob's).
    const standaloneRows = screen.getAllByTestId('pose-unit-action-standalone');
    expect(standaloneRows.length).toBe(1);
  });
});
