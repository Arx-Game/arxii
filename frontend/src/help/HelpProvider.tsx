/**
 * Help entries for every page under it (#5346).
 *
 * Loads the list of entries once for a signed-in account, answers "which entry do these
 * words have" for every `HelpWord`, and holds the one open entry (or the staff editor).
 * A page with a side panel of its own shows the panel there (`HelpPanelSlot`); any other
 * page, and any page narrower than its side panel needs, gets it from the screen edge.
 */

import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet';
import { useStaffEditMode } from '@/character_sheets/staffEditMode';
import { useAccount } from '@/store/hooks';
import { HelpPanelBody } from './HelpPanel';
import { HelpContext, type HelpContextValue } from './helpContext';
import { useHelpIndex } from './queries';
import { normalizeHelpName, type HelpEditTarget, type HelpIndexEntry } from './types';
import './help.css';

/** Below this a page's side panel drops under its text, so the panel uses the edge. */
const SIDE_PANEL_QUERY = '(max-width: 74rem)';
const PHONE_QUERY = '(max-width: 40rem)';

function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia(query).matches
      : false
  );
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined;
    const list = window.matchMedia(query);
    const onChange = () => setMatches(list.matches);
    onChange();
    list.addEventListener('change', onChange);
    return () => list.removeEventListener('change', onChange);
  }, [query]);
  return matches;
}

function buildLookup(entries: HelpIndexEntry[] | undefined): Map<string, HelpIndexEntry> {
  const lookup = new Map<string, HelpIndexEntry>();
  if (!entries) return lookup;
  // A name wins over an alias, so aliases go in first and names overwrite them.
  for (const entry of entries) {
    for (const alias of entry.aliases) lookup.set(normalizeHelpName(alias), entry);
  }
  for (const entry of entries) lookup.set(normalizeHelpName(entry.name), entry);
  return lookup;
}

export function HelpProvider({ children }: { children: ReactNode }) {
  const account = useAccount();
  const canEdit = account?.is_staff ?? false;
  const [editOn] = useStaffEditMode();
  const editing = canEdit && editOn;
  const { data: entries } = useHelpIndex(!!account);
  const lookup = useMemo(() => buildLookup(entries), [entries]);

  const [openEntryId, setOpenEntryId] = useState<number | null>(null);
  const [editTarget, setEditTarget] = useState<HelpEditTarget | null>(null);
  const [slots, setSlots] = useState(0);
  const narrow = useMediaQuery(SIDE_PANEL_QUERY);
  const phone = useMediaQuery(PHONE_QUERY);
  const inlinePanel = slots > 0 && !narrow;

  const find = useCallback((name: string) => lookup.get(normalizeHelpName(name)), [lookup]);
  const toggle = useCallback((id: number) => {
    setEditTarget(null);
    setOpenEntryId((current) => (current === id ? null : id));
  }, []);
  const close = useCallback(() => setOpenEntryId(null), []);
  const edit = useCallback((target: HelpEditTarget) => {
    setOpenEntryId(null);
    setEditTarget(target);
  }, []);
  const closeEditor = useCallback(() => setEditTarget(null), []);
  const registerSlot = useCallback(() => {
    setSlots((count) => count + 1);
    return () => setSlots((count) => count - 1);
  }, []);

  const showingEditor = editing && editTarget !== null;
  const panelOpen = openEntryId !== null || showingEditor;

  // Escape closes an open entry. The editor is left alone: it may hold unsaved words.
  useEffect(() => {
    if (openEntryId === null) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpenEntryId(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [openEntryId]);

  const value = useMemo<HelpContextValue>(
    () => ({
      find,
      openEntryId,
      toggle,
      close,
      canEdit,
      editing,
      editTarget: editing ? editTarget : null,
      edit,
      closeEditor,
      registerSlot,
      inlinePanel,
    }),
    [
      find,
      openEntryId,
      toggle,
      close,
      canEdit,
      editing,
      editTarget,
      edit,
      closeEditor,
      registerSlot,
      inlinePanel,
    ]
  );

  return (
    <HelpContext.Provider value={value}>
      {children}
      {!inlinePanel && (
        <Sheet
          open={panelOpen}
          modal={false}
          onOpenChange={(open) => {
            if (!open) {
              setOpenEntryId(null);
              setEditTarget(null);
            }
          }}
        >
          <SheetContent
            side={phone ? 'bottom' : 'right'}
            hideOverlay
            hideClose
            className="help-sheet"
            onInteractOutside={(event) => event.preventDefault()}
          >
            <SheetTitle className="sr-only">Help</SheetTitle>
            <SheetDescription className="sr-only">An explanation of this page.</SheetDescription>
            <HelpPanelBody />
          </SheetContent>
        </Sheet>
      )}
    </HelpContext.Provider>
  );
}
