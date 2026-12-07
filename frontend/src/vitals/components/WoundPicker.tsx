/**
 * The wound a heal mends (#5436): one row per wound of the patient, each with its size and
 * what a heal can still mend. A row that heals next round is listed and cannot be picked.
 * `WoundOption` is the one pickable row, shared with the scene treat panel.
 */

import { cn } from '@/lib/utils';
import { isHealable, type WoundSummary } from '../woundLabels';
import { WoundFigures } from './WoundFigures';

interface OptionProps {
  wound: WoundSummary;
  selected: boolean;
  onSelect: (woundId: number) => void;
  disabled?: boolean;
  testId: string;
}

/** One wound as a pick-one row: its figures with a radio dot, ringed while picked. */
export function WoundOption({ wound, selected, onSelect, disabled = false, testId }: OptionProps) {
  return (
    <button
      type="button"
      disabled={disabled || !isHealable(wound)}
      aria-pressed={selected}
      onClick={() => onSelect(wound.id)}
      data-testid={testId}
      className={cn(
        'block w-full rounded border border-border bg-card px-2.5 py-1.5 text-left',
        'transition-colors hover:border-teal-600 dark:hover:border-teal-400',
        'disabled:cursor-not-allowed disabled:opacity-55 disabled:hover:border-border',
        selected && 'border-teal-600 ring-1 ring-teal-600 dark:border-teal-400 dark:ring-teal-400'
      )}
    >
      <WoundFigures wound={wound} picked={selected} />
    </button>
  );
}

interface Props {
  wounds: readonly WoundSummary[];
  /** The picked wound's id, or null with none picked. */
  selectedId: number | null;
  onSelect: (woundId: number) => void;
  disabled?: boolean;
}

export function WoundPicker({ wounds, selectedId, onSelect, disabled = false }: Props) {
  if (wounds.length === 0) return null;
  return (
    <div className="space-y-1.5" data-testid="wound-picker">
      <p className="text-[10px] uppercase tracking-wide text-muted-foreground">Wound to mend</p>
      <div className="space-y-1.5">
        {wounds.map((wound) => (
          <WoundOption
            key={wound.id}
            wound={wound}
            selected={wound.id === selectedId}
            onSelect={onSelect}
            disabled={disabled}
            testId={`wound-row-${wound.id}`}
          />
        ))}
      </div>
    </div>
  );
}
