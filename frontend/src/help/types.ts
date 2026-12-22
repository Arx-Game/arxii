/**
 * Help entries (#5346): out-of-character explanations a heading or label links to.
 *
 * The rows come from Evennia's own help table through `/api/help/entries/`, the table
 * telnet `help` reads.
 */

import type { components } from '@/generated/api';

/** What a page needs to link a word: the names an entry answers to and its mouse-over text. */
export type HelpIndexEntry = components['schemas']['HelpEntryList'];

/** One entry with its main text, the text telnet `help` prints. */
export type HelpEntryDetail = components['schemas']['HelpEntryDetail'];

/** The words of an entry as the staff editor saves them. Never a lock or a category. */
export interface HelpEntryWrite {
  name: string;
  text: string;
  hover_text: string;
  aliases: string[];
}

/** A text a save replaced, kept so it can be put back. */
export interface TextVersion {
  id: number;
  /** Which of a row's texts this was: `text` or `hover` for a help entry, the column's
   * name for a card or a modifier target (#5654); absent for a row of CG copy. */
  field?: string;
  text: string;
  created_at: string;
  saved_by: string;
}

/** The thing the staff editor is open on: a heading or label, by the words it shows, or
 * a card (#5654). */
export interface HelpEditTarget {
  /** The words on the page. A heading finds its help entry by these; a card shows its name. */
  name: string;
  /** The card's distinction, when the editor is open on a card and not on a heading. */
  distinctionId?: number;
  /** The `CGExplanation` key the words come from, when staff can reword them. */
  copyKey?: string;
  /** The key of the paragraph drawn under the heading, when it has one. */
  paragraphKey?: string;
}

/** The form two names are compared in: case and surrounding spaces ignored. */
export function normalizeHelpName(name: string): string {
  return name.split(/\s+/).filter(Boolean).join(' ').toLowerCase();
}
