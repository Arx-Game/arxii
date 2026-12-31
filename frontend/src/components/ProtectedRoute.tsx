import { ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuthStatus } from '@/evennia_replacements/queries';
import { loginAddress } from '@/lib/siteAddress';

interface ProtectedRouteProps {
  children: ReactNode;
}

/**
 * Route guard that redirects unauthenticated users to the login page.
 * See useAuthStatus for the race-condition rationale.
 */
export function ProtectedRoute({ children }: ProtectedRouteProps) {
  const { isLoading, account } = useAuthStatus();
  const { pathname, search, hash } = useLocation();

  if (isLoading) {
    return (
      <p role="status" className="p-6 text-center text-muted-foreground">
        Loading…
      </p>
    );
  }

  if (!account) {
    return <Navigate to={loginAddress(`${pathname}${search}${hash}`)} replace />;
  }

  return <>{children}</>;
}
