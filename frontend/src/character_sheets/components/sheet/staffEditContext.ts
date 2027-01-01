import { createContext, useContext } from 'react';

import type { CharacterSheetStaffEdit, StaffEditBody } from '@/character_sheets/api';

/** On a waiting sheet (#6198): the draft the edits save to, and the fields it holds. */
export interface StaffEditDraft {
  fields: ReadonlySet<string>;
  /** Saves to the draft; `onDone` runs once the save is in. */
  save: (body: StaffEditBody, onDone: () => void) => void;
  isSaving: boolean;
}

/** Staff edit mode for the fields below a provider (#3988): null when off. */
export interface StaffEditState {
  sheetId: number;
  stored: CharacterSheetStaffEdit;
  /** Set on a waiting sheet, where no character exists yet. */
  draft?: StaffEditDraft;
}

export const StaffEditContext = createContext<StaffEditState | null>(null);

/** Whether the fields here are being edited, so an empty one keeps a slot. */
export function useStaffEditing(): boolean {
  return useContext(StaffEditContext) !== null;
}

/** Whether the editors that write to a character (the rows, magic) are on: never on a
 *  waiting sheet, whose character does not exist yet. */
export function useStaffCharacterEditing(): boolean {
  const state = useContext(StaffEditContext);
  return state !== null && state.draft === undefined;
}
