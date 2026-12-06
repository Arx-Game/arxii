import type { KeyboardEvent } from 'react';
import { cn } from '@/lib/utils';
import { DifficultyWord } from './DifficultyWord';
import { useDifficultyWords } from './queries';

/**
 * The six difficulty words as a radio group, for a GM calling a check and a staff author
 * setting one mission option (#5405). `value` is the stored difficulty key.
 */
export function DifficultyWordPicker({
  value,
  onChange,
  showGap = true,
}: {
  value: string;
  onChange: (key: string) => void;
  /** Whether each word carries its signed rank gap. */
  showGap?: boolean;
}) {
  const { data: words = [] } = useDifficultyWords();

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const forward = event.key === 'ArrowRight' || event.key === 'ArrowDown';
    const backward = event.key === 'ArrowLeft' || event.key === 'ArrowUp';
    if ((!forward && !backward) || words.length === 0) return;
    event.preventDefault();
    const current = words.findIndex((entry) => entry.key === value);
    const nextIndex = (current + (forward ? 1 : -1) + words.length) % words.length;
    onChange(words[nextIndex].key);
    event.currentTarget.querySelectorAll<HTMLElement>('[role="radio"]')[nextIndex]?.focus();
  }

  return (
    <div
      role="radiogroup"
      aria-label="Difficulty"
      className="flex flex-wrap gap-1.5"
      onKeyDown={handleKeyDown}
    >
      {words.map((entry) => {
        const selected = entry.key === value;
        return (
          <button
            key={entry.key}
            type="button"
            role="radio"
            aria-checked={selected}
            aria-label={entry.word}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(entry.key)}
            className={cn(
              'rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              selected ? 'opacity-100 ring-2 ring-ring/40' : 'opacity-55'
            )}
          >
            <DifficultyWord word={entry.word} gap={showGap ? entry.rank_gap : null} />
          </button>
        );
      })}
    </div>
  );
}
