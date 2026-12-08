/**
 * Which character's kit disguise editor is open (#5403).
 *
 * The editor is opened from places that can go away while it is up (an item row whose last
 * charge the use spent, a closed action menu), so one `KitEditorHost` in the layout shows it.
 */

import { useSyncExternalStore } from 'react';

let openFor: number | null = null;
const listeners = new Set<() => void>();

function set(characterSheetId: number | null): void {
  openFor = characterSheetId;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const read = () => openFor;

export const openKitEditor = (characterSheetId: number) => set(characterSheetId);

export const closeKitEditor = () => set(null);

/** Opens the editor when an action's result says it put a kit disguise on. */
export function openKitEditorAfter(
  result: { success?: boolean | null; data?: Record<string, unknown> | null },
  characterSheetId: number
): void {
  if (result.success !== false && result.data?.wears_kit_disguise === true) {
    openKitEditor(characterSheetId);
  }
}

/** The character whose kit editor is open, or null. */
export function useKitEditorCharacter(): number | null {
  return useSyncExternalStore(subscribe, read, read);
}
