import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';

import type { InboxItem } from '@/staff/types';
import { detailPath, opensInAdmin } from '@/staff/utils';

interface InboxItemLinkProps {
  item: InboxItem;
  className?: string;
  children: ReactNode;
}

/** Opens an inbox item where staff review it: a page of the web app, a Django admin
 *  page, or, for a kind nothing reviews yet, no link at all. */
export function InboxItemLink({ item, className, children }: InboxItemLinkProps) {
  const path = detailPath(item);
  if (path === null) return <div className={className}>{children}</div>;
  if (opensInAdmin(path)) {
    return (
      <a href={path} className={className}>
        {children}
      </a>
    );
  }
  return (
    <Link to={path} className={className}>
      {children}
    </Link>
  );
}
