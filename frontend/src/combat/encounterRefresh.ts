import { hashKey, type QueryKey } from '@tanstack/react-query';
import { queryClient } from '@/queryClient';

/** A round sends its result lines within about half a second, a few at a time. */
const BURST_MS = 250;

const waiting = new Map<string, ReturnType<typeof setTimeout>>();

/**
 * Read a fight again now. A read that waits for the end of a round's result lines is
 * dropped: this one is later than the lines it waited for.
 */
export function refreshEncounter(queryKey: QueryKey): void {
  const key = hashKey(queryKey);
  clearTimeout(waiting.get(key));
  waiting.delete(key);
  queryClient.invalidateQueries({ queryKey }).catch(() => {});
}

/** Read a fight again once its result lines stop, so a round of ten lines is one read. */
export function refreshEncounterSoon(queryKey: QueryKey): void {
  const key = hashKey(queryKey);
  clearTimeout(waiting.get(key));
  waiting.set(
    key,
    setTimeout(() => refreshEncounter(queryKey), BURST_MS)
  );
}
