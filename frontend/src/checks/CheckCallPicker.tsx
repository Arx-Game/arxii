import type { KeyboardEvent } from 'react';
import { cn } from '@/lib/utils';
import { DifficultyWord } from './DifficultyWord';
import { useCheckCallPreview, useDifficultyWords } from './queries';

/**
 * The GM's word picker for a check call: the six difficulty words as a radio group and, once
 * a check and at least one roller are chosen, the word each roller will see for it.
 */
export function CheckCallPicker({
  sceneId,
  checkTypeId,
  targetIds,
  value,
  onChange,
}: {
  sceneId: number;
  checkTypeId: number | null;
  targetIds: number[];
  value: string;
  onChange: (key: string) => void;
}) {
  const { data: words = [] } = useDifficultyWords();
  const previewing = checkTypeId !== null && targetIds.length > 0;
  const { data: preview } = useCheckCallPreview(
    { check_type: checkTypeId ?? 0, difficulty: value, scene: sceneId, targets: targetIds },
    previewing
  );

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
      className="flex min-w-0 flex-col gap-2.5 rounded-lg border border-border bg-card p-3.5 text-sm text-card-foreground"
      data-testid="check-call-picker"
    >
      {previewing && preview && preview.story_level !== null ? (
        <div className="flex gap-3.5">
          <span className="text-muted-foreground">Story level</span>
          <span>{preview.story_level}</span>
        </div>
      ) : null}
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
              <DifficultyWord word={entry.word} gap={entry.rank_gap} />
            </button>
          );
        })}
      </div>
      {previewing && preview ? (
        <>
          <div className="text-xs text-muted-foreground">What each roller will see</div>
          <div className="flex flex-col gap-1.5">
            {preview.rollers.map((roller) => (
              <div
                key={roller.sheet_id}
                className="flex items-center justify-between gap-2 text-[13px]"
                data-testid="check-call-roller"
              >
                <span>
                  {roller.name} · level {roller.level}
                </span>
                {roller.difficulty_word !== null ? (
                  <DifficultyWord word={roller.difficulty_word} gap={roller.rank_gap} />
                ) : null}
              </div>
            ))}
          </div>
        </>
      ) : null}
    </div>
  );
}
