import type { ComponentProps } from 'react';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { InAPage } from '@/lib/pageReads';

/**
 * The boundary of the pages. What stands inside it is a page, whose reads may show the error
 * page in its place. What stands outside it is the frame of the site, whose reads never do.
 */
export function PageBoundary({ children, resetKeys }: ComponentProps<typeof ErrorBoundary>) {
  return (
    <ErrorBoundary resetKeys={resetKeys}>
      <InAPage.Provider value>{children}</InAPage.Provider>
    </ErrorBoundary>
  );
}
