/**
 * The likes, struggles and goals on a sheet as a reader who cannot change them sees them
 * (#5381).
 *
 * `KnownFor` is another player's view (demo screen 5): one list under one heading, likes
 * first, then struggles, then goals, each with how it is known. The server decides what is
 * in it for this viewer (a well known entry, or a rumor the viewer's own character has
 * learned) and this draws exactly the list it is handed, with no control.
 *
 * `ReadOnlyEntries` is the same three sections the owner has, for a reader who is given
 * every entry but writes none here: staff on any sheet, and the waiting sheet, where the
 * character does not exist yet. Each entry carries who can see it as a word.
 */

import type {
  CharacterSheetGoal,
  CharacterSheetKnownFor,
  CharacterSheetQuirk,
} from '@/character_sheets/api';
import { Heading, Tag } from '@/character_sheets/components/sheet/primitives';
import type { EntryVisibilityFields } from '@/goals/types';
import { ENTRY_LABELS } from '../../labels';
import { REACH_WORD, visibilityWord } from './words';

export function KnownFor({ entries }: { entries: CharacterSheetKnownFor[] }) {
  if (entries.length === 0) return null;
  return (
    <section className="refsheet-known-for" aria-label="Known for">
      <Heading>Known for</Heading>
      <ul className="refsheet-personal-list">
        {entries.map((entry) => (
          <li key={`${entry.entry_kind}-${entry.id}`} className="refsheet-personal-entry">
            <div className="refsheet-personal-head">
              <span className="refsheet-personal-name">{entry.name}</span>
              <span className="refsheet-personal-sub">{REACH_WORD[entry.public_reach]}</span>
            </div>
            {entry.description && (
              <p className="refsheet-personal-text whitespace-pre-wrap">{entry.description}</p>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The server's own labels for an entry that is not active (`QuirkStatus`, `GoalStatus`). */
const STATUS_LABEL: Record<string, string> = {
  inactive: 'Inactive',
  hidden: 'Hidden',
  completed: 'Completed',
  failed: 'Failed',
  abandoned: 'Abandoned',
};

function Marks({ entry, status }: { entry: EntryVisibilityFields; status: string }) {
  return (
    <span className="refsheet-tags">
      {STATUS_LABEL[status] && <Tag>{STATUS_LABEL[status]}</Tag>}
      <Tag>{visibilityWord(entry)}</Tag>
    </span>
  );
}

function QuirkList({
  kind,
  quirks,
}: {
  kind: CharacterSheetQuirk['kind'];
  quirks: CharacterSheetQuirk[];
}) {
  const mine = quirks.filter((quirk) => quirk.kind === kind);
  if (mine.length === 0) return null;
  const words = ENTRY_LABELS[kind];
  return (
    <section className="refsheet-personal-section" aria-label={words.many}>
      <Heading>{words.many}</Heading>
      <ul className="refsheet-personal-list">
        {mine.map((quirk) => (
          <li key={quirk.id} className="refsheet-personal-entry">
            <div className="refsheet-personal-head">
              <span className="refsheet-personal-name">{quirk.name}</span>
              <Marks entry={quirk} status={quirk.status} />
            </div>
            {quirk.description && (
              <p className="refsheet-personal-text whitespace-pre-wrap">{quirk.description}</p>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

interface ReadOnlyEntriesProps {
  quirks: CharacterSheetQuirk[];
  goals: CharacterSheetGoal[];
}

export function ReadOnlyEntries({ quirks, goals }: ReadOnlyEntriesProps) {
  if (quirks.length === 0 && goals.length === 0) return null;
  const words = ENTRY_LABELS.goal;
  const listed = [...goals].sort((a, b) => a.ordinal - b.ordinal);
  return (
    <div className="refsheet-personal" data-testid="read-only-entries">
      <QuirkList kind="like" quirks={quirks} />
      <QuirkList kind="struggle" quirks={quirks} />
      {listed.length > 0 && (
        <section className="refsheet-personal-section" aria-label={words.many}>
          <Heading>{words.many}</Heading>
          <ol className="refsheet-personal-list">
            {listed.map((goal) => (
              <li key={goal.id} value={goal.ordinal} className="refsheet-personal-entry">
                <div className="refsheet-personal-head">
                  <span className="refsheet-personal-name">
                    {goal.ordinal}. {goal.title}
                  </span>
                  <span className="refsheet-instrument refsheet-note">{goal.points} pts</span>
                </div>
                <Marks entry={goal} status={goal.status} />
                {goal.description && (
                  <p className="refsheet-personal-text whitespace-pre-wrap">{goal.description}</p>
                )}
              </li>
            ))}
          </ol>
        </section>
      )}
    </div>
  );
}
