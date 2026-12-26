/**
 * What a beat is called in lists: its authored hint, else what the GM wrote about it (the
 * server sends that to the people running the story only), else a neutral placeholder when it
 * is secret, or a bare label.
 */
export function beatLabel(beat: {
  player_hint?: string | null;
  visibility?: string;
  internal_description?: string | null;
}): string {
  if (beat.player_hint && beat.player_hint.trim()) return beat.player_hint;
  if (beat.internal_description?.trim()) return beat.internal_description;
  if (beat.visibility === 'secret') return '(Hidden Beat)';
  return 'Beat';
}
