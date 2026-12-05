/**
 * The entries a player writes about their own character on Final Touches (#5381): a
 * like, a hang-up and a goal. Each is Private or Public. A private entry may be marked
 * shareable; a public one is a rumor at one of the four secret levels or well known.
 *
 * `EntryVisibilityControls` is that choice, used by a quirk's row here and by a goal's
 * row on the stage. `QuirkSection` is the list of likes or of hang-ups: each entry is
 * written in place (a name, a description, who can see it), and the stage saves them
 * all with its one PATCH on leave, as it saves the goals. A card never writes an entry
 * for the player (ruling 7), so the list starts empty. The plain values behind the
 * controls are in `entryVisibility.ts`.
 */

import type { ReactNode } from 'react';
import { SECRET_LEVELS } from '@/secrets/types';
import { ChoiceRow } from '../../folio';
import type { DraftEntryVisibility, DraftQuirk, EntryVisibility, QuirkKind } from '../../types';
import { QUIRK_NAME_MAX_LENGTH } from '../../types';
import {
  DEFAULT_RUMOR_LEVEL,
  PRIVATE_ENTRY,
  visibilityFromDraft,
  type KeyedQuirk,
} from './entryVisibility';

const VISIBILITY_OPTIONS: { value: EntryVisibility; label: string }[] = [
  { value: 'private', label: 'Private' },
  { value: 'public', label: 'Public' },
];

const WELL_KNOWN = 'well_known';

/** The value of the "how widely known" select for a public entry. */
function reachValue(value: DraftEntryVisibility): string {
  if (value.public_reach === 'well_known') return WELL_KNOWN;
  return String(value.secret_level ?? DEFAULT_RUMOR_LEVEL);
}

interface EntryVisibilityControlsProps {
  value: DraftEntryVisibility;
  onChange: (next: DraftEntryVisibility) => void;
}

/**
 * Who can see an entry: Private or Public, then the one choice each opens. A private
 * entry has the Shareable tick; a public one picks a rumor's level or Well known. A
 * newly public entry is a rumor of Uncommon Knowledge until its player picks another.
 */
export function EntryVisibilityControls({ value, onChange }: EntryVisibilityControlsProps) {
  return (
    <div className="entry-vis">
      <ChoiceRow<EntryVisibility>
        label="Visibility"
        options={VISIBILITY_OPTIONS}
        value={value.visibility}
        onChange={(next) => {
          if (next === 'private') onChange(PRIVATE_ENTRY);
          if (next === 'public') onChange(visibilityFromDraft({ visibility: 'public' }));
        }}
      />
      {value.visibility === 'private' ? (
        <button
          type="button"
          className="entry-mark"
          aria-pressed={value.is_shareable}
          onClick={() => onChange({ ...PRIVATE_ENTRY, is_shareable: !value.is_shareable })}
        >
          <span className="mark-box" aria-hidden="true">
            {value.is_shareable ? '✓' : ''}
          </span>
          Shareable
        </button>
      ) : (
        <select
          aria-label="How widely known"
          value={reachValue(value)}
          onChange={(e) =>
            onChange(
              e.target.value === WELL_KNOWN
                ? visibilityFromDraft({ visibility: 'public', public_reach: 'well_known' })
                : visibilityFromDraft({
                    visibility: 'public',
                    public_reach: 'rumor',
                    secret_level: Number(e.target.value),
                  })
            )
          }
        >
          {SECRET_LEVELS.map((level) => (
            <option key={level.value} value={level.value}>
              Rumor: {level.label}
            </option>
          ))}
          <option value={WELL_KNOWN}>Well known</option>
        </select>
      )}
    </div>
  );
}

/** The words for one kind of quirk: what names a row, and what its add door reads. */
const QUIRK_WORDS: Record<QuirkKind, { one: string; add: string }> = {
  like: { one: 'Like', add: 'Add like' },
  hang_up: { one: 'Hang-up', add: 'Add hang-up' },
};

interface QuirkSectionProps {
  kind: QuirkKind;
  /** The section's heading, the stage's own `h2` contents. */
  heading: ReactNode;
  entries: KeyedQuirk[];
  onAdd: () => void;
  onPatch: (key: number, patch: Partial<DraftQuirk>) => void;
  onRemove: (key: number) => void;
}

/**
 * The likes, or the hang-ups: the heading, each entry written in place, and the door
 * that adds one. An entry's name and description are named by their placeholders; the
 * entry itself is a group named for its kind and place ("Like 1").
 */
export function QuirkSection({
  kind,
  heading,
  entries,
  onAdd,
  onPatch,
  onRemove,
}: QuirkSectionProps) {
  const words = QUIRK_WORDS[kind];
  return (
    <>
      <h2 className="section-h">{heading}</h2>
      {entries.map(({ key, quirk }, index) => (
        <div
          className="personal-entry"
          key={key}
          role="group"
          aria-label={`${words.one} ${index + 1}`}
        >
          <input
            type="text"
            className="personal-name"
            aria-label="Name"
            placeholder="Name"
            maxLength={QUIRK_NAME_MAX_LENGTH}
            // A description with no name is refused by the server.
            aria-invalid={quirk.name.trim() === '' && quirk.description.trim() !== ''}
            value={quirk.name}
            onChange={(e) => onPatch(key, { name: e.target.value })}
          />
          <textarea
            className="personal-text"
            aria-label="Description"
            placeholder="Description"
            rows={2}
            value={quirk.description}
            onChange={(e) => onPatch(key, { description: e.target.value })}
          />
          <div className="personal-foot">
            <EntryVisibilityControls
              value={visibilityFromDraft(quirk)}
              onChange={(next) => onPatch(key, next)}
            />
            <button type="button" className="btn-quiet" onClick={() => onRemove(key)}>
              Remove
            </button>
          </div>
        </div>
      ))}
      <p className="ledger-line">
        <button type="button" className="btn-small" onClick={onAdd}>
          {words.add}
        </button>
      </p>
    </>
  );
}
