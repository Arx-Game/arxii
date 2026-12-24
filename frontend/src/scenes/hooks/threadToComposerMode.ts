import { formatPersonaNames, othersIn, type Thread } from './useThreading';
import type { ComposerMode } from '@/game/components/CommandInput';

const NO_FACES: ReadonlySet<number> = new Set();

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
  return { ...thread, participantPersonas: others, label: formatPersonaNames(others) };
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
 * character. The room and a table address nobody by name, so a caller that can only have one
 * of those leaves it out.
 */
export function threadToComposerMode(
  wholeThread: Thread,
  roomName: string,
  ownPersonaIds: ReadonlySet<number> = NO_FACES
): ComposerMode {
  const thread = answeredThread(wholeThread, ownPersonaIds);
  switch (thread.type) {
    case 'room':
      return { command: 'pose', targets: [], label: `Pose → ${roomName}` };
    case 'place':
      return { command: 'tt', targets: [], label: `TT → ${thread.label}` };
    case 'whisper':
      return {
        command: 'whisper',
        targets: thread.participantPersonas.map((p) => p.name),
        label: `Whisper → ${thread.label.replace('Whisper: ', '')}`,
      };
    case 'target':
      return {
        command: 'pose',
        targets: thread.participantPersonas.map((p) => p.name),
        label: `Pose → ${thread.label}`,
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
          label: `Page → ${pageCorrespondent}`,
          locked: true,
        }
      : { command: 'page', targets: [], label: 'Page', locked: true };
  }
  const thread = threads.find((t) => t.key === key);
  if (thread) return { ...threadToComposerMode(thread, roomName, ownPersonaIds), locked: true };
  if (key.startsWith('place:')) {
    return { command: 'tt', targets: [], label: 'Tabletalk', locked: true };
  }
  if (key.startsWith('whisper:')) {
    return { command: 'whisper', targets: [], label: 'Whisper', locked: true };
  }
  return { command: 'pose', targets: [], label: `Pose → ${roomName}`, locked: true };
}

/**
 * Composer mode for a channel row in the rail (#3299): always `locked`, posting
 * through the channels REST API. `channelId` is set only once the player has a
 * speaker chosen in that channel; without it the composer refuses to send.
 */
export function channelRowComposerMode(
  channel: { id: number; name: string },
  canSpeak: boolean
): ComposerMode {
  return {
    command: 'channel',
    targets: [],
    label: `Channel → ${channel.name}`,
    locked: true,
    ...(canSpeak ? { channelId: channel.id } : {}),
  };
}
