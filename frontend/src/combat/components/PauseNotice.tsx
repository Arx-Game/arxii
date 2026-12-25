/**
 * PauseNotice: that a fight or battle is paused, and whose return it waits for (#5770).
 *
 * `waitingFor` is empty when a GM paused the fight; then only the first sentence shows. The
 * telnet line (`pause_line` in `world/roster/services/presence.py`) says the same words.
 */

const names = new Intl.ListFormat('en-US', { style: 'long', type: 'conjunction' });

export function PauseNotice({
  what,
  waitingFor,
}: {
  what: 'fight' | 'battle';
  waitingFor: string[];
}) {
  return (
    <output
      className="block rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-foreground"
      data-testid="pause-notice"
    >
      {`The ${what} is paused.`}
      {waitingFor.length > 0 && ` The ${what} waits for ${names.format(waitingFor)}.`}
    </output>
  );
}
