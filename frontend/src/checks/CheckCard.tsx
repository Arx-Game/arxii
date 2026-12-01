import { useState, type ReactNode } from 'react';
import { cn } from '@/lib/utils';
import { DifficultyWord } from './DifficultyWord';
import { levelColor } from './levelColors';
import type { CheckCardData } from './types';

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
          <DifficultyWord
            word={card.difficulty_word}
            gap={card.rank_gap}
            tabIndex={0}
            onMouseEnter={() => setShowChances(true)}
            onMouseLeave={() => setShowChances(false)}
            onFocus={() => setShowChances(true)}
            onBlur={() => setShowChances(false)}
          />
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
