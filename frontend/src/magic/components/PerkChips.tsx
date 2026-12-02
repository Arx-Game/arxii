/**
 * Chips for a thread perk (#4458): its resonance and affinity, then its effect lines. Shared by
 * the thread page's perk rows and the buy and edit dialog.
 */

import type { PerkTag } from '../types';

/** A resonance or an affinity as a chip. */
function PerkTagChip({ tag }: { tag: PerkTag }) {
  return (
    <span
      className="rounded-full border border-violet-500/60 px-2 py-0.5 text-xs text-violet-700 dark:text-violet-300"
      data-testid="perk-tag-chip"
    >
      {tag.name}
    </span>
  );
}

/** One effect line of a perk as a chip. */
function PerkEffectChip({ effect }: { effect: string }) {
  return (
    <span
      className="rounded-full border border-border px-2 py-0.5 text-xs"
      data-testid="perk-effect-chip"
    >
      {effect}
    </span>
  );
}

/** A perk's resonance and affinity chips, then its effect chips. */
export function PerkTags({
  resonance,
  affinity,
  effects,
}: {
  resonance?: PerkTag | null;
  affinity?: PerkTag | null;
  effects: readonly string[];
}) {
  if (!resonance && !affinity && effects.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {resonance && <PerkTagChip tag={resonance} />}
      {affinity && <PerkTagChip tag={affinity} />}
      {effects.map((effect) => (
        <PerkEffectChip key={effect} effect={effect} />
      ))}
    </div>
  );
}
