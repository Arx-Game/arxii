import { useRef, useState, type Ref } from 'react';
import * as PopoverPrimitive from '@radix-ui/react-popover';
import { PopoverContent } from '@/components/ui/popover';
import { cn } from '@/lib/utils';
import { FEED_KINDS } from '../feedKinds';
import {
  KIND_LABELS,
  MAX_CHIP_LABEL,
  MAX_CUSTOM_CHIPS,
  addCustomChip,
  chipFor,
  deleteChip,
  renameChip,
  setChipWake,
  setKindOwner,
  toggleAll,
  toggleChip,
  type FeedChip,
  type FeedChipState,
} from '../feedChips';

interface FeedChipStripProps {
  state: FeedChipState;
  onChange: (next: FeedChipState) => void;
  /** Unseen waking items per chip id (`chipUnread`); a chip with a count shows a "new" pill. */
  newCounts?: Record<string, number>;
  /** Focus destination when the separate Show hidden action disappears. */
  allButtonRef?: Ref<HTMLButtonElement>;
}

// A pressed chip is filled with the primary token and an unpressed one is an
// outline in muted text: the demo tints a pressed chip with its accent, and
// this theme's primary is near-black, so a 10% tint read as plain grey and
// the on/off state was invisible (demo-fidelity review). Solid fill is the
// same token language the app's other pressed controls use.
const chipClass =
  'inline-flex min-h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 text-xs transition-colors ' +
  'aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-primary-foreground ' +
  'text-muted-foreground hover:border-primary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';

/**
 * The filter chips above the feed (#3856): one plain label per chip, `+` while
 * a custom chip can still be added, All at the right end. A press toggles the
 * chip (or, with All off, brings back only that chip); a right-click opens the
 * chip's editor. Nothing on the strip explains itself, by ruling. On a phone the chips are
 * one row that scrolls sideways, so that the story keeps the height; All stays in sight.
 */
export function FeedChipStrip({
  state,
  onChange,
  newCounts = {},
  allButtonRef,
}: FeedChipStripProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [selectName, setSelectName] = useState(false);
  const customCount = state.chips.filter((chip) => chip.custom).length;

  const openEditor = (id: string, withNameSelected = false) => {
    setSelectName(withNameSelected);
    setEditingId(id);
  };

  const handleAdd = () => {
    const next = addCustomChip(state);
    if (!next.newChipId) return;
    onChange({ chips: next.chips, all: next.all });
    openEditor(next.newChipId, true);
  };

  return (
    <div
      role="toolbar"
      aria-label="Feed filters"
      className="flex min-h-10 shrink-0 flex-wrap items-center gap-1.5 border-b px-3 py-1.5 max-md:flex-nowrap max-md:overflow-x-auto"
    >
      {state.chips.map((chip) => (
        <PopoverPrimitive.Root
          key={chip.id}
          open={editingId === chip.id}
          onOpenChange={(open) => {
            // A left click on the chip is a toggle, never an open; only the
            // context menu opens, and the popover's own dismissals close.
            if (!open) setEditingId(null);
          }}
        >
          <PopoverPrimitive.Anchor asChild>
            <button
              type="button"
              className={chipClass}
              aria-pressed={state.all && chip.on}
              onClick={() => onChange(toggleChip(state, chip.id))}
              onContextMenu={(event) => {
                event.preventDefault();
                openEditor(chip.id);
              }}
            >
              {chip.label}
              {(newCounts[chip.id] ?? 0) > 0 && (
                <span className="rounded-full bg-background px-1.5 text-[10px] text-foreground">
                  new
                </span>
              )}
            </button>
          </PopoverPrimitive.Anchor>
          {editingId === chip.id && (
            <FeedChipEditor
              chip={chip}
              state={state}
              selectName={selectName}
              onChange={onChange}
              onClose={() => setEditingId(null)}
            />
          )}
        </PopoverPrimitive.Root>
      ))}
      {customCount < MAX_CUSTOM_CHIPS && (
        <button
          type="button"
          className={cn(chipClass, 'px-2 font-semibold')}
          onClick={handleAdd}
          aria-label="+"
        >
          +
        </button>
      )}
      <button
        ref={allButtonRef}
        type="button"
        className={cn(
          chipClass,
          'ml-auto bg-background font-semibold max-md:sticky max-md:right-0 max-md:shadow-[0_0_0_8px_hsl(var(--background))]'
        )}
        aria-pressed={state.all}
        onClick={() => onChange(toggleAll(state))}
      >
        All
      </button>
    </div>
  );
}

interface FeedChipEditorProps {
  chip: FeedChip;
  state: FeedChipState;
  selectName: boolean;
  onChange: (next: FeedChipState) => void;
  onClose: () => void;
}

/**
 * The chip's editor, in a popover under the chip: its name, the kinds it
 * carries (with where a kind lives now, when another chip has it), whether
 * it wakes the player, and Delete. Every change writes through at once.
 */
function FeedChipEditor({ chip, state, selectName, onChange, onClose }: FeedChipEditorProps) {
  const [name, setName] = useState(chip.label);
  const nameRef = useRef<HTMLInputElement>(null);

  const commitName = () => {
    if (name.trim() && name.trim() !== chip.label) onChange(renameChip(state, chip.id, name));
  };

  return (
    // Focus the name on open. Radix's own auto-focus selects an input's text,
    // which the demo reserves for a chip just added (so typing replaces the
    // placeholder); a right-click open leaves the name unselected.
    <PopoverContent
      align="start"
      className="w-72 space-y-1.5 p-3 text-xs"
      onOpenAutoFocus={(event) => {
        event.preventDefault();
        const input = nameRef.current;
        if (!input) return;
        input.focus({ preventScroll: true });
        if (selectName) input.select();
      }}
    >
      <input
        ref={nameRef}
        aria-label="Chip name"
        className="mb-1 w-full border-0 border-b bg-transparent pb-0.5 font-medium text-foreground outline-none focus-visible:border-primary"
        value={name}
        maxLength={MAX_CHIP_LABEL}
        onChange={(event) => setName(event.target.value)}
        onBlur={commitName}
        onKeyDown={(event) => {
          if (event.key === 'Enter') {
            event.preventDefault();
            commitName();
            onClose();
          }
        }}
      />
      {FEED_KINDS.map((kind) => {
        const owner = chipFor(kind, state.chips);
        const mine = owner?.id === chip.id;
        return (
          <label key={kind} className="flex items-center gap-2 py-0.5">
            <input
              type="checkbox"
              className="accent-primary"
              checked={mine}
              onChange={(event) =>
                onChange(setKindOwner(state, chip.id, kind, event.target.checked))
              }
            />
            <span className="whitespace-nowrap">{KIND_LABELS[kind]}</span>
            {owner && !mine && (
              <span className="whitespace-nowrap text-muted-foreground">(in {owner.label})</span>
            )}
          </label>
        );
      })}
      <label className="mt-1 flex items-center gap-2 border-t pt-2 font-semibold">
        <input
          type="checkbox"
          className="accent-primary"
          checked={chip.wake}
          onChange={(event) => onChange(setChipWake(state, chip.id, event.target.checked))}
        />
        Wake when this arrives
      </label>
      <button
        type="button"
        className="mt-1 text-destructive underline-offset-2 hover:underline"
        onClick={() => {
          onChange(deleteChip(state, chip.id));
          onClose();
        }}
      >
        Delete chip
      </button>
    </PopoverContent>
  );
}
