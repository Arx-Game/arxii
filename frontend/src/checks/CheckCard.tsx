import { useState, type ReactNode } from 'react';
import { cn } from '@/lib/utils';
import { CanKillMark } from './CanKillMark';
import { DifficultyWord } from './DifficultyWord';
import { levelColor } from './levelColors';
import type { CheckCardData } from './types';

/**
 * What a roll can do before it is made: the check, its difficulty word, and one row per
 * result with the outcomes that can follow. The chance of each result shows only while the
 * difficulty word is hovered or focused. A card given `hideBareResults` shows no results
 * list when no result leads to an outcome or can kill (a check called for with no
 * consequences set).
 */
export function CheckCard({
  card,
  title,
  hideBareResults = false,
  children,
}: {
  card: CheckCardData;
  title?: string;
  hideBareResults?: boolean;
  children?: ReactNode;
}) {
  const [showChances, setShowChances] = useState(false);
  const anyHidden = card.results.some((result) => result.outcomes.some((o) => o.hidden));
  const showResults =
    !hideBareResults ||
    card.results.some((result) => result.outcomes.length > 0 || result.can_kill);

  return (
    <div className="flex min-w-0 flex-col gap-2.5 rounded-lg border border-border bg-card p-3.5 text-card-foreground">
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
      {showResults ? (
        <>
          <div className="text-xs text-muted-foreground">Results</div>
          <div className="flex flex-col gap-1.5">
            {card.results.map((result) => (
              <div
                key={result.success_level}
                className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px]"
              >
                <span
                  className={cn(
                    'h-[9px] w-[9px] shrink-0 rounded-sm',
                    levelColor(result.success_level).bg
                  )}
                />
                <span className="min-w-24">
                  {result.name}
                  {showChances && result.chance_percent !== null ? (
                    <span className="ml-1.5 font-mono text-xs text-muted-foreground">
                      {result.chance_percent}%
                    </span>
                  ) : null}
                  {result.can_kill ? (
                    <span className="ml-1.5">
                      <CanKillMark />
                    </span>
                  ) : null}
                </span>
                {result.outcomes.length > 0 ? (
                  <span className="flex min-w-0 flex-1 basis-40 flex-wrap gap-1.5">
                    {result.outcomes.map((outcome, index) =>
                      outcome.hidden ? (
                        <span
                          key={index}
                          className="rounded-[5px] border border-dashed border-border bg-muted px-1.5 text-[12.5px] font-bold text-muted-foreground"
                        >
                          ?
                        </span>
                      ) : (
                        <span
                          key={index}
                          className={cn(
                            'max-w-full break-words rounded-[5px] border bg-muted px-1.5 text-[12.5px]',
                            outcome.can_kill
                              ? 'border-red-600 font-semibold text-red-700 dark:border-red-700 dark:text-red-300'
                              : 'border-border'
                          )}
                        >
                          {outcome.label}
                        </span>
                      )
                    )}
                  </span>
                ) : null}
              </div>
            ))}
          </div>
        </>
      ) : null}
      {anyHidden ? <div className="text-xs text-muted-foreground">? Undiscovered</div> : null}
      {children}
    </div>
  );
}
