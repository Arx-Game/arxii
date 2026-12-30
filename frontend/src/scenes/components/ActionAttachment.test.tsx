import { render, screen, waitFor, act, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { emitActionResult } from '@/hooks/actionResultBus';
import type { PlayerActionsResponse } from '../actionTypes';

vi.mock('../actionQueries', async (importOriginal) => {
  const { useQuery } = await import('@tanstack/react-query');
  const fetchAvailableActions = vi.fn();
  return {
    // The action keys the set-up's own rules read (`takesThreadPull`) are the real ones.
    ...(await importOriginal<typeof import('../actionQueries')>()),
    fetchAvailableActions,
    createActionRequest: vi.fn(),
    // Who the server says she sees here.
    usePeopleHereQuery: vi.fn(() => ({
      data: [
        { persona_id: 100, name: 'Alice' },
        { persona_id: 101, name: 'Bob' },
      ],
    })),
    useAvailableActionsQuery: (
      characterId: number | null,
      options: { enabled?: boolean; staleTime?: number; refetchInterval?: number } = {}
    ) =>
      useQuery({
        queryKey: ['available-actions', characterId ?? 0],
        queryFn: () => fetchAvailableActions(characterId),
        enabled: (options.enabled ?? true) && characterId !== null && characterId > 0,
        staleTime: options.staleTime ?? 10_000,
        refetchInterval: options.refetchInterval,
      }),
  };
});

// Mock the roster query — component resolves active character → characterId
vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: vi.fn(() => ({
    data: [
      {
        id: 1,
        name: 'TestChar',
        character_id: 42,
        profile_picture_url: null,
        primary_persona_id: null,
        active_persona_id: null,
      },
    ],
  })),
}));

// Mock the Redux selector — return the active character name used above
vi.mock('@/store/hooks', () => ({
  useAppSelector: vi.fn((selector: (state: unknown) => unknown) =>
    selector({ game: { active: 'TestChar' }, auth: {} })
  ),
}));

// What the server lets this character do to the composer's target: the persona menu's
// own answer, asked only while the list is open and someone is chosen (#5381).
const personaMenuAsked = vi.fn();
let personaMenuActions: PlayerActionsResponse['results'] = [];
vi.mock('@/game/persona-menu/personaMenuApi', () => ({
  usePersonaMenuQuery: (characterId: number | null, personaId: number, enabled: boolean) => {
    if (enabled) personaMenuAsked(characterId, personaId);
    return { data: enabled ? { scene_actions: personaMenuActions } : undefined };
  },
}));

import { fetchAvailableActions } from '../actionQueries';
import { ActionAttachment } from './ActionAttachment';
import { makeActionRef, makeMoveAction, makePlayerAction } from '@/test/utils/playerActionFixtures';

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

/** What the server sends with every social action: it is done to one person. */
const AT_ONE_PERSON = { kind: 'persona', cardinality: 'single' };

const MOCK_ACTIONS: PlayerActionsResponse = {
  count: 2,
  next: null,
  previous: null,
  results: [
    makePlayerAction({
      display_name: 'Perform',
      target_spec: AT_ONE_PERSON,
      ref: makeActionRef({ registry_key: 'perform' }),
    }),
    makePlayerAction({
      display_name: 'Intimidate',
      target_spec: AT_ONE_PERSON,
      ref: makeActionRef({ registry_key: 'intimidate' }),
    }),
  ],
};

describe('ActionAttachment', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    personaMenuActions = [];
  });

  it('Regression for #6058: the list stays on the screen and scrolls', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    render(
      <ActionAttachment sceneId="1" attachment={null} onAttach={vi.fn()} onDetach={vi.fn()} />,
      { wrapper: createWrapper() }
    );
    await userEvent.setup().click(screen.getByRole('button', { name: 'Attach action' }));

    const list = document.querySelector('[data-radix-popper-content-wrapper] > *');
    expect(list?.className).toContain('max-h-[var(--radix-popover-content-available-height)]');
    expect(list?.className).toContain('overflow-y-auto');
  });

  it("offers what may be done to the composer's target, and attaches it on them (#5381)", async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    personaMenuActions = [
      makePlayerAction({
        display_name: 'Seduce',
        action_template: { id: 9, name: 'Seduce', default_delivery: 'pose' },
        ref: makeActionRef({ registry_key: 'seduce' }),
      }),
      makePlayerAction({ display_name: 'Blackmail', prerequisite_met: false }),
    ];
    const user = userEvent.setup();
    const onAttach = vi.fn();

    render(
      <ActionAttachment
        sceneId="1"
        attachment={null}
        onAttach={onAttach}
        onDetach={vi.fn()}
        target={{ name: 'Ser Aldric', personaId: 31 }}
      />,
      { wrapper: createWrapper() }
    );
    // Nothing is asked about the target until the list is opened.
    expect(personaMenuAsked).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Attach action' }));

    const onTarget = await screen.findByRole('group', { name: 'Ser Aldric' });
    expect(personaMenuAsked).toHaveBeenCalledWith(42, 31);
    // An action the server says cannot be done to them is not offered.
    expect(within(onTarget).queryByText('Blackmail')).not.toBeInTheDocument();
    await user.click(within(onTarget).getByRole('button', { name: 'Seduce' }));

    // Attached as the persona menu's "Attach to Pose" attaches it, so the composer
    // shows the same set-up: the thread pull and the aim.
    expect(onAttach).toHaveBeenCalledWith({
      actionKey: 'seduce',
      name: 'Seduce',
      target: 'Ser Aldric',
      requiresTarget: true,
      techniqueId: undefined,
      targetPersonaId: 31,
      takesPull: true,
      takesAim: true,
    });
  });

  // Regression for #5777: it was attached on nobody, and sent with no target.
  it('asks who an action from its own list is done to before it attaches it', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    const user = userEvent.setup();
    const onAttach = vi.fn();

    render(
      <ActionAttachment
        sceneId="1"
        attachment={null}
        onAttach={onAttach}
        onDetach={vi.fn()}
        target={{ name: 'Ser Aldric', personaId: 31 }}
      />,
      { wrapper: createWrapper() }
    );
    await user.click(screen.getByRole('button', { name: 'Attach action' }));
    await user.click(await screen.findByRole('button', { name: 'Perform' }));
    expect(onAttach).not.toHaveBeenCalled();
    await user.click(await screen.findByText('Bob'));

    expect(onAttach).toHaveBeenCalledTimes(1);
    expect(onAttach).toHaveBeenCalledWith({
      actionKey: 'perform',
      name: 'Perform',
      target: 'Bob',
      requiresTarget: true,
      techniqueId: undefined,
      targetPersonaId: 101,
      takesPull: false,
      takesAim: false,
    });
  });

  // Regression for #6115: the list offered the player's own character.
  it('leaves the acting persona out of the target list', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    const user = userEvent.setup();
    render(
      <ActionAttachment
        sceneId="1"
        attachment={null}
        onAttach={vi.fn()}
        onDetach={vi.fn()}
        actingPersonaId={100}
      />,
      { wrapper: createWrapper() }
    );
    await user.click(screen.getByRole('button', { name: 'Attach action' }));
    await user.click(await screen.findByRole('button', { name: 'Perform' }));

    expect(await screen.findByText('Bob')).toBeInTheDocument();
    expect(screen.queryByText('Alice')).not.toBeInTheDocument();
  });

  it('renders the attach action button', () => {
    render(
      <ActionAttachment sceneId="1" attachment={null} onAttach={vi.fn()} onDetach={vi.fn()} />,
      { wrapper: createWrapper() }
    );
    expect(screen.getByRole('button', { name: 'Attach action' })).toBeInTheDocument();
  });

  it('opens popover and shows action list on click', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    const user = userEvent.setup();

    render(
      <ActionAttachment sceneId="1" attachment={null} onAttach={vi.fn()} onDetach={vi.fn()} />,
      { wrapper: createWrapper() }
    );

    await user.click(screen.getByRole('button', { name: 'Attach action' }));

    await waitFor(() => {
      expect(screen.getByText('Perform')).toBeInTheDocument();
    });
    expect(screen.getByText('Intimidate')).toBeInTheDocument();
  });

  it('leaves out moves, stunts and the GM Add feature entry (#4675)', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      ...MOCK_ACTIONS,
      results: [
        ...MOCK_ACTIONS.results,
        makeMoveAction(2, { display_name: 'Move to Stage' }),
        makePlayerAction({
          display_name: 'Chandelier to Stage',
          ref: makeActionRef({
            registry_key: 'perform_stunt',
            position_id: 2,
            feature_id: 11,
            approach_id: 5,
          }),
        }),
        makePlayerAction({
          display_name: 'Add feature',
          ref: makeActionRef({ registry_key: 'gm_attach_feature' }),
        }),
      ],
    });
    const user = userEvent.setup();

    render(
      <ActionAttachment sceneId="1" attachment={null} onAttach={vi.fn()} onDetach={vi.fn()} />,
      { wrapper: createWrapper() }
    );
    await user.click(screen.getByRole('button', { name: 'Attach action' }));

    await waitFor(() => {
      expect(screen.getByText('Perform')).toBeInTheDocument();
    });
    expect(screen.queryByText('Move to Stage')).not.toBeInTheDocument();
    expect(screen.queryByText('Chandelier to Stage')).not.toBeInTheDocument();
    expect(screen.queryByText('Add feature')).not.toBeInTheDocument();
  });

  // Regression for #5777.
  it('attaches nothing when the player picks nobody', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    const user = userEvent.setup();
    const onAttach = vi.fn();
    render(
      <ActionAttachment sceneId="1" attachment={null} onAttach={onAttach} onDetach={vi.fn()} />,
      { wrapper: createWrapper() }
    );
    await user.click(screen.getByRole('button', { name: 'Attach action' }));
    await user.click(await screen.findByText('Perform'));
    await screen.findByText('Alice');
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(screen.queryByText('Alice')).not.toBeInTheDocument();
    expect(onAttach).not.toHaveBeenCalled();
  });

  // Regression for #5777.
  it('offers only what a line can carry to somebody', async () => {
    const other = (display_name: string, backend: string) =>
      makePlayerAction({
        backend,
        display_name,
        target_spec: AT_ONE_PERSON,
      });
    const elsewhere = [
      other('Cinder Lash', 'combat'),
      other('Climb over', 'challenge'),
      other('Force it open', 'world_interaction'),
    ];
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      ...MOCK_ACTIONS,
      results: [
        ...MOCK_ACTIONS.results,
        ...elsewhere,
        makePlayerAction({ display_name: 'Set the stage: Tavern' }),
      ],
    });
    personaMenuActions = [...elsewhere, makePlayerAction({ display_name: 'Seduce' })];
    const user = userEvent.setup();
    render(
      <ActionAttachment
        sceneId="1"
        attachment={null}
        onAttach={vi.fn()}
        onDetach={vi.fn()}
        target={{ name: 'Ser Aldric', personaId: 31 }}
      />,
      { wrapper: createWrapper() }
    );
    await user.click(screen.getByRole('button', { name: 'Attach action' }));

    expect(await screen.findByText('Perform')).toBeInTheDocument();
    expect(screen.getByText('Seduce')).toBeInTheDocument();
    for (const name of ['Cinder Lash', 'Climb over', 'Force it open', 'Set the stage: Tavern']) {
      expect(screen.queryByText(name)).not.toBeInTheDocument();
    }
  });

  it('shows chip when action is attached', () => {
    render(
      <ActionAttachment
        sceneId="1"
        attachment={{
          actionKey: 'intimidate',
          name: 'Intimidate',
          requiresTarget: true,
          target: 'Bob',
        }}
        onAttach={vi.fn()}
        onDetach={vi.fn()}
      />,
      { wrapper: createWrapper() }
    );

    expect(screen.getByText('Intimidate')).toBeInTheDocument();
    expect(screen.getByText(/Bob/)).toBeInTheDocument();
  });

  it('calls onDetach when clicking the chip', async () => {
    const user = userEvent.setup();
    const onDetach = vi.fn();

    render(
      <ActionAttachment
        sceneId="1"
        attachment={{
          actionKey: 'intimidate',
          name: 'Intimidate',
          requiresTarget: true,
          target: 'Bob',
        }}
        onAttach={vi.fn()}
        onDetach={onDetach}
      />,
      { wrapper: createWrapper() }
    );

    await user.click(screen.getByRole('button', { name: 'Detach action' }));

    expect(onDetach).toHaveBeenCalled();
  });

  it('calls onDetach when clicking the zap button while action is attached', async () => {
    const user = userEvent.setup();
    const onDetach = vi.fn();

    render(
      <ActionAttachment
        sceneId="1"
        attachment={{
          actionKey: 'perform',
          name: 'Perform',
          requiresTarget: false,
        }}
        onAttach={vi.fn()}
        onDetach={onDetach}
      />,
      { wrapper: createWrapper() }
    );

    await user.click(screen.getByRole('button', { name: 'Attach action' }));

    expect(onDetach).toHaveBeenCalled();
  });

  it('shows "No actions available" when list is empty', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 0,
      next: null,
      previous: null,
      results: [],
    });
    const user = userEvent.setup();

    render(
      <ActionAttachment sceneId="1" attachment={null} onAttach={vi.fn()} onDetach={vi.fn()} />,
      { wrapper: createWrapper() }
    );

    await user.click(screen.getByRole('button', { name: 'Attach action' }));

    await waitFor(() => {
      expect(screen.getByText('No actions available')).toBeInTheDocument();
    });
  });

  it('shows "(select target)" when targeted action has no target', () => {
    render(
      <ActionAttachment
        sceneId="1"
        attachment={{
          actionKey: 'intimidate',
          name: 'Intimidate',
          requiresTarget: true,
        }}
        onAttach={vi.fn()}
        onDetach={vi.fn()}
      />,
      { wrapper: createWrapper() }
    );

    expect(screen.getByText('(select target)')).toBeInTheDocument();
  });

  // -------------------------------------------------------------------------
  // #3760 demo-fidelity review Finding 2 — the attached action's own
  // acknowledged/pending badge (demo Screen 7: "✓ <name> · acknowledged"),
  // sourced from the ACTION_RESULT bus (`useActionResult`). Finding 1 (round
  // 2) folded this status into the SAME pill as the detach chip — the demo
  // shows one combined pill, not two adjacent elements — so the status
  // testid below now lives nested inside the "Detach action" button.
  // -------------------------------------------------------------------------

  it('renders the status inside the single detach pill, not as a separate element', () => {
    render(
      <ActionAttachment
        sceneId="1"
        attachment={{ actionKey: 'intimidate', name: 'Intimidate', requiresTarget: false }}
        onAttach={vi.fn()}
        onDetach={vi.fn()}
      />,
      { wrapper: createWrapper() }
    );

    const detachButton = screen.getByRole('button', { name: 'Detach action' });
    const status = screen.getByTestId('action-attachment-status');

    expect(detachButton).toContainElement(status);
    expect(within(detachButton).getByText('Intimidate')).toBeInTheDocument();
    // Merged into one pill means there's exactly one "Detach action" control
    // carrying both the name and the status — not a second floating badge.
    expect(screen.getAllByTestId('action-attachment-status')).toHaveLength(1);
  });

  it('shows the pending badge while an action is attached but no result has arrived yet', () => {
    render(
      <ActionAttachment
        sceneId="1"
        attachment={{ actionKey: 'intimidate', name: 'Intimidate', requiresTarget: false }}
        onAttach={vi.fn()}
        onDetach={vi.fn()}
      />,
      { wrapper: createWrapper() }
    );

    const status = screen.getByTestId('action-attachment-status');
    expect(status).toHaveTextContent('pending');
    expect(status).not.toHaveTextContent('acknowledged');
  });

  it('does not show any status badge when no action is attached', () => {
    render(
      <ActionAttachment sceneId="1" attachment={null} onAttach={vi.fn()} onDetach={vi.fn()} />,
      { wrapper: createWrapper() }
    );

    expect(screen.queryByTestId('action-attachment-status')).not.toBeInTheDocument();
  });

  it('flips to the acknowledged badge once a successful ACTION_RESULT arrives on the bus', () => {
    render(
      <ActionAttachment
        sceneId="1"
        attachment={{ actionKey: 'intimidate', name: 'Intimidate', requiresTarget: false }}
        onAttach={vi.fn()}
        onDetach={vi.fn()}
      />,
      { wrapper: createWrapper() }
    );

    expect(screen.getByTestId('action-attachment-status')).toHaveTextContent('pending');

    act(() => {
      emitActionResult({ success: true, message: null, data: null });
    });

    const status = screen.getByTestId('action-attachment-status');
    expect(status).toHaveTextContent('acknowledged');
    expect(status).not.toHaveTextContent('pending');
  });

  it('does not acknowledge on a failed ACTION_RESULT — the badge stays pending', () => {
    render(
      <ActionAttachment
        sceneId="1"
        attachment={{ actionKey: 'intimidate', name: 'Intimidate', requiresTarget: false }}
        onAttach={vi.fn()}
        onDetach={vi.fn()}
      />,
      { wrapper: createWrapper() }
    );

    act(() => {
      emitActionResult({ success: false, message: 'Failed.', data: null });
    });

    expect(screen.getByTestId('action-attachment-status')).toHaveTextContent('pending');
  });

  it('resets to pending when a different action gets attached (rerender)', () => {
    const { rerender } = render(
      <ActionAttachment
        sceneId="1"
        attachment={{ actionKey: 'intimidate', name: 'Intimidate', requiresTarget: false }}
        onAttach={vi.fn()}
        onDetach={vi.fn()}
      />,
      { wrapper: createWrapper() }
    );

    act(() => {
      emitActionResult({ success: true, message: null, data: null });
    });
    expect(screen.getByTestId('action-attachment-status')).toHaveTextContent('acknowledged');

    rerender(
      <ActionAttachment
        sceneId="1"
        attachment={{ actionKey: 'perform', name: 'Perform', requiresTarget: false }}
        onAttach={vi.fn()}
        onDetach={vi.fn()}
      />
    );

    expect(screen.getByTestId('action-attachment-status')).toHaveTextContent('pending');
  });
});
