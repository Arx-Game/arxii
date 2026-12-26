import { isPrivateParty } from './hooks/useThreading';
import type { Interaction } from './types';

/** How a sent line names the line it answers, on every path that takes one. */
export interface ReplyFields {
  reply_to?: { id: number; timestamp: string };
}

/**
 * The reference an answer to *line* sent as the action *key* carries (#5778): the line's own id and time, as the reader
 * holds them. Nothing for a line of a temporary scene, whose id is negative: it was never stored,
 * so there is nothing for the server to link to. Nothing either for a whisper about a line the
 * room heard: it goes to its one listener and stays out of the room's thread.
 */
export function replyFields(line: Interaction | null | undefined, key?: string): ReplyFields {
  if (!line || Number(line.id) < 1) return {};
  if (key === 'whisper' && !isPrivateParty(line)) return {};
  return { reply_to: { id: line.id, timestamp: line.timestamp } };
}
