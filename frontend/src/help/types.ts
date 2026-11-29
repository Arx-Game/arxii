/**
 * Help entries (#5346): out-of-character explanations a heading or label links to.
 *
 * The rows come from Evennia's own help table through `/api/help/entries/`, the table
 * telnet `help` reads.
 */

/** What a page needs to link a word: the names an entry answers to and its mouse-over text. */
export interface HelpIndexEntry {
  id: number;
  name: string;
  category: string;
  aliases: string[];
  hover_text: string;
}

/** One entry with its main text, the text telnet `help` prints. */
export interface HelpEntryDetail extends HelpIndexEntry {
  text: string;
}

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
  /** `text` or `hover` for a help entry; absent for a row of CG copy. */
  field?: 'text' | 'hover';
  text: string;
  created_at: string;
  saved_by: string;
}

/** The thing the staff editor is open on: a heading or label, by the words it shows. */
export interface HelpEditTarget {
  /** The words on the page. A heading finds its help entry by these. */
  name: string;
  /** The `CGExplanation` key the words come from, when staff can reword them. */
  copyKey?: string;
  /** The key of the paragraph drawn under the heading, when it has one. */
  paragraphKey?: string;
}

/** The form two names are compared in: case and surrounding spaces ignored. */
export function normalizeHelpName(name: string): string {
  return name.split(/\s+/).filter(Boolean).join(' ').toLowerCase();
}
