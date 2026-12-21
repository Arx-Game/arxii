/**
 * FeelingRow (#5614): the optional "Feeling" row of a pose.
 * Switching it on offers each word staff wrote. A word alone sets the mood. When the chosen word
 * kindles something of hers it says what, and a word with depth takes a reason ("Why") and the
 * levels to add ("Add") with the fatigue they cost; at the cap those two give way.
 *
 * Wire contract: `GET /api/magic/mood-choices/?character_sheet=<id>`; the request fields come
 * from `feelingFields` in `feeling.ts`.
 */

import { cn } from '@/lib/utils';
import {
  chooseFeeling,
  setFeelingDepth,
  setFeelingReason,
  toggleFeeling,
  type FeelingDraft,
} from '@/magic/feeling';
import { useMoodChoices } from '@/magic/queries';

interface Props {
  /** CharacterSheet pk of the writer; null while unknown, which leaves no word to offer. */
  characterSheetId: number | null;
  value: FeelingDraft;
  onChange: (value: FeelingDraft) => void;
  className?: string;
}

/** Several resonances read as one phrase: "Fury and Joy", "Fury, Joy, and Awe". */
const NAME_LIST = new Intl.ListFormat('en-US', { style: 'long', type: 'conjunction' });
export function FeelingRow({ characterSheetId, value, onChange, className }: Props) {
  const { data: words = [] } = useMoodChoices(characterSheetId);
  if (words.length === 0) return null;

  const chosen = words.find((word) => word.id === value.moodId);
  const atCap = chosen !== undefined && chosen.carried >= chosen.cap;
  const room = chosen === undefined ? 1 : Math.max(chosen.cap - chosen.carried, 1);

  return (
    <div
      className={cn('space-y-2 rounded border border-border px-3 py-2', className)}
      data-testid="feeling-row"
    >
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          aria-pressed={value.on}
          onClick={() => onChange(toggleFeeling(value))}
          data-testid="feeling-toggle"
          className={cn(
            'min-h-8 cursor-pointer rounded-full border px-3 py-1 text-xs',
            value.on
              ? 'border-foreground bg-foreground text-background'
              : 'border-border bg-transparent text-foreground hover:bg-accent'
          )}
        >
          Feeling
        </button>
        {value.on && (
          <select
            aria-label="Word"
            value={value.moodId ?? ''}
            onChange={(event) =>
              onChange(chooseFeeling(value, event.target.value ? Number(event.target.value) : null))
            }
            data-testid="feeling-select"
            className="min-h-8 rounded border border-border bg-background px-2 text-sm"
          >
            <option value="">Choose</option>
            {words.map((word) => (
              <option key={word.id} value={word.id}>
                {word.name}
              </option>
            ))}
          </select>
        )}
        {value.on && chosen && chosen.resonance_names.length > 0 && (
          <span className="text-xs text-muted-foreground" data-testid="feeling-kindles">
            Kindles {NAME_LIST.format(chosen.resonance_names)}
          </span>
        )}
      </div>
      {value.on && chosen?.description && (
        <p className="text-xs text-muted-foreground" data-testid="feeling-help">
          {chosen.description}
        </p>
      )}
      {value.on && chosen && chosen.cap > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="text"
            aria-label="Why"
            placeholder="Why"
            value={value.reason}
            disabled={atCap}
            onChange={(event) => onChange(setFeelingReason(value, event.target.value))}
            data-testid="feeling-why"
            className="min-h-8 min-w-48 flex-1 rounded border border-border bg-background px-2 text-sm disabled:opacity-50"
          />
          <label className="flex items-center gap-1.5 text-sm">
            <span>Add</span>
            <input
              type="number"
              min={1}
              max={room}
              value={value.depth}
              disabled={atCap}
              onChange={(event) =>
                onChange(setFeelingDepth(value, event.target.valueAsNumber, room))
              }
              data-testid="feeling-add"
              className="min-h-8 w-16 rounded border border-border bg-background px-2 text-sm disabled:opacity-50"
            />
          </label>
          <span className="text-xs text-muted-foreground" data-testid="feeling-depth">
            Depth {atCap ? chosen.cap : chosen.carried}/{chosen.cap}
          </span>
          {!atCap && (
            // What the levels in the Add box will cost, worded as Dig Deep's cost is.
            <span className="text-xs text-muted-foreground" data-testid="feeling-cost">
              Costs: {chosen.level_cost * value.depth} {chosen.fatigue_category} fatigue
            </span>
          )}
        </div>
      )}
    </div>
  );
}
