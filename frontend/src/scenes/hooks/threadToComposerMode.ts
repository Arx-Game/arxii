import type { Thread } from './useThreading';
import type { ComposerMode } from '@/game/components/CommandInput';

/**
 * Translates a scene thread into the CommandInput composer mode that targets
 * it: room threads pose broadly, place threads use tabletalk, whisper threads
 * address their private audience, and ad-hoc target threads @-mention the
 * thread's participants.
 *
 * Extracted from `SceneInteractionPanel` (#2156) so `GamePage` — the new
 * composition root for `/game` — can reuse the same thread→composer
 * translation without duplicating it.
 */
export function threadToComposerMode(thread: Thread, roomName: string): ComposerMode {
  switch (thread.type) {
    case 'room':
      return { command: 'pose', targets: [], label: `Pose in ${roomName}` };
    case 'place':
      return { command: 'tt', targets: [], label: `Table talk at ${thread.label}` };
    case 'whisper':
      return {
        command: 'whisper',
        targets: thread.participantPersonas.map((p) => p.name),
        label: `Whisper to ${thread.label.replace('Whisper: ', '')}`,
      };
    case 'target':
      return {
        command: 'pose',
        targets: thread.participantPersonas.map((p) => p.name),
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
  if (thread) return { ...threadToComposerMode(thread, roomName), locked: true };
  if (key.startsWith('place:')) {
    return { command: 'tt', targets: [], label: 'Tabletalk', locked: true };
  }
  if (key.startsWith('whisper:')) {
    return { command: 'whisper', targets: [], label: 'Whisper', locked: true };
  }
  return { command: 'pose', targets: [], label: `Pose in ${roomName}`, locked: true };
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
    label: `Post in ${channel.name}`,
    locked: true,
    ...(canSpeak ? { channelId: channel.id } : {}),
  };
}
