/**
 * What a page of entries says about itself (#3941).
 *
 * Search's "About someone" list and a writer's About filters are the same
 * question asked in two places — who the entries in front of the reader are
 * about — so the answer is derived once, here, from the rows the page already
 * holds. No endpoint: this is a way into what is on the page, not a catalogue.
 */
import { cn } from '@/lib/utils';

import type { JournalEntrySummary } from './api';

/** The band a private entry wears, in both places that draw one (#3941, #3957). */
export const BLACK_JOURNAL_BAND = 'Black journal';

/** An entry row's own classes: hairline-separated, night ground when private. */
export function entryRowClass({
  isBlack,
  isRevealed,
}: {
  isBlack?: boolean;
  isRevealed?: boolean;
} = {}): string {
  return cn(
    'grid gap-[.35rem] border-t py-[1.1rem] first:border-t-0 first:pt-0',
    isBlack && 'jr-black my-[.35rem] border-t-0 px-5 first:border-t first:pt-[1.1rem]',
    isRevealed && 'border-l-[3px] border-l-primary pl-4'
  );
}

/** One face the current rows are about, with how many of them are. */
export interface AboutSubject {
  /** Persona id. */
  id: number;
  name: string;
  count: number;
}

/** Who these entries are about, most-written-about first. */
export function subjectsOf(rows: JournalEntrySummary[]): AboutSubject[] {
  const found = new Map<number, AboutSubject>();
  for (const row of rows) {
    if (row.about_persona === null || !row.about_name) continue;
    const seen = found.get(row.about_persona);
    if (seen) {
      seen.count += 1;
      continue;
    }
    found.set(row.about_persona, { id: row.about_persona, name: row.about_name, count: 1 });
  }
  return [...found.values()].sort((a, b) => b.count - a.count);
}

/** Every tag worn by these entries, in the order they first appear. */
export function tagsOf(rows: JournalEntrySummary[]): string[] {
  const names = new Set<string>();
  for (const row of rows) {
    for (const tag of row.tags) names.add(tag.name);
  }
  return [...names];
}
