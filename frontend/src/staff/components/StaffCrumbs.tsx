import { Fragment } from 'react';
import { Link } from 'react-router-dom';

import type { StaffCrumb } from '@/staff/utils';

interface StaffCrumbsProps {
  /** The pages above this one, from the staff dashboard down. */
  trail: StaffCrumb[];
  /** This page's own name: the last step, never a link. */
  current: string;
}

/** The way back up from a staff page, shown above its heading. */
export function StaffCrumbs({ trail, current }: StaffCrumbsProps) {
  return (
    <nav aria-label="Breadcrumb" className="mb-2 text-sm text-muted-foreground">
      <ol className="flex flex-wrap items-center gap-1.5">
        {trail.map((step) => (
          <Fragment key={step.to}>
            <li>
              <Link to={step.to} className="hover:text-foreground hover:underline">
                {step.label}
              </Link>
            </li>
            <li aria-hidden="true">/</li>
          </Fragment>
        ))}
        <li aria-current="page" className="text-foreground">
          {current}
        </li>
      </ol>
    </nav>
  );
}
