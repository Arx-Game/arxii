import { ReactNode, useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuthStatus } from '@/evennia_replacements/queries';
import { addressAfterSignIn, useGoTo } from '@/lib/siteAddress';

interface GuestOnlyRouteProps {
  children: ReactNode;
}

/**
 * Route guard that sends a signed-in account on, from the login and register pages to the
 * page `?next=` asks for, or home.
 *
 * The login page must not navigate as well (#5788). Signing in writes the account into the
 * cache this guard reads, so this guard always acts. Before, both navigated, and this
 * guard's "/" replaced the page that was asked for. A sign-in through a provider comes back
 * to AuthCallbackPage, which sends the account on itself.
 *
 * See useAuthStatus for the race-condition rationale.
 */
export function GuestOnlyRoute({ children }: GuestOnlyRouteProps) {
  const { isLoading, account } = useAuthStatus();
  const [searchParams] = useSearchParams();
  const goTo = useGoTo();
  const onward = account ? addressAfterSignIn(account, searchParams.get('next')) : null;

  useEffect(() => {
    if (onward !== null) goTo(onward);
  }, [onward, goTo]);

  if (isLoading || onward !== null) {
    return null;
  }

  return <>{children}</>;
}
