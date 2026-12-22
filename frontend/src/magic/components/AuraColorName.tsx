/**
 * AuraColorName (#5642): one resonance of an aura, named beside its colour. It carries its
 * strength word while it is kindled.
 */

import type { AuraColor, AuraPicture } from '@/magic/auraPicture';
import { cn } from '@/lib/utils';
import { KindledChip } from './KindledChip';

/** The dot of a resonance's own colour. */
export function ColorDot({ hex }: { hex: string }) {
  return (
    <span
      aria-hidden="true"
      data-testid="aura-color-dot"
      className="inline-block size-3 flex-none rounded-full border border-black/20 dark:border-white/30"
      style={{ backgroundColor: hex }}
    />
  );
}

export function AuraColorName({ color }: { color: AuraColor }) {
  return (
    <span className="flex items-center gap-2">
      <ColorDot hex={color.color_hex} />
      <span className="font-semibold">{color.name}</span>
      <span className="text-[0.88em] text-muted-foreground">{color.affinity_name}</span>
      {color.strength_name && (
        <span className="ml-auto pl-2">
          <KindledChip strength={color.strength_name} />
        </span>
      )}
    </span>
  );
}

/** Every resonance in the picture, the largest share first. */
export function AuraColorList({
  picture,
  className,
}: {
  picture: AuraPicture;
  className?: string;
}) {
  return (
    <ul className={cn('space-y-1', className)} data-testid="aura-color-list">
      {picture.colors.map((color) => (
        <li key={color.name}>
          <AuraColorName color={color} />
        </li>
      ))}
    </ul>
  );
}
