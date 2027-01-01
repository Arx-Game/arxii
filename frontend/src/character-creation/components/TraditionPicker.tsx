/**
 * TraditionPicker (#3630) — traditions as index entries, first step of the
 * Gift funnel.
 *
 * Reading is free (Decision 6): a tradition's full description sits in its
 * entry body, and its holder perspectives appear there too, but only once
 * it's chosen — never on hover. The body also names the Gifts and affinities
 * the tradition favors, with the training each adds (#4659). Wrapped by `TraditionStep`, which guards on
 * the draft having a selected Beginning.
 */

import { LabelParts } from '@/components/LabelParts';
import { countNoun } from '../utils';
import { CodexLine, Entry, EntryDoors, EntryList, Paragraphs } from '../folio';
import {
  useCGExplanations,
  useSelectTradition,
  useTraditionPerspectives,
  useTraditions,
} from '../queries';
import { NOT_YET_IMPLEMENTED } from '../constants';
import type { CGExplanations, CharacterDraft, MagicTraining, Tradition } from '../types';
import { trainingBonusLabel } from './gift/magicTraining';
import { SchoolingStances } from './offers/SchoolingStances';
import { PerspectivesPanel } from './PerspectivesPanel';

interface TraditionPickerProps {
  draft: CharacterDraft;
  beginningId: number;
}

/**
 * The refund or cost of the carried drawback, if any: `refund` is its `cost_per_rank`
 * (negative = the player is refunded points, positive = the tradition costs points to join).
 */
function bite(refund: number): string {
  if (refund === 0) return '';
  return refund < 0 ? `Awards ${-refund}` : countNoun(refund, 'CG point');
}

function tagFor(tradition: Tradition) {
  return (
    <LabelParts>
      {tradition.state_line}
      {bite(tradition.refund)}
    </LabelParts>
  );
}

/**
 * The Gifts and affinities a Tradition favors (#4659): its gift grant rows and favored
 * affinities, as tags, with the training each match adds. Nothing when it favors neither.
 */
function FavoredLine({
  tradition,
  training,
  copy,
}: {
  tradition: Tradition;
  training?: MagicTraining;
  copy?: CGExplanations;
}) {
  const gifts = tradition.favored_gift_names ?? [];
  const affinities = tradition.favored_affinity_names ?? [];
  if (gifts.length === 0 && affinities.length === 0) return null;
  return (
    <p className="ledger-line">
      <LabelParts>
        {gifts.length > 0 && (
          <>
            {copy?.gift_teaches_well_gifts ?? 'Gifts:'}{' '}
            <span className="tags">
              {gifts.map((name) => (
                <span key={name} className="tag">
                  {name}
                </span>
              ))}
            </span>{' '}
            {trainingBonusLabel(copy, training?.gift_match_points)}
          </>
        )}
        {affinities.length > 0 && (
          <>
            {copy?.gift_teaches_well_affinities ?? 'Affinity:'}{' '}
            <span className="tags">
              {affinities.map((name) => (
                <span key={name} className="tag">
                  {name}
                </span>
              ))}
            </span>{' '}
            {trainingBonusLabel(copy, training?.affinity_match_points)}
          </>
        )}
      </LabelParts>
    </p>
  );
}

/** "A", "A and B", "A, B, and C": the names a Tradition teaches, read as a sentence part. */
function joinNames(names: string[]): string {
  if (names.length <= 2) return names.join(' and ');
  return `${names.slice(0, -1).join(', ')}, and ${names.at(-1)}`;
}

/** The affinity skills a Tradition's teachers teach (#5326). Nothing when the list is empty. */
function TeachesSkills({ tradition }: { tradition: Tradition }) {
  const names = tradition.taught_skill_names ?? [];
  if (names.length === 0) return null;
  return <p className="ledger-line">Teaches {joinNames(names)}</p>;
}

export function TraditionPicker({ draft, beginningId }: TraditionPickerProps) {
  const {
    data: traditions,
    isLoading,
    error,
  } = useTraditions(beginningId, draft.selected_path?.id);
  const selectTradition = useSelectTradition();
  const { data: perspectives } = useTraditionPerspectives(draft.selected_tradition?.id);
  const { data: copy } = useCGExplanations();

  const handleSelect = (traditionId: number) => {
    if (selectTradition.isPending) return;
    selectTradition.mutate({ draftId: draft.id, traditionId });
  };

  const handleClear = () => {
    selectTradition.mutate({ draftId: draft.id, traditionId: null });
  };

  if (isLoading) {
    return (
      <p className="ledger-line" aria-busy="true">
        Loading traditions…
      </p>
    );
  }

  if (error) {
    return <p className="ledger-line">The traditions could not be read. Try again.</p>;
  }

  if (!traditions || traditions.length === 0) {
    return <p className="ledger-line">No traditions for this Beginning.</p>;
  }

  return (
    <EntryList label="Traditions">
      {traditions.map((tradition) => {
        const isChosen = draft.selected_tradition?.id === tradition.id;
        return (
          <Entry
            key={tradition.id}
            name={tradition.name}
            tag={tagFor(tradition)}
            tags={tradition.not_yet_implemented ? [NOT_YET_IMPLEMENTED] : undefined}
            chosen={isChosen}
            open={isChosen || traditions.length === 1}
            onChoose={() => handleSelect(tradition.id)}
            onSetAside={handleClear}
          >
            <Paragraphs text={tradition.description} />
            <TeachesSkills tradition={tradition} />
            <FavoredLine tradition={tradition} training={draft.magic_training} copy={copy} />
            {isChosen && perspectives && perspectives.length > 0 && (
              // `.note` is scoped to `.note-group` in cg.css, so a bare panel
              // here would render unstyled; this is Marginalia's own markup.
              <div className="note-group">
                <PerspectivesPanel perspectives={perspectives} />
              </div>
            )}
            {/* The server decides which states open stances (living masters: ranks 0-2,
                teachers gone: 0-1, self-taught: none), so the field follows the rows. */}
            {isChosen && tradition.schooling.length > 0 && (
              <div className="field">
                <label>
                  {(copy?.gift_schooling_label ?? 'Schooling in {tradition}').replace(
                    '{tradition}',
                    tradition.name
                  )}
                </label>
                <SchoolingStances draft={draft} tradition={tradition} copy={copy} />
              </div>
            )}
            <CodexLine entryId={tradition.codex_entry_ids?.[0]} name={tradition.name} />
            <EntryDoors
              chooseLabel={`Select ${tradition.name}`}
              onChoose={() => handleSelect(tradition.id)}
              chosen={isChosen}
              onSetAside={handleClear}
            />
          </Entry>
        );
      })}
    </EntryList>
  );
}
