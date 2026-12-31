/**
 * A heading or field label that may have a help entry (#5346).
 *
 * The words find their entry by themselves (owner ruling 2026-11-29). With no entry the
 * words render exactly as they were given: no button, no mouse-over, nothing to focus.
 * With one, the words become a button that shows the entry's mouse-over text on hover
 * and on keyboard focus, and opens the entry in the help panel on click. Clicking the
 * open entry's word again closes it.
 *
 * Never wrap anything that is already clickable (a card, an entry row, a choice): those
 * keep doing what they do, and a button inside a button is not valid either.
 */

import { useState, type ReactNode } from 'react';
import { HoverCard, HoverCardContent, HoverCardTrigger } from '@/components/ui/hover-card';
import { HelpText } from './HelpText';
import { useHelp } from './helpContext';
import type { HelpIndexEntry } from './types';

/** How long the mouse rests on a word before its mouse-over text appears. */
export const HELP_HOVER_DELAY_MS = 500;

/** The mouse-over's look: these utilities replace the primitive's own card look (width,
 * border, corners, fill). The houses overview's linked names wear it too (#6163). */
export const HELP_HOVER_CLASS =
  'help-hover w-max rounded-none border-0 bg-foreground px-2.5 py-1.5 text-background shadow-none';

interface HelpWordProps {
  /** The words on the page. A string, so the entry can be found by it. */
  children: string;
  /** The `CGExplanation` key the words come from, when staff can reword them in place. */
  copyKey?: string;
  /** The key of the paragraph drawn under these words, when it has one. */
  paragraphKey?: string;
  /** Per-page wait before the mouse-over appears. */
  hoverDelayMs?: number;
}

/** The words as a button, for a word that has an entry. */
function LinkedWord({
  entry,
  hoverDelayMs,
  children,
}: {
  entry: HelpIndexEntry;
  hoverDelayMs: number;
  children: string;
}) {
  const help = useHelp();
  const [hovering, setHovering] = useState(false);
  const open = help?.openEntryId === entry.id;
  const button = (
    <button
      type="button"
      className="help-word"
      aria-expanded={open}
      onClick={(event) => {
        event.stopPropagation();
        help?.toggle(entry.id);
      }}
    >
      {children}
    </button>
  );
  if (!entry.hover_text) return button;
  // The mouse-over line is not drawn while the word's own entry is open: the full text is
  // already showing. The card itself always follows the mouse (`open={hovering}`), and only
  // its content is left out. Were the card held shut instead, it would never hear the mouse
  // leave, and the line would come back when the entry closed, with no mouse on the word.
  // The card is kept mounted either way, so the button keeps its focus on a click.
  return (
    <HoverCard open={hovering} onOpenChange={setHovering} openDelay={hoverDelayMs} closeDelay={100}>
      <HoverCardTrigger asChild>{button}</HoverCardTrigger>
      {!open && (
        <HoverCardContent className={HELP_HOVER_CLASS} align="start">
          <HelpText text={entry.hover_text} />
        </HoverCardContent>
      )}
    </HoverCard>
  );
}

export function HelpWord({
  children,
  copyKey,
  paragraphKey,
  hoverDelayMs = HELP_HOVER_DELAY_MS,
}: HelpWordProps) {
  const help = useHelp();
  if (!help) return <>{children}</>;

  const entry = help.find(children);
  const word: ReactNode = entry ? (
    <LinkedWord entry={entry} hoverDelayMs={hoverDelayMs}>
      {children}
    </LinkedWord>
  ) : (
    children
  );

  if (!help.editing) return <>{word}</>;
  return (
    <>
      {word}
      <button
        type="button"
        className="help-edit-mark"
        aria-label={`Edit ${children}`}
        aria-pressed={help.editTarget?.name === children}
        onClick={(event) => {
          event.stopPropagation();
          help.edit({ name: children, copyKey, paragraphKey });
        }}
      >
        Edit
      </button>
    </>
  );
}
