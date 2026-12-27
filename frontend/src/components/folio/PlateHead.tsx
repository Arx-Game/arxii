import * as React from 'react';

import { cn } from '@/lib/utils';

export interface PlateHeadProps extends React.HTMLAttributes<HTMLElement> {
  /** Element/component to render as (default `div`) — callers own heading semantics. */
  as?: React.ElementType;
}

/**
 * Commonplace Book folio primitive (#3412): the label strip at the top of a `Plate`, in the
 * shared `.section-label` style (#5627). `as` defaults to `div` rather than assuming a heading
 * level: a Plate can sit anywhere in a page's outline, so the caller decides (`as="h2"`,
 * `as="h3"`, ...) when it needs to be one.
 */
export function PlateHead({
  as: Component = 'div',
  className,
  children,
  ...props
}: PlateHeadProps) {
  return (
    <Component className={cn('section-label', className)} {...props}>
      {children}
    </Component>
  );
}
