/**
 * Character Creation Page
 *
 * Main page component for the staged character creation flow.
 */

import { useRealmTheme } from '@/components/realm-theme-provider';
import { Button } from '@/components/ui/button';
import { useAccount } from '@/store/hooks';
import { pageBackgroundStyle, usePageBackgrounds } from '@/hooks/usePageBackgrounds';
import { AlertCircle } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  AppearanceStage,
  AttributesStage,
  FinalTouchesStage,
  GiftStage,
  HeritageStage,
  IdentityStage,
  LineageStage,
  OriginStage,
  PathStage,
  ReviewStage,
  StageErrorBoundary,
} from './components';
import { MessageEntry, sentBackNotes } from './components/ApplicationThread';
import { RestartDialog } from './components/RestartDialog';
import { StepFeedback } from './components/StepFeedback';
import { LineagePageTurn } from './components/lineage/LineagePageTurn';
import {
  CHAPTERS,
  CodexWord,
  ContentsRail,
  NightPlate,
  PageTurn,
  PointsHint,
  pointsHint,
} from './folio';
import { ReadOnlyStageContext } from './folio/readOnlyStage';
import {
  characterCreationKeys,
  useCanCreateCharacter,
  useCGExplanations,
  useCGPointBudget,
  useCreateDraft,
  useDeleteDraft,
  useDraft,
  useDraftApplication,
  useUpdateDraft,
} from './queries';
import type { BeforeLeave } from './types';
import { Stage, STAGE_LABELS } from './types';
import { applicationStatusLine, getRealmTheme } from './utils';
import './cg.css';

/** Why a stage takes no input while the character is with staff (#5773). */
const READ_ONLY_REASON = {
  submitted: 'Submitted for review. To edit, un-submit on Review.',
  in_review: 'Staff are reviewing this character. You can edit it if they send it back.',
};

const ARRIVAL_INTRO_FALLBACK =
  'You will be creating one of the Gifted, those who carry magic in their blood and have ' +
  'caught their first Glimpse of who one day they might become.';

export function CharacterCreationPage() {
  const account = useAccount();
  // Pending and not only loading: without a network the reads wait, and nothing is known yet.
  const {
    data: canCreate,
    isPending: canCreateLoading,
    error: canCreateError,
  } = useCanCreateCharacter();
  const { data: draft, isPending: draftLoading, error: draftError } = useDraft();
  // A submitted character is read-only until staff answer or its player takes it back
  // (#5773). Asked before a stage is drawn, because some stages save on opening.
  const { data: application, isLoading: applicationLoading } = useDraftApplication(draft?.id);
  const reviewStatus =
    application?.status === 'submitted' || application?.status === 'in_review'
      ? application.status
      : null;
  const readOnly = reviewStatus !== null;
  const staffNotes = sentBackNotes(application);
  const { data: copy } = useCGExplanations();
  // Approval deletes the draft and its application, so the page keeps the name of the
  // character staff were reading, and takes the disappearance as the yes.
  const queryClient = useQueryClient();
  const [waitingName, setWaitingName] = useState<string | null>(null);
  const firstName = draft?.draft_data.first_name;
  useEffect(() => {
    if (application) setWaitingName(readOnly ? (firstName ?? null) : null);
  }, [application, readOnly, firstName]);
  const applicationGone = waitingName !== null && application === null;
  useEffect(() => {
    if (!applicationGone) return;
    void Promise.all([
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.draft() }),
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.canCreate() }),
    ]).then(() => {
      // A draft that is still there was not approved: the player goes on with it.
      if (queryClient.getQueryData(characterCreationKeys.draft())) setWaitingName(null);
    });
  }, [applicationGone, queryClient]);
  // What becomes of unspent points, said on the points row of the selections panel (#5201).
  const { data: budget } = useCGPointBudget();
  const { data: backgrounds } = usePageBackgrounds();
  const createDraft = useCreateDraft();
  const updateDraft = useUpdateDraft();
  const deleteDraft = useDeleteDraft();
  const { setRealmTheme } = useRealmTheme();
  // Which species the Origin and Heritage lists are narrowed to; never saved on the draft.
  const [speciesFilter, setSpeciesFilter] = useState('');
  const [restartDialogOpen, setRestartDialogOpen] = useState(false);

  // Set realm theme from draft area, clear on unmount
  const selectedArea = draft?.selected_area;
  useEffect(() => {
    if (selectedArea) {
      setRealmTheme(getRealmTheme(selectedArea));
    }
    return () => {
      setRealmTheme(null);
    };
  }, [selectedArea, setRealmTheme]);

  // A stage opens at its top (#5198). The window kept its scroll position across a stage
  // change, so Next at the foot of a long stage showed the middle of the next one with its
  // title off screen. The window goes to the top whenever the stage shown changes; a
  // refetch of the same stage leaves it where it is.
  const shownStage = draft?.current_stage;
  const lastShownStage = useRef(shownStage);
  useEffect(() => {
    if (shownStage === undefined || lastShownStage.current === shownStage) return;
    lastShownStage.current = shownStage;
    document.documentElement.scrollTop = 0;
    document.body.scrollTop = 0;
  }, [shownStage]);

  // Track beforeLeave callbacks from stages
  const beforeLeaveRef = useRef<BeforeLeave | null>(null);
  // The stage save in flight, so a save started by leaving a field and the save
  // before Next never run at once.
  const savingRef = useRef<Promise<boolean> | null>(null);

  const runStageSave = useCallback(async (quiet: boolean) => {
    if (savingRef.current) await savingRef.current;
    // Read after the wait: the stage registers a new save when the last one answers.
    const beforeLeave = beforeLeaveRef.current;
    if (!beforeLeave) return true;
    const pending = beforeLeave({ quiet });
    savingRef.current = pending;
    try {
      return await pending;
    } finally {
      if (savingRef.current === pending) savingRef.current = null;
    }
  }, []);

  // What is typed on a stage is saved when its field is left (#5369). It was saved
  // only when the stage changed, so a reload before Next lost it.
  const handleFieldBlur = useCallback(
    (event: React.FocusEvent<HTMLDivElement>) => {
      if (readOnly) return;
      if (event.target.matches('input, textarea, select')) void runStageSave(true);
    },
    [runStageSave, readOnly]
  );

  const isStaff = account?.is_staff ?? false;
  const isLoading =
    canCreateLoading || draftLoading || applicationLoading || (applicationGone && !!draft);

  // Handle stage navigation with beforeLeave check
  const handleStageSelect = useCallback(
    async (stage: Stage) => {
      if (!draft) return;

      // Save what the current stage holds; a refused save keeps the player on it.
      if (!readOnly && !(await runStageSave(false))) return;

      updateDraft.mutate({ draftId: draft.id, data: { current_stage: stage } });
    },
    [draft, updateDraft, runStageSave, readOnly]
  );

  // Register/unregister beforeLeave callback
  const registerBeforeLeave = useCallback((check: BeforeLeave) => {
    beforeLeaveRef.current = check;
    return () => {
      beforeLeaveRef.current = null;
    };
  }, []);

  // Restart CG: delete current draft and create a fresh one
  const handleRestart = useCallback(() => {
    if (!draft) return;
    setWaitingName(null);
    deleteDraft.mutate(draft.id, {
      onSuccess: () => {
        createDraft.mutate();
        setRestartDialogOpen(false);
      },
    });
  }, [draft, deleteDraft, createDraft]);

  if (isLoading) {
    return (
      <div className="container mx-auto max-w-5xl px-4 py-8">
        <div className="flex items-center justify-center py-12">
          <div className="h-8 w-8 animate-spin rounded-full border-4 border-primary border-t-transparent" />
        </div>
      </div>
    );
  }

  // A read that failed is not an answer: without this the page offered to begin a new
  // character, or refused one, to a player whose draft it could not read.
  const unread = draft ? null : (draftError ?? canCreateError);
  if (unread) throw unread;

  if (!draft && waitingName) {
    return (
      <div className="interview">
        <NightPlate
          titleId="approved-title"
          title={applicationStatusLine('approved', waitingName)}
          quiet={{ label: 'Return to the Hall', to: '/' }}
        />
      </div>
    );
  }

  // Check if user can create characters
  if (!canCreate?.can_create && !draft) {
    return (
      <div className="container mx-auto max-w-5xl px-4 py-8">
        <div className="rounded-lg border border-destructive/50 bg-destructive/10 p-6">
          <div className="flex items-start gap-3">
            <AlertCircle className="mt-0.5 h-5 w-5 text-destructive" />
            <div>
              <h2 className="font-semibold">Cannot Create Character</h2>
              <p className="mt-1 text-sm text-muted-foreground">
                {canCreate?.reason || 'You are not eligible to create a new character.'}
              </p>
              <Button asChild className="mt-4" variant="outline">
                <Link to="/">Return Home</Link>
              </Button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  // No draft yet: the arrival plate, the first of the two night moments.
  function renderArrival() {
    const backgroundUrl = backgrounds
      ? pageBackgroundStyle(backgrounds, 'cg_stage', 'Character Creation')
          ?.backgroundImage?.toString()
          .replace(/^url\((.*)\)$/, '$1')
      : undefined;
    return (
      <div className="interview">
        <NightPlate
          titleId="arrival-title"
          title={copy?.arrival_title ?? 'Creating a Character and Starting their Story'}
          backgroundImage={backgroundUrl}
          door={{
            label: createDraft.isPending ? 'Starting…' : (copy?.arrival_door ?? 'Begin'),
            onClick: () => createDraft.mutate(),
            disabled: createDraft.isPending,
          }}
          quiet={{ label: copy?.arrival_quiet ?? 'Return to the Hall', to: '/' }}
        >
          <p className="plate-sub">
            {(copy?.arrival_intro || ARRIVAL_INTRO_FALLBACK)
              .split(/\b(Gifted|Glimpse)\b/)
              .map((part, index) =>
                part === 'Gifted' || part === 'Glimpse' ? (
                  <CodexWord
                    key={index} // NOSONAR the parts of a fixed text never move
                    name={part}
                  >
                    {part}
                  </CodexWord>
                ) : (
                  part
                )
              )}
          </p>
        </NightPlate>
      </div>
    );
  }

  if (!draft) return renderArrival();

  // Render current stage
  const renderStage = () => {
    switch (draft.current_stage) {
      case Stage.ORIGIN:
        return (
          <OriginStage
            draft={draft}
            onStageSelect={handleStageSelect}
            speciesFilter={speciesFilter}
            onSpeciesFilter={setSpeciesFilter}
          />
        );
      case Stage.HERITAGE:
        return (
          <HeritageStage
            draft={draft}
            onStageSelect={handleStageSelect}
            speciesFilter={speciesFilter}
            onSpeciesFilter={setSpeciesFilter}
          />
        );
      case Stage.LINEAGE:
        return <LineageStage draft={draft} onStageSelect={handleStageSelect} />;
      case Stage.ATTRIBUTES:
        return <AttributesStage draft={draft} />;
      case Stage.PATH:
        return <PathStage draft={draft} />;
      case Stage.GIFT:
        return <GiftStage draft={draft} onRegisterBeforeLeave={registerBeforeLeave} />;
      case Stage.APPEARANCE:
        return <AppearanceStage draft={draft} onRegisterBeforeLeave={registerBeforeLeave} />;
      case Stage.IDENTITY:
        return <IdentityStage draft={draft} onRegisterBeforeLeave={registerBeforeLeave} />;
      case Stage.FINAL_TOUCHES:
        return <FinalTouchesStage draft={draft} onRegisterBeforeLeave={registerBeforeLeave} />;
      case Stage.REVIEW:
        return (
          <ReviewStage
            draft={draft}
            isStaff={isStaff}
            onStageSelect={handleStageSelect}
            shownAboveIds={staffNotes.map((comment) => comment.id)}
          />
        );
      default:
        return (
          <OriginStage
            draft={draft}
            onStageSelect={handleStageSelect}
            speciesFilter={speciesFilter}
            onSpeciesFilter={setSpeciesFilter}
          />
        );
    }
  };

  const currentIndex = CHAPTERS.findIndex((c) => c.stage === draft.current_stage);
  const prev = CHAPTERS[currentIndex - 1]?.stage;
  const nextStage = CHAPTERS[currentIndex + 1]?.stage;

  const backDoor =
    prev !== undefined
      ? { label: `Back: ${STAGE_LABELS[prev]}`, onClick: () => handleStageSelect(prev) }
      : undefined;
  const nextDoor =
    nextStage !== undefined
      ? { label: `Next: ${STAGE_LABELS[nextStage]}`, onClick: () => handleStageSelect(nextStage) }
      : undefined;

  // Origin draws its own door while it takes input (it waits for a realm); a stage that
  // staff are reading leaves every door to the page, outside the disabled group.
  const isReview = draft.current_stage === Stage.REVIEW;
  const pageTurn = renderPageTurn(draft);

  function renderPageTurn(currentDraft: NonNullable<typeof draft>): ReactNode {
    if (readOnly) return isReview ? null : <PageTurn back={backDoor} next={nextDoor} />;
    if (currentDraft.current_stage === Stage.LINEAGE) {
      // Lineage puts "Restart: Clear All Choices" between the two doors (#5146).
      return <LineagePageTurn draft={currentDraft} copy={copy} back={backDoor} next={nextDoor} />;
    }
    if (currentDraft.current_stage === Stage.ORIGIN || isReview) return null;
    return <PageTurn back={backDoor} next={nextDoor} />;
  }

  const restartDoor = (
    <button type="button" onClick={() => setRestartDialogOpen(true)}>
      Restart character creation
    </button>
  );

  return (
    <div className="interview">
      {/* A character that was sent back: what staff wrote comes before every stage. */}
      {staffNotes.length > 0 && (
        <section aria-label="Staff note" className="mx-auto w-full max-w-3xl space-y-2 px-4 pt-4">
          {staffNotes.map((comment) => (
            <MessageEntry key={comment.id} comment={comment} />
          ))}
        </section>
      )}
      <PointsHint.Provider value={pointsHint(budget?.xp_conversion_rate)}>
        <div className="interview-grid">
          <ContentsRail
            currentStage={draft.current_stage}
            stageCompletion={draft.stage_completion}
            stageErrors={draft.stage_errors ?? {}}
            visitedStages={draft.visited_stages ?? []}
            optionalStages={draft.optional_stages ?? []}
            onStageSelect={handleStageSelect}
            restartSlot={restartDoor}
          />
          <div
            className="chapter-column"
            id={`chapter-${draft.current_stage}`}
            onBlur={handleFieldBlur}
          >
            <StageErrorBoundary
              currentStage={draft.current_stage}
              onNavigateToStage={handleStageSelect}
            >
              {readOnly && !isReview ? (
                <>
                  <p className="ledger-line read-only-line" role="status" aria-label="Editing">
                    {READ_ONLY_REASON[reviewStatus]}
                  </p>
                  {/* A disabled fieldset turns off every control inside it. */}
                  <fieldset disabled className="contents">
                    <ReadOnlyStageContext.Provider value>
                      {renderStage()}
                    </ReadOnlyStageContext.Provider>
                  </fieldset>
                </>
              ) : (
                renderStage()
              )}
            </StageErrorBoundary>
            {pageTurn}
            <StepFeedback stage={draft.current_stage} copy={copy} />
          </div>
        </div>
      </PointsHint.Provider>

      <RestartDialog
        open={restartDialogOpen}
        onOpenChange={setRestartDialogOpen}
        draftId={draft?.id}
        pending={deleteDraft.isPending || createDraft.isPending}
        onRestart={handleRestart}
      />
    </div>
  );
}
