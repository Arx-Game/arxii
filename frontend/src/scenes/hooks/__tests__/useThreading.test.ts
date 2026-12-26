import { describe, it, expect } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useThreading, getThreadKey, countUnread } from '../useThreading';
import type { Interaction } from '../../types';

function makeInteraction(overrides: Partial<Interaction> = {}): Interaction {
  return {
    id: 1,
    persona: { id: 10, name: 'Alice' },
    content: 'Hello',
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

describe('getThreadKey', () => {
  it('returns "room" for a basic interaction', () => {
    expect(getThreadKey(makeInteraction())).toBe('room');
  });

  it('returns whisper key with sorted sender + receiver IDs', () => {
    const i = makeInteraction({
      mode: 'whisper',
      receiver_persona_ids: [5, 2, 8],
    });
    // sender persona id is 10 (default)
    expect(getThreadKey(i)).toBe('whisper:2,5,8,10');
  });

  it('returns place key for place interactions', () => {
    const i = makeInteraction({ place: 42, place_name: 'Balcony' });
    expect(getThreadKey(i)).toBe('place:42');
  });

  it('returns target key with sorted target IDs', () => {
    const i = makeInteraction({ target_persona_ids: [9, 3] });
    expect(getThreadKey(i)).toBe('target:3,9');
  });

  it('whisper takes precedence over place', () => {
    const i = makeInteraction({
      mode: 'whisper',
      receiver_persona_ids: [1],
      place: 5,
    });
    // sender persona id is 10 (default), sorted with receiver id 1
    expect(getThreadKey(i)).toBe('whisper:1,10');
  });

  it('place takes precedence over target', () => {
    const i = makeInteraction({
      place: 5,
      target_persona_ids: [1, 2],
    });
    expect(getThreadKey(i)).toBe('place:5');
  });

  it('keeps mechanical rows in one scene group even when they carry targets', () => {
    const outcome = makeInteraction({
      mode: 'outcome',
      scene: 7,
      target_persona_ids: [42],
      thread_id: null,
      place: null,
    });
    const otherVictim = makeInteraction({
      mode: 'outcome',
      scene: 7,
      target_persona_ids: [99],
      thread_id: null,
      place: null,
    });
    expect(getThreadKey(outcome)).toEqual(getThreadKey(otherVictim));
  });

  it('still groups an ordinary targeted pose by its targets', () => {
    const pose = makeInteraction({
      mode: 'pose',
      target_persona_ids: [42],
      thread_id: null,
      place: null,
    });
    expect(getThreadKey(pose)).toBe('target:42');
  });

  it('keys a nested exchange by its root thread, so one back-and-forth is one tab', () => {
    // #3787 rework: `thread_id` is what a row ANSWERS, so answering a reply
    // nests a thread. Without the root preference, each level of one exchange
    // would open a tab of its own.
    const nested = makeInteraction({
      thread_id: 'nested-thread',
      root_thread_id: 'root-thread',
    });
    expect(getThreadKey(nested)).toBe('root-thread');
  });

  it('an explicit reply on a mechanical row still keys by thread_id', () => {
    const reply = makeInteraction({
      mode: 'outcome',
      scene: 7,
      target_persona_ids: [42],
      thread_id: 'reply:1',
      place: null,
    });
    expect(getThreadKey(reply)).toBe('reply:1');
  });
});

describe('useThreading', () => {
  it('groups room-wide interactions into "room" thread', () => {
    const interactions = [makeInteraction({ id: 1 }), makeInteraction({ id: 2 })];

    const { result } = renderHook(() => useThreading(interactions, 'Grand Hall'));

    expect(result.current.threads).toHaveLength(1);
    expect(result.current.threads[0].key).toBe('room');
    expect(result.current.threads[0].type).toBe('room');
    expect(result.current.threads[0].label).toBe('Grand Hall');
  });

  it('groups place interactions by place ID', () => {
    const interactions = [
      makeInteraction({ id: 1, place: 10, place_name: 'Balcony' }),
      makeInteraction({ id: 2, place: 10, place_name: 'Balcony' }),
      makeInteraction({ id: 3, place: 20, place_name: 'Garden' }),
    ];

    const { result } = renderHook(() => useThreading(interactions, 'Room'));

    const placeThreads = result.current.threads.filter((t) => t.type === 'place');
    expect(placeThreads).toHaveLength(2);
    expect(placeThreads.map((t) => t.key).sort()).toEqual(['place:10', 'place:20']);
  });

  it('groups whispers by sorted sender + receiver IDs', () => {
    const interactions = [
      makeInteraction({ id: 1, mode: 'whisper', receiver_persona_ids: [2, 5] }),
      makeInteraction({ id: 2, mode: 'whisper', receiver_persona_ids: [5, 2] }),
      makeInteraction({ id: 3, mode: 'whisper', receiver_persona_ids: [3] }),
    ];

    const { result } = renderHook(() => useThreading(interactions, 'Room'));

    const whisperThreads = result.current.threads.filter((t) => t.type === 'whisper');
    expect(whisperThreads).toHaveLength(2);
  });

  it('groups bidirectional whispers into same thread', () => {
    // Alice (id 10) whispers Bob (id 20), Bob whispers Alice back
    const interactions = [
      makeInteraction({
        id: 1,
        mode: 'whisper',
        persona: { id: 10, name: 'Alice' },
        receiver_persona_ids: [20],
      }),
      makeInteraction({
        id: 2,
        mode: 'whisper',
        persona: { id: 20, name: 'Bob' },
        receiver_persona_ids: [10],
      }),
    ];

    const { result } = renderHook(() => useThreading(interactions, 'Room'));

    const whisperThreads = result.current.threads.filter((t) => t.type === 'whisper');
    expect(whisperThreads).toHaveLength(1);
    expect(whisperThreads[0].key).toBe('whisper:10,20');
  });

  it('groups targeted interactions by sorted target IDs', () => {
    const interactions = [
      makeInteraction({ id: 1, target_persona_ids: [3, 1] }),
      makeInteraction({ id: 2, target_persona_ids: [1, 3] }),
    ];

    const { result } = renderHook(() => useThreading(interactions, 'Room'));

    const targetThreads = result.current.threads.filter((t) => t.type === 'target');
    expect(targetThreads).toHaveLength(1);
    expect(targetThreads[0].key).toBe('target:1,3');
  });

  it('filtering: toggling a thread hides/shows its interactions', () => {
    const interactions = [
      makeInteraction({ id: 1 }),
      makeInteraction({ id: 2, place: 5, place_name: 'Alcove' }),
    ];

    const { result } = renderHook(() => useThreading(interactions, 'Room'));

    // Initially all visible
    expect(result.current.filteredInteractions).toHaveLength(2);

    // Toggle place thread on — now only place thread visible
    act(() => {
      result.current.toggleThreadVisibility('place:5');
    });

    expect(result.current.filteredInteractions).toHaveLength(1);
    expect(result.current.filteredInteractions[0].id).toBe(2);
  });

  it('filtering: "show all" resets to unfiltered', () => {
    const interactions = [
      makeInteraction({ id: 1 }),
      makeInteraction({ id: 2, place: 5, place_name: 'Alcove' }),
    ];

    const { result } = renderHook(() => useThreading(interactions, 'Room'));

    act(() => {
      result.current.toggleThreadVisibility('place:5');
    });
    expect(result.current.filteredInteractions).toHaveLength(1);

    act(() => {
      result.current.showAll();
    });
    expect(result.current.filteredInteractions).toHaveLength(2);
  });

  it('per-persona hiding removes a specific persona interactions', () => {
    const interactions = [
      makeInteraction({ id: 1, persona: { id: 10, name: 'Alice' } }),
      makeInteraction({ id: 2, persona: { id: 20, name: 'Bob' } }),
    ];

    const { result } = renderHook(() => useThreading(interactions, 'Room'));

    act(() => {
      result.current.togglePersonaHidden('room', 10);
    });

    expect(result.current.filteredInteractions).toHaveLength(1);
    expect(result.current.filteredInteractions[0].persona.name).toBe('Bob');
  });

  it('thread labels use room name for room thread', () => {
    const interactions = [makeInteraction()];
    const { result } = renderHook(() => useThreading(interactions, 'The Grand Ballroom'));

    expect(result.current.threads[0].label).toBe('The Grand Ballroom');
  });

  it('thread labels use place name for place threads', () => {
    const interactions = [makeInteraction({ id: 1, place: 7, place_name: 'The Balcony' })];
    const { result } = renderHook(() => useThreading(interactions, 'Room'));

    const placeThread = result.current.threads.find((t) => t.type === 'place');
    expect(placeThread?.label).toBe('The Balcony');
  });

  it('persona names truncated at 3 with "..."', () => {
    const interactions = [
      makeInteraction({ id: 1, target_persona_ids: [1, 2, 3, 4], persona: { id: 10, name: 'A' } }),
      makeInteraction({ id: 2, target_persona_ids: [1, 2, 3, 4], persona: { id: 20, name: 'B' } }),
      makeInteraction({ id: 3, target_persona_ids: [1, 2, 3, 4], persona: { id: 30, name: 'C' } }),
      makeInteraction({ id: 4, target_persona_ids: [1, 2, 3, 4], persona: { id: 40, name: 'D' } }),
    ];

    const { result } = renderHook(() => useThreading(interactions, 'Room'));

    const targetThread = result.current.threads.find((t) => t.type === 'target');
    expect(targetThread?.label).toBe('A, B, C...');
  });

  it('getHiddenPersonaIds returns empty set for unknown thread', () => {
    const { result } = renderHook(() => useThreading([], 'Room'));
    const hidden = result.current.getHiddenPersonaIds('nonexistent');
    expect(hidden.size).toBe(0);
  });

  it('interactionsByThread groups interactions per thread key (#2165)', () => {
    const interactions = [
      makeInteraction({
        id: 1,
        mode: 'whisper',
        persona: { id: 1, name: 'Alice' },
        receiver_persona_ids: [2],
      }),
      makeInteraction({
        id: 2,
        mode: 'whisper',
        persona: { id: 2, name: 'Bob' },
        receiver_persona_ids: [1],
      }),
      makeInteraction({ id: 3 }),
      makeInteraction({ id: 4 }),
    ];

    const { result } = renderHook(() => useThreading(interactions, 'Room'));

    const whisperInteractions = result.current.interactionsByThread.get('whisper:1,2');
    expect(whisperInteractions?.map((i) => i.id)).toEqual([1, 2]);

    const roomInteractions = result.current.interactionsByThread.get('room');
    expect(roomInteractions?.map((i) => i.id)).toEqual([3, 4]);
  });

  describe('unread counts', () => {
    it('defaults unreadCount to 0 when no opts are passed at all', () => {
      const interactions = [makeInteraction({ id: 1 }), makeInteraction({ id: 2 })];
      const { result } = renderHook(() => useThreading(interactions, 'Room'));
      expect(result.current.threads[0].unreadCount).toBe(0);
    });

    it('defaults unreadCount to 0 when lastSeenByThread has no entry for the thread (no stale badge wall on login)', () => {
      const interactions = [makeInteraction({ id: 1 }), makeInteraction({ id: 2 })];
      const { result } = renderHook(() =>
        useThreading(interactions, 'Room', { lastSeenByThread: {}, viewerPersonaId: 999 })
      );
      expect(result.current.threads[0].unreadCount).toBe(0);
    });

    it("counts interactions newer than lastSeenByThread for that key, excluding the viewer's own", () => {
      const interactions = [
        makeInteraction({
          id: 10,
          mode: 'whisper',
          persona: { id: 1, name: 'Viewer' },
          receiver_persona_ids: [2],
        }),
        makeInteraction({
          id: 11,
          mode: 'whisper',
          persona: { id: 2, name: 'Other' },
          receiver_persona_ids: [1],
        }),
        makeInteraction({
          id: 12,
          mode: 'whisper',
          persona: { id: 1, name: 'Viewer' },
          receiver_persona_ids: [2],
        }),
      ];

      const { result } = renderHook(() =>
        useThreading(interactions, 'Room', {
          lastSeenByThread: { 'whisper:1,2': 10 },
          viewerPersonaId: 1,
        })
      );

      const whisperThread = result.current.threads.find((t) => t.type === 'whisper');
      // id 11 (persona 2) counts; id 12 is the viewer's own interaction and never counts.
      expect(whisperThread?.unreadCount).toBe(1);
    });

    it('counts multiple unread interactions above the baseline', () => {
      const interactions = [
        makeInteraction({ id: 1, persona: { id: 10, name: 'Alice' } }),
        makeInteraction({ id: 2, persona: { id: 20, name: 'Bob' } }),
        makeInteraction({ id: 3, persona: { id: 20, name: 'Bob' } }),
      ];

      const { result } = renderHook(() =>
        useThreading(interactions, 'Room', {
          lastSeenByThread: { room: 1 },
          viewerPersonaId: 10,
        })
      );

      expect(result.current.threads[0].unreadCount).toBe(2);
    });
  });
});

describe('countUnread for the lines of a temporary scene', () => {
  // A temporary line is never stored: its id is negative and built from its send time, so
  // a newer line has the more negative id (Interaction.unstored on the server).
  const first = makeInteraction({ id: -1_800_000_000_000_001, persona: { id: 20, name: 'Bram' } });
  const second = makeInteraction({ id: -1_800_000_000_500_001, persona: { id: 20, name: 'Bram' } });

  // Regression for #5482: a temporary line never showed as unread on the rail.
  it('counts every line that came after the scene was opened', () => {
    expect(countUnread([first, second], 'room', {}, 10, 0)).toBe(2);
  });

  it('counts only the lines newer than the one last seen', () => {
    expect(countUnread([first, second], 'room', { room: first.id }, 10, 0)).toBe(1);
    expect(countUnread([first, second], 'room', { room: second.id }, 10, 0)).toBe(0);
  });

  it('is not hidden by a mark that a stored scene left on the same row', () => {
    expect(countUnread([first], 'room', { room: 500 }, 10, 0)).toBe(1);
  });

  it('counts stored lines after a temporary scene left its mark', () => {
    const stored = makeInteraction({ id: 12 });
    expect(countUnread([stored], 'room', { room: second.id }, 99, 0)).toBe(1);
  });
});

describe('a private line keeps the conversation of the people who heard it (#5778)', () => {
  const answer = { thread_id: 'nested-thread', root_thread_id: 'root-thread' };

  it('a whisper that is stored as an answer stays in the whisper', () => {
    const whisper = makeInteraction({ mode: 'whisper', receiver_persona_ids: [2] });
    expect(getThreadKey({ ...whisper, ...answer })).toBe(getThreadKey(whisper));
    expect(getThreadKey({ ...whisper, ...answer })).toBe('whisper:2,10');
  });

  it('table talk that is stored as an answer stays at its table', () => {
    expect(getThreadKey(makeInteraction({ place: 42, ...answer }))).toBe('place:42');
  });

  it('the full words of a mutter are kept with a whisper, and what the room heard is not', () => {
    const full = makeInteraction({
      mode: 'mutter',
      receiver_persona_ids: [2],
      target_persona_ids: [2],
    });
    expect(getThreadKey(full)).toBe('whisper:2,10');
    expect(getThreadKey(makeInteraction({ mode: 'mutter' }))).toBe('room');
  });

  it("a GM's private emit is kept with the people it was for", () => {
    const pemit = makeInteraction({ mode: 'emit', receiver_persona_ids: [2], ...answer });
    expect(getThreadKey(pemit)).toBe('whisper:2,10');
  });
});
