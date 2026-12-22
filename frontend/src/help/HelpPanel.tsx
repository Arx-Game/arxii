/**
 * What the help panel shows (#5346): the open entry, or the staff editor. The editor is
 * `HelpEditor` for a heading or label and `CardWordsEditor` for a card (#5654).
 *
 * One body, drawn in two places: at the top of a page's own side panel where the page
 * has one (`HelpPanelSlot`), and in a sheet from the screen edge everywhere else.
 */

import { useEffect } from 'react';
import { Switch } from '@/components/ui/switch';
import { useStaffEditMode } from '@/character_sheets/staffEditMode';
import { CardWordsEditor } from './CardWordsEditor';
import { HelpEditor } from './HelpEditor';
import { HelpText } from './HelpText';
import { useHelp } from './helpContext';
import { useHelpEntry } from './queries';

function HelpEntryCard({ id }: { id: number }) {
  const help = useHelp();
  const { data: entry, isError } = useHelpEntry(id);
  return (
    <section className="help-card" aria-label="Help">
      <div className="help-card-top">
        <h2 className="help-card-name">{entry?.name ?? ''}</h2>
        <button type="button" className="help-close" onClick={() => help?.close()}>
          Close
        </button>
      </div>
      {entry && <HelpText text={entry.text} />}
      {isError && <p className="help-text">This entry could not be loaded.</p>}
    </section>
  );
}

/** The open entry or the staff editor; nothing when neither is open. */
export function HelpPanelBody() {
  const help = useHelp();
  if (!help) return null;
  if (help.editing && help.editTarget) {
    const target = help.editTarget;
    // A card has an editor of its own (#5654): its name, its description and its effects.
    if (target.distinctionId !== undefined) {
      return <CardWordsEditor key={`card-${target.distinctionId}`} target={target} />;
    }
    return <HelpEditor key={target.copyKey ?? target.name} target={target} />;
  }
  if (help.openEntryId !== null) return <HelpEntryCard id={help.openEntryId} />;
  return null;
}

/**
 * A page's own place for the help panel. Mounting it tells the provider the page has
 * one; at a width where the page's side panel no longer sits beside the text, the
 * panel comes from the screen edge instead and this draws nothing.
 */
export function HelpPanelSlot() {
  const help = useHelp();
  const registerSlot = help?.registerSlot;
  useEffect(() => registerSlot?.(), [registerSlot]);
  if (!help || !help.inlinePanel) return null;
  return <HelpPanelBody />;
}

/**
 * The Edit switch. Drawn only for a staff account: a player never sees it, and the
 * server refuses a save from anyone who is not staff whatever the page draws.
 */
export function HelpEditSwitch() {
  const help = useHelp();
  const [on, setOn] = useStaffEditMode();
  if (!help?.canEdit) return null;
  return (
    <label className="help-edit-switch">
      <Switch checked={on} onCheckedChange={setOn} aria-label="Edit" />
      Edit
    </label>
  );
}
