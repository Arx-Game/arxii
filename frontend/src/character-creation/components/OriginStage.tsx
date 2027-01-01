/**
 * Stage 1: Origin (#3540).
 *
 * One question, then the starting realms as index entries (each the capital
 * of its realm, prose verbatim from the StartingArea row). Reading is free;
 * the realm enters when the player chooses (never on hover, Decision 6), and
 * choosing a different realm asks first when it would clear a stage that
 * depended on it (#4022: no dependent choice, no question). The record rail lists the
 * choice; it says nothing else (Decision 8), and no marginal note repeats the confirm. The first name is asked here too (#4874, ruled 2026-10-19): the rail and
 * the life then read "Marisol was born" instead of "you"; it saves on blur by itself.
 */

import { useRealmTheme } from '@/components/realm-theme-provider';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ChapterLeaf,
  ConfirmDialog,
  Entry,
  EntryDoors,
  EntryList,
  Field,
  PageTurn,
  Paragraphs,
  RecordRail,
} from '../folio';
import { useReadOnlyStage } from '../folio/readOnlyStage';
import { useCGExplanations, useStartingAreas, useUpdateDraft } from '../queries';
import { Stage, STAGE_LABELS } from '../types';
import type { CharacterDraft, StartingArea } from '../types';
import { getRealmTheme } from '../utils';
import { cgRecord } from '../cgRecord';
import { NamesProfile, SpeciesFilter } from './speciesRows';

/** Letters only (any script), 2 to 20 of them. */
const FIRST_NAME_PATTERN = /^\p{L}{2,20}$/u;

interface OriginStageProps {
  draft: CharacterDraft;
  onStageSelect: (stage: Stage) => void;
  /** The species the page's lists are filtered by; '' for any (#6210). */
  speciesFilter?: string;
  onSpeciesFilter?: (species: string) => void;
}

export function OriginStage({
  draft,
  onStageSelect,
  speciesFilter: species = '',
  onSpeciesFilter,
}: OriginStageProps) {
  // Staff are reviewing the draft (#5773): the page draws the door, outside what takes no input.
  const readOnly = useReadOnlyStage();
  const { data: areas, isLoading, error } = useStartingAreas();
  const { data: copy } = useCGExplanations();
  const updateDraft = useUpdateDraft();
  const { setRealmTheme } = useRealmTheme();
  const record = cgRecord(draft);
  const [pending, setPending] = useState<StartingArea | null>(null);

  const chosen = draft.selected_area;
  const firstName = draft.draft_data.first_name ?? '';
  // The rule speaks only when it is broken: no hint under a valid or empty name.
  const [nameInvalid, setNameInvalid] = useState(false);
  const saveFirstName = (value: string) => {
    const trimmed = value.trim();
    const invalid = trimmed !== '' && !FIRST_NAME_PATTERN.test(trimmed);
    setNameInvalid(invalid);
    if (invalid || trimmed === firstName) return;
    updateDraft.mutate({ draftId: draft.id, data: { draft_data: { first_name: trimmed } } });
  };

  const apply = (area: StartingArea | null) => {
    if (area) setRealmTheme(getRealmTheme(area));
    const changing = chosen?.id !== area?.id;
    updateDraft.mutate({
      draftId: draft.id,
      data: {
        selected_area_id: area?.id ?? null,
        ...(changing && {
          selected_beginnings_id: null,
          selected_species_id: null,
          family_id: null,
        }),
      },
    });
  };

  // Beginnings, species and family depend on the realm; the confirm exists to
  // protect those, so it appears only when one of them is set (#4022).
  const hasDependents = Boolean(
    draft.selected_beginnings || draft.selected_species || draft.family
  );

  const choose = (area: StartingArea) => {
    if (chosen && chosen.id !== area.id && hasDependents) {
      setPending(area);
      return;
    }
    apply(area);
  };

  if (isLoading)
    return (
      <p className="ledger-line" aria-busy="true">
        Loading starting realms…
      </p>
    );
  if (error)
    return <p className="ledger-line">The starting realms could not be read. Try again.</p>;

  const allSpecies = [
    ...new Set(areas?.flatMap((area) => area.species?.map((s) => s.name) ?? [])),
  ].sort((a, b) => a.localeCompare(b));
  // The chosen realm stays listed whatever the filter says.
  const shown = areas?.filter(
    (area) => !species || area.species?.some((s) => s.name === species) || area.id === chosen?.id
  );

  // With a species picked, where it can start; otherwise every species the realm takes.
  const profileOf = (area: StartingArea) => {
    const picked = area.species?.find((s) => s.name === species);
    if (picked) return <NamesProfile label="Beginnings" names={picked.beginnings} />;
    if (!area.species?.length) return undefined;
    return <NamesProfile label="Species" names={area.species.map((s) => s.name)} />;
  };

  return (
    <>
      <ChapterLeaf
        stage={Stage.ORIGIN}
        titleKey="origin_heading"
        title={copy?.origin_heading ?? 'Where does the story begin?'}
        aside={
          // No marginal note about changing realm: the confirm dialog already says it,
          // and the player is never warned twice.
          <RecordRail rows={[...record.head, record.points]} />
        }
      >
        <Field
          id="first_name"
          label={copy?.origin_first_name_label ?? 'First name'}
          hint={
            nameInvalid
              ? (copy?.origin_first_name_hint ?? '2-20 characters, letters only.')
              : undefined
          }
        >
          {/* Boxed until a name is saved, so the empty line reads as a place to write. */}
          <input
            id="first_name"
            type="text"
            maxLength={20}
            className={firstName && !nameInvalid ? undefined : 'awaiting'}
            aria-invalid={nameInvalid || undefined}
            defaultValue={firstName}
            onBlur={(e) => saveFirstName(e.target.value)}
          />
        </Field>
        {onSpeciesFilter && allSpecies.length > 1 && (
          <SpeciesFilter names={allSpecies} value={species} onChange={onSpeciesFilter} />
        )}
        <EntryList label="Starting realms">
          {shown?.map((area) => {
            const isChosen = chosen?.id === area.id;
            // The realm's formal name as staff wrote it; its plain name when they wrote none.
            const realmName = area.realm_formal_name || area.realm_name || '';
            return (
              <Entry
                key={area.id}
                name={area.name}
                tag={realmName}
                chosen={isChosen}
                open={isChosen || shown?.length === 1}
                onChoose={() => choose(area)}
                onSetAside={() => apply(null)}
                profile={profileOf(area)}
              >
                <Paragraphs text={area.description} />
                {area.realm_slug && (
                  <p className="ledger-line">
                    <Link to={`/realms/${area.realm_slug}`}>
                      About {area.realm_name ?? realmName}
                    </Link>
                  </p>
                )}
                <EntryDoors
                  chooseLabel={`Select ${area.name}`}
                  onChoose={() => choose(area)}
                  chosen={isChosen}
                  onSetAside={() => apply(null)}
                />
              </Entry>
            );
          })}
        </EntryList>
        {!readOnly && (
          <PageTurn
            next={{
              label: `Next: ${STAGE_LABELS[Stage.HERITAGE]}`,
              onClick: () => onStageSelect(Stage.HERITAGE),
              disabled: !chosen,
              reason: 'Choose a starting realm to continue.',
            }}
          />
        )}
      </ChapterLeaf>
      <ConfirmDialog
        open={pending !== null}
        title="Change starting realm"
        confirmLabel="Change realm"
        cancelLabel="Keep current choice"
        onConfirm={() => {
          if (pending) apply(pending);
          setPending(null);
        }}
        onCancel={() => setPending(null)}
      >
        This clears your Heritage, Lineage, and Species choices.
      </ConfirmDialog>
    </>
  );
}
