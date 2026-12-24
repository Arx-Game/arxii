import type { Interaction } from './types';

/** How a sent line names the line it answers, on every path that takes one. */
export interface ReplyFields {
  reply_to?: { id: number; timestamp: string };
}

/**
 * The reference an answer to *line* carries (#5778): the line's own id and time, as the reader
 * holds them. Nothing for a line of a temporary scene, whose id is negative: it was never stored,
 * so there is nothing for the server to link to.
 */
export function replyFields(line: Interaction | null | undefined): ReplyFields {
  if (!line || Number(line.id) < 1) return {};
  return { reply_to: { id: line.id, timestamp: line.timestamp } };
}
