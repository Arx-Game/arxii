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
 * `SeatPicker`, the `document/FamilyChapter` `DefinerFamilyChapter` mounts,
 * and every Task 6 chapter (`DefinerLandsLeaf`/`DefinerEstateLeaf`/
 * `DefinerRecord`) each render their own `<main className="chapter">` —
 * `DefinerHouseChapter` set that precedent (Task 5); this shell's own
 * `<main>` wrapper is used ONLY for `SeatPicker` (which does not self-wrap)
 * and the "resolving the template" fallback, never doubled up around a
 * chapter that already provides one.
 */
import { useQueryClient } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';

import { LabelParts } from '@/components/LabelParts';
import { useClaimableTitles, useHouseClaim, useUpdateDraft } from '@/character-creation/queries';
import type { HouseClaimStatus, HouseTemplateOption } from '@/character-creation/api';
import type { CharacterDraft } from '@/character-creation/types';
import { extractErrorMessage } from '@/lib/errors';

import { Crumbs } from '../shared/Crumbs';
import '../almanach.css';
import { DEFINER_CRUMB, STATES, houseHeading } from '../copy';
import {
  crownOrRootSwornTo,
  defaultPressedTier,
  TIER_LABELS,
  unclaimedForTier,
} from '../ladder/tree';
import { almanachKeys, useCharter, useLadder, useRealms } from '../queries';
import { DEFINER_LADDER_MODE, type LadderRow } from '../types';

import { useDefinerDraft } from './definerDraft';
import { DefinerEstateLeaf } from './DefinerEstateLeaf';
import { DefinerFamilyChapter } from './DefinerFamilyChapter';
import { DefinerHouseChapter } from './DefinerHouseChapter';
import { DefinerLandsLeaf } from './DefinerLandsLeaf';
import { DefinerRecord } from './DefinerRecord';
import { RecordSoFar } from './RecordSoFar';
import { SeatPicker } from './SeatPicker';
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
import { urls } from '@/utils/urls';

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

/** "N ducal/county/barony seats unclaimed" (plates F-I/F-I b's `vassals` dd)
 * — `unclaimedForTier` (`../ladder/tree`) for the fold, this file's own
 * label formatting on top. */
function seatsUnclaimed(unclaimedByTier: Record<string, number>, tier: string): string {
  const count = unclaimedForTier(unclaimedByTier, tier);
  const label = (TIER_LABELS[tier] ?? tier).toLowerCase();
  return `${count} ${label} seats unclaimed`;
}

/** Every rung `houseName` holds, by name, joined "Fervor, Arsura" (plate
 * F-I b's `holds` dd) — every row whose own `house_name` matches. */
function holdingsOf(rows: LadderRow[], houseName: string): string {
  return rows
    .filter((row) => row.house_name === houseName)
    .map((row) => row.name)
    .join(', ');
}

/** "N county seats unclaimed" among `parentTitleId`'s own direct children
 * (plate F-I b's immediate-liege `vassals` dd) — unlike `seatsUnclaimed`
 * (a realm-wide `unclaimed_by_tier` count), this counts straight off the
 * live `rows`, scoped to one rung's own children. */
function childSeatsUnclaimed(rows: LadderRow[], parentTitleId: number): string {
  const children = rows.filter((row) => row.parent_title_id === parentTitleId);
  const unclaimed = children.filter((row) => row.state === STATES.unclaimed).length;
  const tier = children[0]?.tier ?? '';
  const label = (TIER_LABELS[tier] ?? tier).toLowerCase();
  return `${unclaimed} ${label} seats unclaimed`;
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

/**
 * The Seat step's right rail (plate F-I/F-I b, before `RecordSoFar` takes
 * over from plate F-II on): the selected rung's immediate liege (when its
 * parent title is already held — plate F-I b's "House Candela" group) plus
 * the realm's crown house (plate F-I's only group, or F-I b's second one),
 * and the realm's charter. Simplified from the plate — see Task 4's report
 * for the fields the ladder/charter reads don't carry (a house's own
 * Quiddity, named peer vassals) and are left out rather than invented.
 */
function LiegeRealmAside({
  realmId,
  rows,
  unclaimedByTier,
  selectedRow,
}: {
  realmId: number;
  rows: LadderRow[];
  unclaimedByTier: Record<string, number>;
  selectedRow: LadderRow | null;
}) {
  const { data: realmsPayload } = useRealms();
  const realm = realmsPayload?.results.find((r) => r.id === realmId);
  const { data: charter } = useCharter(realmId);
  const tier = defaultPressedTier(rows);
  const liegeName = crownOrRootSwornTo(rows);

  // The selected rung's own liege, when it's a claimed rung's own vassal
  // (its parent title is held by a house) — plate F-I b: selecting
  // Solfatara (sworn to Fervor, now held by Candela) shows "House Candela"
  // ahead of the realm-crown group. A root row (no parent) or a still-
  // unclaimed parent has no immediate liege of its own to show, matching
  // plate F-I's single-group shape.
  const parentRow =
    selectedRow?.parent_title_id != null
      ? rows.find((row) => row.title_id === selectedRow.parent_title_id)
      : undefined;
  const immediateLiege =
    parentRow && parentRow.state !== STATES.unclaimed && parentRow.house_name !== ''
      ? parentRow
      : undefined;

  return (
    <aside className="record">
      {immediateLiege && (
        <>
          <h4>{houseHeading(immediateLiege.house_name)}</h4>
          <dl>
            <dt>holds</dt>
            <dd>{holdingsOf(rows, immediateLiege.house_name)}</dd>
            <dt>vassals</dt>
            <dd>{childSeatsUnclaimed(rows, immediateLiege.title_id)}</dd>
          </dl>
        </>
      )}
      {liegeName !== '' && (
        <>
          <h4>{houseHeading(liegeName)}</h4>
          <dl>
            <dt>crown</dt>
            <dd>{realm?.formal_name ? realm.formal_name : <abbr title="none">—</abbr>}</dd>
            <dt>vassals</dt>
            <dd>{tier ? seatsUnclaimed(unclaimedByTier, tier) : <abbr title="none">—</abbr>}</dd>
          </dl>
        </>
      )}
      <h4>{realm?.name ?? `Realm ${realmId}`}</h4>
      <dl>
        <dt>succession</dt>
        <dd>
          {charter?.succession_law ? (
            <>
              {charter.succession_law.name}
              {charter.succession_law.codex_entry_id != null && (
                <>
                  {' '}
                  <a href={urls.codexEntry(charter.succession_law.codex_entry_id)}>codex</a>
                </>
              )}
            </>
          ) : (
            <abbr title="none">—</abbr>
          )}
        </dd>
        <dt>particle</dt>
        <dd>
          {charter ? (
            <LabelParts>
              {charter.particle.born}
              {charter.particle.taken_in}
            </LabelParts>
          ) : (
            <abbr title="none">—</abbr>
          )}
        </dd>
      </dl>
    </aside>
  );
}

export function DefinerAlmanach({ draft }: { draft: CharacterDraft }) {
  const { data: claim } = useHouseClaim(draft.id);
  const { data: realmsPayload } = useRealms();
  const realms = realmsPayload?.results ?? [];
  const { data: titles } = useClaimableTitles();
  const queryClient = useQueryClient();
  // The land is the one thing of the house the server holds before filing (#6162); a refused
  // pick is shown here, on the seat step, rather than as a toast.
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
  const unclaimedByTier = ladderPayload?.unclaimed_by_tier ?? {};
  const { data: charter } = useCharter(effectiveRealmId);

  const upbringing = draft.selected_origin_template ?? null;
  const isOpen = (row: LadderRow) => canClaim(row, upbringing, titles);
  const storedRow = rows.find((row) => row.title_id === written.title_id);
  // The seat on the browser's draft may be one the definer can no longer take: they changed
  // the starting area or the beginning, or somebody else has it. The page then opens at the
  // seat, and everything else they wrote waits for the next one. A seat the server does not
  // hold for this application is lost the same way (#6162): joining a family lets the land
  // go while the browser keeps it, and a house written before the hold never saved one.
  const seatLost =
    written.title_id != null &&
    (draft.claimed_title !== written.title_id ||
      (ladderPayload != null && titles != null && !(storedRow && isOpen(storedRow))));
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

  // The Seat step's own row selection (fix round 1, Finding 2): defaults to
  // the shallowest root row (matches plate F-I's own `.sel` on Fervor, and
  // `AlmanachPage.tsx`'s `RealmLadderPage` fallback convention) until the
  // definer picks or claims a different rung.
  const [selectedTitleId, setSelectedTitleId] = useState<number | null>(null);
  const selectedRow =
    (selectedTitleId != null ? rows.find((row) => row.title_id === selectedTitleId) : undefined) ??
    rows.find((row) => row.parent_title_id == null) ??
    null;

  const handleSelectRow = (row: LadderRow) => {
    setSelectedTitleId(row.title_id);
  };

  const handleClaim = (row: LadderRow) => {
    const claimedTitle = titles?.find((t) => t.id === row.title_id);
    const templateId = fittingTemplates(claimedTitle, upbringing)[0]?.id ?? null;
    setClaimRefusal(null);
    // The land is saved first: the page treats it as taken only once the server has said so.
    updateDraft.mutate(
      { draftId: draft.id, data: { claimed_title_id: row.title_id } },
      {
        onSuccess: () => {
          set('title_id', row.title_id);
          set('realm_id', effectiveRealmId);
          set('template_id', templateId);
          setSelectedTitleId(row.title_id);
          setOpenBaronyId(null);
          setStep('house');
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

  const submittedClaim = claim ?? justSubmitted;
  if (submittedClaim) {
    return (
      <div className="almanach">
        <SubmittedPlate
          houseName={submittedClaim.house_name}
          status={submittedClaim.status ?? 'pending'}
          reviewNote={submittedClaim.review_note}
        />
      </div>
    );
  }

  if (effectiveRealmId == null) {
    return <div className="almanach" />;
  }

  const chapter = ((): ReactNode => {
    if (step === 'seat') {
      return (
        <main className="chapter">
          {claimRefusal && (
            <p role="alert" className="text-sm text-destructive">
              {claimRefusal}
            </p>
          )}
          <SeatPicker
            realmId={effectiveRealmId}
            isOpen={isOpen}
            selectedTitleId={selectedRow?.title_id ?? null}
            onSelectRow={handleSelectRow}
            onSelectRealm={areaRealmId == null ? (id) => set('realm_id', id) : undefined}
            onClaim={handleClaim}
          />
        </main>
      );
    }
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

  // The Seat step keeps its own liege/realm rail; the Record step drops the
  // third column entirely (plate F-VI's own 2-column `.almanac` grid,
  // the `two-column` class below); every other
  // step shows the running `RecordSoFar` summary.
  const aside = ((): ReactNode => {
    let aside: ReactNode = null;
    if (step === 'seat') {
      aside = (
        <LiegeRealmAside
          realmId={effectiveRealmId}
          rows={rows}
          unclaimedByTier={unclaimedByTier}
          selectedRow={selectedRow}
        />
      );
    } else if (step !== 'record') {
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
