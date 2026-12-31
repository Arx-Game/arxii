import { AlertTriangle } from 'lucide-react';
import { Link, useLocation } from 'react-router-dom';

import { useWaitingApplicationCount } from '@/staff/queries';

export const APPLICATIONS_PATH = '/staff/applications';

/** The red alert on every staff page while a character application waits for staff.
 *  Left off the applications list itself, which shows them. */
export function ApplicationsAlert() {
  const waiting = useWaitingApplicationCount();
  const { pathname } = useLocation();
  if (waiting === 0 || pathname === APPLICATIONS_PATH) return null;
  return (
    <div
      role="alert"
      className="mt-4 flex items-center gap-2 rounded-md border border-destructive bg-destructive/10 px-4 py-3 text-sm font-medium text-destructive"
    >
      <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden />
      <span>
        {waiting} character {waiting === 1 ? 'application is' : 'applications are'} waiting.
      </span>
      <Link to={APPLICATIONS_PATH} className="ml-auto underline">
        Review
      </Link>
    </div>
  );
}
