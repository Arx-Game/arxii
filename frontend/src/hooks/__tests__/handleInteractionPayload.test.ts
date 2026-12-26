/**
 * Tests for handleInteractionPayload's background-whisper attention toast
 * (#2166 Task 3). The scene-interaction dispatch itself is covered
 * incidentally; the focus here is the toast-fire/dedupe/own-persona/click
 * behavior layered on top.
 */

import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';

const { toastMock, getStateMock, getQueryDataMock, getQueriesDataMock, invalidateMock } =
  vi.hoisted(() => ({
    toastMock: vi.fn(),
    getStateMock: vi.fn(),
    getQueryDataMock: vi.fn(),
    getQueriesDataMock: vi.fn(),
    invalidateMock: vi.fn(),
  }));

vi.mock('sonner', () => ({
  toast: Object.assign(toastMock, { error: vi.fn(), success: vi.fn() }),
}));

vi.mock('@/store/store', () => ({
  store: { getState: getStateMock },
}));

const { refreshRowMock } = vi.hoisted(() => ({ refreshRowMock: vi.fn() }));

vi.mock('@/scenes/sceneFeedCache', () => ({ refreshSceneFeedRow: refreshRowMock }));

vi.mock('@/queryClient', () => ({
  queryClient: {
    getQueryData: getQueryDataMock,
    getQueriesData: getQueriesDataMock,
    invalidateQueries: invalidateMock,
  },
}));

import { handleInteractionPayload } from '../handleInteractionPayload';
import { addSceneInteraction, setActiveThreadTab } from '@/store/gameSlice';
import type { InteractionWsPayload } from '../types';
import type { MyRosterEntry } from '@/roster/types';
import type { NavigateFunction } from 'react-router-dom';
import type { AppDispatch } from '@/store/store';

function makeRosterEntries(): MyRosterEntry[] {
  return [
    {
      id: 1,
      name: 'Alice',
      character_id: 101,
      profile_picture_url: null,
      loan: null,
      npc_notes: null,
      is_crowd_voice: false,
      is_story_npc: false,
      primary_persona_id: 11,
      active_persona_id: 11,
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
    },
    {
      id: 2,
      name: 'Bob',
      character_id: 102,
      profile_picture_url: null,
      loan: null,
      npc_notes: null,
      is_crowd_voice: false,
      is_story_npc: false,
      primary_persona_id: 22,
      active_persona_id: 22,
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
    },
  ];
}

function makeWhisperPayload(overrides: Partial<InteractionWsPayload> = {}): InteractionWsPayload {
  return {
    id: 500,
    persona: { id: 11, name: 'Alice-Persona', thumbnail_url: '' },
    content: 'psst',
    mode: 'whisper',
    timestamp: '2026-07-12T00:00:00Z',
    scene_id: 9,
    place_id: null,
    place_name: null,
    receiver_persona_ids: [22],
    target_persona_ids: [],
    ...overrides,
  };
}

describe('handleInteractionPayload', () => {
  let dispatch: AppDispatch;
  let navigate: NavigateFunction;

  beforeEach(() => {
    vi.clearAllMocks();
    dispatch = vi.fn() as unknown as AppDispatch;
    navigate = vi.fn() as unknown as NavigateFunction;
    getStateMock.mockReturnValue({ game: { active: 'Alice' } });
    getQueryDataMock.mockReturnValue(makeRosterEntries());
    getQueriesDataMock.mockReturnValue([]);
    invalidateMock.mockResolvedValue(undefined);
    refreshRowMock.mockResolvedValue(undefined);
  });

  it('always dispatches addSceneInteraction regardless of toast outcome', () => {
    const payload = makeWhisperPayload({ id: 490 });
    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());

    expect(dispatch).toHaveBeenCalledWith(
      addSceneInteraction({ character: 'Bob', interaction: payload })
    );
  });

  it('refreshes a live entrance that carries entry endorsers (#4508)', () => {
    const endorser = { sheet_id: 1, name: 'Ann', resonance_id: 2, resonance_name: 'Fire' };
    const payload = makeWhisperPayload({
      id: 494,
      mode: 'pose',
      entry_endorsers: [endorser] as unknown as InteractionWsPayload['entry_endorsers'],
    });
    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());
    expect(refreshRowMock).toHaveBeenCalledWith(expect.anything(), {
      interactionId: 494,
      sceneId: 9,
    });
  });

  it('does not refresh a live pose with no entry endorsers', () => {
    handleInteractionPayload(
      'Bob',
      makeWhisperPayload({ id: 495, mode: 'pose' }),
      dispatch,
      navigate,
      vi.fn()
    );
    expect(refreshRowMock).not.toHaveBeenCalled();
  });

  it('refreshes a live pose whose endorsee is hidden by a disguise (#4508)', () => {
    handleInteractionPayload(
      'Bob',
      makeWhisperPayload({ id: 496, mode: 'pose', endorsee_sheet_id: null }),
      dispatch,
      navigate,
      vi.fn()
    );
    expect(refreshRowMock).toHaveBeenCalledWith(expect.anything(), {
      interactionId: 496,
      sceneId: 9,
    });
  });

  it('does not refresh a live pose whose endorsee is shown, or a non-pose row', () => {
    handleInteractionPayload(
      'Bob',
      makeWhisperPayload({ id: 497, mode: 'pose', endorsee_sheet_id: 12 }),
      dispatch,
      navigate,
      vi.fn()
    );
    handleInteractionPayload(
      'Bob',
      makeWhisperPayload({ id: 498, mode: 'say', endorsee_sheet_id: null }),
      dispatch,
      navigate,
      vi.fn()
    );
    expect(refreshRowMock).not.toHaveBeenCalled();
  });

  // #5381: the live frame carries no tag and no reverie mark, so the row of a roll is read
  // again for the people the server tells more than the room.
  describe('a live row that carries a roll (#5381)', () => {
    const rolledBy = (personaId: number) =>
      [
        { outcome_id: 1, roller_persona_id: personaId, roller_name: 'Someone' },
      ] as unknown as InteractionWsPayload['check_lines'];

    it("reads the row again for the roller's own session", () => {
      // Bob's acting persona is 22; the result row was written by the Narrator.
      getStateMock.mockReturnValue({ game: { active: 'Bob' }, auth: { account: null } });
      handleInteractionPayload(
        'Bob',
        makeWhisperPayload({ id: 601, mode: 'outcome', check_lines: rolledBy(22) }),
        dispatch,
        navigate,
        vi.fn()
      );
      expect(refreshRowMock).toHaveBeenCalledWith(expect.anything(), {
        interactionId: 601,
        sceneId: 9,
      });
    });

    it("asks nothing more for another player's roll", () => {
      getStateMock.mockReturnValue({
        game: { active: 'Bob' },
        auth: { account: { is_staff: false } },
      });
      handleInteractionPayload(
        'Bob',
        makeWhisperPayload({ id: 602, mode: 'outcome', check_lines: rolledBy(11) }),
        dispatch,
        navigate,
        vi.fn()
      );
      expect(refreshRowMock).not.toHaveBeenCalled();
    });

    it('reads any roll again for a staff account', () => {
      getStateMock.mockReturnValue({
        game: { active: 'Bob' },
        auth: { account: { is_staff: true } },
      });
      handleInteractionPayload(
        'Bob',
        makeWhisperPayload({ id: 603, mode: 'outcome', check_lines: rolledBy(11) }),
        dispatch,
        navigate,
        vi.fn()
      );
      expect(refreshRowMock).toHaveBeenCalledWith(expect.anything(), {
        interactionId: 603,
        sceneId: 9,
      });
    });
  });

  it('fires a toast for a whisper delivered to a background session', () => {
    const payload = makeWhisperPayload({ id: 491 });
    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());

    expect(toastMock).toHaveBeenCalledTimes(1);
    expect(toastMock).toHaveBeenCalledWith(
      'Whisper to Bob from Alice-Persona',
      expect.objectContaining({ action: expect.objectContaining({ label: 'Switch' }) })
    );
  });

  it('dedupes on a repeat interaction id', () => {
    const payload = makeWhisperPayload({ id: 492 });
    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());
    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());

    expect(toastMock).toHaveBeenCalledTimes(1);
  });

  it('toasts for BOTH characters when the same payload id is delivered to two background sessions', () => {
    // A whisper addressed to two of the player's characters arrives on two
    // separate sockets, each processing the same payload.id — the dedupe
    // key must be scoped per receiving character or the second toast is
    // silently dropped (#2166 review fix).
    getStateMock.mockReturnValue({ game: { active: 'Dave' } });
    const payload = makeWhisperPayload({
      id: 493,
      receiver_persona_ids: [22, 33],
    });

    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());
    handleInteractionPayload('Carol', payload, dispatch, navigate, vi.fn());

    expect(toastMock).toHaveBeenCalledTimes(2);
    expect(toastMock).toHaveBeenNthCalledWith(
      1,
      'Whisper to Bob from Alice-Persona',
      expect.objectContaining({ action: expect.objectContaining({ label: 'Switch' }) })
    );
    expect(toastMock).toHaveBeenNthCalledWith(
      2,
      'Whisper to Carol from Alice-Persona',
      expect.objectContaining({ action: expect.objectContaining({ label: 'Switch' }) })
    );
  });

  it('does not toast when the receiving session is the active session', () => {
    getStateMock.mockReturnValue({ game: { active: 'Bob' } });
    const payload = makeWhisperPayload({ id: 502 });

    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());

    expect(toastMock).not.toHaveBeenCalled();
  });

  it('does not toast for a non-whisper interaction', () => {
    const payload = makeWhisperPayload({ id: 503, mode: 'pose' });

    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());

    expect(toastMock).not.toHaveBeenCalled();
  });

  it('does not toast a whisper echoed back to its own author session', () => {
    // Bob's own persona (22) whispering out — Bob's own socket sees the echo.
    const payload = makeWhisperPayload({
      id: 504,
      persona: { id: 22, name: 'Bob-Persona', thumbnail_url: '' },
      receiver_persona_ids: [11],
    });

    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());

    expect(toastMock).not.toHaveBeenCalled();
  });

  it('still toasts when the roster cache has not resolved own-persona (MVP fallback)', () => {
    getQueryDataMock.mockReturnValue(undefined);
    const payload = makeWhisperPayload({ id: 505 });

    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());

    expect(toastMock).toHaveBeenCalledTimes(1);
  });

  it('click switches the tab, selects the thread and navigates to /game', () => {
    const payload = makeWhisperPayload({ id: 506 });
    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());

    const [, options] = toastMock.mock.calls[0];
    options.action.onClick();

    // The switch itself: `game/__tests__/tabCharacter.test.tsx` presses the real button.
    expect(dispatch).toHaveBeenCalledWith(expect.any(Function));
    expect(dispatch).toHaveBeenCalledWith(
      setActiveThreadTab({ character: 'Bob', threadKey: 'whisper:11,22' })
    );
    expect(navigate).toHaveBeenCalledWith('/game');
  });

  it('click does not navigate again when already on /game', () => {
    const originalLocation = window.location;
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...originalLocation, pathname: '/game' },
    });

    const payload = makeWhisperPayload({ id: 507 });
    handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());

    const [, options] = toastMock.mock.calls[0];
    options.action.onClick();

    expect(navigate).not.toHaveBeenCalled();

    Object.defineProperty(window, 'location', {
      configurable: true,
      value: originalLocation,
    });
  });

  describe('live combat refresh (#4147)', () => {
    const encounterKey = ['combat', 'encounter', 5];

    beforeEach(() => {
      vi.useFakeTimers();
      getQueriesDataMock.mockReturnValue([[encounterKey, { id: 5, scene: 9 }]]);
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    it('invalidates the open encounter when an outcome for its scene arrives', () => {
      const payload = makeWhisperPayload({ id: 600, mode: 'outcome', scene_id: 9 });
      handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());
      vi.runAllTimers();

      expect(invalidateMock).toHaveBeenCalledWith({ queryKey: encounterKey });
    });

    it('ignores an outcome for a different scene', () => {
      const payload = makeWhisperPayload({ id: 601, mode: 'outcome', scene_id: 10 });
      handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());
      vi.runAllTimers();

      expect(invalidateMock).not.toHaveBeenCalled();
    });

    it('ignores a non-outcome line for the open scene', () => {
      const payload = makeWhisperPayload({ id: 602, mode: 'pose', scene_id: 9 });
      handleInteractionPayload('Bob', payload, dispatch, navigate, vi.fn());
      vi.runAllTimers();

      expect(invalidateMock).not.toHaveBeenCalled();
    });
  });
});
