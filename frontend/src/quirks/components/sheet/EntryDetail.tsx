/**
 * What an entry on the player's own sheet opens to (#5381): its record of uses and its
 * journal.
 *
 * The record is every time the goal, the like or the struggle was named on a roll or on an
 * interaction with no roll (`GET /api/quirks/tagged-checks/`): the day, the scene it hangs
 * on where the interaction is stored, what was rolled and how it came out, the other entry
 * the same roll named, and the player's own note, written then or later
 * (`PATCH /api/quirks/tagged-checks/{id}/`). The journal is what the player has written
 * about the entry at length, with the one switch a journal entry has: whether others may
 * read it.
 *
 * Both lists are handed in by the row that owns the entry, which reads them to know
 * whether the entry has anything on it (an entry with nothing can be deleted).
 */

import { useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { LabelParts } from '@/components/LabelParts';
import { QuietDoor, Subheading } from '@/character_sheets/components/sheet/primitives';
import { urls } from '@/utils/urls';
import { ENTRY_LABELS } from '../../labels';
import { useTaggedCheckNoteMutation } from '../../queries';
import type { TaggedCheck, TaggedCheckPage } from '../../types';
import {
  shortDate,
  type EntryJournals,
  type SheetEntryRef,
  type SheetJournalEntry,
} from './entryJournals';

/**
 * The other entry one use named, as the tail of its line: a like's or a struggle's record
 * names the goal the roll was also about, and a goal's record names the like or struggle.
 */
function otherEntry(use: TaggedCheck, entry: SheetEntryRef): string | null {
  if (entry.kind === 'quirk') {
    return use.goal_title
      ? `with the ${ENTRY_LABELS.goal.one.toLowerCase()} ${use.goal_title}`
      : null;
  }
  if (!use.quirk_name || !use.quirk_kind) return null;
  return `with the ${ENTRY_LABELS[use.quirk_kind].one.toLowerCase()} ${use.quirk_name}`;
}

/** What one use rolled and how it came out, or "no roll" for an interaction with none. */
function rolledLabel(use: TaggedCheck): string {
  if (!use.check_name) return 'no roll';
  const outcome = use.outcome_name ? `: ${use.outcome_name}` : '';
  return `${use.check_name}${outcome}`;
}

/** One use: the day, what it was, and the player's note under it. */
function UseRow({
  characterId,
  use,
  entry,
}: {
  characterId: number;
  use: TaggedCheck;
  entry: SheetEntryRef;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const saveNote = useTaggedCheckNoteMutation(characterId);
  const refusal = saveNote.error instanceof Error ? saveNote.error.message : null;

  const rolled = rolledLabel(use);
  const tail = [rolled, otherEntry(use, entry), use.reverie_spent ? 'Reverie' : null].filter(
    Boolean
  );

  return (
    <li>
      <time className="refsheet-uses-when" dateTime={use.created_at}>
        {shortDate(use.created_at)}
      </time>
      <span className="refsheet-uses-what">
        <LabelParts>
          {use.scene_name && use.scene_id !== null && (
            <Link to={urls.scene(use.scene_id)}>{use.scene_name}</Link>
          )}
          {tail}
        </LabelParts>
      </span>
      {draft === null ? (
        <>
          <p className={use.note ? 'refsheet-uses-note' : 'refsheet-uses-note refsheet-unwritten'}>
            {use.note || 'No note written.'}
          </p>
          <span className="refsheet-uses-door">
            <QuietDoor onClick={() => setDraft(use.note)}>
              {use.note ? 'Edit note' : 'Add a note'}
            </QuietDoor>
          </span>
        </>
      ) : (
        <form
          className="refsheet-uses-note refsheet-entry-form"
          onSubmit={(event) => {
            event.preventDefault();
            saveNote.mutate(
              { taggedCheckId: use.id, note: draft },
              { onSuccess: () => setDraft(null) }
            );
          }}
        >
          <textarea
            className="refsheet-input"
            aria-label="Note"
            rows={3}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
          />
          {refusal && (
            <p role="alert" className="refsheet-note refsheet-error">
              {refusal}
            </p>
          )}
          <div className="refsheet-doors">
            <button type="submit" className="refsheet-quiet-door" disabled={saveNote.isPending}>
              Save
            </button>
            <QuietDoor onClick={() => setDraft(null)}>Cancel</QuietDoor>
          </div>
        </form>
      )}
    </li>
  );
}

/** One journal entry: its title and day, then the words. */
function JournalRow({ row }: { row: SheetJournalEntry }) {
  return (
    <li>
      <time className="refsheet-uses-when" dateTime={row.created_at}>
        {shortDate(row.created_at)}
      </time>
      <span className="refsheet-uses-what">
        <LabelParts>
          {row.title}
          {row.is_public ? 'Public' : null}
          {row.xp_awarded > 0 ? `${row.xp_awarded} XP` : null}
        </LabelParts>
      </span>
      <p className="refsheet-uses-note whitespace-pre-wrap">{row.content}</p>
    </li>
  );
}

/** The form that writes a journal entry: a title, the words, and the public switch. */
function JournalForm({ journals, onDone }: { journals: EntryJournals; onDone: () => void }) {
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [isPublic, setIsPublic] = useState(false);
  const canSave = title.trim() !== '' && content.trim() !== '' && !journals.isWriting;

  return (
    <form
      className="refsheet-entry-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (!canSave) return;
        journals.write(
          { title: title.trim(), content: content.trim(), is_public: isPublic },
          { onSuccess: onDone }
        );
      }}
    >
      <input
        type="text"
        className="refsheet-input"
        aria-label="Title"
        placeholder="Title"
        value={title}
        onChange={(event) => setTitle(event.target.value)}
      />
      <textarea
        className="refsheet-input"
        aria-label="Entry"
        placeholder="Entry"
        rows={5}
        value={content}
        onChange={(event) => setContent(event.target.value)}
      />
      <button
        type="button"
        className="entry-mark"
        aria-pressed={isPublic}
        onClick={() => setIsPublic((was) => !was)}
      >
        <span className="mark-box" aria-hidden="true">
          {isPublic ? '✓' : ''}
        </span>
        Public
      </button>
      {journals.writeError && (
        <p role="alert" className="refsheet-note refsheet-error">
          {journals.writeError}
        </p>
      )}
      <div className="refsheet-doors">
        <button type="submit" className="refsheet-quiet-door" disabled={!canSave}>
          Save
        </button>
        <QuietDoor onClick={onDone}>Cancel</QuietDoor>
      </div>
    </form>
  );
}

interface EntryDetailProps {
  characterId: number;
  entry: SheetEntryRef;
  /** The first page of the record, or undefined until it loads. */
  record: TaggedCheckPage | undefined;
  recordFailed: boolean;
  journals: EntryJournals;
  /** What the player may do with the entry, drawn between the record and the journal. */
  actions?: ReactNode;
}

export function EntryDetail({
  characterId,
  entry,
  record,
  recordFailed,
  journals,
  actions,
}: EntryDetailProps) {
  const [writing, setWriting] = useState(false);
  const uses = record?.results ?? [];
  const entries = journals.entries ?? [];

  return (
    <div className="refsheet-entry-detail">
      {recordFailed && (
        <p role="alert" className="refsheet-note refsheet-error">
          The record could not be read.
        </p>
      )}
      {record && uses.length === 0 && <p className="refsheet-note">No uses yet.</p>}
      {uses.length > 0 && (
        <ul className="refsheet-uses" aria-label="Record">
          {uses.map((use) => (
            <UseRow key={use.id} characterId={characterId} use={use} entry={entry} />
          ))}
        </ul>
      )}
      {record && record.count > uses.length && (
        <p className="refsheet-note">
          Newest {uses.length} of {record.count}.
        </p>
      )}
      {actions}

      <Subheading>Journal</Subheading>
      {journals.isError && (
        <p role="alert" className="refsheet-note refsheet-error">
          The journal could not be read.
        </p>
      )}
      {journals.entries && entries.length === 0 && !writing && (
        <p className="refsheet-note">No entries yet.</p>
      )}
      {entries.length > 0 && (
        <ul className="refsheet-uses" aria-label="Journal">
          {entries.map((row) => (
            <JournalRow key={row.id} row={row} />
          ))}
        </ul>
      )}
      {journals.count !== undefined && journals.count > entries.length && (
        <p className="refsheet-note">
          Newest {entries.length} of {journals.count}.
        </p>
      )}
      {writing ? (
        <JournalForm journals={journals} onDone={() => setWriting(false)} />
      ) : (
        <QuietDoor onClick={() => setWriting(true)}>Write an entry</QuietDoor>
      )}
    </div>
  );
}
