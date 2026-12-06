/**
 * The likes, struggles and goals on a player's own sheet (#5381, demo screen 4).
 *
 * Three sections side by side where there is room: likes, struggles, and one numbered
 * list of goals with the points active goals use out of the character's total. The
 * player's own sheet lists every entry they hold, private ones included; who else reads
 * an entry is the entry's own visibility, changed here with the control Final Touches
 * uses and decided by the server.
 *
 * An entry opens (its name is the door) to its record of uses, each with the player's
 * note, then what the player may do with it, then its journal (`EntryDetail`). What may be
 * done is what the server allows, and a refusal is shown in the server's words:
 *
 * - a like or a struggle: edit its words, hide it, make it inactive or active again
 *   (`PATCH /api/quirks/my-quirks/{id}/`), and delete it while nothing is recorded or
 *   written on it (`DELETE`). A hidden one sits last, folded to its name and its uses.
 * - a goal: edit its words and points, retire it, or take an inactive one up again, all
 *   through the one save that sets the active goals at once
 *   (`POST /api/goals/my-goals/update/`): the server deletes a retired goal that has
 *   nothing on it and keeps one that has as inactive, so the door reads "Delete" for the
 *   first and "Retire" for the second. Completing a goal is its own call
 *   (`POST /api/goals/my-goals/{id}/complete/`) and the server's line is shown.
 *
 * Goals that are no longer active (inactive, completed, failed, abandoned) stay listed
 * apart, as history; only active goals count toward the total.
 *
 * Every write names the sheet's character in the `X-Character-ID` header, so this is
 * mounted only on a sheet the viewer plays.
 */

import { useState, type ReactNode } from 'react';
import { EntryVisibilityControls } from '@/character-creation/components/finaltouches/PersonalEntries';
import { visibilityFromDraft } from '@/character-creation/components/finaltouches/entryVisibility';
import {
  Heading,
  QuietDoor,
  Subheading,
  Tag,
} from '@/character_sheets/components/sheet/primitives';
import { inListOrder } from '@/goals/goalName';
import { useCompleteGoalMutation, useMyGoalsQuery, useUpdateGoalsMutation } from '@/goals/queries';
import {
  GOAL_TITLE_MAX_LENGTH,
  MIN_GOAL_POINTS,
  type CharacterGoal,
  type EntryVisibilityFields,
  type GoalInput,
  type MyGoalsResponse,
} from '@/goals/types';
import { ENTRY_LABELS } from '../../labels';
import {
  useCreateQuirkMutation,
  useDeleteQuirkMutation,
  useMyQuirksQuery,
  useTaggedChecksQuery,
  useUpdateQuirkMutation,
} from '../../queries';
import type { Quirk, UpdateQuirkRequest } from '../../types';
import { EntryDetail } from './EntryDetail';
import { useEntryJournals } from './entryJournals';
import { usesWord } from './words';

/** Mirrors `QUIRK_NAME_MAX_LENGTH` on the server. */
const QUIRK_NAME_MAX_LENGTH = 200;

/** The server's own labels for a goal that is no longer active (`GoalStatus`). */
const GOAL_STATUS_LABEL: Record<string, string> = {
  inactive: 'Inactive',
  completed: 'Completed',
  failed: 'Failed',
  abandoned: 'Abandoned',
};

function refusalOf(error: unknown): string | null {
  return error instanceof Error && error.message ? error.message : null;
}

/** The server's refusal of the row's last change, in its own words. */
function Refusal({ text }: { text: string | null }) {
  if (!text) return null;
  return (
    <p role="alert" className="refsheet-note refsheet-error">
      {text}
    </p>
  );
}

/**
 * A door for something that cannot be taken back: the first press asks, the second does it.
 */
function ConfirmDoor({
  label,
  onConfirm,
  disabled,
}: {
  label: string;
  onConfirm: () => void;
  disabled?: boolean;
}) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <QuietDoor onClick={() => setAsking(true)} disabled={disabled}>
        {label}
      </QuietDoor>
    );
  }
  return (
    <fieldset className="refsheet-confirm m-0 min-w-0 border-0 p-0" aria-label={label}>
      <span>{label}?</span>
      <QuietDoor
        onClick={() => {
          setAsking(false);
          onConfirm();
        }}
        disabled={disabled}
      >
        Yes
      </QuietDoor>
      <QuietDoor onClick={() => setAsking(false)}>No</QuietDoor>
    </fieldset>
  );
}

/** The words of an entry as its form holds them: a name or a title, and a description. */
interface EntryWords {
  name: string;
  description: string;
  /** A goal's points; absent on a like or a struggle. */
  points?: number;
}

interface WordsFormProps {
  /** What the form opens on. */
  initial: EntryWords;
  /** What the first field is called: a like's or a struggle's "Name", a goal's "Title". */
  nameLabel: string;
  nameMaxLength: number;
  /** The most one goal may hold; the points box is drawn only when this is set. */
  pointLimit?: number;
  busy: boolean;
  refusal: string | null;
  onSave: (words: EntryWords) => void;
  onCancel: () => void;
}

/** A name and a description on the hairline, named by their placeholders, and a goal's points. */
function WordsForm({
  initial,
  nameLabel,
  nameMaxLength,
  pointLimit,
  busy,
  refusal,
  onSave,
  onCancel,
}: WordsFormProps) {
  const [name, setName] = useState(initial.name);
  const [description, setDescription] = useState(initial.description);
  // An emptied box holds 0 while a new number is typed into it.
  const [points, setPoints] = useState(initial.points ?? MIN_GOAL_POINTS);
  const hasPoints = pointLimit !== undefined;
  const canSave = !busy && name.trim() !== '' && (!hasPoints || points >= MIN_GOAL_POINTS);

  return (
    <form
      className="refsheet-entry-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (!canSave) return;
        onSave({
          name: name.trim(),
          description: description.trim(),
          ...(hasPoints ? { points } : {}),
        });
      }}
    >
      <input
        type="text"
        className="refsheet-input"
        aria-label={nameLabel}
        placeholder={nameLabel}
        maxLength={nameMaxLength}
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      <textarea
        className="refsheet-input"
        aria-label="Description"
        placeholder="Description"
        rows={hasPoints ? 5 : 2}
        value={description}
        onChange={(event) => setDescription(event.target.value)}
      />
      {hasPoints && (
        <label className="refsheet-entry-points">
          Points
          <input
            type="number"
            className="refsheet-input refsheet-instrument"
            min={MIN_GOAL_POINTS}
            max={pointLimit}
            required
            value={points === 0 ? '' : points}
            onChange={(event) =>
              setPoints(Math.max(0, Math.min(pointLimit, parseInt(event.target.value, 10) || 0)))
            }
          />
        </label>
      )}
      <Refusal text={refusal} />
      <div className="refsheet-doors">
        <button type="submit" className="refsheet-quiet-door" disabled={!canSave}>
          Save
        </button>
        <QuietDoor onClick={onCancel}>Cancel</QuietDoor>
      </div>
    </form>
  );
}

/** Who can see an active entry: the control Final Touches uses, held still while a save runs. */
function Visibility({
  value,
  busy,
  onChange,
}: {
  value: Partial<EntryVisibilityFields>;
  busy: boolean;
  onChange: (next: EntryVisibilityFields) => void;
}) {
  return (
    <fieldset className="refsheet-entry-vis" disabled={busy}>
      <EntryVisibilityControls value={visibilityFromDraft(value)} onChange={onChange} />
    </fieldset>
  );
}

// --- Likes and struggles ---------------------------------------------------------------

function QuirkRow({ characterId, quirk }: { characterId: number; quirk: Quirk }) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const update = useUpdateQuirkMutation(characterId);
  const remove = useDeleteQuirkMutation(characterId);
  const hidden = quirk.status === 'hidden';
  const entry = { kind: 'quirk', id: quirk.id } as const;
  // A hidden row reads how many uses it has, so its record is asked for while it is folded.
  const record = useTaggedChecksQuery(characterId, { quirk: quirk.id }, open || hidden);
  const journals = useEntryJournals(characterId, entry, open);
  const busy = update.isPending || remove.isPending;
  const refusal = refusalOf(update.error) ?? refusalOf(remove.error);

  const change = (body: UpdateQuirkRequest, onSuccess?: () => void) =>
    update.mutate({ quirkId: quirk.id, body }, { onSuccess });

  if (hidden) {
    return (
      <fieldset
        className="refsheet-personal-entry refsheet-personal-hidden m-0 min-w-0 border-x-0 border-b-0"
        aria-label={quirk.name}
      >
        <div className="refsheet-personal-head">
          <span className="refsheet-personal-name">{quirk.name}</span>
          <QuietDoor onClick={() => change({ status: 'active' })} disabled={busy}>
            Show
          </QuietDoor>
        </div>
        <p className="refsheet-personal-text">
          Hidden.{record.data ? ` ${usesWord(record.data.count)}.` : ''}
        </p>
        <Refusal text={refusal} />
      </fieldset>
    );
  }

  // Nothing recorded and nothing written: the server will delete it.
  const bare = record.data?.count === 0 && journals.entries?.length === 0;

  return (
    <fieldset
      className="refsheet-personal-entry m-0 min-w-0 border-x-0 border-b-0"
      aria-label={quirk.name}
    >
      <div className="refsheet-personal-head">
        <button
          type="button"
          className="refsheet-personal-name"
          aria-expanded={open}
          onClick={() => setOpen((was) => !was)}
        >
          {quirk.name}
        </button>
        {quirk.status === 'active' ? (
          <Visibility
            value={quirk as Partial<EntryVisibilityFields>}
            busy={busy}
            onChange={(next) => change(next as UpdateQuirkRequest)}
          />
        ) : (
          <Tag>Inactive</Tag>
        )}
      </div>
      {quirk.description && !editing && (
        <p className="refsheet-personal-text">{quirk.description}</p>
      )}
      {editing && (
        <WordsForm
          initial={{ name: quirk.name, description: quirk.description }}
          nameLabel="Name"
          nameMaxLength={QUIRK_NAME_MAX_LENGTH}
          busy={busy}
          refusal={refusal}
          onSave={({ name, description }) => change({ name, description }, () => setEditing(false))}
          onCancel={() => setEditing(false)}
        />
      )}
      {!editing && <Refusal text={refusal} />}
      {open && (
        <EntryDetail
          characterId={characterId}
          entry={entry}
          record={record.data}
          recordFailed={record.isError}
          journals={journals}
          actions={
            <div className="refsheet-doors">
              <QuietDoor onClick={() => setEditing(true)} disabled={busy || editing}>
                Edit
              </QuietDoor>
              <QuietDoor onClick={() => change({ status: 'hidden' })} disabled={busy}>
                Hide
              </QuietDoor>
              {quirk.status === 'active' ? (
                <QuietDoor onClick={() => change({ status: 'inactive' })} disabled={busy}>
                  Make inactive
                </QuietDoor>
              ) : (
                <QuietDoor onClick={() => change({ status: 'active' })} disabled={busy}>
                  Reactivate
                </QuietDoor>
              )}
              {bare && (
                <ConfirmDoor
                  label="Delete"
                  onConfirm={() => remove.mutate(quirk.id)}
                  disabled={busy}
                />
              )}
            </div>
          }
        />
      )}
    </fieldset>
  );
}

/** The door that adds an entry, and the form it opens. */
function AddEntry({
  label,
  nameLabel,
  nameMaxLength,
  pointLimit,
  busy,
  refusal,
  onSave,
}: {
  label: string;
  nameLabel: string;
  nameMaxLength: number;
  pointLimit?: number;
  busy: boolean;
  refusal: string | null;
  /** Saves the words; `done` closes the form once the server has them. */
  onSave: (words: EntryWords, done: () => void) => void;
}) {
  const [adding, setAdding] = useState(false);
  if (!adding) return <QuietDoor onClick={() => setAdding(true)}>{label}</QuietDoor>;
  return (
    <WordsForm
      initial={{ name: '', description: '' }}
      nameLabel={nameLabel}
      nameMaxLength={nameMaxLength}
      pointLimit={pointLimit}
      busy={busy}
      refusal={refusal}
      onSave={(words) => onSave(words, () => setAdding(false))}
      onCancel={() => setAdding(false)}
    />
  );
}

function QuirkSection({
  characterId,
  kind,
  quirks,
}: {
  characterId: number;
  kind: Quirk['kind'];
  quirks: Quirk[];
}) {
  const words = ENTRY_LABELS[kind];
  const create = useCreateQuirkMutation(characterId);
  const mine = quirks.filter((quirk) => quirk.kind === kind);
  // A hidden entry sits last, folded.
  const listed = [
    ...mine.filter((quirk) => quirk.status !== 'hidden'),
    ...mine.filter((quirk) => quirk.status === 'hidden'),
  ];

  return (
    <section className="refsheet-personal-section" aria-label={words.many}>
      <Heading>{words.many}</Heading>
      {listed.map((quirk) => (
        <QuirkRow key={quirk.id} characterId={characterId} quirk={quirk} />
      ))}
      <AddEntry
        label={words.add}
        nameLabel="Name"
        nameMaxLength={QUIRK_NAME_MAX_LENGTH}
        busy={create.isPending}
        refusal={refusalOf(create.error)}
        onSave={({ name, description }, done) =>
          create.mutate({ kind, name, description }, { onSuccess: done })
        }
      />
    </section>
  );
}

// --- Goals -----------------------------------------------------------------------------

/** A goal as one row of the save that sets the active goals; it keeps its visibility. */
function toInput(goal: CharacterGoal): GoalInput {
  return { id: goal.id, title: goal.title, description: goal.description, points: goal.points };
}

interface GoalRowProps {
  characterId: number;
  goal: CharacterGoal;
  /** The active goals as the save takes them; a row's change is this list with one row changed. */
  active: GoalInput[];
  pointLimit: number;
  /** The server's line after a completion, shown by the section: the row itself moves. */
  onCompleted: (line: string) => void;
}

function GoalRow({ characterId, goal, active, pointLimit, onCompleted }: GoalRowProps) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const save = useUpdateGoalsMutation(characterId);
  const complete = useCompleteGoalMutation(characterId);
  const entry = { kind: 'goal', id: goal.id } as const;
  const record = useTaggedChecksQuery(characterId, { goal: goal.id }, open);
  const journals = useEntryJournals(characterId, entry, open);
  const busy = save.isPending || complete.isPending;
  const refusal = refusalOf(save.error) ?? refusalOf(complete.error);
  const isActive = goal.status === 'active';

  /** Save the active goals with this goal's row changed. */
  const change = (patch: Partial<GoalInput>, onSuccess?: () => void) =>
    save.mutate(
      active.map((row) => (row.id === goal.id ? { ...row, ...patch } : row)),
      { onSuccess }
    );
  // Left out of the list, the goal is retired: deleted, or kept as inactive with its record.
  const retire = () => save.mutate(active.filter((row) => row.id !== goal.id));
  const reactivate = () => save.mutate([...active, toInput(goal)]);

  const loaded = record.data !== undefined && journals.entries !== undefined;
  const bare = record.data?.count === 0 && journals.entries?.length === 0;

  let doors: ReactNode = null;
  if (isActive) {
    doors = (
      <div className="refsheet-doors">
        <QuietDoor onClick={() => setEditing(true)} disabled={busy || editing}>
          Edit
        </QuietDoor>
        <ConfirmDoor
          label="Complete"
          onConfirm={() =>
            complete.mutate(goal.id, { onSuccess: (result) => onCompleted(result.detail) })
          }
          disabled={busy}
        />
        {bare ? (
          <ConfirmDoor label="Delete" onConfirm={retire} disabled={busy} />
        ) : (
          <QuietDoor onClick={retire} disabled={busy || !loaded}>
            Retire
          </QuietDoor>
        )}
      </div>
    );
  } else if (goal.status === 'inactive') {
    doors = (
      <div className="refsheet-doors">
        <QuietDoor onClick={reactivate} disabled={busy}>
          Reactivate
        </QuietDoor>
      </div>
    );
  }

  return (
    <li className="refsheet-personal-entry" value={goal.ordinal} aria-label={goal.title}>
      <div className="refsheet-personal-head">
        <button
          type="button"
          className="refsheet-personal-name"
          aria-expanded={open}
          onClick={() => setOpen((was) => !was)}
        >
          {goal.ordinal}. {goal.title}
        </button>
        <span className="refsheet-instrument refsheet-note">{goal.points} pts</span>
      </div>
      {isActive ? (
        <Visibility value={goal} busy={busy} onChange={(next) => change(next)} />
      ) : (
        <div className="refsheet-tags">
          <Tag>{GOAL_STATUS_LABEL[goal.status] ?? goal.status}</Tag>
        </div>
      )}
      {goal.description && !editing && (
        <p className="refsheet-personal-text whitespace-pre-wrap">{goal.description}</p>
      )}
      {editing && (
        <WordsForm
          initial={{ name: goal.title, description: goal.description, points: goal.points }}
          nameLabel="Title"
          nameMaxLength={GOAL_TITLE_MAX_LENGTH}
          pointLimit={pointLimit}
          busy={busy}
          refusal={refusal}
          onSave={({ name, description, points }) =>
            change({ title: name, description, points }, () => setEditing(false))
          }
          onCancel={() => setEditing(false)}
        />
      )}
      {!editing && <Refusal text={refusal} />}
      {open && (
        <EntryDetail
          characterId={characterId}
          entry={entry}
          record={record.data}
          recordFailed={record.isError}
          journals={journals}
          actions={doors}
        />
      )}
    </li>
  );
}

function GoalSection({ characterId, data }: { characterId: number; data: MyGoalsResponse }) {
  const words = ENTRY_LABELS.goal;
  const add = useUpdateGoalsMutation(characterId);
  const [completedLine, setCompletedLine] = useState<string | null>(null);
  const goals = inListOrder(data.goals);
  const activeGoals = goals.filter((goal) => goal.status === 'active');
  const past = goals.filter((goal) => goal.status !== 'active');
  const active = activeGoals.map(toInput);
  const row = (goal: CharacterGoal) => (
    <GoalRow
      key={goal.id}
      characterId={characterId}
      goal={goal}
      active={active}
      pointLimit={data.point_limit}
      onCompleted={setCompletedLine}
    />
  );

  return (
    <section className="refsheet-personal-section" aria-label={words.many}>
      <div className="refsheet-personal-head">
        <Heading>{words.many}</Heading>
        <span className="refsheet-instrument refsheet-personal-points" data-testid="goal-points">
          {data.points_used} / {data.points_total}
        </span>
      </div>
      {activeGoals.length > 0 && <ol className="refsheet-personal-list">{activeGoals.map(row)}</ol>}
      {completedLine && <output className="refsheet-note block">{completedLine}</output>}
      <AddEntry
        label={words.add}
        nameLabel="Title"
        nameMaxLength={GOAL_TITLE_MAX_LENGTH}
        pointLimit={data.point_limit}
        busy={add.isPending}
        refusal={refusalOf(add.error)}
        onSave={({ name, description, points }, done) =>
          add.mutate([...active, { title: name, description, points: points ?? MIN_GOAL_POINTS }], {
            onSuccess: done,
          })
        }
      />
      {past.length > 0 && (
        <>
          <Subheading>Past {words.manyLower}</Subheading>
          <ol className="refsheet-personal-list">{past.map(row)}</ol>
        </>
      )}
    </section>
  );
}

// --- The three sections ----------------------------------------------------------------

export function OwnEntries({ characterId }: { characterId: number }) {
  const quirks = useMyQuirksQuery(characterId);
  const goals = useMyGoalsQuery(characterId);
  const failed = quirks.isError || goals.isError;

  return (
    <div className="refsheet-personal" data-testid="own-entries">
      {failed && (
        <p role="alert" className="refsheet-note refsheet-error">
          The entries could not be read.
        </p>
      )}
      {quirks.data && (
        <>
          <QuirkSection characterId={characterId} kind="like" quirks={quirks.data.quirks} />
          <QuirkSection characterId={characterId} kind="struggle" quirks={quirks.data.quirks} />
        </>
      )}
      {goals.data && <GoalSection characterId={characterId} data={goals.data} />}
    </div>
  );
}
