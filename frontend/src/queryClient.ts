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
  if (error instanceof ApiError && error.status < 500) return false;
  return failureCount < 2;
}

/** When this tab last changed its character. What it read before then was for the old one. */
let switchedAt = 0;
export function keptAnswersAreForAnother(): void {
  switchedAt = Date.now();
}

/**
 * What `throwOnError: true` means here: a read that fails replaces the page only while the
 * character has nothing to look at. A page that polls keeps what it already read, through a
 * restart of the server too.
 */
function throwUnlessShown(_error: unknown, { state }: Pick<Query, 'state'>): boolean {
  if (state.data === undefined) return true;
  // An error from before the switch says nothing about the new character, who is asked for next.
  return state.dataUpdatedAt < switchedAt && state.errorUpdatedAt >= switchedAt;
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
