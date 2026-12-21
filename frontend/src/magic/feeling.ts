/**
 * Declaring a feeling (#5614): what the "Feeling" row of a pose holds and what it sends.
 *
 * A pose can name what her character feels. A word alone only sets the mood. A word with a
 * reason also lays that feeling on her, `depth` levels at a time, and the resonances it stirs
 * kindle. The row's state is a `FeelingDraft`: whether the row is open, which word is chosen,
 * the reason and how many levels to add. The optional fields the server takes come from
 * `feelingFields`.
 */

/** The row's switch, the word chosen (null until one is), the reason and the levels to add. */
export interface FeelingDraft {
  on: boolean;
  moodId: number | null;
  reason: string;
  /** Levels to add with the reason; at least 1. */
  depth: number;
}

/** The idle row: feeling nothing in particular. */
export const NO_FEELING: FeelingDraft = { on: false, moodId: null, reason: '', depth: 1 };

/** The fields a pose request carries for a feeling (none when idle). */
export interface FeelingFields {
  mood_id?: number;
  /** Present only when the writer gave a reason. */
  mood_reason?: string;
  /** Present only with a reason: a word alone has no depth. */
  mood_depth?: number;
}

/** The request fields for the draft: nothing while it is off or no word is chosen. */
export function feelingFields(draft: FeelingDraft): FeelingFields {
  if (!draft.on || draft.moodId === null) return {};
  const reason = draft.reason.trim();
  if (!reason) return { mood_id: draft.moodId };
  return { mood_id: draft.moodId, mood_reason: reason, mood_depth: draft.depth };
}

/** The draft after the writer flips the switch; closing it forgets every choice. */
export function toggleFeeling(draft: FeelingDraft): FeelingDraft {
  return draft.on ? NO_FEELING : { ...draft, on: true };
}

/** The draft after the writer chooses a word (null clears it); the depth starts again at 1. */
export function chooseFeeling(draft: FeelingDraft, moodId: number | null): FeelingDraft {
  return { ...draft, moodId, depth: 1 };
}

/** The draft after the writer types a reason. */
export function setFeelingReason(draft: FeelingDraft, reason: string): FeelingDraft {
  return { ...draft, reason };
}

/** The draft after the writer sets the levels to add, kept from 1 to `max`. */
export function setFeelingDepth(draft: FeelingDraft, depth: number, max: number): FeelingDraft {
  const wanted = Number.isFinite(depth) ? Math.trunc(depth) : 1;
  return { ...draft, depth: Math.min(Math.max(wanted, 1), Math.max(max, 1)) };
}
