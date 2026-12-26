import { ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuthStatus } from '@/evennia_replacements/queries';
import { loginAddress } from '@/lib/siteAddress';

interface StaffRouteProps {
  children: ReactNode;
}

/**
 * Route guard that redirects non-staff users. Reads auth state from
 * the React Query cache so the loading state and the resolved account
 * arrive in the same render — see useAuthStatus for the full
 * race-condition rationale.
 */
export function StaffRoute({ children }: StaffRouteProps) {
  const { isLoading, account } = useAuthStatus();
  const { pathname, search, hash } = useLocation();

  if (isLoading) {
    return null;
  }

  if (!account) {
    return <Navigate to={loginAddress(`${pathname}${search}${hash}`)} replace />;
  }

  if (!account.is_staff) {
    return <Navigate to="/" replace />;
  }

  return <>{children}</>;
}
