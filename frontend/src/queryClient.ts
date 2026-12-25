import { QueryClient } from '@tanstack/react-query';
import { ApiError } from '@/lib/errors';

/**
 * Retry transient failures only. A 4xx is deterministic — retrying a 403/404
 * three times just triples the request load and adds ~seconds of spinner
 * before the same failure surfaces (and auth failures hammered the backend
 * exactly when the session was invalid). Only `ApiError` carries a status;
 * plain string-Errors from not-yet-migrated call sites keep the old policy.
 */
function retryTransientOnly(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError && error.status < 500) return false;
  return failureCount < 2;
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 60 * 5, // 5 minutes
      retry: retryTransientOnly,
    },
  },
});

/**
 * `throwOnError: true` gives the page to the error boundary. That is right for a page with
 * nothing to show, and wrong when a later read fails: a restart of the server would take a
 * whole game page away. So a query that already has its data leaves the page alone, the rule
 * #5844 made for the player's own characters.
 */
const withDefaults = queryClient.defaultQueryOptions.bind(queryClient);
queryClient.defaultQueryOptions = ((options: Parameters<typeof withDefaults>[0]) => {
  const defaulted = withDefaults(options);
  if (defaulted.throwOnError !== true) return defaulted;
  return { ...defaulted, throwOnError: (_error, query) => query.state.data === undefined };
}) as typeof withDefaults;
