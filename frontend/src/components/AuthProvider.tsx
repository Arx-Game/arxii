import { ReactNode } from 'react';
import { useAccountQuery } from '@/evennia_replacements/queries';
import { useRefetchOnCharacterSwitch } from '@/store/useRefetchOnCharacterSwitch';

interface AuthProviderProps {
  children: ReactNode;
}

/**
 * Mounted once at the app root — the sole call site of `useAccountQuery()`.
 * That single mount is why the hydration effect lives inside the hook itself
 * rather than here: every hard reload runs this component before any route,
 * so `GET /api/user/`'s `selected_entry` reaches `gameSlice` (via
 * `hydrateActiveCharacter`, #3412) as early as the account fetch itself
 * resolves — no separate wiring needed per page.
 *
 * It is also the one place that asks the server again when the tab changes its
 * character (#5831): above every query, and before the account query that seeds it.
 */
export function AuthProvider({ children }: AuthProviderProps) {
  useRefetchOnCharacterSwitch();
  useAccountQuery();

  return <>{children}</>;
}
