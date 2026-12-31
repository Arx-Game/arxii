import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// No existing test file/harness covered useGameSocket.ts before this task (verified:
// no useGameSocket.test.ts existed, and the only other test that touches this hook,
// game/GamePage.test.tsx, mocks the whole hook away rather than exercising it). This
// harness follows the vi.hoisted + per-module vi.mock convention already used for
// hooks with the same dependency shape (e.g.
// scenes/components/ConsentAttentionNotifier.test.tsx's `@/store/hooks` /
// `react-router-dom` mocks) and adds a minimal mock WebSocket to drive the
// connect/close/message lifecycle useGameSocket.ts actually listens for.

const { mockDispatch, mockNavigate, myCharacters } = vi.hoisted(() => ({
  mockDispatch: vi.fn(),
  mockNavigate: vi.fn(),
  myCharacters: [{ id: 42, name: 'Reconcile-One' }],
}));

vi.mock('@/store/hooks', () => ({
  useAppDispatch: () => mockDispatch,
  useAppSelector: (selector: (state: unknown) => unknown) =>
    selector({
      auth: {
        account: {
          id: 1,
          username: 'tester',
          available_characters: myCharacters,
        },
      },
    }),
}));

vi.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate,
}));

vi.mock('@/config', () => ({
  getWebSocketUrl: () => 'ws://test.invalid/ws/game/',
}));

vi.mock('@/evennia_replacements/api', () => ({
  fetchAccount: vi.fn(),
}));

vi.mock('@/queryClient', () => ({
  queryClient: {
    cancelQueries: vi.fn(() => Promise.resolve()),
    invalidateQueries: vi.fn(() => Promise.resolve()),
  },
}));

const { mockFetchPoseSubmission } = vi.hoisted(() => ({
  mockFetchPoseSubmission: vi.fn(),
}));

vi.mock('@/scenes/queries', () => ({
  fetchPoseSubmission: mockFetchPoseSubmission,
}));

const { mockToast } = vi.hoisted(() => ({
  mockToast: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() }),
}));

vi.mock('sonner', () => ({
  toast: mockToast,
}));

// The `commands` frame's handler writes to the app store; these tests only pin
// what the socket hands it (#4346).
const { mockHandleCommandPayload } = vi.hoisted(() => ({
  mockHandleCommandPayload: vi.fn(),
}));

vi.mock('./handleCommandPayload', () => ({
  handleCommandPayload: mockHandleCommandPayload,
}));

import {
  PAGE_RESUME_CLOSE_CODE,
  useGameSocket,
  __resetGameSocketModuleStateForTests,
} from './useGameSocket';
import { queryClient } from '@/queryClient';
import { draftStorageKey, type Draft } from '@/game/useDraftStore';
import { QueryClient } from '@tanstack/react-query';
import { sceneFeedQueryKey } from '@/scenes/sceneFeedCache';
import { recordedUnknownFrames, __resetUnknownFramesForTests } from './unknownFrames';

type Listener = (event: unknown) => void;

/**
 * Minimal mock WebSocket: enough of the constructor/addEventListener/send
 * surface for useGameSocket.ts's connect() to drive, plus a `dispatch` helper
 * tests use to simulate the server pushing open/close/message frames. Kept in
 * this file (rather than a shared fixture) since this is the first test to
 * exercise useGameSocket.ts directly.
 */
class MockWebSocket {
  static instances: MockWebSocket[] = [];
  readyState = 0;
  url: string;
  sent: string[] = [];
  private listeners: Record<string, Listener[]> = {};

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instances.push(this);
  }

  addEventListener(type: string, callback: Listener): void {
    (this.listeners[type] ??= []).push(callback);
  }

  send(data: string): void {
    this.sent.push(data);
  }

  /** Records the caller's intent only; a test dispatches the resulting
   * `close` event itself, the way a real socket fires it asynchronously.
   *
   * Rejects a close code the way a browser does: anything other than 1000 or
   * 3000-4999 throws `InvalidAccessError` and leaves the socket open. A mock
   * that accepted any code hid #4026, where `close(1001)` threw inside a
   * try/catch and every wake resume leaked a live socket. A reason longer
   * than 123 UTF-8 bytes throws `SyntaxError`, as it does in a browser.
   * `failClose` makes a test's socket throw on close whatever it is given. */
  closed = false;
  closeCode: number | undefined;
  failClose = false;
  close(code?: number, reason?: string): void {
    if (code !== undefined && code !== 1000 && (code < 3000 || code > 4999)) {
      throw new DOMException(
        `Failed to execute 'close' on 'WebSocket': The close code must be either 1000, ` +
          `or between 3000 and 4999. ${code} is neither.`,
        'InvalidAccessError'
      );
    }
    if (reason !== undefined && new TextEncoder().encode(reason).length > 123) {
      throw new DOMException(
        "Failed to execute 'close' on 'WebSocket': The close reason must not be greater " +
          'than 123 UTF-8 bytes.',
        'SyntaxError'
      );
    }
    if (this.failClose) {
      throw new DOMException('close failed', 'InvalidStateError');
    }
    this.closed = true;
    this.closeCode = code;
  }

  dispatch(type: string, event: unknown = {}): void {
    (this.listeners[type] ?? []).forEach((callback) => callback(event));
  }
}

/** Seeds a `pending`/`unknown` draft directly in sessionStorage, the format
 * `reconcileStoredDrafts` (useGameSocket.ts's reconnect-open handler) scans. */
function seedStoredDraft(overrides: Partial<Draft> & { clientRequestId: string }): void {
  const key = draftStorageKey({ accountId: 1, personaId: 7, conversationKey: 'room:1' });
  const draft: Draft = {
    content: 'Silas waves.',
    languageId: null,
    recipients: [],
    replyTo: null,
    companion: false,
    attachment: null,
    status: 'pending',
    rejectionReason: null,
    mode: null,
    ...overrides,
  };
  sessionStorage.setItem(key, JSON.stringify(draft));
}

describe('useGameSocket connection generation', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    // useGameSocket.ts keeps its connection bookkeeping (sockets, reconnect
    // attempts/timers, generations) at module scope, not per-hook-instance -
    // without this, a socket or pending reconnect timer left over from a
    // previous test case would silently leak into the next one.
    __resetGameSocketModuleStateForTests();
    sessionStorage.clear();
    mockFetchPoseSubmission.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('increments the generation number on each connect() for the same character', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Gen-One';

    await act(async () => {
      await result.current.connect(character);
    });
    expect(result.current.currentGeneration(character)).toBe(1);

    const firstSocket = MockWebSocket.instances[0];
    // Explicit (normal) disconnect frees the character for a fresh connect().
    act(() => {
      firstSocket.dispatch('close', { code: 1000 });
    });

    await act(async () => {
      await result.current.connect(character);
    });
    expect(result.current.currentGeneration(character)).toBe(2);
    expect(MockWebSocket.instances).toHaveLength(2);
  });

  it('discards a message delivered on a connection superseded by a reconnect', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Gen-Two';

    await act(async () => {
      await result.current.connect(character);
    });
    expect(result.current.currentGeneration(character)).toBe(1);
    const staleSocket = MockWebSocket.instances[0];

    // Abnormal close (not code 1000) triggers the automatic-reconnect path.
    act(() => {
      staleSocket.dispatch('close', { code: 1006 });
    });

    // First backoff delay is 1000ms; advancing past it fires the reconnect's
    // connect() call, which (since the mocked account is already present)
    // runs synchronously through to creating the new socket.
    act(() => {
      vi.advanceTimersByTime(1000);
    });

    expect(result.current.currentGeneration(character)).toBe(2);
    expect(MockWebSocket.instances).toHaveLength(2);

    const dispatchCallsBeforeStaleMessage = mockDispatch.mock.calls.length;

    // A message arrives late on the now-superseded first socket - it must be
    // discarded before it reaches any state update (e.g. addSessionMessage).
    act(() => {
      staleSocket.dispatch('message', { data: JSON.stringify(['text', ['hi'], {}]) });
    });

    expect(mockDispatch.mock.calls.length).toBe(dispatchCallsBeforeStaleMessage);
  });
});

describe('useGameSocket wake resume (#3933)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    __resetGameSocketModuleStateForTests();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('replaces a stale suspended socket and ignores its late close event', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Wake-Resume';

    await act(async () => {
      await result.current.connect(character);
    });
    const staleSocket = MockWebSocket.instances[0];

    act(() => {
      result.current.resume(character);
    });

    // The replaced socket really closes (#4026): with a code the browser
    // rejects, close() throws and the socket stays open behind the new one.
    expect(staleSocket.closed).toBe(true);
    expect(staleSocket.closeCode).toBe(PAGE_RESUME_CLOSE_CODE);
    expect(MockWebSocket.instances).toHaveLength(2);
    expect(MockWebSocket.instances.filter((socket) => !socket.closed)).toHaveLength(1);
    expect(mockDispatch).toHaveBeenCalledWith({
      type: 'game/setSessionConnectionStatus',
      payload: { character, status: false },
    });
    expect(mockDispatch).toHaveBeenCalledWith({
      type: 'game/setSessionLifecycle',
      payload: { character, lifecycleState: 'reconnecting' },
    });

    act(() => {
      staleSocket.dispatch('close', { code: PAGE_RESUME_CLOSE_CODE });
    });
    expect(mockDispatch).not.toHaveBeenCalledWith({ type: 'game/resetGame', payload: undefined });
  });

  it('replaces the socket when a line it sent is never answered', async () => {
    // Regression for a composer left on "Sending..." when the server restarted under a send.
    const { result } = renderHook(() => useGameSocket());
    const character = 'Unanswered';
    await act(async () => {
      await result.current.connect(character);
    });
    const socket = MockWebSocket.instances[0];
    act(() => {
      socket.dispatch('open');
      socket.readyState = WebSocket.OPEN;
      result.current.executeAction(character, 'say', { client_request_id: 'answered' });
      socket.dispatch('message', {
        data: JSON.stringify([
          'action_result',
          [],
          { success: true, message: null, data: null, client_request_id: 'answered' },
        ]),
      });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(20_000);
    });
    expect(socket.closed).toBe(false);

    act(() => result.current.executeAction(character, 'say', { client_request_id: 'lost' }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(20_000);
    });
    expect(socket.closed).toBe(true);
    expect(MockWebSocket.instances).toHaveLength(2);
  });

  // Regression for #5995. A reloaded Wardrobe page did nothing on Wear and said nothing, and a
  // reloaded scene page dropped a typed line.
  it.each<[string, (socket: ReturnType<typeof useGameSocket>) => boolean]>([
    ['an action', (socket) => socket.executeAction('Never-Connected', 'equip', { target_id: 1 })],
    ['a typed line', (socket) => socket.send('Never-Connected', 'look')],
    ['a staff command', (socket) => socket.sendConsole('Never-Connected', '@dig East')],
  ])('says to enter the world first when %s has no connection', (_what, attempt) => {
    const { result } = renderHook(() => useGameSocket());
    mockToast.error.mockClear();

    let sent = true;
    act(() => {
      sent = attempt(result.current);
    });

    expect(sent).toBe(false);
    expect(mockToast.error).toHaveBeenCalledWith('You must enter or return to the world first.', {
      id: 'not-in-world',
    });
  });

  it('reads the inventory again when a line about an item arrives', async () => {
    // Regression for #5995. An open Items panel did not show what a GM had given.
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Given-To');
    });
    const socket = MockWebSocket.instances[0];
    act(() => {
      socket.dispatch('open');
      socket.dispatch('message', {
        data: JSON.stringify([
          'text',
          ['You have a new item: Ring.'],
          { type: 'narrative', category: 'system', inventory_changed: true },
        ]),
      });
    });

    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({ queryKey: ['inventory'] });
  });

  it('still replaces the socket, and reports it, when close() throws', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const { result } = renderHook(() => useGameSocket());
    const character = 'Wake-Resume-Throw';

    await act(async () => {
      await result.current.connect(character);
    });
    const staleSocket = MockWebSocket.instances[0];
    staleSocket.failClose = true;

    act(() => {
      result.current.resume(character);
    });

    expect(MockWebSocket.instances).toHaveLength(2);
    expect(warn).toHaveBeenCalledWith(
      '[socket] wake resume could not close the replaced socket',
      expect.any(DOMException)
    );
    warn.mockRestore();
  });
});

/** Resolves/rejects on demand — lets a test hold a lookup call open mid-flight. */
function createDeferred<T>(): { promise: Promise<T>; resolve: (value: T) => void } {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

/**
 * How many `game/setSessionConnectionStatus` actions with `status: true`
 * `mockDispatch` has seen so far — the abnormal-close path also dispatches
 * this action type (with `status: false`), so the payload must be checked
 * too, not just the action type.
 */
function readyDispatchCount(): number {
  return mockDispatch.mock.calls.filter(([action]) => {
    const typed = action as { type?: string; payload?: { status?: boolean } };
    return typed?.type === 'game/setSessionConnectionStatus' && typed.payload?.status === true;
  }).length;
}

/** Delivers the protocol milestones required before a socket is application-ready. */
function dispatchReadiness(socket: MockWebSocket, character: string): void {
  socket.dispatch('message', {
    data: JSON.stringify([
      'puppet_changed',
      [],
      { session_id: 1, character_id: 42, character_name: character },
    ]),
  });
  socket.dispatch('message', {
    data: JSON.stringify([
      'room_state',
      [],
      {
        room: { dbref: '#1', name: 'The Room' },
        characters: [],
        objects: [],
        exits: [],
      },
    ]),
  });
}

describe('useGameSocket reconnect reconciliation ordering (#3760 Task 12)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    __resetGameSocketModuleStateForTests();
    sessionStorage.clear();
    mockFetchPoseSubmission.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('marks only the socket actor target menus stale when an action result arrives', async () => {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Reconcile-One');
    });
    const socket = MockWebSocket.instances[0];

    act(() => {
      socket.dispatch('message', {
        data: JSON.stringify(['action_result', [], { success: false, message: 'No.' }]),
      });
    });

    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
      queryKey: ['target-menu', 'account-1', 42],
      refetchType: 'none',
    });
  });

  it('reauthorizes (re-puppets) immediately, then reconciles a stranded draft, and only then flips ready / invalidates the room-snapshot query', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Reconcile-One';
    seedStoredDraft({ clientRequestId: 'req-1', status: 'pending', content: 'Silas waves.' });

    const deferred = createDeferred<{ interaction_id: number; replayed: boolean } | null>();
    mockFetchPoseSubmission.mockReturnValueOnce(deferred.promise);

    await act(async () => {
      await result.current.connect(character);
    });
    const socket = MockWebSocket.instances[0];

    act(() => {
      socket.dispatch('open');
    });

    // Reauthorize: the puppet frame is sent immediately, before reconciliation
    // is even asked to start.
    expect(socket.sent).toHaveLength(1);
    expect(JSON.parse(socket.sent[0])).toEqual(['puppet', [], { character }]);
    dispatchReadiness(socket, character);
    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
      queryKey: ['target-menu', 'account-1', 42],
      refetchType: 'none',
    });

    // Reconcile: the lookup for the stranded draft has been dispatched...
    expect(mockFetchPoseSubmission).toHaveBeenCalledWith('req-1');
    // ...but it hasn't resolved yet, so readiness must not have flipped and
    // the feed query must not have been invalidated. The accepted room snapshot
    // already marked this actor's target menu stale without refetching it.
    expect(readyDispatchCount()).toBe(0);
    expect(queryClient.invalidateQueries).not.toHaveBeenCalledWith({
      queryKey: ['scene-interactions'],
    });
    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
      queryKey: ['target-menu', 'account-1', 42],
      refetchType: 'none',
    });

    // The lookup resolves: the send had actually landed.
    await act(async () => {
      deferred.resolve({ interaction_id: 42, replayed: false });
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
    });

    // Only now does readiness flip and the feed get invalidated.
    expect(readyDispatchCount()).toBe(1);
    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
      queryKey: ['scene-interactions'],
    });
    // Channel messages pushed while the socket was down are fetched again.
    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({ queryKey: ['channels'] });

    // The stranded draft was reconciled (cleared) since the lookup found it.
    const stored = sessionStorage.getItem(
      draftStorageKey({ accountId: 1, personaId: 7, conversationKey: 'room:1' })
    );
    expect(stored && (JSON.parse(stored) as Draft).status).toBe('clean');
  });

  it('discards a reauthorization/reconciliation that completes after this generation has been superseded by a fresh reconnect', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Reconcile-Two';
    seedStoredDraft({ clientRequestId: 'req-stale', status: 'unknown', content: 'Silas waves.' });

    const staleDeferred = createDeferred<{ interaction_id: number; replayed: boolean } | null>();
    // First lookup call (generation 1, slow) hangs; second call (generation
    // 2's own reconciliation of the same still-pending stored draft)
    // resolves immediately so generation 2 can reach Ready.
    mockFetchPoseSubmission.mockReturnValueOnce(staleDeferred.promise).mockResolvedValueOnce(null);

    await act(async () => {
      await result.current.connect(character);
    });
    const staleSocket = MockWebSocket.instances[0];
    expect(result.current.currentGeneration(character)).toBe(1);

    act(() => {
      staleSocket.dispatch('open');
    });
    expect(mockFetchPoseSubmission).toHaveBeenCalledTimes(1);
    expect(readyDispatchCount()).toBe(0);

    // Generation 1's connection drops abnormally before its reconciliation
    // resolves, and the automatic reconnect supersedes it.
    act(() => {
      staleSocket.dispatch('close', { code: 1006 });
    });
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(result.current.currentGeneration(character)).toBe(2);
    const freshSocket = MockWebSocket.instances[1];

    act(() => {
      freshSocket.dispatch('open');
    });
    dispatchReadiness(freshSocket, character);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
    });

    // Generation 2 reconciled (its own lookup resolved immediately) and
    // reached Ready.
    expect(readyDispatchCount()).toBe(1);
    const invalidateCallsAfterGenTwo = (queryClient.invalidateQueries as ReturnType<typeof vi.fn>)
      .mock.calls.length;
    expect(invalidateCallsAfterGenTwo).toBeGreaterThan(0);

    // Generation 1's stale reauthorization/reconciliation finally resolves —
    // it must be discarded, not flip readiness again.
    await act(async () => {
      staleDeferred.resolve({ interaction_id: 1, replayed: false });
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(readyDispatchCount()).toBe(1);
    expect((queryClient.invalidateQueries as ReturnType<typeof vi.fn>).mock.calls.length).toBe(
      invalidateCallsAfterGenTwo
    );
  });
});

describe('useGameSocket disconnect (#3818 "Leave the world")', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    __resetGameSocketModuleStateForTests();
    sessionStorage.clear();
    mockFetchPoseSubmission.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('closes only that character, forgets its session, and never reconnects it', async () => {
    const { result } = renderHook(() => useGameSocket());

    await act(async () => {
      await result.current.connect('Aria');
      await result.current.connect('Bram');
    });
    const [ariaSocket, bramSocket] = MockWebSocket.instances;

    act(() => {
      result.current.disconnect('Aria');
    });

    expect(ariaSocket.closed).toBe(true);
    expect(bramSocket.closed).toBe(false);
    expect(mockDispatch).toHaveBeenCalledWith({ type: 'game/endSession', payload: 'Aria' });

    // Even an abnormal-looking close is local because disconnect() marked the
    // socket before calling close(); Bram is still in the world, and Aria is
    // never resurrected.
    act(() => {
      ariaSocket.dispatch('close', { code: 1006 });
    });
    expect(mockDispatch).not.toHaveBeenCalledWith({ type: 'game/resetGame', payload: undefined });
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(MockWebSocket.instances).toHaveLength(2);
  });

  it('cancels a pending reconnect for that character', async () => {
    const { result } = renderHook(() => useGameSocket());

    await act(async () => {
      await result.current.connect('Aria');
    });
    const ariaSocket = MockWebSocket.instances[0];
    // An abnormal close arms the backoff reconnect...
    act(() => {
      ariaSocket.dispatch('close', { code: 1006 });
    });

    // ...which leaving the world on purpose must cancel.
    act(() => {
      result.current.disconnect('Aria');
    });
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(MockWebSocket.instances).toHaveLength(1);
  });
});

describe('useGameSocket sessions the server ends on purpose', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    __resetGameSocketModuleStateForTests();
    sessionStorage.clear();
    mockFetchPoseSubmission.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  // The server closes the socket for a typed `quit`, and for a staff `boot` or
  // `ban` (#5679), with code 1000 and the command's own reason. The code alone is
  // a remote close like any other (#4007 reconnects those); the reason is the
  // server saying it meant to end the session.
  it.each(['quit', 'quit/all', 'boot', 'boot/sid', 'ban'])(
    'a close the server gives the reason %s for leaves the world and never reconnects',
    async (reason) => {
      const { result } = renderHook(() => useGameSocket());
      await act(async () => {
        await result.current.connect('Aria');
      });
      const socket = MockWebSocket.instances[0];

      act(() => {
        socket.dispatch('close', { code: 1000, reason });
      });

      expect(mockDispatch).toHaveBeenCalledWith({ type: 'game/endSession', payload: 'Aria' });
      expect(mockDispatch).toHaveBeenCalledWith({ type: 'game/resetGame', payload: undefined });
      expect(mockDispatch).not.toHaveBeenCalledWith({
        type: 'game/setSessionLifecycle',
        payload: { character: 'Aria', lifecycleState: 'reconnecting' },
      });
      expect(queryClient.invalidateQueries).toHaveBeenCalledWith({ queryKey: ['account'] });
      expect(mockNavigate).toHaveBeenCalledWith('/');

      act(() => {
        vi.advanceTimersByTime(60_000);
      });
      expect(MockWebSocket.instances).toHaveLength(1);
    }
  );

  it('leaves another character in the world', async () => {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
      await result.current.connect('Bram');
    });
    const [ariaSocket] = MockWebSocket.instances;

    act(() => {
      ariaSocket.dispatch('close', { code: 1000, reason: 'quit' });
    });

    expect(mockDispatch).toHaveBeenCalledWith({ type: 'game/endSession', payload: 'Aria' });
    expect(mockDispatch).not.toHaveBeenCalledWith({ type: 'game/endSession', payload: 'Bram' });
    expect(mockDispatch).not.toHaveBeenCalledWith({ type: 'game/resetGame', payload: undefined });
  });

  // Regression for #5844: ending Aria from another tab took this one, on Bram, to the Hall.
  it.each([
    ['Bram', false],
    ['Aria', true],
  ])('with %s on the screen, the end of Aria opens the Hall: %s', async (shown, opensHall) => {
    mockDispatch.mockImplementation((action) =>
      typeof action === 'function'
        ? action(mockDispatch, () => ({ game: { active: shown } }))
        : action
    );
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
      await result.current.connect('Bram');
    });

    act(() => {
      MockWebSocket.instances[0].dispatch('close', { code: 1000, reason: 'boot/sid' });
    });

    expect(mockDispatch).toHaveBeenCalledWith({ type: 'game/endSession', payload: 'Aria' });
    expect(mockNavigate.mock.calls).toEqual(opensHall ? [['/']] : []);
    mockDispatch.mockReset();
  });

  // Regression for #5679: the dropped socket's retry carried a booted player back in.
  it('a boot also stops a character whose own socket was waiting to reconnect', async () => {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
      await result.current.connect('Bram');
    });
    const [ariaSocket, bramSocket] = MockWebSocket.instances;

    act(() => {
      bramSocket.dispatch('close', { code: 1006, reason: '' });
      ariaSocket.dispatch('close', { code: 1000, reason: 'boot' });
      vi.advanceTimersByTime(60_000);
    });

    expect(MockWebSocket.instances).toHaveLength(2);
    expect(mockDispatch).toHaveBeenCalledWith({ type: 'game/endSession', payload: 'Bram' });
  });

  // Regression for #5679: the server had no session to end for a socket still opening.
  it('a boot also closes the socket of another character that has just come back', async () => {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
      await result.current.connect('Bram');
    });
    const [ariaSocket, bramSocket] = MockWebSocket.instances;
    const closeBram = vi.spyOn(bramSocket, 'close');

    act(() => {
      ariaSocket.dispatch('close', { code: 1000, reason: 'boot' });
    });

    expect(closeBram).toHaveBeenCalled();
    expect(mockDispatch).toHaveBeenCalledWith({ type: 'game/endSession', payload: 'Bram' });
  });

  it('a boot of one session leaves another character waiting to reconnect', async () => {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
      await result.current.connect('Bram');
    });
    const [ariaSocket, bramSocket] = MockWebSocket.instances;

    act(() => {
      bramSocket.dispatch('close', { code: 1006, reason: '' });
      ariaSocket.dispatch('close', { code: 1000, reason: 'boot/sid' });
    });
    await act(async () => {
      vi.advanceTimersByTime(1_500);
    });

    expect(MockWebSocket.instances).toHaveLength(3);
  });

  it('still reconnects a normal close that carries any other reason', async () => {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
    });

    act(() => {
      MockWebSocket.instances[0].dispatch('close', { code: 1000, reason: 'idle timeout' });
      vi.advanceTimersByTime(1000);
    });

    expect(MockWebSocket.instances).toHaveLength(2);
    expect(mockNavigate).not.toHaveBeenCalled();
  });
});

describe('useGameSocket remote close recovery (#4007)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    __resetGameSocketModuleStateForTests();
    sessionStorage.clear();
    mockFetchPoseSubmission.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it.each([1000, 1001, 1006])('reconnects a remote close code %s', async (code) => {
    const { result } = renderHook(() => useGameSocket());
    const character = `Remote-${code}`;
    await act(async () => {
      await result.current.connect(character);
    });
    const socket = MockWebSocket.instances[0];

    act(() => {
      socket.dispatch('close', { code });
    });
    expect(MockWebSocket.instances).toHaveLength(1);

    act(() => {
      vi.advanceTimersByTime(999);
    });
    expect(MockWebSocket.instances).toHaveLength(1);
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(MockWebSocket.instances).toHaveLength(2);
  });

  it('stops retrying after a puppet refusal', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Refused';
    await act(async () => {
      await result.current.connect(character);
    });
    const socket = MockWebSocket.instances[0];
    act(() => {
      socket.dispatch('message', {
        data: JSON.stringify(['command_error', [], { command: 'puppet', error: 'Refused.' }]),
      });
      socket.dispatch('close', { code: 1006 });
      vi.advanceTimersByTime(60_000);
    });
    expect(MockWebSocket.instances).toHaveLength(1);
    expect(mockDispatch).toHaveBeenCalledWith({
      type: 'game/setSessionLifecycle',
      payload: { character, lifecycleState: 'entry-error' },
    });
  });

  it('does not reset retry accounting on open without readiness', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Not-Ready';
    await act(async () => {
      await result.current.connect(character);
    });

    // A transport open and completed backfill are not enough: the puppet and
    // room-state milestones are intentionally absent.
    act(() => {
      MockWebSocket.instances[0].dispatch('open');
    });
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(readyDispatchCount()).toBe(0);

    act(() => {
      MockWebSocket.instances[0].dispatch('close', { code: 1000 });
      vi.advanceTimersByTime(1000);
    });
    expect(MockWebSocket.instances).toHaveLength(2);

    act(() => {
      MockWebSocket.instances[1].dispatch('open');
      MockWebSocket.instances[1].dispatch('close', { code: 1000 });
    });
    // The second close is attempt 2, not attempt 1 again.
    expect(mockDispatch).toHaveBeenCalledWith({
      type: 'game/setSessionLifecycle',
      payload: { character, lifecycleState: 'reconnecting' },
    });
  });

  it('caps retries and enters an actionable error after exhaustion', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Exhausted';
    await act(async () => {
      await result.current.connect(character);
    });

    const delays = [1000, 2000, 4000, 8000, 16000, 30000];
    for (const delay of delays) {
      const socket = MockWebSocket.instances.at(-1) as MockWebSocket;
      act(() => {
        socket.dispatch('close', { code: 1006 });
        vi.advanceTimersByTime(delay);
      });
    }
    expect(MockWebSocket.instances).toHaveLength(7);

    act(() => {
      MockWebSocket.instances.at(-1)?.dispatch('close', { code: 1006 });
    });
    expect(mockDispatch).toHaveBeenCalledWith({
      type: 'game/setSessionLifecycle',
      payload: { character, lifecycleState: 'entry-error' },
    });
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(MockWebSocket.instances).toHaveLength(7);

    // Regression for a page that stayed disconnected after a minute without a network.
    await act(async () => {
      window.dispatchEvent(new Event('online'));
      await vi.advanceTimersByTimeAsync(3_000);
    });
    expect(MockWebSocket.instances).toHaveLength(8);
    // One try for one return of the network, and none once the player has left.
    act(() => {
      MockWebSocket.instances.at(-1)?.dispatch('close', { code: 1006 });
      result.current.disconnectAll();
      window.dispatchEvent(new Event('online'));
      vi.advanceTimersByTime(60_000);
    });
    expect(MockWebSocket.instances).toHaveLength(8);
  });
});

describe('useGameSocket text frames become feed notes (#3856)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-09-14T22:00:00.000Z'));
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    __resetGameSocketModuleStateForTests();
    sessionStorage.clear();
    mockFetchPoseSubmission.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  function dispatchedTypes(): string[] {
    return mockDispatch.mock.calls.map(([action]) => (action as { type: string }).type);
  }

  function noteDispatches(): unknown[] {
    return mockDispatch.mock.calls
      .map(([action]) => action as { type?: string; payload?: unknown })
      .filter((action) => action.type === 'game/addFeedNote')
      .map((action) => action.payload);
  }

  async function deliver(frame: unknown): Promise<void> {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
    });
    act(() => {
      MockWebSocket.instances[0].dispatch('message', { data: JSON.stringify(frame) });
    });
  }

  it('routes a typed text frame to addFeedNote with the kind from kwargs.type', async () => {
    await deliver(['text', ['A quiet room.'], { type: 'look' }]);

    expect(noteDispatches()).toEqual([
      {
        character: 'Aria',
        note: { kind: 'look', content: 'A quiet room.', timestamp: '2026-09-14T22:00:00.000Z' },
      },
    ]);
  });

  it('keeps the subject a look names', async () => {
    await deliver(['text', ['A tall woman.'], { type: 'look', subject: 'Aurelia' }]);

    expect(noteDispatches()[0]).toMatchObject({ note: { subject: 'Aurelia' } });
  });

  it('files a narrative emit as ambience, no longer as a separate ambient notice', async () => {
    await deliver(['text', ['Rain begins.'], { type: 'narrative' }]);

    expect(noteDispatches()[0]).toMatchObject({
      note: { kind: 'ambience', content: 'Rain begins.' },
    });
    expect(dispatchedTypes()).not.toContain('game/addAmbientNotice');
  });

  it('refreshes what a reflection can name when a kindled deed is told (#5124)', async () => {
    (queryClient.invalidateQueries as ReturnType<typeof vi.fn>).mockClear();

    await deliver([
      'text',
      ['You earned 5 Domination.'],
      { type: 'narrative', category: 'system', earned_resonance: true },
    ]);

    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
      queryKey: ['magic', 'reflection-options'],
    });
    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
      queryKey: ['magic', 'settling-rite'],
    });
    // The line is still an ordinary note in the feed.
    expect(noteDispatches()[0]).toMatchObject({ note: { content: 'You earned 5 Domination.' } });
  });

  // Regression for #5746. An act done elsewhere moved a mission the journal never re-read.
  it('re-reads the missions when a line says one moved on', async () => {
    (queryClient.invalidateQueries as ReturnType<typeof vi.fn>).mockClear();

    await deliver([
      'text',
      ['The teacher nods.'],
      { type: 'narrative', category: 'story', missions_changed: true },
    ]);

    await vi.waitFor(() =>
      expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
        queryKey: ['missions', 'journal'],
      })
    );
    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
      queryKey: ['missions', 'beat'],
    });
  });

  // Regression for #5796: nothing on a page refreshed the number or the list.
  it('refreshes the story messages and their numbers when the server says one was sent', async () => {
    (queryClient.invalidateQueries as ReturnType<typeof vi.fn>).mockClear();

    await deliver(['story_messages_changed', [], {}]);

    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({ queryKey: ['narrative'] });
    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
      queryKey: ['my-roster-entries'],
    });
  });

  // Regression for #5796.
  it('refreshes the gemits when one arrives', async () => {
    (queryClient.invalidateQueries as ReturnType<typeof vi.fn>).mockClear();

    await deliver(['text', ['|G[GEMIT]|n Snow.'], { type: 'gemit' }]);

    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
      queryKey: ['narrative', 'gemits'],
    });
  });

  it('refreshes nothing for an ordinary narrative line', async () => {
    (queryClient.invalidateQueries as ReturnType<typeof vi.fn>).mockClear();

    await deliver(['text', ['Rain begins.'], { type: 'narrative' }]);

    expect(queryClient.invalidateQueries).not.toHaveBeenCalled();
  });

  // Regression for #3771. A walk through a room with no scene unmounts "Resonances",
  // so only the socket can mark the last charged room's reading stale.
  it('marks what is kindled stale when she walks into another room', async () => {
    const room = (dbref: string) => [
      'room_state',
      [],
      { room: { dbref, name: 'Room' }, characters: [], objects: [], exits: [] },
    ];
    await deliver(room('#1'));
    (queryClient.invalidateQueries as ReturnType<typeof vi.fn>).mockClear();

    act(() => {
      MockWebSocket.instances[0].dispatch('message', { data: JSON.stringify(room('#2')) });
    });

    expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
      queryKey: ['magic', 'kindled-resonances'],
    });
  });

  it.each(['good', 'bad'])('keeps the %s tone of a place warning (#3771)', async (tone) => {
    await deliver(['text', ['The place presses on you.'], { type: 'warning', tone }]);

    expect(noteDispatches()[0]).toMatchObject({ note: { kind: 'warning', tone } });
  });

  it('files an untyped text frame as a system note', async () => {
    await deliver(['text', ['You are now logged in.'], {}]);

    expect(noteDispatches()[0]).toMatchObject({ note: { kind: 'system' } });
  });

  it('does not make a note out of a non-text legacy frame', async () => {
    // vn_message, not logged_in (#3933): logged_in is now a dropped
    // milestone tag with no message of its own - see the control-frames
    // describe block below.
    await deliver(['vn_message', [], { text: 'A voice speaks.' }]);

    expect(noteDispatches()).toEqual([]);
    expect(dispatchedTypes()).toContain('game/addSessionMessage');
  });

  it('hands a commands frame its kwargs, names included, and ignores its descriptors (#4346)', async () => {
    const descriptor = { action: 'look', prompt: 'Look', params_schema: {}, icon: 'eye' };
    // The wire shape Evennia sends: descriptors as args, `names` (and its own
    // `options`) in kwargs.
    await deliver(['commands', [descriptor], { names: ['look', 'who'], options: {} }]);

    expect(mockHandleCommandPayload).toHaveBeenCalledWith('Aria', {
      names: ['look', 'who'],
      options: {},
    });
  });
});

describe('useGameSocket staff console (#3857)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    __resetGameSocketModuleStateForTests();
    sessionStorage.clear();
    mockFetchPoseSubmission.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('sendConsole flags the text frame so the server tags its answer', async () => {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
    });
    // The mock never opens on its own; `send` refuses a socket that is not OPEN.
    const socket = MockWebSocket.instances[0];
    socket.readyState = 1;
    vi.stubGlobal('WebSocket', Object.assign(MockWebSocket, { OPEN: 1 }));
    act(() => {
      result.current.sendConsole('Aria', '@dig East');
    });
    const frames = MockWebSocket.instances[0].sent.map((raw) => JSON.parse(raw));
    expect(frames).toContainEqual(['text', ['@dig East'], { console: true }]);
    // The line is echoed into the console above whatever the server says back.
    expect(mockDispatch).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'game/addConsoleLine',
        payload: { character: 'Aria', content: '@dig East', sent: true },
      })
    );
  });

  it('a text frame tagged console becomes a console line, never a note', async () => {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
    });
    act(() => {
      MockWebSocket.instances[0].dispatch('message', {
        data: JSON.stringify([
          'text',
          ['Created room East(#412).'],
          { console: true, type: 'error' },
        ]),
      });
    });
    const types = mockDispatch.mock.calls.map(([action]) => (action as { type: string }).type);
    expect(types).toContain('game/addConsoleLine');
    expect(types).not.toContain('game/addFeedNote');
  });
});

describe('useGameSocket puppet handshake (#3933)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    __resetGameSocketModuleStateForTests();
    sessionStorage.clear();
    mockFetchPoseSubmission.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  function dispatchedTypes(): string[] {
    return mockDispatch.mock.calls.map(([action]) => (action as { type: string }).type);
  }

  function confirmDispatches(): unknown[] {
    return mockDispatch.mock.calls
      .map(([action]) => action as { type?: string; payload?: unknown })
      .filter((action) => action.type === 'game/setSessionPuppetConfirmed')
      .map((action) => action.payload);
  }

  it('sends a puppet frame on open, never @ic', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Aria';
    await act(async () => {
      await result.current.connect(character);
    });
    const socket = MockWebSocket.instances[0];

    act(() => {
      socket.dispatch('open');
    });

    const frames = socket.sent.map((raw) => JSON.parse(raw) as unknown[]);
    expect(frames).toContainEqual(['puppet', [], { character }]);
    const textFrames = frames.filter((frame) => frame[0] === 'text');
    const hasIcCommand = textFrames.some((frame) => {
      const args = frame[1] as unknown[];
      return typeof args[0] === 'string' && args[0].startsWith('@ic');
    });
    expect(hasIcCommand).toBe(false);
  });

  it('a puppet_changed naming this socket character confirms the puppet', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Aria';
    await act(async () => {
      await result.current.connect(character);
    });
    const socket = MockWebSocket.instances[0];
    act(() => {
      socket.dispatch('open');
    });

    act(() => {
      socket.dispatch('message', {
        data: JSON.stringify([
          'puppet_changed',
          [],
          { session_id: 1, character_id: 42, character_name: character },
        ]),
      });
    });

    expect(confirmDispatches()).toEqual([{ character }]);
  });

  it('a puppet_changed for another character does not', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Aria';
    await act(async () => {
      await result.current.connect(character);
    });
    const socket = MockWebSocket.instances[0];
    act(() => {
      socket.dispatch('open');
    });

    act(() => {
      socket.dispatch('message', {
        data: JSON.stringify([
          'puppet_changed',
          [],
          { session_id: 2, character_id: 7, character_name: 'SomeoneElse' },
        ]),
      });
    });

    expect(confirmDispatches()).toEqual([]);
    expect(dispatchedTypes()).not.toContain('game/setSessionPuppetConfirmed');
  });

  it('a close clears the confirmation', async () => {
    const { result } = renderHook(() => useGameSocket());
    const character = 'Aria';
    await act(async () => {
      await result.current.connect(character);
    });
    const socket = MockWebSocket.instances[0];
    act(() => {
      socket.dispatch('open');
    });
    act(() => {
      socket.dispatch('message', {
        data: JSON.stringify([
          'puppet_changed',
          [],
          { session_id: 1, character_id: 42, character_name: character },
        ]),
      });
    });
    expect(confirmDispatches()).toEqual([{ character }]);

    // A close dispatches setSessionConnectionStatus(status: false); the
    // reducer clears puppetConfirmed on that transition (gameSlice.ts).
    act(() => {
      socket.dispatch('close', { code: 1000 });
    });

    expect(mockDispatch).toHaveBeenCalledWith({
      type: 'game/setSessionConnectionStatus',
      payload: { character, status: false },
    });
  });
});

describe('useGameSocket drops tagged compatibility text (#3933)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-09-19T12:00:00.000Z'));
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    __resetGameSocketModuleStateForTests();
    sessionStorage.clear();
    mockFetchPoseSubmission.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  function noteDispatches(): unknown[] {
    return mockDispatch.mock.calls
      .map(([action]) => action as { type?: string; payload?: unknown })
      .filter((action) => action.type === 'game/addFeedNote')
      .map((action) => action.payload);
  }

  function dispatchedTypes(): string[] {
    return mockDispatch.mock.calls.map(([action]) => (action as { type: string }).type);
  }

  async function deliver(frame: unknown): Promise<void> {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
    });
    act(() => {
      MockWebSocket.instances[0].dispatch('message', { data: JSON.stringify(frame) });
    });
  }

  it('an interaction_echo frame adds no note', async () => {
    await deliver(['text', ['Aria waves.'], { type: 'pose', interaction_echo: true }]);

    expect(noteDispatches()).toEqual([]);
  });

  it('a lifecycle frame adds no note and no message', async () => {
    await deliver(['text', ['You become Aria.'], { type: 'lifecycle', event: 'become' }]);

    expect(noteDispatches()).toEqual([]);
    expect(dispatchedTypes()).not.toContain('game/addSessionMessage');
  });

  it('an on_entry look adds no note', async () => {
    await deliver(['text', ['Limbo...'], { type: 'look', on_entry: true }]);

    expect(noteDispatches()).toEqual([]);
  });

  it('an ordinary look still becomes a note', async () => {
    await deliver(['text', ['A quiet room.'], { type: 'look' }]);

    expect(noteDispatches()).toEqual([
      {
        character: 'Aria',
        note: { kind: 'look', content: 'A quiet room.', timestamp: '2026-09-19T12:00:00.000Z' },
      },
    ]);
  });
});

describe('useGameSocket control frames (#3933)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    __resetGameSocketModuleStateForTests();
    __resetUnknownFramesForTests();
    sessionStorage.clear();
    mockFetchPoseSubmission.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  function dispatchedTypes(): string[] {
    return mockDispatch.mock.calls.map(([action]) => (action as { type: string }).type);
  }

  async function deliver(frame: unknown): Promise<void> {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
    });
    act(() => {
      MockWebSocket.instances[0].dispatch('message', { data: JSON.stringify(frame) });
    });
  }

  it('logged_in adds no message', async () => {
    await deliver(['logged_in', [], {}]);

    expect(dispatchedTypes()).not.toContain('game/addSessionMessage');
  });

  it('character_died toasts the condolence', async () => {
    await deliver(['character_died', [], { character: 'Aria', body: 'Aria has died.' }]);

    expect(mockToast).toHaveBeenCalledWith('Aria has died.');
  });

  // Regression for #5679: the game screen closes a moment after this line comes.
  it('session_ended keeps its line up until it is closed, once for every socket', async () => {
    await deliver(['session_ended', [], { message: 'Staff ended this session.' }]);

    expect(mockToast.error).toHaveBeenCalledWith('Staff ended this session.', {
      id: 'session-ended',
      duration: Infinity,
      closeButton: true,
    });
  });

  it('webclient_options, oob and estate_settlement_opened add nothing and no diagnostic', async () => {
    await deliver(['webclient_options', [], {}]);
    await deliver(['oob', [], {}]);
    await deliver(['estate_settlement_opened', [], {}]);

    expect(dispatchedTypes()).not.toContain('game/addSessionDiagnostic');
    expect(recordedUnknownFrames()).toEqual([]);
  });

  it('an Evennia protocol frame such as channel adds nothing and no diagnostic', async () => {
    await deliver(['channel', ['General', 'hello'], {}]);

    expect(dispatchedTypes()).not.toContain('game/addSessionDiagnostic');
    expect(recordedUnknownFrames()).toEqual([]);
  });

  it('an unknown type adds no diagnostic and is recorded', async () => {
    await deliver(['mystery', [], {}]);

    expect(dispatchedTypes()).not.toContain('game/addSessionDiagnostic');
    expect(recordedUnknownFrames()).toEqual([expect.objectContaining({ type: 'mystery' })]);
  });

  it('unparseable data still adds the diagnostic', async () => {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect('Aria');
    });
    act(() => {
      MockWebSocket.instances[0].dispatch('message', { data: '{not json' });
    });

    expect(dispatchedTypes()).toContain('game/addSessionDiagnostic');
  });
});

describe('useGameSocket state resync (#4508)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    __resetGameSocketModuleStateForTests();
    sessionStorage.clear();
    mockFetchPoseSubmission.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('marks the real scene feed key stale for the resynced scene only', async () => {
    const real = new QueryClient();
    vi.mocked(queryClient.invalidateQueries).mockImplementation((...args) =>
      real.invalidateQueries(...args)
    );
    const character = 'Reconcile-One';
    const sceneKey = sceneFeedQueryKey({ sceneId: 7, accountId: 1, viewerKey: character });
    const otherKey = sceneFeedQueryKey({ sceneId: 8, accountId: 1, viewerKey: character });

    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect(character);
    });
    const socket = MockWebSocket.instances[0];
    act(() => {
      socket.dispatch('open');
    });
    dispatchReadiness(socket, character);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    socket.readyState = 1;
    // Seeded after readiness: reaching ready already marks every feed stale.
    real.setQueryData(sceneKey, { pages: [], pageParams: [] });
    real.setQueryData(otherKey, { pages: [], pageParams: [] });

    let requestId: string | null = null;
    act(() => {
      requestId = result.current.requestRoomState(character);
    });
    expect(requestId).not.toBeNull();
    socket.dispatch('message', {
      data: JSON.stringify([
        'room_state',
        [],
        {
          room: { dbref: '#1', name: 'The Room' },
          characters: [],
          objects: [],
          exits: [],
          resync_request_id: requestId,
          state_epoch: 'e1',
          state_sequence: 5,
        },
      ]),
    });
    await act(async () => {
      socket.dispatch('message', {
        data: JSON.stringify([
          'state_resync',
          [],
          {
            client_request_id: requestId,
            state_epoch: 'e1',
            state_sequence: 5,
            room_id: 1,
            scene_id: 7,
          },
        ]),
      });
      await Promise.resolve();
    });

    expect(real.getQueryState(sceneKey)?.isInvalidated).toBe(true);
    expect(real.getQueryState(otherKey)?.isInvalidated).toBe(false);
  });
});

/**
 * Regression for #5759. After a dropped connection the Portal accepts two sockets a second and
 * queues the next, so the `puppet` request a queued socket sends on open can reach a server that
 * does not know the socket yet and be lost. Login then puts the socket on the account's
 * remembered character, which may be the one in the other window.
 */
describe('useGameSocket asks for its character until the server confirms it (#5759)', () => {
  const character = 'Second-Window';

  function roomState(name: string, sequence: number) {
    return [
      'room_state',
      [],
      {
        character_name: name,
        room: { dbref: '#3', name: `${name}'s room`, thumbnail_url: null },
        characters: [],
        objects: [],
        exits: [],
        scene: null,
        state_epoch: 'epoch-1',
        state_sequence: sequence,
      },
    ];
  }

  function receive(socket: MockWebSocket, frame: unknown): void {
    act(() => socket.dispatch('message', { data: JSON.stringify(frame) }));
  }

  /** The frames of one type this socket sent, newest last. */
  function sentFrames(socket: MockWebSocket, type: string): unknown[] {
    return socket.sent.map((raw) => JSON.parse(raw)).filter(([sent]) => sent === type);
  }

  function dispatched(type: string): unknown[] {
    return mockDispatch.mock.calls
      .map(([action]) => action as { type: string; payload: unknown })
      .filter((action) => action.type === type)
      .map((action) => action.payload);
  }

  async function open(): Promise<MockWebSocket> {
    const { result } = renderHook(() => useGameSocket());
    await act(async () => {
      await result.current.connect(character);
    });
    const socket = MockWebSocket.instances[0];
    socket.readyState = 1;
    await act(async () => {
      socket.dispatch('open');
    });
    return socket;
  }

  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', Object.assign(MockWebSocket, { OPEN: 1 }));
    __resetGameSocketModuleStateForTests();
    sessionStorage.clear();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("asks again after the server answered with another window's character", async () => {
    const socket = await open();
    // The first request was lost; login put this socket on the other window's character.
    receive(socket, roomState('First-Window', 40));
    receive(socket, ['puppet_changed', [], { character_name: 'First-Window' }]);

    act(() => vi.advanceTimersByTime(5000));

    expect(sentFrames(socket, 'puppet')).toEqual([
      ['puppet', [], { character }],
      ['puppet', [], { character }],
    ]);
  });

  it('keeps asking until the answer comes, then stops', async () => {
    const socket = await open();
    act(() => vi.advanceTimersByTime(15000));
    expect(sentFrames(socket, 'puppet')).toHaveLength(4);
    expect(sentFrames(socket, 'request_room_state').length).toBeGreaterThan(0);

    receive(socket, roomState(character, 1));
    receive(socket, ['puppet_changed', [], { character_name: character }]);
    act(() => vi.advanceTimersByTime(60000));

    expect(sentFrames(socket, 'puppet')).toHaveLength(4);
  });

  it("never shows another character's room in this window", async () => {
    const socket = await open();
    receive(socket, roomState('First-Window', 40));
    expect(dispatched('game/setSessionRoom')).toEqual([]);

    // Snapshots are numbered per character, so this one's low number is not an old one.
    receive(socket, roomState(character, 1));
    expect(dispatched('game/setSessionRoom')).toEqual([
      expect.objectContaining({
        character,
        room: expect.objectContaining({ name: `${character}'s room` }),
      }),
    ]);
  });

  it('does not call a window broken because an earlier room request was lost', async () => {
    const socket = await open();
    // Asked for the room at five seconds while the server was away; that answer never comes.
    act(() => vi.advanceTimersByTime(5000));
    expect(sentFrames(socket, 'request_room_state')).toHaveLength(1);
    act(() => vi.advanceTimersByTime(5500));
    // The character comes back with her room, and then the lost request's wait runs out.
    receive(socket, roomState(character, 1));
    receive(socket, ['puppet_changed', [], { character_name: character }]);
    act(() => vi.advanceTimersByTime(20000));

    expect(dispatched('game/setSessionLifecycle').at(-1)).toEqual({
      character,
      lifecycleState: 'ready-no-scene',
    });
  });

  it("goes on asking after the server refused another window's character", async () => {
    const socket = await open();
    receive(socket, [
      'command_error',
      [],
      { error: 'state_unavailable', command: 'puppet', character_name: 'First-Window' },
    ]);
    act(() => vi.advanceTimersByTime(5000));
    expect(sentFrames(socket, 'puppet')).toHaveLength(2);
  });

  it('goes on showing rooms after the character is renamed while playing', async () => {
    const socket = await open();
    receive(socket, roomState(character, 1));
    receive(socket, ['puppet_changed', [], { character_name: character }]);
    receive(socket, roomState('A-New-Name', 2));
    expect(dispatched('game/setSessionRoom')).toHaveLength(2);
  });

  // Regression for #5844: after `/ic` this socket plays the other character, and the page
  // goes on showing where its typed lines land.
  it('follows an `ic` typed in this window, and still drops a room nobody asked for', async () => {
    myCharacters.push({ id: 43, name: character }, { id: 44, name: 'First-Window' });
    const socket = await open();
    receive(socket, roomState(character, 7));
    receive(socket, roomState('First-Window', 8));
    expect(dispatched('game/setSessionRoom')).toHaveLength(1);

    receive(socket, [
      'text',
      ['Switching from Second-Window to First-Window.'],
      { type: 'lifecycle', event: 'switch', character_name: 'First-Window' },
    ]);
    // Snapshots are numbered per character, so the count starts again.
    expect(dispatched('game/resetSessionRoomRevision').at(-1)).toEqual({ character });
    receive(socket, roomState('First-Window', 1));
    expect(dispatched('game/setSessionRoom')).toHaveLength(2);
    myCharacters.splice(1);
  });

  it('stops asking when the server refuses the character, and when the socket closes', async () => {
    const refused = await open();
    receive(refused, ['command_error', [], { error: 'Not one of yours.', command: 'puppet' }]);
    act(() => vi.advanceTimersByTime(20000));
    expect(sentFrames(refused, 'puppet')).toHaveLength(1);

    __resetGameSocketModuleStateForTests();
    MockWebSocket.instances = [];
    const closed = await open();
    act(() => closed.dispatch('close', { code: 1006 }));
    act(() => vi.advanceTimersByTime(20000));
    expect(sentFrames(closed, 'puppet')).toHaveLength(1);
  });
});
