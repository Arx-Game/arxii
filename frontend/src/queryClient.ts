import { QueryClient, type Query } from '@tanstack/react-query';
import { ApiError } from '@/lib/errors';

/**
 * Retry transient failures only. A 4xx is deterministic — retrying a 403/404
 * three times just triples the request load and adds ~seconds of spinner
 * before the same failure surfaces (and auth failures hammered the backend
 * exactly when the session was invalid). Only `ApiError` carries a status;
 * plain string-Errors from not-yet-migrated call sites keep the old policy.
 */
function retryTransientOnly(failureCount: number, error: unknown): boolean {
  if (isRefusal(error)) return false;
  return failureCount < 2;
}

function isRefusal(error: unknown): boolean {
  return error instanceof ApiError && error.status < 500;
}

/**
 * What `throwOnError: true` means here. A read the server refuses replaces the page. One
 * that did not get through, as during a restart of the server, does so only while there is
 * nothing to show: a page that polls keeps what it already read.
 */
function throwUnlessShown(error: unknown, query: Pick<Query, 'state'>): boolean {
  return isRefusal(error) || query.state.data === undefined;
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 60 * 5, // 5 minutes
      retry: retryTransientOnly,
    },
  },
});

// Every hook that says `throwOnError: true` gets the rule above.
const withDefaults = queryClient.defaultQueryOptions.bind(queryClient);
queryClient.defaultQueryOptions = ((options: Parameters<typeof withDefaults>[0]) => {
  const defaulted = withDefaults(options);
  return defaulted.throwOnError === true
    ? { ...defaulted, throwOnError: throwUnlessShown }
    : defaulted;
}) as typeof queryClient.defaultQueryOptions;
