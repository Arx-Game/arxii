/**
 * Stage 2: Heritage (#3630).
 *
 * Beginnings, species, and gender as index entries: reading is free, and an
 * option enters the draft only when the player chooses it (never on hover,
 * Decision 6). A parent species with subspecies is a door to a nested list of
 * its children, not a choice on its own; a leaf species is choosable. Choosing
 * a different beginnings clears the species pick only when the new beginnings
 * does not allow it (#6217). The record rail lists the choices; it
 * explains nothing (Decision 8).
 *
 * Family selection has moved to LineageStage (Stage 3). Pronouns are
 * auto-derived at finalization. Age is set in AppearanceStage.
 */

import { HelpWord } from '@/help/HelpWord';
import {
  ChapterLeaf,
  ChoiceRow,
  CodexLine,
  Entry,
  EntryDoors,
  EntryList,
  Marginalia,
  Paragraphs,
  RecordRail,
} from '../folio';
import {
  useBeginnings,
  useBeginningsPerspectives,
  useCGExplanations,
  useGenders,
  useSpecies,
  useUpdateDraft,
} from '../queries';
import { NOT_YET_IMPLEMENTED } from '../constants';
import type { Beginnings, CharacterDraft, Species } from '../types';
import { countNoun } from '../utils';
import { Stage } from '../types';
import { PerspectivesPanel } from './PerspectivesPanel';
import { NamesProfile, SpeciesFilter } from './speciesRows';
import { cgRecord } from '../cgRecord';

interface HeritageStageProps {
  draft: CharacterDraft;
  onStageSelect: (stage: Stage) => void;
  /** The species the Beginnings are filtered by, kept by the page from Origin (#6210). */
  speciesFilter?: string;
  onSpeciesFilter?: (species: string) => void;
}

/** The cost for a Beginnings option, plain and unhedged; read beside its codex link. */
function costTag(cost: number): string {
  return cost === 0 ? 'No cost' : `${cost} CG points`;
}

/**
 * A species' stat bonuses as a gloss line (e.g. "+1 strength, −1 wits").
 * Empty when the species carries no bonuses.
 */
function formatStatBonuses(bonuses: Record<string, number>): string {
  return Object.entries(bonuses)
    .filter(([, value]) => value !== 0)
    .map(([stat, value]) => `${value > 0 ? '+' : '−'}${Math.abs(value)} ${stat}`)
    .join(', ');
}

type SpeciesEntryItem =
  | { kind: 'leaf'; species: Species }
  | { kind: 'group'; parentId: number; name: string; children: Species[] };

export function HeritageStage({
  draft,
  onStageSelect,
  speciesFilter = '',
  onSpeciesFilter,
}: HeritageStageProps) {
  const updateDraft = useUpdateDraft();
  const { data: copy } = useCGExplanations();
  const record = cgRecord(draft);
  const { data: beginnings, isLoading: beginningsLoading } = useBeginnings(draft.selected_area?.id);
  const { data: allSpecies, isLoading: speciesLoading } = useSpecies();
  const { data: genders, isLoading: gendersLoading } = useGenders();
  const { data: perspectives } = useBeginningsPerspectives(draft.selected_beginnings?.id);

  const remaining = draft.cg_points_remaining;

  // Species allowed by the selected beginnings (unchanged filter:
  // allowed_species_ids only ever lists leaves, never a parent "hub").
  const allowedIds = draft.selected_beginnings?.allowed_species_ids;
  const filteredSpecies = allSpecies?.filter((species) => allowedIds?.includes(species.id));

  // Group into standalones (no parent) and parent groups (with subspecies).
  // A parent group is synthesized from its children's parent/parent_name
  // fields, not a separate Species row — the API never returns a selectable
  // "hub" species alongside its own subspecies in the allowed set.
  const standalones: Species[] = [];
  const parentGroups = new Map<number, { name: string; children: Species[] }>();
  for (const species of filteredSpecies ?? []) {
    if (!species.parent) {
      standalones.push(species);
      continue;
    }
    const group = parentGroups.get(species.parent);
    if (group) {
      group.children.push(species);
    } else {
      parentGroups.set(species.parent, {
        name: species.parent_name ?? 'Unknown',
        children: [species],
      });
    }
  }
  const topLevel: SpeciesEntryItem[] = [
    ...standalones.map((species): SpeciesEntryItem => ({ kind: 'leaf', species })),
    ...Array.from(parentGroups.entries()).map(([parentId, group]): SpeciesEntryItem => ({
      kind: 'group',
      parentId,
      ...group,
    })),
  ];

  // If no area selected, prompt user to go back.
  if (!draft.selected_area) {
    return (
      <>
        <p className="ledger-line">No starting realm chosen.</p>
        <button type="button" className="btn-quiet" onClick={() => onStageSelect(Stage.ORIGIN)}>
          Go to Origin
        </button>
      </>
    );
  }

  const loading = beginningsLoading || speciesLoading || gendersLoading;
  if (loading)
    return (
      <p className="ledger-line" aria-busy="true">
        Loading heritage…
      </p>
    );

  // A subspecies is named by its parent: Khati stands for every kind of Khati.
  const byName = (x: string, y: string) => x.localeCompare(y);
  const speciesOf = (b: Beginnings) =>
    [
      ...new Set(
        allSpecies
          ?.filter((s) => b.allowed_species_ids.includes(s.id))
          .map((s) => s.parent_name ?? s.name)
      ),
    ].sort(byName);
  const hereNames = [...new Set(beginnings?.flatMap(speciesOf))].sort(byName);
  // No filter where there is nothing to choose between, or for a species no beginning here takes.
  const filters = onSpeciesFilter && hereNames.length > 1;
  const species = filters && hereNames.includes(speciesFilter) ? speciesFilter : '';
  // The chosen beginning stays listed whatever the filter says.
  const shown = beginnings?.filter(
    (b) => !species || speciesOf(b).includes(species) || b.id === draft.selected_beginnings?.id
  );

  // A species the new beginning also takes stays picked; any other goes with the old one.
  const chooseBeginning = (b: Beginnings) => {
    const speciesId = draft.selected_species?.id;
    const baseId = draft.selected_base_species?.id;
    const keepsSpecies = speciesId !== undefined && b.allowed_species_ids.includes(speciesId);
    const keepsBase =
      keepsSpecies && baseId !== undefined && b.allowed_base_species_ids.includes(baseId);
    updateDraft.mutate({
      draftId: draft.id,
      data: {
        selected_beginnings_id: b.id,
        selected_species_id: keepsSpecies ? speciesId : null,
        selected_base_species_id: keepsBase ? baseId : null,
      },
    });
  };

  const clearBeginning = () => {
    updateDraft.mutate({
      draftId: draft.id,
      data: {
        selected_beginnings_id: null,
        selected_species_id: null,
        selected_base_species_id: null,
      },
    });
  };

  const chooseSpecies = (id: number) => {
    // A new species asks Life Before Undeath again (#5612): no default carries over.
    updateDraft.mutate({
      draftId: draft.id,
      data: { selected_species_id: id, selected_base_species_id: null },
    });
  };

  // The same null the beginnings doors write when a beginning is set aside,
  // so the species pick has a Clear door of its own rather than being
  // changeable only by picking a different species.
  const clearSpecies = () => {
    updateDraft.mutate({
      draftId: draft.id,
      data: { selected_species_id: null, selected_base_species_id: null },
    });
  };

  // `sole`: the only entry of its list, which arrives open (#5204).
  const renderLeafSpecies = (s: Species, sole = false) => {
    const isChosen = draft.selected_species?.id === s.id;
    const overBudget = remaining < 0 && !isChosen;
    const gloss = formatStatBonuses(s.stat_bonuses) || undefined;
    return (
      <Entry
        key={s.id}
        name={s.name}
        gloss={gloss}
        tag={overBudget ? 'CG points overspent' : undefined}
        chosen={isChosen}
        closed={overBudget}
        open={isChosen || sole}
        onChoose={() => chooseSpecies(s.id)}
        onSetAside={clearSpecies}
      >
        <Paragraphs text={s.description} />
        <CodexLine entryId={s.codex_entry_id} name={s.name} />
        {!overBudget && (
          <EntryDoors
            chooseLabel={`Select ${s.name}`}
            onChoose={() => chooseSpecies(s.id)}
            chosen={isChosen}
            onSetAside={clearSpecies}
          />
        )}
      </Entry>
    );
  };

  const renderSpeciesEntry = (item: SpeciesEntryItem) => {
    if (item.kind === 'leaf') return renderLeafSpecies(item.species, topLevel.length === 1);
    // A closed parent tells you which of its kinds you chose, so the pick is
    // legible without opening the group.
    const chosenChild = item.children.find(
      (child) => child.id === draft.selected_species?.id
    )?.name;
    return (
      <Entry
        key={`parent-${item.parentId}`}
        name={item.name}
        gloss={chosenChild}
        tag={countNoun(item.children.length, 'kind')}
        chosen={false}
        closed
      >
        <EntryList label={`${item.name} kinds`}>
          {item.children.map((child) => renderLeafSpecies(child, item.children.length === 1))}
        </EntryList>
      </Entry>
    );
  };

  // Life Before Undeath (#5612): a vampire picks the species they were, from the
  // beginning's list. A dhampir is not asked; the vampire parent decides it.
  const chosenSpecies = draft.selected_species;
  const asksBase = Boolean(chosenSpecies?.is_layered && !chosenSpecies.base_from_parent);
  const baseIds = draft.selected_beginnings?.allowed_base_species_ids;
  const baseChoices = (allSpecies ?? []).filter((species) => baseIds?.includes(species.id));
  const chooseBase = (id: number | null) => {
    updateDraft.mutate({ draftId: draft.id, data: { selected_base_species_id: id } });
  };
  const renderBaseSpecies = (s: Species) => {
    const isChosen = draft.selected_base_species?.id === s.id;
    return (
      <Entry
        key={s.id}
        name={s.name}
        gloss={formatStatBonuses(s.stat_bonuses) || undefined}
        chosen={isChosen}
        open={isChosen || baseChoices.length === 1}
        onChoose={() => chooseBase(s.id)}
        onSetAside={() => chooseBase(null)}
      >
        <Paragraphs text={s.description} />
        <CodexLine entryId={s.codex_entry_id} name={s.name} />
        <EntryDoors
          chooseLabel={`Select ${s.name}`}
          onChoose={() => chooseBase(s.id)}
          chosen={isChosen}
          onSetAside={() => chooseBase(null)}
        />
      </Entry>
    );
  };

  const rail = (
    <>
      <RecordRail rows={[...record.head, record.points]} />
      {perspectives && perspectives.length > 0 && (
        <Marginalia id="note-heritage">
          <PerspectivesPanel perspectives={perspectives} />
        </Marginalia>
      )}
    </>
  );

  return (
    <ChapterLeaf
      stage={Stage.HERITAGE}
      titleKey="heritage_heading"
      title={copy?.heritage_heading ?? 'Heritage'}
      intro={copy?.heritage_intro}
      introKey="heritage_intro"
      aside={rail}
    >
      {copy?.heritage_lore_intro && (
        <div className="leaf-body">
          <p>{copy.heritage_lore_intro}</p>
        </div>
      )}

      <h2 className="section-h" id="beginnings">
        <HelpWord copyKey="heritage_beginnings_heading" paragraphKey="heritage_beginnings_desc">
          {copy?.heritage_beginnings_heading ?? 'Beginnings'}
        </HelpWord>
      </h2>
      {copy?.heritage_beginnings_desc && (
        <p className="section-desc">{copy.heritage_beginnings_desc}</p>
      )}
      {filters && <SpeciesFilter names={hereNames} value={species} onChange={onSpeciesFilter} />}
      <EntryList label="Beginnings">
        {shown?.map((b) => {
          const isChosen = draft.selected_beginnings?.id === b.id;
          const speciesNames = speciesOf(b);
          return (
            <Entry
              key={b.id}
              name={b.name}
              gloss={b.station || undefined}
              tag=""
              tags={b.not_yet_implemented ? [NOT_YET_IMPLEMENTED] : undefined}
              chosen={isChosen}
              open={isChosen || shown?.length === 1}
              onChoose={() => chooseBeginning(b)}
              onSetAside={clearBeginning}
              preview={b.frame}
              profile={
                speciesNames.length > 0 ? (
                  <NamesProfile label="Species" names={speciesNames} />
                ) : undefined
              }
            >
              {/* Decorative: the entry name beside it is the text. */}
              {b.art_image && <img className="entry-art" src={b.art_image} alt="" />}
              <Paragraphs text={b.description} />
              <CodexLine
                entryId={b.codex_entry_ids?.[0]}
                name={b.name}
                note={costTag(b.cg_point_cost)}
              />
              <EntryDoors
                chooseLabel={`Select ${b.name}`}
                onChoose={() => chooseBeginning(b)}
                chosen={isChosen}
                onSetAside={clearBeginning}
              />
            </Entry>
          );
        })}
      </EntryList>

      {draft.selected_beginnings && (
        <>
          <h2 className="section-h" id="species">
            <HelpWord copyKey="heritage_species_heading" paragraphKey="heritage_species_desc">
              {copy?.heritage_species_heading ?? 'Species'}
            </HelpWord>
          </h2>
          {copy?.heritage_species_desc && (
            <p className="section-desc">{copy.heritage_species_desc}</p>
          )}
          <EntryList label="Species">{topLevel.map(renderSpeciesEntry)}</EntryList>
        </>
      )}

      {asksBase && (
        <>
          <h2 className="section-h" id="life-before-undeath">
            <HelpWord copyKey="heritage_base_species_heading">
              {copy?.heritage_base_species_heading ?? 'Life Before Undeath'}
            </HelpWord>
          </h2>
          <EntryList label="Life Before Undeath">{baseChoices.map(renderBaseSpecies)}</EntryList>
        </>
      )}

      <h2 className="section-h" id="gender">
        <HelpWord copyKey="heritage_gender_heading">
          {copy?.heritage_gender_heading ?? 'Gender'}
        </HelpWord>
      </h2>
      <ChoiceRow
        label="Gender"
        options={(genders ?? []).map((g) => ({ value: g.id, label: g.display_name }))}
        value={draft.selected_gender?.id ?? null}
        onChange={(id) => {
          if (id !== null) {
            updateDraft.mutate({ draftId: draft.id, data: { selected_gender_id: id } });
          }
        }}
      />
    </ChapterLeaf>
  );
}
