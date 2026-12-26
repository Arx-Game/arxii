import { Children, Fragment, type ReactNode } from 'react';

import { cn } from '@/lib/utils';

/**
 * Two or more short facts on one line, set apart by space (#5627). The one way to do it: no
 * dot, dash or slash between them. An empty part is left out, so a caller passes each fact
 * as it is, present or not. The space between parts is real text, so a screen reader and a
 * copied line keep the words apart.
 */
export function LabelParts({ children, className }: { children: ReactNode; className?: string }) {
  const parts = Children.toArray(children).filter((part) => part !== '');
  return (
    <span className={cn('inline-flex flex-wrap items-baseline gap-x-3', className)}>
      {parts.map((part, index) => (
        <Fragment key={index}>
          {index > 0 && ' '}
          <span>{part}</span>
        </Fragment>
      ))}
    </span>
  );
}
