import { useState } from 'react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Button } from '@/components/ui/button';
import { CheckCard } from '@/checks/CheckCard';
import type { CheckCardData } from '@/checks/types';
import type { TargetSpec } from '../actionTypes';

/**
 * Subset of the Persona shape this picker actually reads.  The full generated
 * Persona schema is larger; we keep the local interface narrow so test
 * fixtures don't need to construct the entire model.
 */
export interface TargetCandidate {
  id: number;
  name: string;
}

interface TargetPickerProps {
  spec: TargetSpec;
  /** The check the action rolls, shown above the list before anyone is picked. */
  card?: CheckCardData | null;
  /** The action's own name: the card's title and, with a card, the confirm button's label. */
  actionName?: string;
  candidates: TargetCandidate[];
  onConfirm: (ids: number[]) => void;
  onCancel: () => void;
}

/**
 * Popover-based picker for selecting one or more targets to apply an action
 * against.  Single-cardinality specs commit on click; multi-cardinality specs
 * accumulate selections and commit on the Confirm button.
 *
 * The picker is opened-by-default and controlled by the parent: when the
 * picker closes (via confirm/cancel), the parent unmounts it.
 */
export function TargetPicker({
  spec,
  card,
  actionName,
  candidates,
  onConfirm,
  onCancel,
}: TargetPickerProps) {
  const isMulti = spec.cardinality === 'area' || spec.cardinality === 'filtered_group';
  const [selected, setSelected] = useState<Set<number>>(new Set());

  function handleSingleSelect(id: number) {
    onConfirm([id]);
  }

  function toggleMultiSelect(id: number) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  }

  function handleConfirmMulti() {
    onConfirm(Array.from(selected));
  }

  // Controlled open — the parent unmounts us when picking is done, so we
  // wire up an open={true} popover with onOpenChange triggering cancel.
  return (
    <Popover
      open
      onOpenChange={(next) => {
        if (!next) onCancel();
      }}
    >
      <PopoverTrigger asChild>
        <span className="sr-only">Select target</span>
      </PopoverTrigger>
      {/* A fixed cap, not the space beside the trigger: with that one the list stays under a
          composer at the bottom of the window, four names tall, and never flips above it. */}
      <PopoverContent
        align="end"
        collisionPadding={8}
        className="max-h-[45dvh] w-72 overflow-y-auto"
      >
        <div className="space-y-3">
          {card ? <CheckCard card={card} title={actionName} /> : null}
          <p className="text-sm font-medium">Select target{isMulti ? 's' : ''}</p>

          {candidates.length === 0 ? (
            <p className="text-xs text-muted-foreground">No valid targets.</p>
          ) : (
            <ul className="space-y-1">
              {candidates.map((candidate) => {
                if (!isMulti) {
                  return (
                    <li key={candidate.id}>
                      <button
                        type="button"
                        onClick={() => handleSingleSelect(candidate.id)}
                        className="flex w-full items-center justify-between rounded px-2 py-1 text-left text-sm hover:bg-muted/50"
                      >
                        {candidate.name}
                      </button>
                    </li>
                  );
                }

                const isSelected = selected.has(candidate.id);
                return (
                  <li key={candidate.id}>
                    <button
                      type="button"
                      role="checkbox"
                      aria-checked={isSelected}
                      onClick={() => toggleMultiSelect(candidate.id)}
                      className={`flex w-full items-center justify-between rounded px-2 py-1 text-left text-sm hover:bg-muted/50 ${
                        isSelected ? 'bg-muted font-semibold' : ''
                      }`}
                    >
                      <span>{candidate.name}</span>
                      {isSelected && <span aria-hidden="true">✓</span>}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}

          <div className="flex justify-end gap-2">
            <Button size="sm" variant="outline" onClick={onCancel}>
              Cancel
            </Button>
            {isMulti && (
              <Button size="sm" onClick={handleConfirmMulti} disabled={selected.size === 0}>
                {card && actionName ? actionName : 'Confirm'}
              </Button>
            )}
          </div>
        </div>
      </PopoverContent>
    </Popover>
  );
}
