import { useState, type ReactNode } from 'react';
import { cn } from '@/lib/utils';
import { levelColor } from './levelColors';
import type { CheckCardData } from './types';

const MINUS = '−';

/** The gap with an explicit sign and a true minus sign: `+1`, `0`, `−1`. */
function formatGap(gap: number): string {
  if (gap > 0) return `+${gap}`;
  if (gap < 0) return `${MINUS}${Math.abs(gap)}`;
  return '0';
}

/** The pill's colour runs from teal for an easy gap to red for a hopeless one. */
function wordClasses(gap: number | null): string {
  if (gap === null || gap >= 2) return 'border-teal-700 bg-teal-700/20 text-teal-200';
  if (gap >= 1) return 'border-sky-700 bg-sky-700/20 text-sky-200';
  if (gap >= -2) return 'border-yellow-700 bg-yellow-700/20 text-yellow-200';
  if (gap >= -4) return 'border-orange-700 bg-orange-700/20 text-orange-200';
  return 'border-red-800 bg-red-800/20 text-red-200';
}

/**
 * What a roll can do before it is made: the check, its difficulty word, and one row per
 * result with the outcomes that can follow. The chance of each result shows only while the
 * difficulty word is hovered or focused.
 */
export function CheckCard({
  card,
  title,
  children,
}: {
  card: CheckCardData;
  title?: string;
  children?: ReactNode;
}) {
  const [showChances, setShowChances] = useState(false);
  const anyHidden = card.results.some((result) => result.outcomes.some((o) => o.hidden));

  return (
    <div className="flex min-w-0 flex-col gap-2.5 rounded-lg border border-zinc-800 bg-zinc-900 p-3.5 text-zinc-100">
      {title ? <div className="font-serif text-[15px] tracking-wide">{title}</div> : null}
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span>{card.check_name}</span>
        {card.difficulty_word !== null ? (
          <span
            tabIndex={0}
            data-testid="difficulty-word"
            className={cn(
              'inline-flex items-baseline gap-1.5 rounded-full border px-2.5 py-0.5 text-[13px] font-semibold',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
              wordClasses(card.rank_gap)
            )}
            onMouseEnter={() => setShowChances(true)}
            onMouseLeave={() => setShowChances(false)}
            onFocus={() => setShowChances(true)}
            onBlur={() => setShowChances(false)}
          >
            {card.difficulty_word}
            {card.rank_gap !== null ? (
              <span className="font-mono text-xs font-normal opacity-90">
                ({formatGap(card.rank_gap)})
              </span>
            ) : null}
          </span>
        ) : null}
      </div>
      <div className="text-xs text-zinc-400">Results</div>
      <div className="flex flex-col gap-1.5">
        {card.results.map((result) => (
          <div
            key={result.success_level}
            className="grid grid-cols-[9px_minmax(96px,auto)_1fr] items-center gap-x-2 text-[13px]"
          >
            <span
              className={cn('h-[9px] w-[9px] rounded-sm', levelColor(result.success_level).bg)}
            />
            <span>
              {result.name}
              {showChances && result.chance_percent !== null ? (
                <span className="ml-1.5 font-mono text-xs text-zinc-400">
                  {result.chance_percent}%
                </span>
              ) : null}
              {result.can_kill ? (
                <span className="ml-1.5 whitespace-nowrap rounded border border-red-700 px-1.5 text-[11.5px] font-semibold text-red-300">
                  Can kill
                </span>
              ) : null}
            </span>
            <span className="flex flex-wrap gap-1.5">
              {result.outcomes.map((outcome, index) =>
                outcome.hidden ? (
                  <span
                    key={index}
                    className="rounded-[5px] border border-dashed border-zinc-700 bg-zinc-800 px-1.5 text-[12.5px] font-bold text-zinc-400"
                  >
                    ?
                  </span>
                ) : (
                  <span
                    key={index}
                    className={cn(
                      'rounded-[5px] border bg-zinc-800 px-1.5 text-[12.5px]',
                      outcome.can_kill
                        ? 'border-red-700 font-semibold text-red-300'
                        : 'border-zinc-700'
                    )}
                  >
                    {outcome.label}
                  </span>
                )
              )}
            </span>
          </div>
        ))}
      </div>
      {anyHidden ? <div className="text-xs text-zinc-400">? Undiscovered</div> : null}
      {children}
    </div>
  );
}
