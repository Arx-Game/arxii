/**
 * The colour of a warning about a place that tests a cast or a pull (#3771): amber at the
 * first stage, red at the second, green while she is Fortified.
 */
const TONES: Record<string, string> = {
  first: 'text-amber-700 dark:text-amber-400',
  second: 'text-red-600 dark:text-red-400',
  fortified: 'text-emerald-600 dark:text-emerald-400',
};

/** The tone for `stage`; the muted tone when the server names none. */
export function placeHintTone(stage: string | null | undefined): string {
  return (stage && TONES[stage]) || 'text-muted-foreground';
}
