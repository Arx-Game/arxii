/**
 * Stage 8: Appearance (#3630; the controls as the owner ruled them in #5241).
 *
 * The stage is short fields and compact pickers:
 *
 * - Age and the birthday share a line. The birthday is typed as two numbers, month
 *   then day, and read back as "Day 14 of <the game's name for that month>"; a row
 *   of twelve month names a new player cannot place in the year is gone.
 * - Height band and build are dropdowns on one line with the height in inches.
 * - Each physical feature is one `TraitBlock` on a line of its own: a strip of swatches
 *   for a color, a dropdown for anything else. The side panel lists every feature
 *   after Build, then the markings and the striking features.
 * - Markings and striking features take a smaller heading than Physical features,
 *   because they are parts of it; Physical description comes last.
 * - Under the features and the markings, `StrikingFeatures` (#5283): one row for each
 *   feature that is alluring, menacing or majestic, with the player's description of
 *   it. The first is free and each one after costs 1 CG point, said only in the hover
 *   on its button. A trait holding one reaches every option the trait carries.
 *
 * Between the height line and the features, `ChapterOffers` mounts this chapter's
 * own offered distinctions (`chapter="appearance"`, #3675 Task 15), one block per
 * authored section (#3709). A height band's own `cg_hint` column (#3675 fix round
 * 1) reads under the height field when staff wrote one, never a name match against
 * a literal band name.
 */

import { HelpWord } from '@/help/HelpWord';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useForm } from 'react-hook-form';
import {
  ChapterLeaf,
  Field,
  Marginalia,
  Note,
  RecordRail,
  stageEyebrow,
  type RecordRow,
} from '../folio';
import {
  characterCreationKeys,
  useBuilds,
  useCGExplanations,
  useDraftOffers,
  useFormOptions,
  useUpdateDraft,
} from '../queries';
import { COLORING_SAVE_MUTATION_KEY, savesAnswered, savesOut } from '../useColoringSave';
import { formatHeight } from '../utils';
import { useShownPicks } from '../useShownPicks';
import { listDraftMarkings, updateDraftMarking, type DraftMarking } from '../api';
import { ChapterOffers } from './offers/ChapterOffers';
import {
  MarkingsEditor,
  MARKINGS_QUERY_KEY,
  markingKindLabel,
  markingRegionLabel,
} from './MarkingsEditor';
import {
  StrikingFeatures,
  rowKey,
  strikingFeatureName,
  type StrikingFeatureChoice,
} from './appearance/StrikingFeatures';
import { TraitBlock } from './appearance/TraitBlock';
import { Stage } from '../types';
import type { BeforeLeave, CharacterDraft, FormTrait, FormTraitOption, HeightBand } from '../types';
import { cgRecord } from '../cgRecord';

interface AppearanceStageProps {
  draft: CharacterDraft;
  onRegisterBeforeLeave?: (check: BeforeLeave) => (() => void) | void;
}

interface AppearanceFormValues {
  description: string;
}

// The age range comes from the draft payload (`age_min` / `age_max`, #3663):
// the server composes the general cap, eternal youth (#2756) and the heritage's
// first appearance, and `age_min` also rises with the career points spent on Lineage
// (#5202), so the age starts at that minimum and never drops under it.

// Month names come from the draft payload (`ic_month_names`, #4185); the game's
// calendar keeps the Gregorian layout, so the day counts below still hold.
// 29 for February: leap-day birthdays are legal (#2756).
const DAYS_IN_MONTH = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];

/** A typed number held to a range, or null when the text is not a number. */
function clampedInt(text: string, min: number, max: number): number | null {
  const parsed = parseInt(text, 10);
  return Number.isNaN(parsed) ? null : Math.max(min, Math.min(max, parsed));
}

/**
 * What a striking feature can sit on (#5283): a trait with an option chosen, since a
 * feature with no value cannot be striking, and every marking.
 */
function strikingChoicesFor(
  traits: { id: number; name: string; display_name: string }[],
  markings: DraftMarking[],
  selectedOptionId: (traitName: string) => number | null,
  descriptorOf: (traitName: string) => string
): StrikingFeatureChoice[] {
  const choices: StrikingFeatureChoice[] = [];
  const seenTraits = new Set<number>();
  for (const trait of traits) {
    if (seenTraits.has(trait.id) || selectedOptionId(trait.name) === null) continue;
    seenTraits.add(trait.id);
    choices.push({
      key: `t:${trait.id}`,
      label: trait.display_name,
      traitId: trait.id,
      traitName: trait.name,
      description: descriptorOf(trait.name),
    });
  }
  for (const marking of markings) {
    choices.push({
      key: `m:${marking.id}`,
      label: marking.name,
      // A marking's name alone does not say what or where it is.
      optionLabel: `${marking.name} (${markingKindLabel(marking.kind).toLowerCase()}, ${markingRegionLabel(marking.body_region).toLowerCase()})`,
      markingId: marking.id,
      description: marking.description,
    });
  }
  return choices;
}

/** The side panel's name for each of the draft's rows: "Alluring eye color". */
function strikingRowNames(draft: CharacterDraft, choices: StrikingFeatureChoice[]): string[] {
  return draft.striking_features.map((row) => {
    const feature = choices.find((choice) => choice.key === rowKey(row));
    const quality = draft.striking_qualities.find((q) => q.value === row.quality);
    return strikingFeatureName(
      quality?.label ?? row.quality,
      feature?.label ?? row.trait_name.replace(/_/g, ' ')
    );
  });
}

type TraitOptions = { trait: FormTrait; options: FormTraitOption[] };

function ordinaryOptionIds(
  traits: TraitOptions[],
  strayInherited: TraitOptions[],
  inheritedOptionsFor: (traitId: number) => FormTraitOption[]
) {
  const ordinaryIdsByTrait = new Map<string, Set<number>>();
  for (const t of traits) {
    ordinaryIdsByTrait.set(
      t.trait.name,
      new Set([...t.options, ...inheritedOptionsFor(t.trait.id)].map((o) => o.id))
    );
  }
  for (const group of strayInherited) {
    if (!ordinaryIdsByTrait.has(group.trait.name)) {
      ordinaryIdsByTrait.set(group.trait.name, new Set(group.options.map((o) => o.id)));
    }
  }
  return ordinaryIdsByTrait;
}

export function AppearanceStage({ draft, onRegisterBeforeLeave }: AppearanceStageProps) {
  const updateDraft = useUpdateDraft();
  const { data: copy } = useCGExplanations();
  // The chapter's own offers, read once here to know its sections (#3709); each
  // section's block re-reads the same cached query through `ChapterOffers`.
  const { data: appearanceOffers } = useDraftOffers(draft.id, 'appearance');
  const sections = useMemo(() => {
    const seen = new Map<string, string>();
    for (const offer of appearanceOffers?.offers ?? []) {
      if (offer.opener_key && !seen.has(offer.opener_key)) {
        seen.set(offer.opener_key, offer.opener_label);
      }
    }
    return Array.from(seen, ([key, label]) => ({ key, label }));
  }, [appearanceOffers]);
  // The bands the draft is offered, which a taller height band card widens (#5315).
  // Staff get the same list: the draft refuses any other band, staff included.
  const bandOptions = draft.height_bands ?? [];
  const { data: builds, isLoading: buildsLoading } = useBuilds();
  const { data: formOptions, isLoading: formOptionsLoading } = useFormOptions(
    draft.selected_species?.id,
    draft.id
  );
  const draftData = draft.draft_data;
  // The picks as the page shows them (#5141), so the points line moves with a card.
  const shown = useShownPicks(draft);
  // The rows every stage's side panel shares (#5199), with the points as shown.
  const record = cgRecord(draft, { points: shown });
  const queryClient = useQueryClient();
  const { data: markings = [] } = useQuery({
    queryKey: MARKINGS_QUERY_KEY,
    queryFn: listDraftMarkings,
  });
  const describeMarking = useMutation({
    mutationFn: ({ id, description }: { id: number; description: string }) =>
      updateDraftMarking(id, { description }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: MARKINGS_QUERY_KEY }),
  });

  // Traits the species offers directly (#2815); a trait id absent from this
  // set but present in `formOptions.inherited` is a stray pinned value (e.g.
  // from a family line) with no own-palette row of its own.
  const ownTraitIds = useMemo(
    () => new Set((formOptions?.traits ?? []).map((t) => t.trait.id)),
    [formOptions]
  );
  const inheritedOptionsFor = useCallback(
    (traitId: number): FormTraitOption[] =>
      (formOptions?.inherited ?? [])
        .filter((group) => group.trait.id === traitId)
        .flatMap((group) => group.options),
    [formOptions]
  );
  const strayInherited = useMemo(
    () => (formOptions?.inherited ?? []).filter((group) => !ownTraitIds.has(group.trait.id)),
    [formOptions, ownTraitIds]
  );

  const { register, getValues, reset, formState } = useForm<AppearanceFormValues>({
    defaultValues: {
      description: draftData.description ?? '',
    },
  });

  const saveDescription = useCallback<BeforeLeave>(
    async (options) => {
      if (!formState.isDirty) return true;
      try {
        await updateDraft.mutateAsync({
          draftId: draft.id,
          data: {
            draft_data: {
              description: getValues('description'),
            },
          },
        });
        // Clear isDirty so the next field left does not resend an unchanged description.
        reset(getValues());
        return true;
      } catch {
        if (options?.quiet) return false;
        return window.confirm('Failed to save description. Discard changes and continue?');
      }
    },
    [draft.id, updateDraft, formState.isDirty, getValues, reset]
  );

  useEffect(() => {
    if (!onRegisterBeforeLeave) return;
    // Return the unregister as cleanup (2026-07 audit): without it, an
    // unmounted stage's save closure stayed registered and re-fired on every
    // later navigation, PATCHing stale values over newer edits.
    return onRegisterBeforeLeave(saveDescription) ?? undefined;
  }, [onRegisterBeforeLeave, saveDescription]);

  const ageMin = draft.age_min;
  const ageMax = draft.age_max;
  const [localAge, setLocalAge] = useState(String(draft.age ?? ageMin));
  const heritage = draft.selected_beginnings?.heritage ?? null;

  // Auto-save the minimum age on first visit when unset, so backend sees age != None
  useEffect(() => {
    if (draft.age === null || draft.age === undefined) {
      updateDraft.mutate({ draftId: draft.id, data: { age: ageMin } });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft.id]);

  const commitAge = () => {
    // A field left as it was changes nothing, an age that no longer fits included: the
    // stage list says so, and the player picks another (#5773).
    if (localAge === String(draft.age)) return;
    const clamped = clampedInt(localAge, ageMin, ageMax) ?? ageMin;
    setLocalAge(String(clamped));
    if (clamped !== draft.age) {
      updateDraft.mutate({
        draftId: draft.id,
        data: { age: clamped },
      });
    }
  };

  // Celebrated birthday (#2756), the waking day for Sleeper beginnings. Typed as
  // two numbers (#5241) and saved once both are there: a month alone is not a
  // birthday, and the server wants both or neither.
  const [bdayMonth, setBdayMonth] = useState(String(draft.birthday_month ?? ''));
  const [bdayDay, setBdayDay] = useState(String(draft.birthday_day ?? ''));

  const commitBirthday = () => {
    const month = clampedInt(bdayMonth, 1, 12);
    if (month === null) return;
    setBdayMonth(String(month));
    const day = clampedInt(bdayDay, 1, DAYS_IN_MONTH[month - 1]);
    if (day === null) return;
    setBdayDay(String(day));
    if (month !== draft.birthday_month || day !== draft.birthday_day) {
      updateDraft.mutate({
        draftId: draft.id,
        data: { birthday_month: month, birthday_day: day },
      });
    }
  };

  // What is saved, in the game's own words. Read from the draft, not the inputs,
  // so the line confirms the save.
  const birthdayWords =
    draft.birthday_month && draft.birthday_day
      ? `Day ${draft.birthday_day} of ${draft.ic_month_names[draft.birthday_month - 1]}`
      : undefined;

  const handleHeightBandSelect = (band: HeightBand) => {
    const midpoint = Math.floor((band.min_inches + band.max_inches) / 2);
    updateDraft.mutate({
      draftId: draft.id,
      data: {
        height_band_id: band.id,
        height_inches: midpoint,
      },
    });
  };

  // Local buffer while typing; null once committed, so display tracks the
  // draft value again (including a band swap's midpoint reset).
  const [heightInput, setHeightInput] = useState<string | null>(null);

  const commitHeightInches = () => {
    const band = draft.height_band;
    if (!band) return;
    const clamped = clampedInt(heightInput ?? '', band.min_inches, band.max_inches);
    if (clamped !== null && clamped !== draft.height_inches) {
      updateDraft.mutate({
        draftId: draft.id,
        data: { height_inches: clamped },
      });
    }
    setHeightInput(null);
  };

  const handleFormTraitChange = (traitName: string, optionId: number | null) => {
    const send = () => {
      // The draft as the page holds it now, which a coloring's answer may have changed.
      const held =
        queryClient.getQueryData<CharacterDraft>(characterCreationKeys.draft())?.draft_data ??
        draftData;
      const nextFormTraits = { ...(held.form_traits ?? {}) };
      if (optionId === null) {
        delete nextFormTraits[traitName];
      } else {
        nextFormTraits[traitName] = optionId;
      }
      updateDraft.mutate({
        draftId: draft.id,
        data: {
          // Only this key: the server keeps the rest, and an older answer that no longer
          // fits would make it refuse the pick (#5773).
          draft_data: { form_traits: nextFormTraits },
        },
      });
    };
    // A coloring save that is out can move a pick (#5611). A pick sent beside it would
    // carry the older picks and move it back, so this one waits for the answer.
    if (savesOut(queryClient, COLORING_SAVE_MUTATION_KEY)) {
      void savesAnswered(queryClient, COLORING_SAVE_MUTATION_KEY).then(send);
    } else {
      send();
    }
  };

  // #2632: optional per-trait flavor text ("red" + "flowing crimson"). The
  // normalized option stays the mechanical value and this text follows it in
  // brackets wherever the trait is read (#5283). Written on the trait's striking
  // feature row and saved when the field is left.
  const getTraitDescriptor = (traitName: string): string => {
    const descriptors = draftData.form_trait_descriptors as Record<string, string> | undefined;
    return descriptors?.[traitName] ?? '';
  };

  const handleTraitDescriptorCommit = (traitName: string, text: string) => {
    if (text.trim() === getTraitDescriptor(traitName).trim()) return;
    updateDraft.mutate({
      draftId: draft.id,
      data: {
        draft_data: {
          form_trait_descriptors: {
            ...((draftData.form_trait_descriptors as Record<string, string>) ?? {}),
            [traitName]: text.trim(),
          },
        },
      },
    });
  };

  const getSelectedOptionId = (traitName: string): number | null => {
    const formTraits = draftData.form_traits as Record<string, number> | undefined;
    return formTraits?.[traitName] ?? null;
  };

  // A color feature's exact shade, pattern and second color (#5611), when it has any.
  const coloringFor = (traitId: number) =>
    (draft.colorings ?? []).find((c) => c.trait === traitId) ?? null;

  // What each trait offers without a striking feature on it: the species palette and
  // the lineage's own inherited options.
  const ordinaryOptions = (traitId: number, own: FormTraitOption[]) => [
    ...own,
    ...inheritedOptionsFor(traitId),
  ];
  const ordinaryIdsByTrait = ordinaryOptionIds(
    formOptions?.traits ?? [],
    strayInherited,
    inheritedOptionsFor
  );

  // The last striking feature came off a trait. A color only a trait with one may
  // hold is let go here; left in place, the stage would report it as not available to
  // the species.
  const handleTraitLeft = (traitName: string) => {
    const selected = getSelectedOptionId(traitName);
    const ordinaryIds = ordinaryIdsByTrait.get(traitName);
    if (selected !== null && ordinaryIds && !ordinaryIds.has(selected)) {
      handleFormTraitChange(traitName, null);
    }
  };

  const strikingChoices = strikingChoicesFor(
    [
      ...(formOptions?.traits ?? []).map((t) => t.trait),
      ...strayInherited.map((group) => group.trait),
    ],
    markings,
    getSelectedOptionId,
    getTraitDescriptor
  );
  const describeFeature = (feature: StrikingFeatureChoice, text: string) => {
    if (feature.markingId !== undefined) {
      describeMarking.mutate({ id: feature.markingId, description: text });
    } else if (feature.traitName) {
      handleTraitDescriptorCommit(feature.traitName, text);
    }
  };
  const strikingNames = strikingRowNames(draft, strikingChoices);

  // The side panel lists every feature in the page's order (owner ruling 2026-12-07),
  // so a player sees what is chosen and what is left without scrolling back up. An
  // empty one reads "not yet chosen", as every other empty row does.
  const featureRows: RecordRow[] = [];
  const railed = new Set<string>();
  const addFeatureRow = (trait: FormTrait, options: FormTraitOption[]) => {
    if (railed.has(trait.name)) return;
    railed.add(trait.name);
    const selected = getSelectedOptionId(trait.name);
    // A customized color reads as its whole coloring, the words the feature itself
    // shows (#5611).
    const row = coloringFor(trait.id);
    featureRows.push({
      label: trait.display_name,
      value:
        row && row.base_color.option === selected
          ? row.words
          : options.find((o) => o.id === selected)?.display_name,
    });
  };
  for (const t of formOptions?.traits ?? []) {
    addFeatureRow(t.trait, ordinaryOptions(t.trait.id, t.options));
  }
  for (const group of strayInherited) addFeatureRow(group.trait, group.options);

  const rail = (
    <>
      <RecordRail
        rows={[
          ...record.head,
          { label: 'Age', value: draft.age !== null ? String(draft.age) : undefined },
          { label: 'Birthday', value: birthdayWords },
          {
            label: 'Height',
            value:
              draft.height_band && draft.height_inches !== null
                ? `${draft.height_band.display_name}, ${formatHeight(draft.height_inches)}`
                : undefined,
          },
          { label: 'Build', value: draft.build?.display_name },
          ...featureRows,
          {
            label: 'Markings',
            value: markings.length > 0 ? markings.map((m) => m.name).join(', ') : 'None',
            absent: markings.length === 0,
          },
          ...(draft.striking_qualities.length > 0 || strikingNames.length > 0
            ? [
                {
                  label: 'Striking features',
                  value: strikingNames.length > 0 ? strikingNames.join(', ') : 'None',
                  absent: strikingNames.length === 0,
                },
              ]
            : []),
          record.points,
        ]}
        ledger={stageEyebrow(draft.current_stage)}
      />
      <Marginalia id="note-appearance">
        {/* PLACEHOLDER: Apostate rewrite */}
        <Note lead="Age">
          must be between {ageMin} and {ageMax} years.
          {heritage?.first_appeared_ic_year != null && (
            <>
              {' '}
              The first {heritage.name} were born in {heritage.first_appeared_ic_year} AS.
            </>
          )}
        </Note>
        {/* PLACEHOLDER: Apostate rewrite */}
        <Note lead="Birthday">
          is the day your character celebrates each year. Friends will see it coming up in the Town
          Crier’s tidings.
        </Note>
        {/* PLACEHOLDER: Apostate rewrite */}
        <Note lead="Height">
          is a category first and an exact figure within it second.
          {draft.height_band && (
            <>
              {' '}
              Other characters see you as “{draft.height_band.display_name}” rather than your exact
              height.
            </>
          )}
        </Note>
        {/* PLACEHOLDER: Apostate rewrite */}
        <Note lead="Build">is your character’s body type.</Note>
        {draft.selected_species && (
          // PLACEHOLDER: Apostate rewrite
          <Note lead="Physical features">
            are drawn from the palette your species offers, plus anything a parent line passes down.
          </Note>
        )}
        {/* Moved from MarkingsEditor.tsx, which has no margin of its own. */}
        {/* PLACEHOLDER: Apostate rewrite */}
        <Note lead="Markings">
          are tattoos, scars, brands and birthmarks: what your character’s skin remembers. Clothing
          conceals a marking at the regions it covers; revealing garments and the in-game reveal
          bare it. Optional.
        </Note>
        {/* PLACEHOLDER: Apostate rewrite */}
        <Note lead="Physical description">
          is optional, and is appended to the automatic description.
        </Note>
      </Marginalia>
    </>
  );

  const ageHint = draft.selected_species?.eternal_youth
    ? 'Your species keeps its eternal youth; apparent age locks in the early twenties.'
    : // Unseeded copy key today; renders nothing until staff write it.
      copy?.appearance_age_hint;

  return (
    <ChapterLeaf
      stage={Stage.APPEARANCE}
      titleKey="appearance_heading"
      title={copy?.appearance_heading ?? 'Appearance'}
      intro={copy?.appearance_intro}
      introKey="appearance_intro"
      aside={rail}
    >
      <div className="field-row">
        <Field id="age" label={copy?.appearance_age_heading ?? 'Age'} className="narrow">
          <input
            id="age"
            type="number"
            min={ageMin}
            max={ageMax}
            value={localAge}
            onChange={(e) => setLocalAge(e.target.value)}
            onBlur={commitAge}
          />
        </Field>
        <div className="field birthday" role="group" aria-labelledby="bday-label">
          <span className="label" id="bday-label">
            {copy?.appearance_birthday_heading ?? 'Birthday'}
          </span>
          <span className="birthday-inputs">
            <input
              type="number"
              min={1}
              max={12}
              placeholder="Month"
              aria-label="Birthday month"
              value={bdayMonth}
              onChange={(e) => setBdayMonth(e.target.value)}
              onBlur={commitBirthday}
            />
            <input
              type="number"
              min={1}
              max={31}
              placeholder="Day"
              aria-label="Birthday day"
              value={bdayDay}
              onChange={(e) => setBdayDay(e.target.value)}
              onBlur={commitBirthday}
            />
            {birthdayWords && <span className="birthday-words">{birthdayWords}</span>}
          </span>
        </div>
      </div>
      {ageHint && <p className="ledger-line">{ageHint}</p>}

      <div className="field-row">
        <Field
          id="height-band"
          label={copy?.appearance_height_heading ?? 'Height'}
          hint={draft.height_band?.cg_hint || undefined}
        >
          <select
            id="height-band"
            value={draft.height_band?.id ?? ''}
            onChange={(e) => {
              const band = bandOptions.find((b) => b.id === Number(e.target.value));
              if (band) handleHeightBandSelect(band);
            }}
          >
            {!draft.height_band && (
              <option value="" disabled>
                Select
              </option>
            )}
            {bandOptions.map((band) => (
              <option key={band.id} value={band.id} title={band.cg_hint || undefined}>
                {band.display_name}
              </option>
            ))}
          </select>
        </Field>
        {draft.height_band && (
          <Field
            id="height"
            label="Inches"
            className="narrow"
            hint={`${formatHeight(draft.height_band.min_inches)} to ${formatHeight(
              draft.height_band.max_inches
            )}`}
          >
            <input
              id="height"
              type="number"
              min={draft.height_band.min_inches}
              max={draft.height_band.max_inches}
              value={heightInput ?? String(draft.height_inches ?? '')}
              onChange={(e) => setHeightInput(e.target.value)}
              onBlur={commitHeightInches}
            />
          </Field>
        )}
        {buildsLoading ? (
          <p className="ledger-line" aria-busy="true">
            Loading builds…
          </p>
        ) : (
          <Field id="build" label={copy?.appearance_build_heading ?? 'Build'}>
            <select
              id="build"
              value={draft.build?.id ?? ''}
              onChange={(e) => {
                const build = (builds ?? []).find((b) => b.id === Number(e.target.value));
                if (build) updateDraft.mutate({ draftId: draft.id, data: { build_id: build.id } });
              }}
            >
              {!draft.build && (
                <option value="" disabled>
                  Select
                </option>
              )}
              {(builds ?? []).map((build) => (
                <option key={build.id} value={build.id}>
                  {build.display_name}
                </option>
              ))}
            </select>
          </Field>
        )}
      </div>

      {/* What shows, in sections (#3709): one offers block per authored Appearance
          section, in the sections' own order. A card the route closes is absent and
          named nowhere (#4979). */}
      {sections.length > 0 && (
        <h2 className="section-h">
          <HelpWord copyKey="appearance_offers_heading">
            {copy?.appearance_offers_heading ?? 'What people notice first'}
          </HelpWord>
          <small>{copy?.appearance_offers_note ?? 'offered here'}</small>
        </h2>
      )}
      {sections.map((section) => (
        <ChapterOffers
          key={section.key}
          draft={draft}
          chapter="appearance"
          filter={(o) => o.opener_key === section.key}
          heading={section.label}
          headingTag={copy?.offers_chip_distinctions ?? 'Distinctions'}
          showOpener={false}
          syncErrorHint={copy?.offers_sync_error ?? 'That pick did not save. Try again.'}
          wordBundled={copy?.offers_word_bundled}
          wordPerRank={copy?.offers_word_per_rank}
          wordSpent={copy?.offers_word_spent}
          wordAwards={copy?.offers_word_awards}
          wordSeeMore={copy?.offers_word_see_more}
          wordHeld={copy?.offers_word_held}
          className="conditional"
        />
      ))}

      {draft.selected_species && (
        <>
          <h2 className="section-h">
            <HelpWord copyKey="appearance_features_heading">
              {copy?.appearance_features_heading ?? 'Physical features'}
            </HelpWord>
          </h2>
          {formOptionsLoading && (
            <p className="ledger-line" aria-busy="true">
              Loading physical features…
            </p>
          )}
          <div className="feature-grid">
            {(formOptions?.traits ?? []).map((t) => {
              const ordinary = ordinaryOptions(t.trait.id, t.options);
              return (
                <TraitBlock
                  key={t.trait.id}
                  trait={t.trait}
                  // A striking feature opens no colors: a trait offers its species list
                  // and what the parents add, and nothing else (#5605).
                  options={ordinary}
                  ownIds={new Set(ordinary.map((o) => o.id))}
                  required={t.is_required}
                  selectedId={getSelectedOptionId(t.trait.name)}
                  onSelect={(optionId) => handleFormTraitChange(t.trait.name, optionId)}
                  draftId={draft.id}
                  coloring={coloringFor(t.trait.id)}
                />
              );
            })}
            {strayInherited.map((group) => {
              const ids = new Set(group.options.map((o) => o.id));
              return (
                <TraitBlock
                  key={`${group.trait.id}-${group.source}`}
                  trait={group.trait}
                  idSuffix={`-${group.source}`}
                  options={group.options}
                  ownIds={ids}
                  source={group.source}
                  selectedId={getSelectedOptionId(group.trait.name)}
                  onSelect={(optionId) => handleFormTraitChange(group.trait.name, optionId)}
                  draftId={draft.id}
                  coloring={coloringFor(group.trait.id)}
                />
              );
            })}
          </div>
        </>
      )}

      {/* Markings, then the striking features that sit on a feature or a marking,
          then the description last: it sums up everything above it. Markings and
          striking features are parts of the body, so they take a smaller heading
          under Physical features (owner rulings 2026-12-07). */}
      <h3 className="sub-h">
        <HelpWord copyKey="appearance_markings_heading">
          {copy?.appearance_markings_heading ?? 'Markings'}
        </HelpWord>
      </h3>
      <MarkingsEditor draft={draft} />

      <StrikingFeatures
        draft={draft}
        features={strikingChoices}
        onDescribe={describeFeature}
        onTraitLeft={handleTraitLeft}
        syncErrorHint={copy?.offers_sync_error}
      />

      <h2 className="section-h">
        <HelpWord copyKey="appearance_description_heading">
          {copy?.appearance_description_heading ?? 'Physical description'}
        </HelpWord>
      </h2>
      {/* The heading names the box; a visible label under it said the same words again. */}
      <div className="field">
        <textarea
          id="description"
          rows={6}
          aria-label="Physical description"
          {...register('description')}
        />
      </div>
    </ChapterLeaf>
  );
}
