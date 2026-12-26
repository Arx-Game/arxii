import { useState, useMemo, useCallback } from 'react';
import type { Interaction } from '../types';
import { isNewerThan } from '../arrivalOrder';

export interface ThreadPersona {
  id: number;
  name: string;
  /** The face the rail draws (#4129); absent on rows that never carried one. */
  thumbnailUrl?: string | null;
}

export interface Thread {
  key: string;
  type: 'room' | 'place' | 'whisper' | 'target';
  label: string;
  participantPersonas: ThreadPersona[];
  /**
   * Who the lines were sent to: a whisper's receivers, the people a targeted pose names.
   * Only those known by name; see `UseThreadingOpts.people`.
   */
  addressedPersonas?: ThreadPersona[];
  /**
   * Faces only the game has written as here: the Narrator of a fight, a fighter whose blow was
   * recorded (#5778). They have said nothing, so nobody answers them.
   */
  voicelessPersonaIds?: ReadonlySet<number>;
  latestTimestamp: string;
  unreadCount: number;
}

export interface UseThreadingOpts {
  /** The play rail uses server receipts for saved poses. */
  useReadReceipts?: boolean;
  /** Highest interaction id already seen per thread key (Redux `Session.threadLastSeen`). */
  lastSeenByThread?: Record<string, number>;
  /** The viewing persona's id — its own interactions never count toward its own unread. */
  viewerPersonaId?: number | null;
  /**
   * Highest interaction id present at scene-load time (Redux
   * `Session.sceneBaselineId`, #2156 review fix). Used as the unread
   * threshold for any thread key with no `lastSeenByThread` entry — so a
   * brand-new thread that appears mid-session (no baseline of its own yet)
   * badges unread from its first message, rather than being silently marked
   * seen the moment it's first observed.
   */
  sceneBaselineId?: number | null;
  /**
   * The people in the room (`useRoomPeople`). A line names its receivers and targets by id
   * alone, so someone who has written nothing yet is only known by name from here (#5759).
   */
  people?: ThreadPersona[];
}

export interface ThreadingState {
  threads: Thread[];
  /**
   * Interactions grouped by thread key (#2165 per-tab feeds) — same
   * grouping the threads list is built from.
   */
  interactionsByThread: Map<string, Interaction[]>;
  filteredInteractions: Interaction[];
  selectedThreadKey: string;
  enabledThreadKeys: Set<string>;
  hiddenPersonaIds: Map<string, Set<number>>;
  setSelectedThread: (key: string) => void;
  toggleThreadVisibility: (key: string) => void;
  showAll: () => void;
  togglePersonaHidden: (threadKey: string, personaId: number) => void;
  getHiddenPersonaIds: (threadKey: string) => Set<number>;
  /**
   * Clears the thread filter (enabledThreadKeys), selection, and every
   * per-thread hidden-persona mute (#2156 review fix). `showAll` alone only
   * clears the first two — this is the full reset a scene change or puppet
   * switch needs so a filter/mute picked in the PREVIOUS scene/puppet
   * context doesn't silently strand-hide interactions in a new one that
   * happens to reuse the same thread key (e.g. two puppets in the same
   * room, or a room re-entering an old scene id).
   */
  resetForNewScene: () => void;
}

/** A line the game wrote about what happened (a fight's blow, a roll), not anybody's words. */
export function isGameWritten(interaction: Interaction): boolean {
  return interaction.mode === 'action' || interaction.mode === 'outcome';
}

/**
 * Words only the people they name could read: a whisper, the full words of a mutter, a GM's
 * private emit. Only such a line names receivers; table talk does too, and is its table's.
 */
export function isPrivateParty(interaction: Interaction): boolean {
  return (
    interaction.receiver_persona_ids.length > 0 &&
    (interaction.mode === 'whisper' || (interaction.place == null && !isGameWritten(interaction)))
  );
}

export function getThreadKey(interaction: Interaction): string {
  // #5778: who could read a line comes before what it answers. Private words and table talk stay in the conversation of the people who heard them, so a line that is
  // stored as an answer never leaves that conversation for one the composer poses to the room
  // from. Everything below was heard by the whole room, or was written by the game.
  if (isPrivateParty(interaction)) {
    const ids = [interaction.persona.id, ...interaction.receiver_persona_ids].sort((a, b) => a - b);
    return `whisper:${ids.join(',')}`;
  }
  if (interaction.place != null) {
    return `place:${interaction.place}`;
  }
  // New play payloads carry explicit topology. Legacy rows continue through
  // the audience-based fallback below; proximity and names are never used to
  // infer a reply relationship.
  //
  // #3787 rework: a row's `thread_id` is what it ANSWERS, so answering a reply
  // nests a thread and one back-and-forth spans several of them. `root_thread_id`
  // is the top of that tree, so preferring it keeps a nested exchange in ONE tab
  // rather than opening a fresh one per level. It is null on a root thread (and
  // on an unthreaded row), which is exactly when `thread_id` is already the top.
  const explicitTopology = interaction.root_thread_id || interaction.thread_id;
  if (explicitTopology) return explicitTopology;
  // #3787 decision 5: targeting drives the involvement mark and the direct badge
  // tier, never the grouping. Without this, giving combat rows targets (which they
  // gained so a player can be told a blow was theirs) would split one fight into a
  // separate group per victim.
  if (isGameWritten(interaction)) {
    return interaction.scene != null ? `scene:${interaction.scene}` : 'room';
  }
  if (interaction.target_persona_ids.length > 0) {
    const ids = [...interaction.target_persona_ids].sort((a, b) => a - b);
    return `target:${ids.join(',')}`;
  }
  return 'room';
}

function getParticipantPersonas(interactions: Interaction[]): ThreadPersona[] {
  const seen = new Map<number, ThreadPersona>();
  for (const interaction of interactions) {
    if (!seen.has(interaction.persona.id)) {
      seen.set(interaction.persona.id, {
        id: interaction.persona.id,
        name: interaction.persona.name,
        thumbnailUrl: interaction.persona.thumbnail_url ?? null,
      });
    }
  }
  return [...seen.values()];
}

/** The faces in a thread that carry only lines the game wrote (#5778). */
function getVoicelessPersonaIds(interactions: Interaction[]): ReadonlySet<number> {
  const voiced = new Set(
    interactions.filter((i) => !isGameWritten(i)).map((interaction) => interaction.persona.id)
  );
  return new Set(interactions.map((i) => i.persona.id).filter((id) => !voiced.has(id)));
}

/**
 * Who these lines were sent to, by the names in `known`; a face with no known name is left out.
 * A blow names whom it struck, which is not somebody the player is talking to.
 */
function getAddressedPersonas(
  type: Thread['type'],
  interactions: Interaction[],
  known: Map<number, ThreadPersona>
): ThreadPersona[] {
  if (type !== 'whisper' && type !== 'target') return [];
  const ids = new Set(
    interactions
      .filter((i) => type === 'whisper' || !isGameWritten(i))
      .flatMap((i) => (type === 'whisper' ? i.receiver_persona_ids : i.target_persona_ids))
  );
  return [...ids].flatMap((id) => known.get(id) ?? []);
}

/**
 * The people in a thread who are not the player: those who wrote in it, then those its lines
 * were sent to (#5759). Empty when nobody else is known by name. The rail names its rows by this
 * and the composer answers these people, so the two agree.
 *
 * @param ownPersonaIds every face of the played character (`useViewerPersonaIds`), not only the
 *   worn one: a player may have written under another face than the one worn now.
 */
export function othersIn(thread: Thread, ownPersonaIds: ReadonlySet<number>): ThreadPersona[] {
  const speakers = thread.participantPersonas.filter(
    (persona) => !thread.voicelessPersonaIds?.has(persona.id)
  );
  const everyone = [...speakers, ...(thread.addressedPersonas ?? [])];
  const others = everyone.filter((persona) => !ownPersonaIds.has(persona.id));
  return others.filter((persona, i) => others.findIndex((p) => p.id === persona.id) === i);
}

export function formatPersonaNames(personas: Array<{ name: string }>): string {
  if (personas.length <= 3) return personas.map((p) => p.name).join(', ');
  return `${personas
    .slice(0, 3)
    .map((p) => p.name)
    .join(', ')}...`;
}

/**
 * What a conversation is called for the player in it: a whisper or a thread of poses by the others
 * in it, the room and a table by their own name. A conversation always has a name, so one whose
 * other party is unknown keeps its writers'. The rail and the scene page's list both read it.
 */
export function threadNameFor(thread: Thread, ownPersonaIds: ReadonlySet<number>): string {
  if (thread.type !== 'whisper' && thread.type !== 'target') return thread.label;
  const others = othersIn(thread, ownPersonaIds);
  if (others.length === 0) return thread.label;
  const names = formatPersonaNames(others);
  return thread.type === 'whisper' ? `Whisper: ${names}` : names;
}

function getThreadLabel(
  _key: string,
  type: string,
  interactions: Interaction[],
  roomName: string
): string {
  if (type === 'room') return roomName;
  if (type === 'place') {
    const first = interactions.find((i) => i.place_name);
    return first?.place_name ?? 'Place';
  }
  if (type === 'whisper') {
    const personas = getParticipantPersonas(interactions);
    return `Whisper: ${formatPersonaNames(personas)}`;
  }
  const personas = getParticipantPersonas(interactions);
  return formatPersonaNames(personas);
}

/** Quiet-room and temporary lines have no scene feed to supply receipts. */
function usesPoseReceipt(row: Interaction): boolean {
  return (
    row.availability !== 'temporary' &&
    Number(row.id) > 0 &&
    (row.scene != null || row.is_unread != null)
  );
}

// Ratified semantics (#2156, review-fixed): a thread key with a real
// `lastSeenByThread` entry counts interactions newer than it, excluding the
// viewer's own (an author never owes themself an unread badge for their own
// words). A thread key with NO entry falls back to the scene-load baseline
// scalar (`sceneBaselineId`) — this is what lets a brand-new thread that
// appears mid-session (a first whisper, say) badge unread starting from its
// very first message, instead of being silently marked "seen" the moment
// it's first observed (the old per-thread-key baseline's bug). With no entry
// AND no baseline (e.g. `/scenes/:id` passing no opts at all) unread is 0,
// exactly as before.
// Exported (#2166) so `game/attention.ts`'s `sessionAttention` can reuse the
// exact same threshold rule per thread key instead of duplicating it.
export function countUnread(
  threadInteractions: Interaction[],
  threadKey: string,
  lastSeenByThread: Record<string, number> | undefined,
  viewerPersonaId: number | null | undefined,
  sceneBaselineId: number | null | undefined,
  useReadReceipts = false
): number {
  const lastSeen = lastSeenByThread?.[threadKey];
  const threshold = lastSeen ?? sceneBaselineId;
  return threadInteractions.filter((i) => {
    if (viewerPersonaId != null && i.persona.id === viewerPersonaId) return false;
    // A live frame has no account-specific flag. Count it until REST supplies one.
    if (useReadReceipts && usesPoseReceipt(i)) return i.is_unread ?? true;
    return threshold != null && isNewerThan(Number(i.id), threshold);
  }).length;
}

/** Which channel a thread key names. */
export function channelKind(key: string): 'room' | 'place' | 'whisper' | 'target' {
  if (key === 'room') return 'room';
  if (key.startsWith('place:')) return 'place';
  if (key.startsWith('whisper:')) return 'whisper';
  return 'target';
}

export interface ThreadGroups {
  threads: Thread[];
  threadKeyMap: Map<number, string>;
  interactionsByThread: Map<string, Interaction[]>;
}

/**
 * Group a list of interactions into conversations, room first and then newest
 * first. Pure, so the conversation rail (#4129) runs the same grouping over the
 * quiet room's ambient interactions as this hook runs over the scene's.
 */
export function groupThreads(
  interactions: Interaction[],
  roomName: string,
  opts: UseThreadingOpts = {}
): ThreadGroups {
  const { lastSeenByThread, viewerPersonaId, sceneBaselineId } = opts;
  const groups = new Map<string, Interaction[]>();
  const keyMap = new Map<number, string>();
  const known = new Map(
    [...getParticipantPersonas(interactions), ...(opts.people ?? [])].map((p) => [p.id, p])
  );
  for (const interaction of interactions) {
    const key = getThreadKey(interaction);
    keyMap.set(interaction.id, key);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(interaction);
  }
  const threadList = [...groups.entries()]
    .map(([key, threadInteractions]) => {
      const type: Thread['type'] = channelKind(key);
      return {
        key,
        type,
        label: getThreadLabel(key, type, threadInteractions, roomName),
        participantPersonas: getParticipantPersonas(threadInteractions),
        addressedPersonas: getAddressedPersonas(type, threadInteractions, known),
        voicelessPersonaIds: getVoicelessPersonaIds(threadInteractions),
        latestTimestamp: threadInteractions[threadInteractions.length - 1]?.timestamp ?? '',
        unreadCount: countUnread(
          threadInteractions,
          key,
          lastSeenByThread,
          viewerPersonaId,
          sceneBaselineId,
          opts.useReadReceipts
        ),
      } as Thread;
    })
    .sort((a, b) => {
      if (a.type === 'room') return -1;
      if (b.type === 'room') return 1;
      return b.latestTimestamp.localeCompare(a.latestTimestamp);
    });
  return { threads: threadList, threadKeyMap: keyMap, interactionsByThread: groups };
}

export function useThreading(
  interactions: Interaction[],
  roomName: string,
  opts?: UseThreadingOpts
): ThreadingState {
  const [selectedThreadKey, setSelectedThread] = useState('room');
  const [enabledThreadKeys, setEnabledThreadKeys] = useState<Set<string>>(new Set());
  const [hiddenPersonaIds, setHiddenPersonaIds] = useState<Map<string, Set<number>>>(new Map());
  const isUnfiltered = enabledThreadKeys.size === 0;
  const lastSeenByThread = opts?.lastSeenByThread;
  const viewerPersonaId = opts?.viewerPersonaId;
  const sceneBaselineId = opts?.sceneBaselineId;
  const useReadReceipts = opts?.useReadReceipts;
  const people = opts?.people;

  const { threads, threadKeyMap, interactionsByThread } = useMemo(
    () =>
      groupThreads(interactions, roomName, {
        lastSeenByThread,
        viewerPersonaId,
        sceneBaselineId,
        useReadReceipts,
        people,
      }),
    [
      interactions,
      roomName,
      lastSeenByThread,
      viewerPersonaId,
      sceneBaselineId,
      useReadReceipts,
      people,
    ]
  );

  const filteredInteractions = useMemo(() => {
    // Fast path: no thread filter and no hidden personas — return interactions as-is (Fix #6)
    if (isUnfiltered && hiddenPersonaIds.size === 0) {
      return interactions;
    }

    let filtered = interactions;

    if (!isUnfiltered) {
      filtered = filtered.filter((i) => {
        const key = threadKeyMap.get(i.id) ?? getThreadKey(i);
        return enabledThreadKeys.has(key);
      });
    }

    if (hiddenPersonaIds.size > 0) {
      filtered = filtered.filter((i) => {
        const threadKey = threadKeyMap.get(i.id) ?? getThreadKey(i);
        const hidden = hiddenPersonaIds.get(threadKey);
        if (hidden && hidden.has(i.persona.id)) return false;
        return true;
      });
    }

    return filtered;
  }, [interactions, enabledThreadKeys, hiddenPersonaIds, isUnfiltered, threadKeyMap]);

  const toggleThreadVisibility = useCallback((key: string) => {
    setEnabledThreadKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
    setSelectedThread(key);
  }, []);

  const showAll = useCallback(() => {
    setEnabledThreadKeys(new Set());
    setSelectedThread('room');
  }, []);

  const resetForNewScene = useCallback(() => {
    setEnabledThreadKeys(new Set());
    setSelectedThread('room');
    setHiddenPersonaIds(new Map());
  }, []);

  const togglePersonaHidden = useCallback((threadKey: string, personaId: number) => {
    setHiddenPersonaIds((prev) => {
      const next = new Map(prev);
      const set = new Set(next.get(threadKey) ?? []);
      if (set.has(personaId)) {
        set.delete(personaId);
      } else {
        set.add(personaId);
      }
      next.set(threadKey, set);
      return next;
    });
  }, []);

  const getHiddenPersonaIds = useCallback(
    (threadKey: string) => {
      return hiddenPersonaIds.get(threadKey) ?? new Set<number>();
    },
    [hiddenPersonaIds]
  );

  return {
    threads,
    interactionsByThread,
    filteredInteractions,
    selectedThreadKey,
    enabledThreadKeys,
    hiddenPersonaIds,
    setSelectedThread,
    toggleThreadVisibility,
    showAll,
    togglePersonaHidden,
    getHiddenPersonaIds,
    resetForNewScene,
  };
}
