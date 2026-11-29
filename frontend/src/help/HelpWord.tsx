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

import type { ReactNode } from 'react';
import { HoverCard, HoverCardContent, HoverCardTrigger } from '@/components/ui/hover-card';
import { HelpText } from './HelpText';
import { useHelp } from './helpContext';

/** How long the mouse rests on a word before its mouse-over text appears. */
export const HELP_HOVER_DELAY_MS = 500;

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

export function HelpWord({
  children,
  copyKey,
  paragraphKey,
  hoverDelayMs = HELP_HOVER_DELAY_MS,
}: HelpWordProps) {
  const help = useHelp();
  if (!help) return <>{children}</>;

  const entry = help.find(children);
  let word: ReactNode = children;
  if (entry) {
    const open = help.openEntryId === entry.id;
    const button = (
      <button
        type="button"
        className="help-word"
        aria-expanded={open}
        onClick={(event) => {
          event.stopPropagation();
          help.toggle(entry.id);
        }}
      >
        {children}
      </button>
    );
    word = entry.hover_text ? (
      <HoverCard openDelay={hoverDelayMs} closeDelay={100}>
        <HoverCardTrigger asChild>{button}</HoverCardTrigger>
        <HoverCardContent className="help-hover" align="start">
          <HelpText text={entry.hover_text} />
        </HoverCardContent>
      </HoverCard>
    ) : (
      button
    );
  }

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
