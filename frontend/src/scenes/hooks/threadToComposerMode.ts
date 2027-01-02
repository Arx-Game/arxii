import {
  formatPersonaNames,
  isGameWritten,
  isPrivateParty,
  othersIn,
  type Thread,
} from './useThreading';
import type { ComposerMode } from '@/game/components/CommandInput';
import type { Interaction } from '../types';

/** The ways of speaking that the whole room hears. */
const ROOM_MODES: ReadonlySet<string> = new Set(['pose', 'say', 'emit']);

/**
 * A private or targeted thread as the player answers it: the others in it, and named by them. A
 * thread of poses with nobody else known in it has only the room to pose to, and says so.
 */
function answeredThread(thread: Thread, ownPersonaIds: ReadonlySet<number>): Thread {
  if (thread.type !== 'whisper' && thread.type !== 'target') return thread;
  const others = othersIn(thread, ownPersonaIds);
  if (others.length === 0) {
    return thread.type === 'target'
      ? { ...thread, type: 'room' }
      : { ...thread, participantPersonas: [] };
  }
  // A whisper goes to one person, so with several the box names the one it reaches (#5778).
  const answered = thread.type === 'whisper' ? others.slice(0, 1) : others;
  return { ...thread, participantPersonas: answered, label: formatPersonaNames(answered) };
}

/**
 * Translates a scene thread into the CommandInput composer mode that targets
 * it: room threads pose broadly, place threads use tabletalk, whisper threads
 * address their private audience, and ad-hoc target threads @-mention the
 * thread's participants.
 *
 * Extracted from `SceneInteractionPanel` (#2156) so `GamePage` — the new
 * composition root for `/game` — can reuse the same thread→composer
 * translation without duplicating it.
 *
 * The player is never a target (#5759): `ownPersonaIds` holds every face of the played
 * character.
 */
export function threadToComposerMode(
  wholeThread: Thread,
  roomName: string,
  ownPersonaIds: ReadonlySet<number>
): ComposerMode {
  const thread = answeredThread(wholeThread, ownPersonaIds);
  switch (thread.type) {
    case 'room':
      return { command: 'pose', targets: [], label: `Pose in ${roomName}` };
    case 'place':
      return {
        command: 'tt',
        targets: [],
        label: `Table talk at ${thread.label}`,
        placeId: placeIdOf(thread.key),
      };
    case 'whisper':
      return {
        command: 'whisper',
        targets: thread.participantPersonas.map((p) => p.name),
        targetPersonaId: thread.participantPersonas[0]?.id,
        label: `Whisper to ${thread.label.replace('Whisper: ', '')}`,
      };
    case 'target':
      return {
        command: 'pose',
        targets: thread.participantPersonas.map((p) => p.name),
        targetPersonaId: thread.participantPersonas[0]?.id,
        label: `Pose to ${thread.label}`,
      };
  }
}

/**
 * Composer mode for the conversation the rail has selected (#4129, formerly a
 * tab, #2165) — always `locked`. Prefers the resolved thread; a key whose
 * thread hasn't backfilled yet derives a safe audience from the key shape
 * alone. An unresolved whisper key yields `targets: []`, which CommandInput's
 * whisper guard refuses to send — fail-closed beats mis-sending to the room.
 * A page row (`page:<persona id>`) addresses the OOC page command to its
 * correspondent by name.
 */
export function tabKeyToComposerMode(
  key: string,
  threads: Thread[],
  roomName: string,
  ownPersonaIds: ReadonlySet<number>,
  pageCorrespondent?: string
): ComposerMode {
  if (key.startsWith('page:')) {
    return pageCorrespondent
      ? {
          command: 'page',
          targets: [pageCorrespondent],
          label: `Page ${pageCorrespondent}`,
          locked: true,
        }
      : { command: 'page', targets: [], label: 'Page', locked: true };
  }
  const thread = threads.find((t) => t.key === key);
  if (thread) return { ...threadToComposerMode(thread, roomName, ownPersonaIds), locked: true };
  if (key.startsWith('place:')) {
    return {
      command: 'tt',
      targets: [],
      label: 'Tabletalk',
      locked: true,
      placeId: placeIdOf(key),
    };
  }
  if (key.startsWith('whisper:')) {
    return { command: 'whisper', targets: [], label: 'Whisper', locked: true };
  }
  return { command: 'pose', targets: [], label: `Pose in ${roomName}`, locked: true };
}

/** The table a `place:<id>` conversation is held at. */
function placeIdOf(key: string): number {
  return Number(key.slice('place:'.length));
}

/**
 * The composer mode while the player answers *line* (#5778): the people who could read the line
 * read the answer, whatever conversation is selected.
 *
 * A whisper or a mutter is whispered back, table talk goes to its table, and a line the game
 * wrote is answered to the room, because its writer is the Narrator and hears nothing. Any other
 * line was heard by the room, so the way of speaking the player had chosen stands.
 */
export function replyComposerMode(
  line: Interaction,
  current: ComposerMode,
  roomName: string,
  ownPersonaIds: ReadonlySet<number>
): ComposerMode {
  if (isPrivateParty(line)) {
    if (!ownPersonaIds.has(line.persona.id)) {
      const { id, name } = line.persona;
      return {
        command: 'whisper',
        targets: [name],
        targetPersonaId: id,
        label: `Whisper to ${name}`,
        locked: true,
      };
    }
    return current.command === 'whisper'
      ? current
      : { command: 'whisper', targets: [], label: 'Whisper', locked: true };
  }
  if (line.place != null) {
    return {
      command: 'tt',
      targets: [],
      label: `Table talk at ${line.place_name ?? 'Place'}`,
      locked: true,
      placeId: line.place,
    };
  }
  if (isGameWritten(line) && ROOM_MODES.has(current.command)) {
    const mode = current.command.charAt(0).toUpperCase() + current.command.slice(1);
    return { ...current, targets: [], targetPersonaId: undefined, label: `${mode} in ${roomName}` };
  }
  return current;
}

/**
 * Composer mode for a channel row in the rail (#3299): always `locked`, posting
 * through the channels REST API. `speaker` is who the player speaks as there: the
 * label names them (#6266), so a player of several characters sees who will speak,
 * and without one `channelId` is left out and the composer refuses to send.
 */
export function channelRowComposerMode(
  channel: { id: number; name: string },
  speaker: string | null
): ComposerMode {
  return {
    command: 'channel',
    targets: [],
    label: speaker ? `Talk in ${channel.name} as ${speaker}` : `Talk in ${channel.name}`,
    locked: true,
    ...(speaker ? { channelId: channel.id } : {}),
  };
}
