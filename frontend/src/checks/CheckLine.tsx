import { useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { cn } from '@/lib/utils';
import { CanKillMark } from './CanKillMark';
import { CheckModifiers } from './CheckModifiers';
import { DifficultyWord } from './DifficultyWord';
import { levelColor } from './levelColors';
import type { CheckLineData } from './types';
import { useHeldLine, withoutResult } from './wheelHold';

type Standout = 'gold' | 'red' | null;

function standout(line: CheckLineData): Standout {
  if (!line.is_critical || line.success_level === null) return null;
  return line.success_level > 0 ? 'gold' : 'red';
}

const STANDOUT_CLASSES: Record<'gold' | 'red', string> = {
  gold: 'shadow-[0_0_14px_#ca8a0455]',
  red: 'shadow-[0_0_14px_#b91c1c55]',
};

/**
 * One roll in the feed: who rolled, the check, its difficulty word, the success level and
 * what it led to. The roller can open their own modifier list under it; nobody else gets
 * the control, and nothing for the list is fetched for them. While the wheel that decides
 * the roll is still to land the line carries no result.
 */
export function CheckLine({
  line: rolled,
  who,
  isMine,
  held = false,
  interactionId,
}: {
  line: CheckLineData;
  who: string;
  isMine: boolean;
  /** The caller already knows a wheel is still to land for this roll (a mission result). */
  held?: boolean;
  /** The feed row this line sits on, so a wheel for another row does not hold it. */
  interactionId?: number;
}) {
  const [open, setOpen] = useState(false);
  const matched = useHeldLine(rolled, interactionId);
  const line = held ? withoutResult(rolled) : matched;
  const mark = standout(line);
  const border =
    mark !== null && line.success_level !== null
      ? levelColor(line.success_level).border
      : 'border-border';

  return (
    <div
      data-testid="check-line"
      data-standout={mark ?? undefined}
      className={cn(
        'flex flex-wrap items-center gap-x-2 gap-y-1.5 rounded-md border bg-card px-2.5 py-1.5',
        'text-[13.5px] text-card-foreground',
        border,
        mark !== null && STANDOUT_CLASSES[mark]
      )}
    >
      <span className="font-semibold">{who}</span>
      <span>{line.check_name}</span>
      {line.difficulty_word !== null ? (
        <DifficultyWord word={line.difficulty_word} gap={line.rank_gap} />
      ) : null}
      {line.success_level_name !== '' ? (
        <span
          className={cn(
            'font-semibold',
            mark === 'gold' && 'text-yellow-700 dark:text-yellow-300',
            mark === 'red' && 'text-red-700 dark:text-red-300'
          )}
        >
          {line.success_level_name}
        </span>
      ) : null}
      {line.outcome_label !== '' ? (
        <span
          data-testid="check-line-outcome"
          className="rounded-[5px] border border-border bg-muted px-1.5 text-[12.5px]"
        >
          {line.outcome_label}
        </span>
      ) : null}
      {line.can_kill ? <CanKillMark /> : null}
      {isMine ? (
        <button
          type="button"
          aria-label="Modifiers"
          aria-expanded={open}
          onClick={() => setOpen((value) => !value)}
          className="ml-auto rounded p-0.5 text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <ChevronDown className={cn('h-4 w-4 transition-transform', open && 'rotate-180')} />
        </button>
      ) : null}
      {isMine && open ? <CheckModifiers outcomeId={line.outcome_id} /> : null}
    </div>
  );
}
