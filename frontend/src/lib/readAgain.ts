import type { QueryClient, QueryKey } from '@tanstack/react-query';

/**
 * Read every query under `queryKey` again, as the server stands now. An invalidate alone
 * reuses a first read that is still running (it has no data yet) and takes its answer as
 * fresh, so the running read is cancelled first.
 */
export function readAgain(queryClient: QueryClient, queryKey: QueryKey): void {
  queryClient.cancelQueries({ queryKey })?.catch(() => {});
  queryClient.invalidateQueries({ queryKey })?.catch(() => {});
}
