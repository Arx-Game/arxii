import type { HTMLAttributes } from 'react';
import { cn } from '@/lib/utils';

const MINUS = '−';

/** The gap with an explicit sign and a true minus sign: `+1`, `0`, `−1`. */
function formatGap(gap: number): string {
  if (gap > 0) return `+${gap}`;
  if (gap < 0) return `${MINUS}${Math.abs(gap)}`;
  return '0';
}

type Tone = 'teal' | 'sky' | 'amber' | 'orange' | 'red';

/** The classes of each tone, light and dark theme together. */
const TONE_CLASSES: Record<Tone, string> = {
  teal: 'border-teal-700 bg-teal-700/15 text-teal-900 dark:bg-teal-700/20 dark:text-teal-200',
  sky: 'border-sky-700 bg-sky-700/15 text-sky-900 dark:bg-sky-700/20 dark:text-sky-200',
  amber: 'border-amber-700 bg-amber-700/15 text-amber-900 dark:bg-amber-700/20 dark:text-amber-200',
  orange:
    'border-orange-700 bg-orange-700/15 text-orange-900 dark:bg-orange-700/20 dark:text-orange-200',
  red: 'border-red-800 bg-red-800/15 text-red-900 dark:bg-red-800/20 dark:text-red-200',
};

/** The tone of each word a GM or a chart can name; staff may name others. */
const TONE_OF_WORD: Record<string, Tone> = {
  trivial: 'teal',
  easy: 'teal',
  normal: 'sky',
  hard: 'amber',
  daunting: 'orange',
  harrowing: 'red',
  impossible: 'red',
};

/** A word the table does not know takes the tone of its gap, teal easy to red hopeless. */
function toneOfGap(gap: number | null): Tone {
  if (gap === null || gap >= 2) return 'teal';
  if (gap >= 1) return 'sky';
  if (gap >= -2) return 'amber';
  if (gap >= -4) return 'orange';
  return 'red';
}

/** The pill's colour follows its word, so a word keeps its colour at every gap. */
function wordClasses(word: string, gap: number | null): string {
  return TONE_CLASSES[TONE_OF_WORD[word.toLowerCase()] ?? toneOfGap(gap)];
}

/** The pointer and focus handlers and the tab stop a caller may give a pill. */
type DifficultyWordEvents = Pick<
  HTMLAttributes<HTMLSpanElement>,
  'tabIndex' | 'onMouseEnter' | 'onMouseLeave' | 'onFocus' | 'onBlur'
>;

/**
 * The difficulty word as a pill, with its signed gap when there is one. A pill given a
 * tab stop shows a focus ring; one without a tab stop looks the same as it always did.
 */
export function DifficultyWord({
  word,
  gap,
  ...events
}: { word: string; gap: number | null } & DifficultyWordEvents) {
  return (
    <span
      data-testid="difficulty-word"
      className={cn(
        'inline-flex items-baseline gap-1.5 rounded-full border px-2.5 py-0.5 text-[13px] font-semibold',
        events.tabIndex !== undefined &&
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
        wordClasses(word, gap)
      )}
      {...events}
    >
      {word}
      {gap !== null ? (
        <span className="font-mono text-xs font-normal opacity-90">({formatGap(gap)})</span>
      ) : null}
    </span>
  );
}
