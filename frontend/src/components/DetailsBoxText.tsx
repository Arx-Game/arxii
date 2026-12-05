/**
 * The two text treatments the look window and the details editors share (#5403): the small
 * muted heading over a block, and the notice with a left rule on a tinted ground.
 */

import type { ReactNode } from 'react';

import { cn } from '@/lib/utils';

export function SectionHeading({
  className,
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return (
    <h3 className={cn('text-xs font-semibold uppercase text-muted-foreground', className)}>
      {children}
    </h3>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return (
    <p className="border-l-[3px] border-primary bg-muted px-3 py-2 text-sm italic">{children}</p>
  );
}
