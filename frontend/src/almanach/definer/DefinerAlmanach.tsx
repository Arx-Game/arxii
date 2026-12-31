/**
 * DefinerAlmanach (#3983 Plan B Task 4-6) — the definer's own Almanach de
 * Catenys, mounted inside character creation's Lineage stage
 * (`FamilyPathSection`) in place of the old `HouseDefiningPanel` (#1884
 * Phase D, retired outright by Task 6). Shares the staff Almanach's
 * `.almanach` chassis (plates F-I onward mirror plates S-I/S-II's
 * three-column grid) but every read here is definer-scoped
 * (`useLadder(realmId, DEFINER_LADDER_MODE)`, the realms/charter/land-shapes routes
 * Plan B Task 3 opens to any authenticated player) and every write stays in
 * the browser (`useDefinerDraft`) until the Record step files the nested
 * claim (Task 3's `POST .../house-claim/`).
 *
 * Before a land is held the page is character creation's houses overview
 * (`HousesOverview`, #6163): its "Customize" picks the land and opens the
 * builder at naming the house, and a land lost to another application sends
 * the player back to it. The builder's own table of lands is gone.
 *
 * The `document/FamilyChapter` `DefinerFamilyChapter` mounts, and every Task 6
 * chapter (`DefinerLandsLeaf`/`DefinerEstateLeaf`/`DefinerRecord`) each render
 * their own `<main className="chapter">` — `DefinerHouseChapter` set that
 * precedent (Task 5); this shell's own `<main>` wrapper is used ONLY for the
 * "resolving the template" fallback, never doubled up around a chapter that
 * already provides one.
 */
import { useQueryClient } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';

import { HousesOverview } from '@/character-creation/components/lineage/HousesOverview';
import { useClaimableTitles, useHouseClaim, useUpdateDraft } from '@/character-creation/queries';
import type { HouseClaimStatus, HouseTemplateOption } from '@/character-creation/api';
import type { CharacterDraft, Family } from '@/character-creation/types';
import { extractErrorMessage } from '@/lib/errors';

import { Crumbs } from '../shared/Crumbs';
import '../almanach.css';
import { DEFINER_CRUMB } from '../copy';
import { almanachKeys, useCharter, useLadder, useRealms } from '../queries';
import { DEFINER_LADDER_MODE, type LadderRow } from '../types';

import { useDefinerDraft } from './definerDraft';
import { DefinerEstateLeaf } from './DefinerEstateLeaf';
import { DefinerFamilyChapter } from './DefinerFamilyChapter';
import { DefinerHouseChapter } from './DefinerHouseChapter';
import { DefinerLandsLeaf } from './DefinerLandsLeaf';
import { DefinerRecord } from './DefinerRecord';
import { RecordSoFar } from './RecordSoFar';
import { SubmittedPlate } from './SubmittedPlate';
import {
  canClaim,
  DEFINER_CONTENTS,
  fittingTemplates,
  grantsOf,
  landBaseLine,
  landFactsOf,
  type DefinerStep,
} from './steps';

/** No name field reaches these definer components yet (`CharacterDraft`
 * carries none) — every chapter that needs the definer's own display name
 * uses this same literal, matching `DefinerHouseChapter`'s own disclosed
 * gap (see its doc comment and the Task 5 report). */
const YOU_NAME = 'Given name';

const STEP_ORDER: DefinerStep[] = ['seat', 'house', 'family', 'land', 'estate', 'record'];

/** Whether `step` is at or past `target` in the definer's fixed chapter
 * order — the record rail's own step-gated rows (quiddity/you/the land/the
 * estate only appear once their chapter is reached, plates F-II/F-III's
 * `.todo` rows becoming real entries chapter by chapter). */
function atOrPast(step: DefinerStep, target: DefinerStep): boolean {
  return STEP_ORDER.indexOf(step) >= STEP_ORDER.indexOf(target);
}

/** "the estate" record line (the name, then the capital), empty before the
 * definer has named an estate. */
function estateLineOf(estateName: string, capitalName: string | undefined): string[] {
  if (estateName === '') return [];
  return capitalName ? [estateName, capitalName] : [estateName];
}

/** What the definer has answered on the template's charter questions, for the
 * record rail and the review page (plates F-II and F-VI): the chosen names across
 * every question, under the question's own name when there is one question and
 * "charter" when there are several (#5110: a realm's question is not always a
 * Quiddity; Umbros asks for a patron). `text` is `''` before a pick exists. */
function charterAnswerOf(
  template: HouseTemplateOption | undefined,
  picks: Record<number, number[]>
): { label: string; text: string } {
  const questions = template?.charter_questions ?? [];
  const text = questions
    .flatMap((question) => {
      const pickedIds = picks[question.id] ?? [];
      return question.options.filter((option) => pickedIds.includes(option.id));
    })
    .map((option) => option.name)
    .join(', ');
  const label = questions.length === 1 ? questions[0].name.toLowerCase() : 'charter';
  return { label, text };
}

/** Whether the seat on the browser's draft is gone: the server does not hold it for this
 * application, or the lists have loaded and no longer offer it. */
function isSeatLost(
  writtenId: number | null,
  heldId: number | null,
  listsLoaded: boolean,
  offered: boolean
) {
  return writtenId != null && (heldId !== writtenId || (listsLoaded && !offered));
}

interface DefinerAlmanachProps {
  draft: CharacterDraft;
  /** The houses the overview draws on their lands, and lists for joining. */
  houses: Family[];
  onJoin: (familyId: number) => void;
}

export function DefinerAlmanach({ draft, houses, onJoin }: DefinerAlmanachProps) {
  const { data: claim } = useHouseClaim(draft.id);
  const { data: realmsPayload } = useRealms();
  const realms = realmsPayload?.results ?? [];
  const { data: titles } = useClaimableTitles();
  const queryClient = useQueryClient();
  // The land is the one thing of the house the server holds before filing (#6162); a refused
  // pick is shown on the overview, rather than as a toast.
  const updateDraft = useUpdateDraft({ refusalOnPage: true });
  const [claimRefusal, setClaimRefusal] = useState<string | null>(null);
  const {
    draft: written,
    set,
    addKin,
    updateKin,
    removeKin,
    setLand,
    reset,
  } = useDefinerDraft(draft.id);

  // The starting area's realm: the server refuses a house in any other (#5773). An area
  // with no realm takes a house in any, so the player chooses one.
  const areaRealmId = draft.selected_area?.realm_id ?? null;
  const effectiveRealmId = areaRealmId ?? written.realm_id ?? realms[0]?.id ?? null;
  const [openStep, setStep] = useState<DefinerStep>(written.title_id != null ? 'house' : 'seat');
  const [justSubmitted, setJustSubmitted] = useState<HouseClaimStatus | null>(null);
  // Which barony's own page `DefinerLandsLeaf` has disclosed — lifted up
  // here (rather than kept as that leaf's own internal state) so the
  // contents rail's nested chain sub-list (below) can open one from
  // outside the leaf, not just from the leaf's own table-row toggle.
  const [openBaronyId, setOpenBaronyId] = useState<number | null>(null);

  const { data: ladderPayload } = useLadder(effectiveRealmId, DEFINER_LADDER_MODE);
  const rows = ladderPayload?.rows ?? [];
  const { data: charter } = useCharter(effectiveRealmId);

  const upbringing = draft.selected_origin_template ?? null;
  const isOpen = (row: LadderRow) => canClaim(row, upbringing, titles);
  const storedRow = rows.find((row) => row.title_id === written.title_id);
  // The seat on the browser's draft may be one the definer can no longer take: they changed
  // the starting area or the beginning, or somebody else has it. The page then opens at the
  // houses overview, and everything else they wrote waits for the next one. A seat the server does not
  // hold for this application is lost the same way (#6162): joining a family lets the land
  // go while the browser keeps it, and a house written before the hold never saved one.
  const listsLoaded = ladderPayload != null && titles != null;
  const offered = storedRow ? isOpen(storedRow) : false;
  const seatLost = isSeatLost(written.title_id, draft.claimed_title, listsLoaded, offered);
  const step: DefinerStep = seatLost ? 'seat' : openStep;
  const seatId = seatLost ? null : written.title_id;
  const seatRow = seatId != null ? storedRow : undefined;
  // The contents rail's "The Land" entry nests the claimed chain plus its
  // loose extras (plate F-IV's own `.contents` sub-list, `founder.html:f4`)
  // — `grantsOf` already returns chain-first-then-extras, the exact order
  // the plate shows. Empty (and so hidden) until a seat is picked.
  const landGrants = seatId != null ? grantsOf(rows, seatId) : [];
  // Lands written for another seat stay on the browser's draft and out of this house.
  const fd = {
    ...written,
    lands: Object.fromEntries(
      Object.entries(written.lands).filter(([id]) =>
        landGrants.some((row) => row.title_id === Number(id))
      )
    ),
  };

  const title = titles?.find((t) => t.id === seatId);
  // `fd.template_id` can be persisted `null` (M8, final review) when
  // `handleClaim` ran before `useClaimableTitles()` resolved — falling back
  // to the title's own first fitting template keeps that draft usable instead
  // of showing "Loading…" on every later visit forever. One of a kind that the
  // upbringing no longer offers gives way the same way (#5773).
  const templates = fittingTemplates(title, upbringing);
  const template = templates.find((t) => t.id === fd.template_id) ?? templates[0];
  const { label: quiddityLabel, text: quiddityName } = charterAnswerOf(template, fd.facet_picks);
  const features = (template?.features ?? []).map((feature) => ({
    name: feature.name,
    // `HouseFeature` (`src/generated/api.d.ts`) carries no codex link field
    // — every entry is real (the name is authored content), just never
    // linked, the same honest-gap call `BaronyPage`'s own produces ledger
    // makes rather than fabricating an id.
    codexEntryId: null,
  }));
  const produces = template?.holdings.map((holding) => holding.name) ?? [];

  const landFacts = seatId != null ? landFactsOf(rows, seatId) : null;
  const landLineShort = landFacts ? landBaseLine(landFacts, fd.lands) : [];
  const landLineFull = landFacts
    ? [
        ...landLineShort,
        (fd.lands[landFacts.topRow.title_id]?.land_shape_names ?? []).join(', ') || 'Undefined',
        produces.join(', ') || 'Undefined',
      ]
    : [];
  const estateLine = estateLineOf(fd.estate_name, charter?.capital_name);

  const landOpenTargetId = openBaronyId ?? seatId;

  const handleOpenLandRung = (row: LadderRow) => {
    setStep('land');
    setOpenBaronyId(row.tier === 'barony' ? row.title_id : null);
  };

  const handleClaim = (row: LadderRow) => {
    const claimedTitle = titles?.find((t) => t.id === row.title_id);
    const templateId = fittingTemplates(claimedTitle, upbringing)[0]?.id ?? null;
    setClaimRefusal(null);
    // The land is saved first: the page treats it as taken only once the server has said so.
    // The server holds a land only while no family is joined, so the save leaves the family.
    updateDraft.mutate(
      { draftId: draft.id, data: { family_id: null, claimed_title_id: row.title_id } },
      {
        onSuccess: () => {
          set('title_id', row.title_id);
          set('realm_id', effectiveRealmId);
          set('template_id', templateId);
          setOpenBaronyId(null);
          setStep('house');
          // Customize sits under the cards; the builder opens at its top.
          document.documentElement.scrollTop = 0;
          document.body.scrollTop = 0;
        },
        onError: (error) => {
          setClaimRefusal(extractErrorMessage(error));
          // The land is held now, so the lists drop it.
          void queryClient.invalidateQueries({ queryKey: [...almanachKeys.all, 'ladder'] });
          void queryClient.invalidateQueries({ queryKey: ['character-creation', 'house-titles'] });
        },
      }
    );
  };

  // A house already filed takes no second land, but its houses can still be joined.
  const submittedClaim = claim ?? justSubmitted;
  const overview = (
    <HousesOverview
      realmId={effectiveRealmId}
      houses={houses}
      isOpen={submittedClaim ? () => false : isOpen}
      onJoin={onJoin}
      onCustomize={handleClaim}
      refusal={claimRefusal}
      onSelectRealm={areaRealmId == null ? (id) => set('realm_id', id) : undefined}
    />
  );
  if (submittedClaim) {
    return (
      <>
        <div className="almanach">
          <SubmittedPlate
            houseName={submittedClaim.house_name}
            status={submittedClaim.status ?? 'pending'}
            reviewNote={submittedClaim.review_note}
          />
        </div>
        {overview}
      </>
    );
  }

  if (step === 'seat' || effectiveRealmId == null) return overview;

  const chapter = ((): ReactNode => {
    if (!template || !ladderPayload) {
      return (
        <main className="chapter">
          <p className="meta">Loading…</p>
        </main>
      );
    }
    switch (step) {
      case 'house':
        return (
          <DefinerHouseChapter
            draft={fd}
            set={set}
            template={template}
            seatName={seatRow?.name ?? ''}
            seatTier={seatRow?.tier ?? ''}
            realmId={effectiveRealmId}
            youName={YOU_NAME}
            onNext={() => setStep('family')}
          />
        );
      case 'family':
        return (
          <DefinerFamilyChapter
            draft={fd}
            set={set}
            addKin={addKin}
            updateKin={updateKin}
            removeKin={removeKin}
            template={template}
            youName={YOU_NAME}
            onNext={() => setStep('land')}
          />
        );
      case 'land':
        return (
          <DefinerLandsLeaf
            draft={fd}
            setLand={setLand}
            rows={rows}
            produces={produces}
            openTitleId={openBaronyId}
            onOpenTitleId={setOpenBaronyId}
            onNext={() => setStep('estate')}
          />
        );
      case 'estate':
        return (
          <DefinerEstateLeaf
            draft={fd}
            set={set}
            realmId={effectiveRealmId}
            onNext={() => setStep('record')}
          />
        );
      case 'record':
        return (
          <DefinerRecord
            draft={fd}
            characterDraftId={draft.id}
            template={template}
            quiddityName={quiddityName}
            quiddityLabel={quiddityLabel}
            seatName={seatRow?.name ?? ''}
            seatTier={seatRow?.tier ?? ''}
            swornTo={seatRow?.sworn_to ?? ''}
            landLine={landLineFull}
            estateLine={estateLine}
            realmId={effectiveRealmId}
            youName={YOU_NAME}
            reset={reset}
            onBack={() => setStep('estate')}
            onSubmitted={(result) => setJustSubmitted(result)}
          />
        );
    }
  })();

  // The Record step drops the third column entirely (plate F-VI's own
  // 2-column `.almanac` grid, the `two-column` class below); every other
  // step shows the running `RecordSoFar` summary.
  const aside = ((): ReactNode => {
    let aside: ReactNode = null;
    if (step !== 'record') {
      aside = (
        <RecordSoFar
          draft={fd}
          seatName={seatRow?.name ?? ''}
          swornTo={seatRow?.sworn_to ?? ''}
          step={step}
          quiddityName={quiddityName !== '' ? quiddityName : undefined}
          quiddityLabel={quiddityLabel}
          features={features.length > 0 ? features : undefined}
          youName={atOrPast(step, 'family') ? YOU_NAME : undefined}
          landText={atOrPast(step, 'land') ? landLineShort : undefined}
          estateText={atOrPast(step, 'estate') ? estateLine : undefined}
        />
      );
    }
    return aside;
  })();

  return (
    <div className="almanach">
      <div className="bar">
        <Crumbs trail={DEFINER_CRUMB.map((crumb) => ({ label: crumb }))} />
        <span className="right">
          <span className="mode">defining</span>
        </span>
      </div>
      <div className={step === 'record' ? 'almanac two-column' : 'almanac'}>
        <aside className="contents">
          {DEFINER_CONTENTS.map((group, index) => (
            // "Holdings" repeats as a group label (two distinct `.mv` blocks per
            // the plate); index disambiguates the key since the list is static.
            <div className="mv" key={`${group.label}-${index}`}>
              <span className="label">{group.label}</span>
              <ol>
                {group.entries.map((entry) => {
                  const reachable = entry.step === 'seat' || seatId != null;
                  let className: string | undefined;
                  if (entry.step === step) {
                    className = 'cur';
                  } else if (!reachable) {
                    className = 'ro';
                  }
                  return (
                    <li key={entry.step} className={className}>
                      {entry.step === 'seat' ? (
                        <button type="button" onClick={() => setStep('seat')}>
                          {entry.label}
                        </button>
                      ) : (
                        entry.label
                      )}
                      {entry.step === 'land' && landGrants.length > 0 && (
                        <ol>
                          {landGrants.map((row) => {
                            const isCur = step === 'land' && row.title_id === landOpenTargetId;
                            return (
                              <li key={row.title_id} className={isCur ? 'cur' : undefined}>
                                <button type="button" onClick={() => handleOpenLandRung(row)}>
                                  {row.is_defined ? (
                                    row.name
                                  ) : (
                                    <span className="chip undef">Undefined</span>
                                  )}
                                </button>
                              </li>
                            );
                          })}
                        </ol>
                      )}
                    </li>
                  );
                })}
              </ol>
            </div>
          ))}
        </aside>
        {chapter}
        {aside}
      </div>
    </div>
  );
}
