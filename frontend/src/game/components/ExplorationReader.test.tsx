import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { stubResizeObserver } from '@/test/utils/resizeObserver';
import { Provider } from 'react-redux';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { handleScenePayload } from '@/hooks/handleScenePayload';
import { store, type AppDispatch } from '@/store/store';
import { fetchInteraction } from '@/scenes/queries';
import { gameSlice, setSessionScene, startSession } from '@/store/gameSlice';
import { ExplorationReader } from './ExplorationReader';

vi.mock('@/scenes/queries', async (original) => ({
  ...(await original<typeof import('@/scenes/queries')>()),
  fetchInteraction: vi.fn(),
}));

// Every ambient row's header is now wrapped in PersonaMenu (#4030), which
// needs a Redux store (useAppSelector) and a query client (useQuery/useMutation)
// above it.
function Wrapper({ children }: { children: React.ReactNode }) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    </Provider>
  );
}

const room = {
  id: 2,
  name: 'Quiet courtyard',
  description: 'Rain rests on the stones.',
  thumbnail_url: null,
  characters: [],
  objects: [],
  exits: [],
  is_owner: false,
  is_public: true,
  hub: null,
};

describe('ExplorationReader', () => {
  // Regression for #6123: a scene ended with no way to its log.
  it.each([true, false])('links the log of an ended scene to who has it: %s', (hasLog) => {
    const { reducer } = gameSlice;
    let state = reducer(undefined, startSession('Aria'));
    const scene = {
      id: 31,
      name: 'Rain',
      description: '',
      has_unseen_observer: false,
      privacy_mode: 'public' as const,
    };
    state = reducer(state, setSessionScene({ character: 'Aria', scene }));
    handleScenePayload(
      'Aria',
      { action: 'end', scene: { ...scene, viewer_has_log: hasLog } },
      ((action: Parameters<typeof reducer>[1]) => (state = reducer(state, action))) as AppDispatch
    );
    render(
      <ExplorationReader
        room={room}
        lifecycleState="aftermath"
        endedSceneId={state.sessions.Aria.endedSceneId}
      />,
      { wrapper: Wrapper }
    );
    const links = screen.queryAllByRole('link', { name: 'Scene log' });
    expect(links.map((link) => link.getAttribute('href'))).toEqual(hasLog ? ['/scenes/31'] : []);
  });

  it('shows a structured entry state without a transcript', () => {
    render(<ExplorationReader room={null} lifecycleState="entering" />);
    expect(screen.getByRole('heading', { name: 'Entering the world' })).toBeInTheDocument();
    expect(screen.getByTestId('exploration-reader')).not.toHaveTextContent('[');
  });

  it('surfaces entry failure text before a room snapshot exists', () => {
    render(
      <ExplorationReader
        room={null}
        lifecycleState="entry-error"
        entryError="Your location could not be confirmed."
      />
    );
    expect(screen.getByRole('alert')).toHaveTextContent('Your location could not be confirmed.');
  });

  it('folds a pose by a muted face until the reader opens it (#6111)', async () => {
    const line = 'Mara yawns.';
    vi.mocked(fetchInteraction).mockResolvedValue({ id: 9, content: 'yawns.', line } as never);
    render(
      <Wrapper>
        <ExplorationReader
          room={room}
          ambientInteractions={[
            {
              id: 9,
              persona: { id: 4, name: 'Mara', thumbnail_url: '' },
              content: '',
              line: '',
              is_muted: true,
              mode: 'pose',
              timestamp: '2026-01-01T00:00:00Z',
              scene_id: null,
              place_id: null,
              place_name: null,
              receiver_persona_ids: [],
              target_persona_ids: [],
            },
          ]}
        />
      </Wrapper>
    );
    expect(screen.queryByTestId('ambient-line')).not.toBeInTheDocument();
    await userEvent.click(screen.getByText('Show 1 hidden'));
    expect(await screen.findByTestId('ambient-line')).toHaveTextContent(line);
  });

  it('renders confirmed room facts and ambient poses as separate entries', () => {
    render(
      <Wrapper>
        <ExplorationReader
          room={room}
          ambientInteractions={[
            {
              id: 9,
              persona: { id: 4, name: 'Mara', thumbnail_url: '' },
              content: 'A bell sounds beyond the wall.',
              line: 'Mara says, "A bell sounds beyond the wall."',
              mode: 'say',
              timestamp: '2026-01-01T00:00:00Z',
              scene_id: null,
              place_id: null,
              place_name: null,
              receiver_persona_ids: [],
              target_persona_ids: [],
            },
          ]}
        />
      </Wrapper>
    );
    expect(screen.getByRole('heading', { name: 'Quiet courtyard' })).toBeInTheDocument();
    expect(screen.getByText('Rain rests on the stones.')).toBeInTheDocument();
    // The body is the whole line (#3858); nothing names the writer twice (#4128).
    expect(screen.getByTestId('actor-line')).toHaveTextContent(
      'Mara says, "A bell sounds beyond the wall."'
    );
    expect(screen.getAllByText('Mara')).toHaveLength(1);
  });

  it('renders notes among the ambient poses at their time, not in a section of their own (#3856)', () => {
    render(
      <Wrapper>
        <ExplorationReader
          room={room}
          ambientInteractions={[
            {
              id: 9,
              persona: { id: 4, name: 'Mara', thumbnail_url: '' },
              content: 'A bell sounds beyond the wall.',
              mode: 'say',
              timestamp: '2026-01-01T00:00:20Z',
              scene_id: null,
              place_id: null,
              place_name: null,
              receiver_persona_ids: [],
              target_persona_ids: [],
            },
          ]}
          notes={[
            {
              id: 'n1',
              kind: 'look',
              content: 'Rain rests on the stones.',
              timestamp: '2026-01-01T00:00:10.000Z',
            },
            {
              id: 'n2',
              kind: 'error',
              content: "Command 'lok' is not available.",
              timestamp: '2026-01-01T00:00:30.000Z',
            },
          ]}
        />
      </Wrapper>
    );

    const column = screen.getByRole('list', { name: 'Activity' });
    const rows = [...column.querySelectorAll('[data-feed-row]')].map((row) =>
      row.getAttribute('data-feed-row')
    );
    expect(rows).toEqual(['note:n1', 'interaction:9', 'note:n2']);
    expect(screen.getByRole('alert')).toHaveTextContent("Command 'lok' is not available.");
    expect(screen.queryByText('Nearby activity')).not.toBeInTheDocument();
  });

  it('renders an ambient pose as one line: avatar as indent, time on hover, no header (#4128)', () => {
    render(
      <Wrapper>
        <ExplorationReader
          room={room}
          ambientInteractions={[
            {
              id: 9,
              persona: { id: 4, name: 'Mara', thumbnail_url: '' },
              content: 'glances up.',
              line: 'Mara glances up.',
              mode: 'pose',
              timestamp: '2026-01-01T00:00:20Z',
              scene_id: null,
              place_id: null,
              place_name: null,
              receiver_persona_ids: [],
              target_persona_ids: [],
            },
          ]}
        />
      </Wrapper>
    );
    const line = screen.getByTestId('ambient-line');
    expect(line.querySelector('header')).toBeNull();
    expect(within(line).getByTestId('pose-avatar')).toHaveClass('float-left');
    expect(within(line).getByTestId('pose-time')).toHaveClass('opacity-0');
    expect(within(line).getByTestId('actor-line')).toHaveAttribute('data-actor', 'Mara');
  });

  it('keeps the newest line in view as activity arrives, until the reader scrolls up', () => {
    const observer = stubResizeObserver();
    try {
      const note = (id: string) => ({
        id,
        kind: 'system' as const,
        content: `Line ${id}.`,
        timestamp: '2026-01-01T00:00:10.000Z',
      });
      const { rerender } = render(<ExplorationReader room={room} notes={[note('n1')]} />);
      const reader = screen.getByTestId('exploration-reader');
      // jsdom lays nothing out: report the heights a browser would, then fire
      // the observer where the browser would have seen the content grow.
      const arrive = (notes: ReturnType<typeof note>[], height: number) => {
        rerender(<ExplorationReader room={room} notes={notes} />);
        Object.defineProperty(reader, 'scrollHeight', { value: height, configurable: true });
        Object.defineProperty(reader, 'clientHeight', { value: 400, configurable: true });
        act(() => observer.resize());
      };

      arrive([note('n1'), note('n2')], 1000);
      expect(reader.scrollTop).toBe(1000);

      // The reader turns the wheel; a move with no input behind it is not theirs.
      fireEvent.wheel(reader);
      reader.scrollTop = 200;
      fireEvent.scroll(reader);
      arrive([note('n1'), note('n2'), note('n3')], 1200);
      expect(reader.scrollTop).toBe(200);
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe('ExplorationReader persona menu (#4030)', () => {
  const ambientInteraction = {
    id: 9,
    persona: { id: 4, name: 'Mara', thumbnail_url: '' },
    content: 'A bell sounds beyond the wall.',
    line: 'Mara says, "A bell sounds beyond the wall."',
    mode: 'say',
    timestamp: '2026-01-01T00:00:00Z',
    scene_id: null,
    place_id: null,
    place_name: null,
    receiver_persona_ids: [],
    target_persona_ids: [],
  };

  it('right-click on the avatar is not the persona menu: that button is the sorting menu (#4128)', () => {
    render(
      <Wrapper>
        <ExplorationReader room={room} ambientInteractions={[ambientInteraction]} />
      </Wrapper>
    );

    // No thumbnail_url in the fixture — the avatar renders as the persona's initial.
    fireEvent.contextMenu(screen.getByText('M'));
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('left-click on the avatar opens the persona menu with Look and View sheet', async () => {
    const user = userEvent.setup();
    render(
      <Wrapper>
        <ExplorationReader room={room} ambientInteractions={[ambientInteraction]} />
      </Wrapper>
    );

    await user.click(within(screen.getByTestId('pose-avatar')).getByRole('button'));
    const menu = await screen.findByRole('menu');
    const labels = within(menu)
      .getAllByRole('menuitem')
      .map((el) => el.textContent);
    expect(labels).toEqual(['Look', 'Glance', 'View sheet']);
  });

  it('left-click on the name that opens the line is the same persona menu (#4791)', async () => {
    const user = userEvent.setup();
    render(
      <Wrapper>
        <ExplorationReader room={room} ambientInteractions={[ambientInteraction]} />
      </Wrapper>
    );

    const name = within(screen.getByTestId('pose-actor')).getByRole('button');
    expect(name).toHaveTextContent('Mara');
    await user.click(name);
    const menu = await screen.findByRole('menu');
    const labels = within(menu)
      .getAllByRole('menuitem')
      .map((el) => el.textContent);
    expect(labels).toEqual(['Look', 'Glance', 'View sheet']);
  });

  it('right-click on the name is not the persona menu either: that button is the sorting menu (#4791)', () => {
    render(
      <Wrapper>
        <ExplorationReader room={room} ambientInteractions={[ambientInteraction]} />
      </Wrapper>
    );

    fireEvent.contextMenu(screen.getByTestId('pose-actor'));
    expect(screen.queryByRole('menu')).toBeNull();
  });
});
