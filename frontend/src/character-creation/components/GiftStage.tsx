/**
 * Stage 6: Gift (#3630).
 *
 * The Gift funnel (Tradition, Gift, Techniques, Resonance, fighting style (#4921, only
 * for a Tradition that teaches one), magical training (#4659, only for a draft with
 * training; after the Resonance, whose affinity its bonus reads, and the style, whose
 * skill it lists)) as nested index entries: each step is an `Entry` in an `EntryList`,
 * closed and unreadable (`gated`) until the step before it is done, and its
 * own body holds that step's picker. The funnel asks for no stat, skill or ritual name
 * (#5394): the magic check rolls the Path's, and the anima ritual is defined after
 * creation. The motif and its facets are defined after creation too (#5204), so the
 * funnel is followed by the Glimpse alone;
 * the Glimpse is mounted via `GlimpseSection` (#2427; folio-grammar
 * `GlimpseAxes` layout, #3675 fix round 1); GiftStage's own `section-h`
 * above it carries the chapter heading, `GlimpseSection` renders no
 * heading of its own. The record rail lists the choices made so far
 * (including one row per Glimpse-offer draft entry, fix round 1); it
 * explains nothing (Decision 8).
 */

import { LabelParts } from '@/components/LabelParts';
import { HelpWord } from '@/help/HelpWord';
import { useCallback, useRef, useState } from 'react';
import { useForm } from 'react-hook-form';
import { useStageFormSave } from '../useStageFormSave';
import type { ReactNode } from 'react';
import { useDraftDistinctions } from '@/hooks/useDistinctions';
import type { DraftDistinctionEntry } from '@/types/distinctions';
import { ChapterLeaf, Entry, EntryList, RecordRail, type RecordRow } from '../folio';
import {
  useCGExplanations,
  useCGCombatStyles,
  useCGGifts,
  useCGTechniqueOptions,
  useDraftOffers,
  useGlimpseTags,
  useAffinities,
  useResonances,
  useUpdateDraft,
} from '../queries';
import { useShownPicks } from '../useShownPicks';
import type {
  CGExplanations,
  CharacterDraft,
  GlimpseCard,
  GlimpseMemory,
  GlimpseTagOption,
  ResonanceWeightPick,
  Tradition,
} from '../types';
import type { BeforeLeave } from '../types';
import { Stage } from '../types';
import { GiftSelector } from './gift/GiftSelector';
import { AXIS_STEPS } from '@/magic/components/glimpse/GlimpseFlow';
import type { GlimpseAxisStep } from '@/magic/components/glimpse/glimpseTypes';
import { GlimpseSection } from './gift/GlimpseSection';
import { AXIS_DISPLAY_NAME, draftGlimpseMemory } from './gift/glimpseParts';
import { MagicTrainingBlock } from './gift/MagicTrainingBlock';
import { PENDING_SIDE_ID, StrengthStep } from './gift/StrengthStep';
import { StyleStep } from './gift/StyleStep';
import { heaviestFirst, strengthPicksComplete } from '../resonanceWeights';
import { hasMagicTraining, isTrainingSpent, trainingHeading } from './gift/magicTraining';
import { TechniqueSelector } from './gift/TechniqueSelector';
import { TraditionStep } from './gift/TraditionStep';
import { cgRecord } from '../cgRecord';

interface GiftStageProps {
  draft: CharacterDraft;
  onRegisterBeforeLeave?: (check: BeforeLeave) => (() => void) | void;
}

export interface GiftFormValues {
  glimpse_story: string;
}

interface FunnelStepProps {
  n: number;
  total: number;
  name: string;
  value?: string;
  done: boolean;
  gated: boolean;
  gateReason: string;
  open: boolean;
  children: ReactNode;
}

/** One step of the Gift funnel: readable once the step before it is done,
 * choosable only then — its body (the step's own picker) mounts only when
 * unlocked, so a gated step never fires the queries its picker would make. */
function FunnelStep({
  n,
  total,
  name,
  value,
  done,
  gated,
  gateReason,
  open,
  children,
}: FunnelStepProps) {
  return (
    <Entry
      name={name}
      gloss={value ?? undefined}
      tag={gated ? gateReason : `Step ${n} of ${total}`}
      chosen={done}
      closed={gated}
      open={open}
    >
      {!gated && children}
    </Entry>
  );
}

/**
 * The name of the schooling stance the draft currently holds under a chosen
 * tradition, if any: the draft entry whose `offer_ids` include one of the
 * tradition's schooling offers, mapped back to that row's name (same lookup
 * `SchoolingStances` itself uses to find its own current pick, #3675).
 */
function schoolingPickName(
  tradition: Tradition | null,
  entries: DraftDistinctionEntry[] | undefined
): string | undefined {
  if (!tradition) return undefined;
  const offerIds = new Set(
    tradition.schooling.map((row) => row.offer_id).filter((id): id is number => id != null)
  );
  const entry = (entries ?? []).find((e) =>
    e.offer_ids.some((id) => typeof id === 'number' && offerIds.has(id))
  );
  if (!entry) return undefined;
  return tradition.schooling.find(
    (row) => row.offer_id != null && entry.offer_ids.includes(row.offer_id)
  )?.name;
}

/**
 * The Glimpse's rows in the side panel (#5292): one row for each part that gives a
 * card, then one for the card that marks a blackout or no memory.
 *
 * A part's row reads the card its answer gave, "no card" for an answer that gives
 * none, nothing (the panel's own "not yet chosen") for a part with no answer, and
 * "not asked" for a part the memory state leaves out. No price: a Glimpse card is
 * free and the CG points never move because of it.
 *
 * The cards are the server's list of what the Glimpse gave the draft (`glimpse_cards`
 * on the chapter's offers). For an answer picked since that list was read, the card
 * printed on the answer itself (the catalogue's) stands in, so the row does not read
 * "no card" for the length of a request. An answer in `read`, the answers the list was
 * read for, never gets it: the list has said that it gives none.
 */
function glimpseRailRows(
  memory: GlimpseMemory,
  answers: GlimpseTagOption[],
  cards: GlimpseCard[] | undefined,
  read: Set<number>,
  copy: CGExplanations | undefined
): RecordRow[] {
  const asked = (step: GlimpseAxisStep) =>
    memory === 'remembered' || (memory === 'blacked_out' && !step.lostInBlackout);
  const rows: RecordRow[] = [];
  for (const step of AXIS_STEPS.filter((candidate) => candidate.givesCard)) {
    const label =
      copy?.[`glimpse_axis_${step.axis.toLowerCase()}_chip`] ?? AXIS_DISPLAY_NAME[step.axis];
    if (!asked(step)) {
      rows.push({ label, value: copy?.glimpse_rail_not_asked ?? 'not asked', absent: true });
      continue;
    }
    const answer = answers.find((tag) => tag.axis === step.axis);
    if (!answer) {
      rows.push({ label, value: undefined });
      continue;
    }
    const given = cards?.find((card) => card.axis === step.axis)?.name;
    const card = given ?? (read.has(answer.id) ? undefined : answer.offers[0]?.name);
    rows.push(
      card
        ? { label, value: card }
        : { label, value: copy?.glimpse_rail_no_card ?? 'no card', absent: true }
    );
  }
  for (const marker of (cards ?? []).filter((card) => card.axis === '')) {
    rows.push({ label: marker.name, value: copy?.glimpse_rail_held ?? 'held' });
  }
  return rows;
}

interface LaterStepsInput {
  showStyle: boolean;
  showTraining: boolean;
  styleChosen: boolean;
  giftDone: boolean;
  resonanceDone: boolean;
  /** What the Resonance step still waits on, worded for the step it gates. */
  resonanceGate: string;
}

/**
 * The steps after the Resonance (#4921): the style step (only for a Tradition that
 * teaches one) and the training (only with training), numbered in that order, and
 * whether the training is open yet and what it waits on if not. The Resonance is the
 * fourth step and the last one every draft has.
 */
function laterSteps({
  showStyle,
  showTraining,
  styleChosen,
  giftDone,
  resonanceDone,
  resonanceGate,
}: LaterStepsInput) {
  const styleNumber = 5;
  const trainingNumber = styleNumber + (showStyle ? 1 : 0);
  const trainingReady = giftDone && resonanceDone && (!showStyle || styleChosen);
  let trainingGate = 'Choose a style first';
  if (!giftDone) trainingGate = 'Choose a gift first';
  else if (!resonanceDone) trainingGate = resonanceGate;
  return {
    styleNumber,
    trainingNumber,
    stepCount: 4 + (showStyle ? 1 : 0) + (showTraining ? 1 : 0),
    trainingReady,
    trainingGate,
  };
}

export function GiftStage({ draft, onRegisterBeforeLeave }: GiftStageProps) {
  const updateDraft = useUpdateDraft();
  const { data: copy } = useCGExplanations();
  const { data: resonances = [] } = useResonances();
  const { data: affinities = [] } = useAffinities();
  const { data: draftDistinctions } = useDraftDistinctions(draft.id);

  const draftData = draft.draft_data;
  const giftId = draftData.selected_gift_id ?? null;
  const resonanceWeights = draftData.gift_resonance_weights ?? [];
  const creationPoints = draft.resonance_creation_points;
  const selectedTechniqueIds = draftData.selected_technique_ids ?? [];
  // A side pressed with no resonance picked for it (#5746): the draft cannot hold it.
  const [sidePending, setSidePending] = useState(false);

  const completion = {
    tradition: draft.selected_tradition != null,
    gift: giftId != null,
    techniques: selectedTechniqueIds.length > 0,
    // The step is done only when the picks obey the rule: one feeling, at most one second
    // pick, every creation point placed (#5231). A draft saved under the old rule is not.
    resonance: !sidePending && strengthPicksComplete(resonanceWeights, resonances, creationPoints),
  };

  // The Gift step's rail/gloss value needs the gift's name, which the draft
  // only carries as an id — read the same catalog GiftSelector fetches,
  // gated on a tradition being chosen so it never fires before GiftSelector
  // itself would (and never races the unmocked network in a test that never
  // selects a tradition).
  const { data: cgGifts } = useCGGifts(
    completion.tradition ? draft.id : undefined,
    draft.selected_path?.id,
    draft.selected_tradition?.id
  );
  const giftName = cgGifts?.find((gift) => gift.id === giftId)?.name;
  // The picks heaviest first: the step's gloss and the rail name them all.
  const pickedNames = heaviestFirst(resonanceWeights)
    .map((pick) => resonances.find((r) => r.id === pick.resonance_id)?.name)
    .filter((name): name is string => name != null);
  const resonanceName = pickedNames.length > 0 ? pickedNames.join(', ') : undefined;
  const resonanceGate = 'Choose a resonance first';
  // The Techniques step and the rail name the chosen techniques (#5204), from the same
  // list TechniqueSelector fetches, asked for only once a gift is chosen.
  const { data: techniqueOptions } = useCGTechniqueOptions(
    completion.gift ? draft.id : undefined,
    giftId ?? undefined,
    draft.selected_species?.id
  );
  const techniqueNames =
    selectedTechniqueIds
      .map((id) => techniqueOptions?.find((technique) => technique.id === id)?.name)
      .filter((name): name is string => name != null)
      .join(', ') || undefined;

  // Magical training (#4659) is its own step after the Resonance: its fit bonuses count
  // the Gift and the resonance's affinity, so it opens only once both are picked. It
  // exists only for a draft with training (or a stale allocation) and stays open until
  // the allocation spends exactly what it must.
  const training = draft.magic_training;
  const showTraining = hasMagicTraining(training);
  const trainingSpent = showTraining && isTrainingSpent(training);

  // The style step (#4921) sits after the Resonance, only for a Tradition that teaches a
  // style; the training after it waits on the style, since its list holds the style's skill.
  const { data: styles = [] } = useCGCombatStyles(draft.id, draft.selected_tradition?.id ?? null);
  const showStyle = styles.length > 0;
  const chosenStyle = styles.find((style) => style.id === draft.selected_combat_style);
  const { styleNumber, trainingNumber, stepCount, trainingReady, trainingGate } = laterSteps({
    showStyle,
    showTraining,
    styleChosen: chosenStyle != null,
    giftDone: completion.gift,
    resonanceDone: completion.resonance,
    resonanceGate,
  });
  const trainingValue = showTraining ? `${training.allocated} of ${training.total}` : undefined;

  // The Tradition row names the schooling stance under it, when one is
  // picked (the tradition step's own SchoolingStances, #3675): the same "How
  // you came to it" line the tradition step itself asks.
  const schoolingName = schoolingPickName(draft.selected_tradition, draftDistinctions);
  const traditionValue = draft.selected_tradition ? (
    <LabelParts>
      {draft.selected_tradition.name}
      {schoolingName}
    </LabelParts>
  ) : undefined;

  // The Glimpse's rows (#5292): the card each part's answer gave, from the chapter's
  // own list of what the Glimpse gave this draft. The answers are read from the draft,
  // so a click shows at once.
  const { data: glimpseOffersData, dataUpdatedAt: cardsReadAt } = useDraftOffers(
    draft.id,
    'glimpse'
  );
  const { data: glimpseTags } = useGlimpseTags(draft.selected_path?.id);
  const glimpseAnswerIds = new Set(draft.draft_data.glimpse_tag_ids ?? []);
  const [cardsRead, setCardsRead] = useState({ at: 0, answers: new Set<number>() });
  if (cardsReadAt !== cardsRead.at) setCardsRead({ at: cardsReadAt, answers: glimpseAnswerIds });
  const glimpseRows = glimpseRailRows(
    draftGlimpseMemory(draft),
    (glimpseTags ?? []).filter((tag) => glimpseAnswerIds.has(tag.id)),
    glimpseOffersData?.glimpse_cards,
    cardsRead.answers,
    copy
  );

  const shownPoints = useShownPicks(draft);
  const record = cgRecord(draft, { tradition: traditionValue, points: shownPoints });

  // The step stays open once the player has picked in it this visit, even though one feeling
  // alone completes it: its second question, slider and aura are still in front of her. A draft
  // that arrives complete shows it folded, like every finished step.
  const [resonancePicked, setResonancePicked] = useState(false);

  const handleResonanceWeights = (weights: ResonanceWeightPick[]) => {
    setResonancePicked(true);
    updateDraft.mutate({
      draftId: draft.id,
      data: { draft_data: { gift_resonance_weights: weights } },
    });
  };

  const form = useForm<GiftFormValues>({
    defaultValues: { glimpse_story: draftData.glimpse_story ?? '' },
  });
  const { register } = form;
  // Leaving with a side still unpicked would drop it, so she is held on the line saying so.
  const sidePendingRef = useRef(sidePending);
  sidePendingRef.current = sidePending;
  const registerBeforeLeave = useCallback(
    (save: BeforeLeave) =>
      onRegisterBeforeLeave?.(async (options) => {
        const saved = await save(options);
        if (options?.quiet || !sidePendingRef.current) return saved;
        const line = document.getElementById(PENDING_SIDE_ID);
        line?.closest('details')?.setAttribute('open', '');
        line?.focus();
        return false;
      }),
    [onRegisterBeforeLeave]
  );
  useStageFormSave<GiftFormValues>(
    draft.id,
    form,
    onRegisterBeforeLeave ? registerBeforeLeave : undefined
  );

  const rail = (
    <RecordRail
      rows={[
        ...record.head,
        { label: 'Gift', value: giftName },
        { label: 'Techniques', value: techniqueNames },
        { label: 'Resonance', value: resonanceName },
        ...(showStyle ? [{ label: 'Style', value: chosenStyle?.name }] : []),
        ...glimpseRows,
        record.points,
      ]}
    />
  );

  return (
    <ChapterLeaf
      stage={Stage.GIFT}
      titleKey="magic_heading"
      title={copy?.magic_heading ?? 'Magic & Gifts'}
      intro={copy?.magic_intro}
      introKey="magic_intro"
      aside={rail}
    >
      {copy?.gift_lore_intro && (
        <div className="leaf-body">
          <p>{copy.gift_lore_intro}</p>
        </div>
      )}

      <EntryList label="Gift steps">
        <FunnelStep
          n={1}
          total={stepCount}
          name={copy?.gift_tradition_heading ?? 'Tradition'}
          value={draft.selected_tradition?.name}
          done={completion.tradition}
          gated={false}
          gateReason=""
          open={!completion.tradition}
        >
          <TraditionStep draft={draft} />
        </FunnelStep>

        <FunnelStep
          n={2}
          total={stepCount}
          name="Gift"
          value={giftName}
          done={completion.gift}
          gated={!completion.tradition}
          gateReason="Choose a tradition first"
          open={completion.tradition && !completion.gift}
        >
          <GiftSelector draft={draft} />
        </FunnelStep>

        <FunnelStep
          n={3}
          total={stepCount}
          name="Techniques"
          value={techniqueNames}
          done={completion.techniques}
          gated={!completion.gift}
          gateReason="Choose a gift first"
          open={completion.gift && !completion.techniques}
        >
          {giftId != null && <TechniqueSelector draft={draft} giftId={giftId} />}
        </FunnelStep>

        <FunnelStep
          n={4}
          total={stepCount}
          name="Resonance"
          value={resonanceName}
          done={completion.resonance}
          gated={!completion.techniques}
          gateReason="Choose techniques first"
          open={completion.techniques && (!completion.resonance || resonancePicked)}
        >
          <StrengthStep
            resonances={resonances}
            affinities={affinities}
            weights={resonanceWeights}
            budget={creationPoints}
            copy={copy}
            onChange={handleResonanceWeights}
            onSidePending={setSidePending}
          />
        </FunnelStep>

        {showStyle && (
          <FunnelStep
            n={styleNumber}
            total={stepCount}
            name="Fighting style"
            value={chosenStyle?.name}
            done={chosenStyle != null}
            gated={!completion.resonance}
            gateReason={resonanceGate}
            open={completion.resonance && chosenStyle == null}
          >
            <StyleStep draft={draft} styles={styles} />
          </FunnelStep>
        )}

        {showTraining && (
          <FunnelStep
            n={trainingNumber}
            total={stepCount}
            name={trainingHeading(copy, draft.selected_tradition?.name ?? '')}
            value={trainingValue}
            done={trainingSpent}
            gated={!trainingReady}
            gateReason={trainingGate}
            open={trainingReady && !trainingSpent}
          >
            <MagicTrainingBlock draft={draft} />
          </FunnelStep>
        )}
      </EntryList>

      <h2 className="section-h part-h" id="glimpse-heading">
        <HelpWord copyKey="magic_glimpse_heading">
          {copy?.magic_glimpse_heading ?? 'The Glimpse'}
        </HelpWord>
      </h2>
      <GlimpseSection draft={draft} glimpseProseField={register('glimpse_story')} />
    </ChapterLeaf>
  );
}
