/**
 * Stage 11: Review & Submit
 *
 * Final review of character sheet with validation summary.
 * Handles 4 application states:
 *   1. No application (building) - submit with notes
 *   2. Submitted / In Review (locked) - un-submit or withdraw
 *   3. Revisions Requested (editable) - resubmit or withdraw
 *   4. Denied / Withdrawn (read-only grace period)
 */

import { HelpWord } from '@/help/HelpWord';
import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { useTables } from '@/tables/queries';
import type { GMTable } from '@/tables/types';
import { useDraftDistinctions } from '@/hooks/useDistinctions';
import type { DraftDistinctionEntry } from '@/types/distinctions';
import { ExternalLink } from 'lucide-react';
import { visibilityWord } from '@/quirks/components/sheet/words';
import { ENTRY_LABELS, type EntryKind } from '@/quirks/labels';
import { ChapterLeaf, Marginalia, Note, NightPlate } from '../folio';
import { FinalizeForTableDialog } from './FinalizeForTableDialog';
import { visibilityFromDraft } from './finaltouches/entryVisibility';
import {
  useAddToRoster,
  useCGExplanations,
  useDraftApplication,
  useDraftCGPoints,
  useResubmitDraft,
  useSubmitDraft,
  useUnsubmitDraft,
  useWithdrawDraft,
} from '../queries';
import type { ApplicationStatus, CharacterDraft } from '../types';
import { resolveFamilyPath, Stage, STAGE_LABELS } from '../types';
import { draftFullName } from '../utils';

/** How one distinction entry arrived, for the record ledger (#3675 fix round 3):
 * a choice pick wins the label over a bundled/carried one when an entry
 * carries more than one contributing offer. Words are staff-authored copy
 * (#3675 final fix F5: `review_arrival_choice`/`_bundled`/`_carried`), the
 * literals below only the fallback. */
function arrivalWord(
  entry: DraftDistinctionEntry,
  copy: Record<string, string> | undefined
): string {
  const arrivals = entry.arrivals ?? [];
  if (arrivals.includes('choice')) return copy?.review_arrival_choice ?? 'choice';
  if (arrivals.includes('bundled')) return copy?.review_arrival_bundled ?? 'bundled';
  if (arrivals.includes('carried')) return copy?.review_arrival_carried ?? 'carried';
  return copy?.review_arrival_choice ?? 'choice';
}

/** One like, struggle or goal as Review lists it (#5381). */
interface PersonalRow {
  name: string;
  /** A goal's points. */
  gloss?: string;
  /** Who can see the entry, in the words of the control that set it. */
  seenBy: string;
}

/**
 * Pairs each row with a React key. A draft's entries have no id, so the key is the row's own
 * words plus how many identical rows stand before it.
 */
function keyedPersonalRows(rows: PersonalRow[]): { key: string; row: PersonalRow }[] {
  const seen = new Map<string, number>();
  return rows.map((row) => {
    const content = `${row.name}|${row.gloss ?? ''}|${row.seenBy}`;
    const earlier = seen.get(content) ?? 0;
    seen.set(content, earlier + 1);
    return { key: `${content}|${earlier}`, row };
  });
}

/** The waiting sheet (#5206): the submitted character's sheet, read while staff review it. */
const WAITING_SHEET_PATH = '/characters/create/sheet';

interface ReviewStageProps {
  draft: CharacterDraft;
  isStaff: boolean;
  onStageSelect: (stage: Stage) => void;
}

export function ReviewStage({ draft, isStaff, onStageSelect }: ReviewStageProps) {
  const navigate = useNavigate();
  const submitDraft = useSubmitDraft();
  const { data: copy } = useCGExplanations();
  const addToRoster = useAddToRoster();
  const application = useDraftApplication(draft.id);
  const unsubmit = useUnsubmitDraft();
  const withdraw = useWithdrawDraft();
  const resubmit = useResubmitDraft();

  const cgPoints = useDraftCGPoints(draft.id);
  const draftDistinctions = useDraftDistinctions(draft.id);
  const distinctionEntries = draftDistinctions.data ?? [];

  // Active tables this (non-staff) account GMs — gates the "Finalize for My
  // Table" flow (#3268). `useTables()` returns every table the requester has
  // any relationship to; `viewer_role` narrows to ones they own as GM.
  const tablesQuery = useTables({ status: 'active' });
  const ownedGMTables: GMTable[] = (tablesQuery.data?.results ?? []).filter(
    (table) => table.viewer_role === 'gm'
  );

  const [submissionNotes, setSubmissionNotes] = useState('');
  const [resubmitComment, setResubmitComment] = useState('');
  const [showConversionModal, setShowConversionModal] = useState(false);
  const [showFinalizeForTable, setShowFinalizeForTable] = useState(false);

  const stageCompletion = draft.stage_completion;
  const incompleteStages = Object.entries(stageCompletion)
    .filter(([stage, complete]) => !complete && parseInt(stage) !== Stage.REVIEW)
    .map(([stage]) => parseInt(stage) as Stage);

  const canSubmit = incompleteStages.length === 0;
  const draftData = draft.draft_data;
  // The path resolved from the chosen Upbringing decides which name feeds the
  // full-name preview and the Family row (#3617): a named family that hasn't
  // been saved to a real Family row yet, the claimed family's name, or ''
  // (spelled out as 'Unknown' below) on the none path.
  const path = resolveFamilyPath(draft);
  const familyName =
    path === 'named' ? (draftData.new_family_name ?? '') : (draft.family?.name ?? '');
  const familyDisplay = path === 'none' ? 'Unknown' : familyName;
  const fullName = draftFullName(draft, 'Unnamed Character');
  // The night plate and the status lines name the character by the first name alone.
  const plateName = draftData.first_name?.trim() || fullName;

  const appStatus = application.data?.status ?? null;
  const hasApplication = application.data != null;

  const cgRemaining = cgPoints.data?.remaining ?? draft.cg_points_remaining;
  const conversionRate = cgPoints.data?.xp_conversion_rate ?? 2;
  const bonusXP = cgRemaining * conversionRate;
  const hasUnspentCgPoints = cgRemaining > 0;
  // The career points the age holds that no career spends (#5202).
  const careerUnspent = draft.career_points_unspent;
  const careerPointsWord = `career point${careerUnspent === 1 ? '' : 's'}`;
  const hasUnspentCareerPoints = careerUnspent > 0;
  const hasUnspentPoints = hasUnspentCgPoints || hasUnspentCareerPoints;
  let unspentTitle = 'Unspent CG Points';
  if (hasUnspentCareerPoints) {
    unspentTitle = hasUnspentCgPoints ? 'Unspent Points' : 'Unspent Career Points';
  }

  const handleSubmit = () => {
    if (hasUnspentPoints) {
      setShowConversionModal(true);
      return;
    }
    submitDraft.mutate({ draftId: draft.id, submissionNotes });
  };

  const handleConfirmSubmit = () => {
    setShowConversionModal(false);
    submitDraft.mutate({ draftId: draft.id, submissionNotes });
  };

  const handleUnsubmit = () => {
    unsubmit.mutate(draft.id);
  };

  const handleWithdraw = () => {
    const confirmed = window.confirm(
      'Are you sure you want to withdraw this application? This cannot be undone.'
    );
    if (confirmed) {
      withdraw.mutate(draft.id);
    }
  };

  const handleResubmit = () => {
    resubmit.mutate({ draftId: draft.id, comment: resubmitComment || undefined });
  };

  const written: { label: string; text?: string; stage: Stage }[] = [
    {
      label: copy?.review_glimpse_label ?? 'What your character would speak of themselves',
      text: draftData.glimpse_story,
      stage: Stage.GIFT,
    },
    { label: 'Background', text: draftData.background, stage: Stage.FINAL_TOUCHES },
    { label: 'Description', text: draftData.description, stage: Stage.APPEARANCE },
  ];
  const birthday =
    draft.birthday_month && draft.birthday_day
      ? `${draft.ic_month_names[draft.birthday_month - 1]} ${draft.birthday_day} (${draft.birthday_month}/${draft.birthday_day})`
      : undefined;
  const record: { label: string; value?: string; stage: Stage }[] = [
    { label: 'Homeland', value: draft.selected_area?.name, stage: Stage.ORIGIN },
    { label: 'Beginning', value: draft.selected_beginnings?.name, stage: Stage.HERITAGE },
    { label: 'Species', value: draft.selected_species?.name, stage: Stage.HERITAGE },
    { label: 'Gender', value: draft.selected_gender?.display_name, stage: Stage.HERITAGE },
    // Age and birthday are asked on Appearance; each row opens the stage that asks it (#5331).
    { label: 'Age', value: draft.age?.toString(), stage: Stage.APPEARANCE },
    { label: 'Birthday', value: birthday, stage: Stage.APPEARANCE },
    // No row for the route (`selected_origin_template`): it comes with the beginning since
    // #4395, the player never picks it, and its name is staff's (#5331).
    { label: 'Family', value: familyDisplay, stage: Stage.LINEAGE },
    { label: 'Path', value: draft.selected_path?.name, stage: Stage.PATH },
    { label: 'Tradition', value: draft.selected_tradition?.name, stage: Stage.GIFT },
  ];
  // The likes, struggles and goals written on Final Touches (#5381), read-only: each
  // entry's name and who can see it, and a goal's points. A row with no name is one the
  // stage does not save.
  const quirkRows = (kind: 'like' | 'struggle'): PersonalRow[] =>
    (draftData.quirks ?? [])
      .filter((quirk) => quirk.kind === kind && quirk.name.trim() !== '')
      .map((quirk) => ({ name: quirk.name, seenBy: visibilityWord(visibilityFromDraft(quirk)) }));
  const personal: { kind: EntryKind; rows: PersonalRow[] }[] = [
    { kind: 'like', rows: quirkRows('like') },
    { kind: 'struggle', rows: quirkRows('struggle') },
    {
      kind: 'goal',
      rows: (draftData.goals ?? [])
        .filter((goal) => goal.title.trim() !== '')
        .map((goal) => ({
          name: goal.title,
          gloss: `${goal.points} pts`,
          seenBy: visibilityWord(visibilityFromDraft(goal)),
        })),
    },
  ];
  const hasPersonal = personal.some((group) => group.rows.length > 0);
  const firstIncomplete = incompleteStages[0];
  const submitted = hasApplication && (appStatus === 'submitted' || appStatus === 'in_review');

  // Focus moves to the second night plate's title the moment the record
  // closes (design law §1). Tracked as a false-to-true transition rather
  // than a submit-mutation callback, so a page load that already finds a
  // submitted draft does not steal focus on mount.
  const wasSubmittedRef = useRef(submitted);
  useEffect(() => {
    if (submitted && !wasSubmittedRef.current) {
      requestAnimationFrame(() => document.getElementById('after-title')?.focus());
    }
    wasSubmittedRef.current = submitted;
  }, [submitted]);

  return (
    <>
      <ChapterLeaf
        stage={Stage.REVIEW}
        titleKey="review_heading"
        title={copy?.review_heading ?? 'Review and Submit'}
        intro={copy?.review_intro}
        introKey="review_intro"
        className="review"
        aside={
          <Marginalia id="note-rite">
            <Note lead="Nothing is final">
              until staff approve the character. You can reopen any stage until then.
            </Note>
          </Marginalia>
        }
      >
        <h2 className="plate-name">{fullName}</h2>
        <p className="plate-kicker">
          {[draft.selected_beginnings?.name, familyDisplay, draft.selected_area?.name]
            .filter(Boolean)
            .join(' · ')}
        </p>

        {written
          .filter((w) => w.text)
          .map((w) => (
            <div className="written" key={w.label}>
              <span className="written-label">{w.label}</span>
              <blockquote>
                “<span>{w.text}</span>”
              </blockquote>
              <button type="button" className="quiet-link" onClick={() => onStageSelect(w.stage)}>
                Edit in {STAGE_LABELS[w.stage]}
              </button>
            </div>
          ))}

        <div
          className="record-frame"
          style={{ ['--rows' as string]: Math.ceil(record.length / 2) }}
        >
          <h2>{copy?.review_record_heading ?? 'Summary'}</h2>
          <dl>
            {record.map((r) => (
              <div className="row" key={r.label}>
                <dt>{r.label}</dt>
                <dd>
                  {r.value ? (
                    <button type="button" onClick={() => onStageSelect(r.stage)}>
                      {r.value}
                    </button>
                  ) : (
                    <span className="unwritten">not set</span>
                  )}
                </dd>
              </div>
            ))}
          </dl>
          {hasUnspentCgPoints && (
            <p className="frame-ledger">
              {cgRemaining} CG points remain unspent; they convert to {bonusXP} XP when the
              character is approved.
            </p>
          )}
          {hasUnspentCareerPoints && (
            <p className="frame-ledger">
              {careerUnspent} {careerPointsWord} unspent.
            </p>
          )}
        </div>

        {distinctionEntries.length > 0 && (
          <div className="field">
            <label>
              <HelpWord copyKey="review_distinctions_heading">
                {copy?.review_distinctions_heading ?? 'What you carry'}
              </HelpWord>
            </label>
            <ul className="stances">
              {distinctionEntries.map((entry) => (
                <li key={entry.distinction_id}>
                  <div className="stance" aria-pressed="true" aria-disabled="true">
                    <span className="dot sq" />
                    <span>
                      <b>{entry.distinction_name}</b>
                      <span className="g">Rank {entry.rank}</span>
                    </span>
                    <span className="price">
                      <span className="locked">{arrivalWord(entry, copy)}</span>
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}

        {personal
          .filter((group) => group.rows.length > 0)
          .map((group) => (
            <div className="field" key={group.kind}>
              <label>{ENTRY_LABELS[group.kind].many}</label>
              <ul className="stances" aria-label={ENTRY_LABELS[group.kind].many}>
                {keyedPersonalRows(group.rows).map(({ key, row }) => (
                  <li key={key}>
                    <div className="stance" aria-pressed="true" aria-disabled="true">
                      <span className="dot sq" />
                      <span>
                        <b>{row.name}</b>
                        {row.gloss && <span className="g">{row.gloss}</span>}
                      </span>
                      <span className="price">
                        <span className="locked">{row.seenBy}</span>
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        {hasPersonal && (
          <button
            type="button"
            className="quiet-link"
            onClick={() => onStageSelect(Stage.FINAL_TOUCHES)}
          >
            Edit in {STAGE_LABELS[Stage.FINAL_TOUCHES]}
          </button>
        )}

        {!hasApplication && (
          <NoApplicationActions
            canSubmit={canSubmit}
            reason={
              firstIncomplete !== undefined ? (
                <>
                  Finish this stage before submitting:{' '}
                  <button
                    type="button"
                    className="quiet-link"
                    id="incomplete-link"
                    onClick={() => onStageSelect(firstIncomplete)}
                  >
                    {STAGE_LABELS[firstIncomplete]}
                  </button>
                  .
                </>
              ) : undefined
            }
            isStaff={isStaff}
            submissionNotes={submissionNotes}
            onNotesChange={setSubmissionNotes}
            onSubmit={handleSubmit}
            submitPending={submitDraft.isPending}
            onAddToRoster={() => addToRoster.mutate(draft.id)}
            addToRosterPending={addToRoster.isPending}
            hasGMTable={ownedGMTables.length > 0}
            onFinalizeForTable={() => setShowFinalizeForTable(true)}
          />
        )}
        {hasApplication && appStatus === 'revisions_requested' && (
          <>
            <p className="ledger-line">
              {getBannerMessage(appStatus, plateName, application.data!.expires_at)}
            </p>
            <Link className="quiet-link" to="/characters/create/application">
              View Application
            </Link>
            <RevisionsActions
              resubmitComment={resubmitComment}
              onCommentChange={setResubmitComment}
              onResubmit={handleResubmit}
              resubmitPending={resubmit.isPending}
              onWithdraw={handleWithdraw}
              withdrawPending={withdraw.isPending}
            />
          </>
        )}
        {hasApplication && appStatus === 'approved' && (
          <div className="plate-door">
            <p className="ledger-line">
              {getBannerMessage(appStatus, plateName, application.data!.expires_at)}
            </p>
            <Link className="quiet-link" to="/characters/create/application">
              View Application
            </Link>
            <button type="button" className="btn" onClick={() => navigate('/game')}>
              {copy?.review_approved_enter_world ?? 'Enter the World'}
            </button>
          </div>
        )}
        {hasApplication && (appStatus === 'denied' || appStatus === 'withdrawn') && (
          <>
            <p className="ledger-line">
              {getBannerMessage(appStatus, plateName, application.data!.expires_at)}
            </p>
            <TerminalActions />
          </>
        )}
        {(submitDraft.isError ||
          addToRoster.isError ||
          unsubmit.isError ||
          withdraw.isError ||
          resubmit.isError) && <p className="ledger-line">Something went wrong. Try again.</p>}
        {!submitted && <p className="plate-imprint">As Arx endures, we remember</p>}
      </ChapterLeaf>

      {submitted && (
        <NightPlate
          id="after"
          titleId="after-title"
          titleAs="h2"
          title={getBannerMessage(appStatus!, plateName, application.data!.expires_at)}
          imprint
          quiet={{
            label: 'Review it again',
            onClick: () => {
              const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
              document
                .getElementById(`chapter-${Stage.REVIEW}`)
                ?.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth' });
            },
          }}
        >
          <div className="plate-links">
            <Link className="quiet-link" to={WAITING_SHEET_PATH}>
              Review Sheet
            </Link>
            <Link className="quiet-link" to="/characters/create/application">
              View Application
            </Link>
          </div>
          <SubmittedActions
            appStatus={appStatus as 'submitted' | 'in_review'}
            onUnsubmit={handleUnsubmit}
            unsubmitPending={unsubmit.isPending}
            onWithdraw={handleWithdraw}
            withdrawPending={withdraw.isPending}
          />
        </NightPlate>
      )}

      {/* CG Points Conversion Confirmation Modal (unchanged) */}
      <Dialog open={showConversionModal} onOpenChange={setShowConversionModal}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{unspentTitle}</DialogTitle>
            <DialogDescription>
              {hasUnspentCgPoints && (
                <>
                  You have <strong>{cgRemaining} unspent CG points</strong> that will convert to{' '}
                  <strong>{bonusXP} bonus XP</strong> locked to this character.{' '}
                </>
              )}
              {hasUnspentCareerPoints && (
                <>
                  You have{' '}
                  <strong>
                    {careerUnspent} unspent {careerPointsWord}
                  </strong>
                  .{' '}
                </>
              )}
              Are you sure you want to submit?
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowConversionModal(false)}>
              Go Back
            </Button>
            <Button onClick={handleConfirmSubmit}>Submit Anyway</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Finalize for My Table (#3268) — player-GM direct-to-roster flow */}
      {!isStaff && ownedGMTables.length > 0 && (
        <FinalizeForTableDialog
          draftId={draft.id}
          tables={ownedGMTables}
          open={showFinalizeForTable}
          onOpenChange={setShowFinalizeForTable}
        />
      )}
    </>
  );
}

// =============================================================================
// Application status message (the second night plate's title / a ledger line)
// =============================================================================

function getBannerMessage(
  status: ApplicationStatus,
  name: string,
  expiresAt: string | null
): string {
  // Short by ruling (#5206, owner 2026-11-25: "the brevity is stylistic"). The submitted
  // line no longer reads the `review_banner_submitted` copy key: a staff-authored sentence
  // cannot carry the character's name.
  const expiry = expiresAt ? ` Draft expires on ${new Date(expiresAt).toLocaleDateString()}.` : '';
  switch (status) {
    case 'submitted':
      return `${name} submitted and awaiting review.`;
    case 'in_review':
      return `${name} in review.`;
    case 'revisions_requested':
      return `${name} sent back for revisions.`;
    case 'approved':
      return `${name} approved.`;
    case 'denied':
      return `${name} denied.${expiry}`;
    case 'withdrawn':
      return `${name} withdrawn.${expiry}`;
  }
}

// =============================================================================
// State 1: No Application - Submit with notes
// =============================================================================

interface NoApplicationActionsProps {
  canSubmit: boolean;
  /** The named reason beside the closed door: the first unwritten chapter, as a door back to it. */
  reason?: ReactNode;
  isStaff: boolean;
  submissionNotes: string;
  onNotesChange: (notes: string) => void;
  onSubmit: () => void;
  submitPending: boolean;
  onAddToRoster: () => void;
  addToRosterPending: boolean;
  /** Non-staff account owns at least one active GM-role table (#3268). */
  hasGMTable: boolean;
  onFinalizeForTable: () => void;
}

function NoApplicationActions({
  canSubmit,
  reason,
  isStaff,
  submissionNotes,
  onNotesChange,
  onSubmit,
  submitPending,
  onAddToRoster,
  addToRosterPending,
  hasGMTable,
  onFinalizeForTable,
}: NoApplicationActionsProps) {
  return (
    <>
      <div className="field">
        <label htmlFor="submission-notes">
          <HelpWord>Notes for staff (optional)</HelpWord>
        </label>
        <textarea
          id="submission-notes"
          value={submissionNotes}
          onChange={(e) => onNotesChange(e.target.value)}
          rows={3}
        />
      </div>

      <div className="plate-door" id="door">
        {reason && (
          <span className="door-reason" id="door-reason">
            {reason}
          </span>
        )}
        <button
          type="button"
          className="btn"
          aria-disabled={!canSubmit ? 'true' : undefined}
          aria-describedby={!canSubmit ? 'door-reason' : undefined}
          disabled={submitPending}
          onClick={() => {
            if (!canSubmit) {
              document.getElementById('incomplete-link')?.focus();
              return;
            }
            onSubmit();
          }}
        >
          {submitPending ? 'Submitting…' : 'Submit for Review'}
        </button>

        {isStaff && (
          <button
            type="button"
            className="quiet-link"
            disabled={!canSubmit || addToRosterPending}
            onClick={onAddToRoster}
          >
            {addToRosterPending ? 'Adding…' : 'Add to Roster'}
          </button>
        )}

        {!isStaff && hasGMTable && (
          <button
            type="button"
            className="quiet-link"
            disabled={!canSubmit}
            onClick={onFinalizeForTable}
          >
            Finalize for My Table
          </button>
        )}
      </div>
    </>
  );
}

// =============================================================================
// State 2: Submitted / In Review - Unsubmit or Withdraw
// =============================================================================

interface SubmittedActionsProps {
  appStatus: 'submitted' | 'in_review';
  onUnsubmit: () => void;
  unsubmitPending: boolean;
  onWithdraw: () => void;
  withdrawPending: boolean;
}

function SubmittedActions({
  appStatus,
  onUnsubmit,
  unsubmitPending,
  onWithdraw,
  withdrawPending,
}: SubmittedActionsProps) {
  return (
    <div className="plate-door">
      {appStatus === 'submitted' && (
        <button type="button" className="btn-quiet" disabled={unsubmitPending} onClick={onUnsubmit}>
          {unsubmitPending ? 'Un-submitting…' : 'Un-submit to edit'}
        </button>
      )}
      <button type="button" className="btn-quiet" disabled={withdrawPending} onClick={onWithdraw}>
        {withdrawPending ? 'Withdrawing…' : 'Withdraw the application'}
      </button>
    </div>
  );
}

// =============================================================================
// State 3: Revisions Requested - Resubmit or Withdraw
// =============================================================================

interface RevisionsActionsProps {
  resubmitComment: string;
  onCommentChange: (comment: string) => void;
  onResubmit: () => void;
  resubmitPending: boolean;
  onWithdraw: () => void;
  withdrawPending: boolean;
}

function RevisionsActions({
  resubmitComment,
  onCommentChange,
  onResubmit,
  resubmitPending,
  onWithdraw,
  withdrawPending,
}: RevisionsActionsProps) {
  return (
    <>
      <div className="field">
        <label htmlFor="resubmit-comment">
          <HelpWord>Notes for staff (optional)</HelpWord>
        </label>
        <textarea
          id="resubmit-comment"
          value={resubmitComment}
          onChange={(e) => onCommentChange(e.target.value)}
          rows={3}
        />
      </div>

      <div className="plate-door">
        <button type="button" className="btn" disabled={resubmitPending} onClick={onResubmit}>
          {resubmitPending ? 'Resubmitting…' : 'Resubmit for review'}
        </button>
        <Link className="quiet-link" to={WAITING_SHEET_PATH}>
          Review Sheet
        </Link>
        <button type="button" className="btn-quiet" disabled={withdrawPending} onClick={onWithdraw}>
          {withdrawPending ? 'Withdrawing…' : 'Withdraw the application'}
        </button>
      </div>
    </>
  );
}

// =============================================================================
// State 4: Denied / Withdrawn - Read-only, link to thread
// =============================================================================

function TerminalActions() {
  return (
    <div className="flex flex-wrap gap-4">
      <Button variant="outline" size="lg" asChild>
        <Link to="/characters/create/application">
          <ExternalLink className="mr-2 h-4 w-4" />
          View Application
        </Link>
      </Button>
    </div>
  );
}
