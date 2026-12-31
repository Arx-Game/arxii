import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';

import type { InboxItem } from '@/staff/types';
import { detailPath, opensInAdmin } from '@/staff/utils';

interface InboxItemLinkProps {
  item: InboxItem;
  className?: string;
  children: ReactNode;
}

/** A link to a staff page: a router link inside the web app, a full page load for a
 *  Django admin page. */
export function StaffPathLink({
  path,
  className,
  children,
}: {
  path: string;
  className?: string;
  children: ReactNode;
}) {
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

/** Opens an inbox item where staff review it, or, for a kind nothing reviews yet,
 *  is no link at all. */
export function InboxItemLink({ item, className, children }: InboxItemLinkProps) {
  const path = detailPath(item);
  if (path === null) return <div className={className}>{children}</div>;
  return (
    <StaffPathLink path={path} className={className}>
      {children}
    </StaffPathLink>
  );
}
