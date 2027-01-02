import { useState } from 'react';

import { readJSON, writeJSON } from '@/lib/localJson';

const PREFIX = 'arxii:cg-typed:';

/**
 * `useState` for typed text that is not part of the draft until a button sends it (#6265): kept in
 * this browser, so leaving the stage or reloading the page does not lose it. Setting `empty`
 * forgets it. Stored by the setter, not an effect, so a set as the component unmounts still
 * counts. Logging out clears it. The `key` holds the draft's id and is read once, on mount.
 */
export function useKeptState<T>(key: string, empty: T): [T, (next: T) => void] {
  const [value, setValue] = useState(() => readJSON<T | null>(PREFIX + key, null) ?? empty);
  const set = (next: T) => {
    setValue(next);
    writeJSON(PREFIX + key, next === empty ? null : next);
  };
  return [value, set];
}
