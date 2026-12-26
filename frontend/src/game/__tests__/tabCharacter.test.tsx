/**
 * The buttons and the reconnect that take a tab to a character.
 *
 * Regression for #5844.
 *
 * The real notices, header, socket hook, app store, query client and `apiFetch`; only
 * `fetch` and the `WebSocket` are faked. What a request named is read from the
 * `X-Character-ID` it was sent with, and the order of the save and the socket from one log.
 */
import { QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast, Toaster } from 'sonner';
import { Provider } from 'react-redux';
import { useState } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AuthProvider } from '@/components/AuthProvider';
import type { AccountData } from '@/evennia_replacements/types';
import { GamePage } from '@/game/GamePage';
import { RoomPanel } from '@/game/components/RoomPanel';
import { useGameSocket, __resetGameSocketModuleStateForTests } from '@/hooks/useGameSocket';
import { TrainingCard } from '@/progression/components/advancement/TrainingCard';
import { queryClient } from '@/queryClient';
import type { MyRosterEntry } from '@/roster/types';
import { ConsentAttentionNotifier } from '@/scenes/components/ConsentAttentionNotifier';
import { setAccount } from '@/store/authSlice';
import { writeTabIdentity } from '@/store/browsingIdentity';
import { resetGame, startSession } from '@/store/gameSlice';
import { store } from '@/store/store';
import { switchTabCharacter } from '@/store/switchTabCharacter';

function entry(id: number, characterId: number, name: string): MyRosterEntry {
  return {
    id,
    name,
    character_id: characterId,
    profile_picture_url: null,
    loan: null,
    npc_notes: null,
    is_crowd_voice: false,
    is_story_npc: false,
    primary_persona_id: id * 10,
    active_persona_id: id * 10,
    unread_narrative_count: 0,
    unread_direct: 0,
    has_ambient_unread: false,
    attention_as_of_id: 0,
    lifecycle_state: 'ALIVE',
    roster_type: 'Active',
    character_type: 'PC',
    activity_state: 'ACTIVE',
    activity_requirement: 'NONE',
    creation_provenance: 'player',
    thaw_available_at: null,
    session_count: 0,
    room_name: null,
  };
}

const ASTER = entry(1, 42, 'Aster');
const BRAM = entry(2, 43, 'Bram');

let roster: MyRosterEntry[];
/** The account's saved character, moved by `POST /api/roster/entries/select/`. */
let saved: MyRosterEntry;
/** The saves, the sockets and what each socket was asked, in order. */
let log: string[];
/** The `X-Character-ID` of each training request. */
let asked: (string | null)[];
let consent: { id: number } | null;
let selectAnswer: 'ok' | 'fails' | 'hangs';
/** What a request no test reads is answered with. */
let unread: 'empty' | 'pending';

class FakeSocket {
  static OPEN = 1;
  static instances: FakeSocket[] = [];
  readyState = 0;
  private listeners: Record<string, ((event: unknown) => void)[]> = {};

  constructor() {
    log.push('socket');
    FakeSocket.instances.push(this);
  }
  addEventListener(type: string, callback: (event: unknown) => void): void {
    (this.listeners[type] ??= []).push(callback);
  }
  send(data: string): void {
    const [type, , kwargs] = JSON.parse(data);
    if (type === 'puppet') log.push(`puppet ${kwargs.character}`);
  }
  close(): void {
    this.fire('close', { code: 1000, reason: '', wasClean: true });
  }
  fire(type: string, event: unknown = {}): void {
    (this.listeners[type] ?? []).forEach((callback) => callback(event));
  }
  open(): void {
    this.readyState = 1;
    this.fire('open');
  }
  drop(): void {
    this.fire('close', { code: 1006, reason: '', wasClean: false });
  }
  push(type: string, kwargs: unknown): void {
    this.fire('message', { data: JSON.stringify([type, [], kwargs]) });
  }
}

function account(): AccountData {
  return {
    id: 7,
    username: 'two-characters',
    is_staff: false,
    is_gm: false,
    available_characters: roster.map((each) => ({
      id: each.character_id,
      roster_entry_id: each.id,
      name: each.name,
      personas: [],
    })),
    pending_applications: [],
    selected_entry: { id: saved.id, name: saved.name, character_id: saved.character_id },
  } as unknown as AccountData;
}

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

async function server(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const path = new URL(String(input)).pathname;
  if (path === '/api/user/') return json(account());
  if (path === '/api/roster/entries/mine/') return json(roster);
  if (path === '/api/roster/entries/select/') {
    const id = JSON.parse(String(init?.body)).entry_id as number;
    log.push(`save ${id}`);
    if (selectAnswer === 'hangs') return new Promise(() => {});
    await new Promise((resolve) => setTimeout(resolve, 20));
    if (selectAnswer === 'fails') return new Response('{}', { status: 500 });
    saved = roster.find((each) => each.id === id)!;
    log.push(`saved ${id}`);
    return json({ selected_entry_id: id, selected_entry: account().selected_entry });
  }
  if (path === '/api/skills/training-allocations/') {
    asked.push(new Headers(init?.headers).get('X-Character-ID'));
    return json({ remaining_weekly_budget: 10, allocations: [] });
  }
  if (path === '/api/action-requests/') {
    return json({
      results: consent
        ? [
            {
              id: consent.id,
              scene: 5,
              target_persona: BRAM.primary_persona_id,
              target_name: 'Bram',
              initiator_name: 'Rivalis',
              action_key: 'intimidate',
              action_name: 'Intimidate',
              technique_name: null,
              created_at: '2026-12-25T00:00:00Z',
            },
          ]
        : [],
    });
  }
  if (path.startsWith('/api/skills/')) return json([]);
  if (path.startsWith('/api/channels')) return json([]);
  // The rest of the game page, which these tests never read, stays loading.
  if (unread === 'pending') return new Promise(() => {});
  return json({ count: 0, next: null, previous: null, results: [] });
}

/** Lets saves and toasts still on their way land, inside React's `act`. */
const pause = (ms: number) => act(() => new Promise<void>((resolve) => setTimeout(resolve, ms)));

let socket: ReturnType<typeof useGameSocket>;
function Connector() {
  socket = useGameSocket();
  return null;
}

function renderPage(children: React.ReactNode) {
  return render(
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <MemoryRouter initialEntries={['/game']}>
            <Connector />
            <Toaster />
            {children}
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>
    </Provider>
  );
}

/** A tab playing Aster, connected, with the lists beside it read. */
async function playAster() {
  renderPage(
    <>
      <ConsentAttentionNotifier />
      <TrainingCard />
    </>
  );
  await waitFor(() => expect(asked).toContain('42'));
  await enter('Aster');
}

/** Opens `name`'s socket and returns it, as the tab does when it takes a character up. */
async function enter(name: string): Promise<FakeSocket> {
  await waitFor(() => expect(store.getState().auth.account).not.toBeNull());
  act(() => {
    store.dispatch(startSession(name));
  });
  await act(() => socket.connect(name));
  const opened = FakeSocket.instances.at(-1)!;
  act(() => opened.open());
  return opened;
}

/** Forgets what happened while the page was set up. */
function fromHere(): void {
  log = [];
  asked = [];
}

async function pressNotice(label: string) {
  await userEvent.click(await screen.findByRole('button', { name: label }));
}

async function expectTheTabToPlayBram() {
  await pause(60);
  // The next requests of the page, whether or not the switch itself asked for any.
  await act(() => queryClient.refetchQueries({ type: 'active' }));
  expect([...new Set(asked)]).toEqual(['43']);
  expect(store.getState().game.active).toBe('Bram');
}

let noticeId = 100;

beforeEach(() => {
  roster = [ASTER, BRAM];
  saved = ASTER;
  log = [];
  asked = [];
  consent = null;
  selectAnswer = 'ok';
  unread = 'empty';
  noticeId += 1;
  FakeSocket.instances = [];
  sessionStorage.clear();
  queryClient.clear();
  __resetGameSocketModuleStateForTests();
  store.dispatch(resetGame());
  store.dispatch(setAccount(null));
  vi.stubGlobal('fetch', vi.fn(server));
  vi.stubGlobal('WebSocket', FakeSocket);
});

afterEach(async () => {
  act(() => {
    toast.dismiss();
  });
  await waitFor(() => expect(queryClient.isMutating()).toBe(0));
  await pause(40);
  __resetGameSocketModuleStateForTests();
  vi.unstubAllGlobals();
});

describe('a notice meant for the other character (#5844)', () => {
  it('View on a consent request takes the whole tab to that character', async () => {
    consent = { id: noticeId };
    await playAster();
    fromHere();

    await pressNotice('View');

    await expectTheTabToPlayBram();
    await waitFor(() => expect(log).toEqual(['save 2', 'saved 2', 'socket']));
  });

  it('Switch on a whisper does the same, with no new socket when one is open', async () => {
    await playAster();
    const bram = await enter('Bram');
    act(() => {
      store.dispatch({
        type: 'game/setSessionConnectionStatus',
        payload: { character: 'Bram', status: true },
      });
      store.dispatch({ type: 'game/setActiveSession', payload: 'Aster' });
    });
    act(() =>
      bram.push('interaction', {
        id: noticeId,
        persona: { id: 999, name: 'Rivalis', thumbnail_url: '' },
        content: 'psst',
        mode: 'whisper',
        timestamp: '2026-12-25T00:00:00Z',
        scene_id: null,
        place_id: null,
        place_name: null,
        receiver_persona_ids: [BRAM.primary_persona_id],
        target_persona_ids: [],
      })
    );
    fromHere();

    await pressNotice('Switch');

    await expectTheTabToPlayBram();
    expect(log).toEqual([]);
  });

  async function offerBramATrade() {
    const bram = await enter('Bram');
    act(() => {
      store.dispatch({ type: 'game/setActiveSession', payload: 'Aster' });
    });
    act(() =>
      bram.push('trade_state', { session_id: noticeId, status: 'proposed', offered_by: 'Owl Mask' })
    );
    return bram;
  }

  it('View on a trade offer takes the tab to that character', async () => {
    await playAster();
    await offerBramATrade();
    fromHere();

    await pressNotice('View');

    await expectTheTabToPlayBram();
  });

  it('starts a session again that ended after the notice appeared', async () => {
    await playAster();
    await offerBramATrade();
    await screen.findByRole('button', { name: 'View' });
    act(() => socket.disconnect('Bram'));
    fromHere();

    await pressNotice('View');

    await expectTheTabToPlayBram();
    await waitFor(() => expect(log).toEqual(['save 2', 'saved 2', 'socket']));
    expect(store.getState().game.sessions.Bram).toBeDefined();
  });

  it('brings up the open window of a character renamed while played', async () => {
    await playAster();
    await offerBramATrade();
    await screen.findByRole('button', { name: 'View' });
    roster = [ASTER, { ...BRAM, name: 'Brann' }];
    await act(() => queryClient.refetchQueries({ queryKey: ['my-roster-entries'] }));
    fromHere();

    await pressNotice('View');

    expect(store.getState().game.active).toBe('Bram');
    expect(log).toEqual([]);
  });

  it('leaves alone a character the player no longer has', async () => {
    consent = { id: noticeId };
    await playAster();
    await screen.findByRole('button', { name: 'View' });
    roster = [ASTER];
    await act(() => queryClient.refetchQueries({ queryKey: ['my-roster-entries'] }));
    fromHere();

    await pressNotice('View');
    await pause(60);

    expect(log).toEqual([]);
    expect(store.getState().game.active).toBe('Aster');
    expect(store.getState().game.sessions.Bram).toBeUndefined();
  });
});

describe('leaving the world (#5831)', () => {
  // Regression for #5831: the tab keeps its character, so nothing is asked again.
  it('asks nothing again, as the tab has not changed its character', async () => {
    await playAster();
    await pause(40);
    fromHere();

    act(() => {
      store.dispatch(resetGame());
    });
    // The account is read again, as "Disconnect Character" does, and it has news.
    roster = [ASTER, BRAM, entry(3, 44, 'Cato')];
    await act(() => queryClient.refetchQueries({ queryKey: ['account'] }));
    await pause(60);

    expect(asked).toEqual([]);
  });
});

describe('a reload of a tab whose character is not the saved one (#5844)', () => {
  async function reload() {
    writeTabIdentity(ASTER);
    unread = 'pending';
    renderPage(<GamePage />);
    await waitFor(() => expect(log).toContain('socket'), { timeout: 3000 });
  }

  it('saves the choice of the tab before the socket opens', async () => {
    saved = BRAM;
    await reload();
    expect(log).toEqual(['save 1', 'saved 1', 'socket']);
  });

  it('connects all the same when the save fails', async () => {
    saved = BRAM;
    selectAnswer = 'fails';
    await reload();
    expect(log).toEqual(['save 1', 'socket']);
  });

  it('saves again when the account was read too long ago to trust', async () => {
    writeTabIdentity(ASTER);
    function LaterGamePage() {
      const [open, setOpen] = useState(false);
      return open ? <GamePage /> : <button onClick={() => setOpen(true)}>Enter the world</button>;
    }
    unread = 'pending';
    renderPage(<LaterGamePage />);
    await waitFor(() => expect(store.getState().game.active).toBe('Aster'));
    // Another tab takes up Bram, and this one has not heard.
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(Date.now() + 60_000);
    saved = BRAM;

    await userEvent.click(screen.getByRole('button', { name: 'Enter the world' }));
    await waitFor(() => expect(log).toContain('socket'));
    vi.useRealTimers();

    expect(log).toEqual(['save 1', 'saved 1', 'socket']);
  });

  it('sends no save when the character is the saved one already', async () => {
    await reload();
    expect(log).toEqual(['socket']);
  });
});

describe('the Reconnect buttons of the game page (#5844)', () => {
  it.each([0, 1])('saves the choice before the socket (button %i)', async (index) => {
    writeTabIdentity(ASTER);
    unread = 'pending';
    renderPage(<GamePage />);
    await waitFor(() => expect(log).toContain('socket'), { timeout: 3000 });
    const first = FakeSocket.instances[0];
    act(() => first.open());
    act(() => first.drop());
    saved = BRAM;
    fromHere();

    const buttons = await screen.findAllByRole('button', { name: 'Reconnect' });
    expect(buttons).toHaveLength(2);
    await userEvent.click(buttons[index]);
    await waitFor(() => expect(log).toContain('socket'));

    expect(log).toEqual(['save 1', 'saved 1', 'socket']);
  });
});

describe('every button that asks for a connection, on a socket that is still open', () => {
  // Regression for buttons that did nothing while the old socket was open and never
  // entered, as after a refusal or a silent server: `connect` leaves an open socket alone.

  /** The game page on Aster, whose socket is open and refused. */
  async function refusedOnTheGamePage(): Promise<FakeSocket> {
    writeTabIdentity(ASTER);
    unread = 'pending';
    renderPage(<GamePage />);
    await waitFor(() => expect(log).toContain('socket'), { timeout: 3000 });
    const first = FakeSocket.instances[0];
    act(() => first.open());
    act(() => first.push('command_error', { command: 'puppet', error: 'Not yet.' }));
    return first;
  }

  /** Whether one more socket opened once `press` ran. */
  async function expectANewSocket(press: () => Promise<void>) {
    const before = FakeSocket.instances.length;
    await press();
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(before + 1));
  }

  it.each([0, 1])('Reconnect above the story and beside the room (button %i)', async (index) => {
    await refusedOnTheGamePage();
    const buttons = await screen.findAllByRole('button', { name: 'Reconnect' });
    expect(buttons).toHaveLength(2);

    await expectANewSocket(() => userEvent.click(buttons[index]));
  });

  it('Try again in the middle of the page', async () => {
    await refusedOnTheGamePage();
    const button = await screen.findByRole('button', { name: 'Try again' });

    await expectANewSocket(() => userEvent.click(button));
  });

  it('Try again for a character who had entered', async () => {
    writeTabIdentity(ASTER);
    unread = 'pending';
    renderPage(<GamePage />);
    await waitFor(() => expect(log).toContain('socket'), { timeout: 3000 });
    const first = FakeSocket.instances[0];
    act(() => first.open());
    act(() => {
      first.push('room_state', {
        character_name: 'Aster',
        room: { dbref: '#5', name: 'Hall', description: '' },
        characters: [],
        objects: [],
        exits: [],
        scene: null,
      });
      first.push('puppet_changed', { character_name: 'Aster' });
    });
    await waitFor(() => expect(store.getState().game.sessions.Aster.isConnected).toBe(true));
    act(() => first.push('command_error', { command: 'puppet', error: 'Not yet.' }));
    const button = await screen.findByRole('button', { name: 'Try again' });

    await expectANewSocket(() => userEvent.click(button));
  });

  it("the character's own picture at the top", async () => {
    await refusedOnTheGamePage();

    await expectANewSocket(() => userEvent.click(screen.getByTitle('Connect as Aster')));
  });

  /** The game page on Aster, with Bram's socket open and never entered. */
  async function bramUnenteredOnTheGamePage() {
    await refusedOnTheGamePage();
    await enter('Bram');
    act(() => {
      store.dispatch({ type: 'game/setActiveSession', payload: 'Aster' });
    });
  }

  it("another character's picture at the top", async () => {
    await bramUnenteredOnTheGamePage();

    await expectANewSocket(() => userEvent.click(screen.getByTitle('Switch to Bram')));
  });

  it("another character's tab above the story", async () => {
    await bramUnenteredOnTheGamePage();

    await expectANewSocket(() => userEvent.click(screen.getByRole('button', { name: 'Bram' })));
  });

  it('View on a consent request', async () => {
    consent = { id: noticeId };
    await playAster();
    await enter('Bram');

    await expectANewSocket(() => pressNotice('View'));
  });

  it('View on a trade offer', async () => {
    await playAster();
    const bram = await enter('Bram');
    act(() => {
      store.dispatch({ type: 'game/setActiveSession', payload: 'Aster' });
    });
    act(() =>
      bram.push('trade_state', { session_id: noticeId, status: 'proposed', offered_by: 'Owl Mask' })
    );

    await expectANewSocket(() => pressNotice('View'));
  });

  it('Switch on a whisper', async () => {
    await playAster();
    const bram = await enter('Bram');
    act(() => {
      store.dispatch({ type: 'game/setActiveSession', payload: 'Aster' });
    });
    act(() =>
      bram.push('interaction', {
        id: noticeId,
        persona: { id: 999, name: 'Rivalis', thumbnail_url: '' },
        content: 'psst',
        mode: 'whisper',
        timestamp: '2026-12-25T00:00:00Z',
        scene_id: null,
        place_id: null,
        place_name: null,
        receiver_persona_ids: [BRAM.primary_persona_id],
        target_persona_ids: [],
      })
    );

    await expectANewSocket(() => pressNotice('Switch'));
  });
});

describe('an automatic reconnect (#5844)', () => {
  afterEach(async () => {
    // Let the save land and the account be read again.
    await act(() => vi.advanceTimersByTimeAsync(200));
    vi.useRealTimers();
  });

  /** Aster's tab drops its socket after another tab has made Bram the saved character. */
  async function dropAster() {
    renderPage(null);
    const first = await enter('Aster');
    saved = BRAM;
    fromHere();
    vi.useFakeTimers();
    act(() => first.drop());
    await act(() => vi.advanceTimersByTimeAsync(1000));
  }

  it('saves the choice of the tab before the socket opens', async () => {
    await dropAster();
    await act(() => vi.advanceTimersByTimeAsync(100));
    expect(log).toEqual(['save 1', 'saved 1', 'socket']);
  });

  it('connects all the same when the save fails', async () => {
    selectAnswer = 'fails';
    await dropAster();
    await act(() => vi.advanceTimersByTimeAsync(100));
    expect(log).toEqual(['save 1', 'socket']);
  });

  it('gives up on a save that hangs and connects', async () => {
    selectAnswer = 'hangs';
    await dropAster();
    expect(log).toEqual(['save 1']);
    await act(() => vi.advanceTimersByTimeAsync(3000));
    expect(log).toEqual(['save 1', 'socket']);
  });

  it('keeps the session of a character still saving when another one leaves', async () => {
    renderPage(null);
    const bram = await enter('Bram');
    await enter('Aster');
    saved = ASTER;
    selectAnswer = 'hangs';
    fromHere();
    vi.useFakeTimers();
    act(() => bram.drop());
    await act(() => vi.advanceTimersByTimeAsync(1000));
    act(() => socket.disconnect('Aster'));
    await act(() => vi.advanceTimersByTimeAsync(3000));

    expect(log).toEqual(['save 2', 'socket']);
    expect(store.getState().game.sessions.Bram).toBeDefined();
  });

  it('opens no socket for a character who left while the save was out', async () => {
    selectAnswer = 'hangs';
    await dropAster();
    act(() => socket.disconnect('Aster'));
    await act(() => vi.advanceTimersByTimeAsync(5000));
    expect(log).toEqual(['save 1']);
  });

  it("shows its own room when the server logs it in on the other tab's character first", async () => {
    await dropAster();
    await act(() => vi.advanceTimersByTimeAsync(100));
    // The other tab saved Bram between this tab's save and its socket.
    const next = FakeSocket.instances.at(-1)!;
    act(() => next.open());
    const room = (character: string, name: string) => ({
      character_name: character,
      room: { dbref: '#5', name, description: '' },
      characters: [],
      objects: [],
      exits: [],
      state_epoch: 'e',
      state_sequence: character === 'Bram' ? 9 : 1,
      scene: null,
    });
    act(() => next.push('room_state', room('Bram', "Bram's cellar")));
    act(() => next.push('room_state', room('Aster', "Aster's hall")));

    expect(store.getState().game.sessions.Aster.room?.name).toBe("Aster's hall");
    expect(log).toContain('puppet Aster');

    // The server may still list this socket under Bram and send it Bram's next room.
    act(() => next.push('room_state', { ...room('Bram', "Bram's cellar"), state_sequence: 10 }));
    expect(store.getState().game.sessions.Aster.room?.name).toBe("Aster's hall");

    // A character renamed while played is not another of the account's characters.
    act(() => next.push('room_state', { ...room('Astrid', 'The new hall'), state_sequence: 11 }));
    expect(store.getState().game.sessions.Aster.room?.name).toBe('The new hall');
  });
});

describe('the composer after the tab changes its character', () => {
  // Regression for a line written as Bram that went to Aster's companion: the composer kept
  // what Aster had picked, and Bram, who has no companion, had no control to put it back.
  it('writes as the new character, not as the companion of the one before', async () => {
    const emotes: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = new URL(String(input)).pathname;
        if (path.endsWith('/emote/')) {
          emotes.push(path);
          return new Response('{}', { status: 404 });
        }
        if (path !== '/api/companions/companions/') return server(input, init);
        const mine = new Headers(init?.headers).get('X-Character-ID') === '42';
        const fenwick = { id: 9, name: 'Fenwick', archetype: { id: 1, name: 'Fox' } };
        return json({ results: mine ? [{ ...fenwick, is_present: true }] : [] });
      })
    );
    unread = 'pending';
    const sent: unknown[][] = [];
    async function arrive(name: string) {
      const opened = FakeSocket.instances.at(-1)!;
      const send = opened.send.bind(opened);
      opened.send = (data) => {
        sent.push([name, ...JSON.parse(data)]);
        send(data);
      };
      await act(async () => opened.open());
      act(() => opened.push('puppet_changed', { character_name: name }));
      act(() =>
        opened.push('room_state', {
          character_name: name,
          room: { dbref: '#5', id: 5, name: 'The hall', description: '' },
          characters: [],
          objects: [],
          exits: [],
          state_epoch: 'e',
          state_sequence: 1,
          scene: null,
        })
      );
      await waitFor(() => expect(store.getState().game.sessions[name].isConnected).toBe(true));
    }

    writeTabIdentity(ASTER);
    renderPage(<GamePage />);
    await waitFor(() => expect(log).toContain('socket'), { timeout: 3000 });
    await arrive('Aster');
    await userEvent.click(await screen.findByTestId('companion-selector-trigger'));
    await userEvent.click(await screen.findByText('Fenwick'));

    fromHere();
    await act(() => store.dispatch(switchTabCharacter(BRAM, socket.connect)));
    await waitFor(() => expect(log).toContain('socket'));
    await arrive('Bram');
    await waitFor(() =>
      expect(screen.queryByTestId('companion-selector-trigger')).not.toBeInTheDocument()
    );
    const box = screen.getAllByRole('textbox').find((each) => each.tagName === 'TEXTAREA')!;
    await userEvent.type(box, 'bows.{Enter}');

    expect(emotes).toEqual([]);
    expect(sent.filter(([, type]) => type === 'execute_action')).toEqual([
      [
        'Bram',
        'execute_action',
        [],
        { action: 'pose', kwargs: expect.objectContaining({ text: 'bows.' }) },
      ],
    ]);
  });
});

// Regression for a pressed Reconnect that waited without a limit on a save that hangs.
describe('a pressed Reconnect', () => {
  it('connects although the save of the character hangs', async () => {
    selectAnswer = 'hangs';
    queryClient.setQueryData(['my-roster-entries'], roster);
    renderPage(<RoomPanel character="Bram" room={null} scene={null} />);
    await waitFor(() => expect(store.getState().auth.account).not.toBeNull());
    act(() => {
      store.dispatch(startSession('Bram'));
    });
    fromHere();

    await userEvent.click(screen.getByRole('button', { name: 'Reconnect' }));

    await waitFor(() => expect(log).toEqual(['save 2', 'socket']), { timeout: 4000 });
  });
});
