import { createContext, useContext } from 'react';
import type { HelpEditTarget, HelpIndexEntry } from './types';

export interface HelpContextValue {
  /** The entry that answers to these words, by name first and then by alias. */
  find: (name: string) => HelpIndexEntry | undefined;
  /** The entry open in the panel, if any. One at a time. */
  openEntryId: number | null;
  /** Open this entry, or close it when it is the one open. */
  toggle: (id: number) => void;
  close: () => void;
  /** True for a staff account. Only then is the Edit switch drawn at all. */
  canEdit: boolean;
  /** True only for a staff account with the Edit switch on. */
  editing: boolean;
  /** The heading or label the staff editor is open on. */
  editTarget: HelpEditTarget | null;
  edit: (target: HelpEditTarget) => void;
  closeEditor: () => void;
  /** A page with a place of its own for the panel announces it; returns the undo. */
  registerSlot: () => () => void;
  /** True when the panel is drawn inside a page's own slot and not from the screen edge. */
  inlinePanel: boolean;
}

/**
 * Null when no `HelpProvider` is above: a `HelpWord` then renders its words unchanged,
 * which is also what every heading and label with no entry does.
 */
export const HelpContext = createContext<HelpContextValue | null>(null);

export function useHelp(): HelpContextValue | null {
  return useContext(HelpContext);
}
