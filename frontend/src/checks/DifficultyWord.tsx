import type { HTMLAttributes } from 'react';
import { cn } from '@/lib/utils';

const MINUS = '−';

/** The gap with an explicit sign and a true minus sign: `+1`, `0`, `−1`. */
function formatGap(gap: number): string {
  if (gap > 0) return `+${gap}`;
  if (gap < 0) return `${MINUS}${Math.abs(gap)}`;
  return '0';
}

/** The pill's colour runs from teal for an easy gap to red for a hopeless one. */
function wordClasses(gap: number | null): string {
  if (gap === null || gap >= 2) {
    return 'border-teal-700 bg-teal-700/15 text-teal-900 dark:bg-teal-700/20 dark:text-teal-200';
  }
  if (gap >= 1) {
    return 'border-sky-700 bg-sky-700/15 text-sky-900 dark:bg-sky-700/20 dark:text-sky-200';
  }
  if (gap >= -2) {
    return 'border-yellow-700 bg-yellow-700/15 text-yellow-900 dark:bg-yellow-700/20 dark:text-yellow-200';
  }
  if (gap >= -4) {
    return 'border-orange-700 bg-orange-700/15 text-orange-900 dark:bg-orange-700/20 dark:text-orange-200';
  }
  return 'border-red-800 bg-red-800/15 text-red-900 dark:bg-red-800/20 dark:text-red-200';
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
        wordClasses(gap)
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
