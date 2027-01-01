import { useState } from 'react';

const PREFIX = 'arxii:cg-typed:';

function readKept<T>(key: string, empty: T): T {
  try {
    const raw = window.localStorage.getItem(PREFIX + key);
    return raw ? (JSON.parse(raw) as T) : empty;
  } catch {
    return empty;
  }
}

/**
 * `useState` for typed text that is not part of the draft until a button sends it (#6265): kept in
 * this browser, so leaving the stage or reloading the page does not lose it. Setting `empty`
 * forgets it. Stored by the setter, not an effect, so a set as the component unmounts still
 * counts. Logging out clears it. The `key` holds the draft's id and is read once, on mount.
 */
export function useKeptState<T>(key: string, empty: T): [T, (next: T) => void] {
  const [value, setValue] = useState(() => readKept(key, empty));
  const set = (next: T) => {
    setValue(next);
    try {
      if (next === empty) window.localStorage.removeItem(PREFIX + key);
      else window.localStorage.setItem(PREFIX + key, JSON.stringify(next));
    } catch {
      // Storage is blocked or full: the box still works, it just is not kept.
    }
  };
  return [value, set];
}
