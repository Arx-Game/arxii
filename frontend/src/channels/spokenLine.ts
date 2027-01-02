/**
 * Who said it and what, as one channel line reads (#6266): `hi` is "Ariel: hi", and a line
 * that opens with a colon is a pose, so `:waves.` is "Ariel waves." and `:'s here` is
 * "Ariel's here". A smiley (`:)`, `:P`, `:'(`) is not a pose. The server writes the same line for
 * MUD clients (`spoken_line` in `world/channels/services.py`).
 */
export function afterSpeaker(body: string): string {
  const pose = /^:\s*(?=\p{L}{2}|['’,]\s?\p{L})(.+)$/su.exec(body)?.[1];
  if (pose === undefined) return `: ${body}`;
  return /^['’,]/.test(pose) ? pose : ` ${pose}`;
}
