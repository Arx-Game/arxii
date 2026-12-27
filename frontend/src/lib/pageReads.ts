/**
 * One rule for where a failed read may show the error page: only inside the pages. The header,
 * the banners and the notices stand above the boundary of the pages, so an error thrown there
 * would replace the whole site. `PageBoundary` marks the pages, and a read that both a page and the
 * frame use asks here, so no caller has to say where it stands.
 */
import { createContext, useContext } from 'react';

export const InAPage = createContext(false);

export function useInAPage(): boolean {
  return useContext(InAPage);
}
