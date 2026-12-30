/**
 * Tests GameWindow's puppet-tab switch handler after #3479 decision 4 as
 * reconciled with #3812 (ADR-0294): clicking a session tab in the
 * multi-puppet tab bar activates that session (as before) and ALWAYS writes
 * this tab's browsing identity (sessionStorage + the gameSlice mirror). The
 * durable server-side selection mutation fires only when the switch opens a
 * socket, and before the connect; a switch to an already-connected session
 * never fires it. `@/roster/queries` is mocked so a stray mutation call is
 * caught. Heavy children (composer, feeds) are stubbed: this file exercises
 * only the switch wiring.
 */
import { fireEvent, screen, waitFor, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const reconnectMock = vi.fn();
vi.mock('@/hooks/useGameSocket', () => ({
  useGameSocket: () => ({
    reconnect: reconnectMock,
    send: vi.fn(),
    disconnectAll: vi.fn(),
    executeAction: vi.fn(),
    requestRoomState: vi.fn(),
  }),
}));

const mutateMock = vi.fn();
vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: () => ({ data: [] }),
  useSelectCharacterMutation: () => ({
    mutate: mutateMock,
    mutateAsync: vi.fn(async (entryId: number) => {
      mutateMock(entryId);
    }),
  }),
}));

vi.mock('./CommandInput', () => ({
  CommandInput: () => null,
}));
vi.mock('./ChatWindow', () => ({
  ChatWindow: () => null,
}));
vi.mock('@/scenes/components/SceneMessages', () => ({
  SceneMessages: () => null,
}));

import { GameWindow } from './GameWindow';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { store } from '@/store/store';
import {
  resetGame,
  startSession,
  setSessionConnectionStatus,
  setSessionLifecycle,
  setSessionEntryError,
} from '@/store/gameSlice';
import { readTabIdentity } from '@/store/browsingIdentity';
import type { MyRosterEntry } from '@/roster/types';
import { makeRosterEntry } from '@/test/utils/accountFixtures';

const aria: MyRosterEntry = makeRosterEntry();

const bianca: MyRosterEntry = makeRosterEntry({
  id: 2,
  name: 'Bianca',
  character_id: 43,
  primary_persona_id: 8,
});

function renderGameWindow() {
  return renderWithProviders(
    <GameWindow characters={[aria, bianca]} onModeChange={vi.fn()} personaId={null} />
  );
}

describe('GameWindow puppet-tab switch wiring (#3479 decision 4)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // Bianca first, Aria second: startSession makes the most recent active,
    // so Aria is active and Bianca is the background tab to switch to.
    store.dispatch(startSession('Bianca'));
    store.dispatch(startSession('Aria'));
  });

  afterEach(() => {
    // Components are still mounted here; reset inside act so they re-render cleanly.
    act(() => {
      store.dispatch(resetGame());
    });
    sessionStorage.clear();
  });

  it('switches to a connected session and writes the tab identity, never the account default', () => {
    store.dispatch(setSessionConnectionStatus({ character: 'Bianca', status: true }));
    renderGameWindow();

    fireEvent.click(screen.getByText('Bianca'));

    expect(mutateMock).not.toHaveBeenCalled();
    expect(reconnectMock).not.toHaveBeenCalled();
    expect(store.getState().game.active).toBe('Bianca');
    expect(store.getState().game.browsingEntryId).toBe(2);
    expect(readTabIdentity()?.entryId).toBe(2);
  });

  it('selects, then connects, a switched-to session that is not connected yet', async () => {
    renderGameWindow();

    fireEvent.click(screen.getByText('Bianca'));

    expect(mutateMock).toHaveBeenCalledWith(2);
    await waitFor(() => expect(reconnectMock).toHaveBeenCalledWith('Bianca'));
    expect(store.getState().game.browsingEntryId).toBe(2);
    expect(readTabIdentity()?.entryId).toBe(2);
  });

  it('offers Reconnect in a scene once the automatic retries have ended', async () => {
    // Regression for a scene that showed nothing but a red dot after a minute offline.
    store.dispatch(setSessionLifecycle({ character: 'Aria', lifecycleState: 'entry-error' }));
    renderWithProviders(
      <GameWindow
        characters={[aria, bianca]}
        onModeChange={vi.fn()}
        personaId={null}
        sceneFeed={{
          sceneId: '7',
          interactions: [],
          hasNextPage: false,
          fetchNextPage: vi.fn(),
        }}
      />
    );

    expect(screen.getByText('Connection lost.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Reconnect' }));
    await waitFor(() => expect(reconnectMock).toHaveBeenCalledWith('Aria'));
  });

  it("shows the server's refusal in a scene instead of a lost connection", () => {
    // Regression for a banner that said the connection was lost after a refusal.
    store.dispatch(setSessionEntryError({ character: 'Aria', error: 'Aria cannot be played.' }));
    store.dispatch(setSessionLifecycle({ character: 'Aria', lifecycleState: 'entry-error' }));
    renderWithProviders(
      <GameWindow
        characters={[aria, bianca]}
        onModeChange={vi.fn()}
        personaId={null}
        sceneFeed={{ sceneId: '7', interactions: [], hasNextPage: false, fetchNextPage: vi.fn() }}
      />
    );

    expect(screen.getByText('Aria cannot be played.')).toBeInTheDocument();
    expect(screen.queryByText('Connection lost.')).not.toBeInTheDocument();
  });
});

describe('GameWindow outside a scene', () => {
  afterEach(() => {
    act(() => {
      store.dispatch(resetGame());
    });
  });

  // Regression for #6115: a page conversation opened with the room's name and text.
  it.each([
    [null, 1],
    ['page:9', 0],
  ])('shows the room text for conversation %s %i times', (selectedConversation, times) => {
    store.dispatch(startSession('Aria'));
    renderWithProviders(
      <GameWindow
        characters={[aria]}
        onModeChange={vi.fn()}
        personaId={null}
        selectedConversation={selectedConversation}
        room={{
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
        }}
      />
    );

    expect(screen.queryAllByText('Quiet courtyard')).toHaveLength(times);
    expect(screen.queryAllByText('Rain rests on the stones.')).toHaveLength(times);
  });
});

describe('GameWindow before a character is in the world', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    act(() => {
      store.dispatch(resetGame());
    });
    sessionStorage.clear();
  });

  it('offers a button that enters the world as the only character', async () => {
    // Regression for #5995. The page said to choose a character and offered nothing to press.
    renderWithProviders(<GameWindow characters={[aria]} onModeChange={vi.fn()} personaId={null} />);

    fireEvent.click(screen.getByRole('button', { name: 'Enter the world as Aria' }));

    await waitFor(() => expect(reconnectMock).toHaveBeenCalledWith('Aria'));
    expect(store.getState().game.active).toBe('Aria');
    expect(mutateMock).toHaveBeenCalledWith(aria.id);
  });

  it('offers one button for each character', () => {
    // Regression for #5995. The page offered nothing to press.
    renderGameWindow();

    expect(screen.getByText('Choose a character to enter the world.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Enter the world as Aria' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Enter the world as Bianca' })).toBeInTheDocument();
  });
});
