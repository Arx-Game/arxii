import { LabelParts } from '@/components/LabelParts';
import { DifficultyWord } from './DifficultyWord';
import { DifficultyWordPicker } from './DifficultyWordPicker';
import { useCheckCallPreview } from './queries';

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
  const previewing = checkTypeId !== null && targetIds.length > 0;
  const { data: preview } = useCheckCallPreview(
    { check_type: checkTypeId ?? 0, difficulty: value, scene: sceneId, targets: targetIds },
    previewing
  );

  return (
    <div
      className="flex min-w-0 flex-col gap-2.5 rounded-lg border border-border bg-card p-3.5 text-sm text-card-foreground"
      data-testid="check-call-picker"
    >
      {previewing && preview ? (
        <div className="flex gap-3.5">
          <span className="text-muted-foreground">Scene level</span>
          <span>{preview.story_level}</span>
        </div>
      ) : null}
      <DifficultyWordPicker value={value} onChange={onChange} />
      {previewing && preview ? (
        <>
          <div className="text-xs text-muted-foreground">Player message</div>
          <div className="flex flex-col gap-1.5">
            {preview.rollers.map((roller) => (
              <div
                key={roller.sheet_id}
                className="flex items-center justify-between gap-2 text-[13px]"
                data-testid="check-call-roller"
              >
                <span>
                  <LabelParts>
                    {roller.name}
                    {`level ${roller.level}`}
                  </LabelParts>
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
