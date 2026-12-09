/**
 * Character Creation Page
 *
 * Main page component for the staged character creation flow.
 */

import { useRealmTheme } from '@/components/realm-theme-provider';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { useAccount } from '@/store/hooks';
import { pageBackgroundStyle, usePageBackgrounds } from '@/hooks/usePageBackgrounds';
import { AlertCircle } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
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
import {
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
import { getRealmTheme } from './utils';
import './cg.css';

export function CharacterCreationPage() {
  const account = useAccount();
  const { data: canCreate, isLoading: canCreateLoading } = useCanCreateCharacter();
  const { data: draft, isLoading: draftLoading } = useDraft();
  const { data: copy } = useCGExplanations();
  // What becomes of unspent points, said on the points row of the selections panel (#5201).
  const { data: budget } = useCGPointBudget();
  const { data: backgrounds } = usePageBackgrounds();
  const createDraft = useCreateDraft();
  const updateDraft = useUpdateDraft();
  const deleteDraft = useDeleteDraft();
  const { setRealmTheme } = useRealmTheme();
  const [restartDialogOpen, setRestartDialogOpen] = useState(false);
  // A restart withdraws a live application before the draft goes (#5203), and says so. The
  // application is asked for only while the dialog is open: a draft never submitted has
  // none, and every stage asking would answer 404 on every load.
  const { data: application, isFetched: applicationKnown } = useDraftApplication(
    restartDialogOpen ? draft?.id : undefined
  );
  const liveApplication =
    application != null &&
    ['submitted', 'in_review', 'revisions_requested'].includes(application.status);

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
      if (event.target.matches('input, textarea, select')) void runStageSave(true);
    },
    [runStageSave]
  );

  const isStaff = account?.is_staff ?? false;
  const isLoading = canCreateLoading || draftLoading;

  // Handle stage navigation with beforeLeave check
  const handleStageSelect = useCallback(
    async (stage: Stage) => {
      if (!draft) return;

      // Save what the current stage holds; a refused save keeps the player on it.
      if (!(await runStageSave(false))) return;

      updateDraft.mutate({ draftId: draft.id, data: { current_stage: stage } });
    },
    [draft, updateDraft, runStageSave]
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
  if (!draft) {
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
          {copy?.arrival_intro ? (
            <p className="plate-sub">{copy.arrival_intro}</p>
          ) : (
            <p className="plate-sub">
              You will be creating one of the <CodexWord name="Gifted">Gifted</CodexWord>, those who
              carry magic in their blood and have caught their first{' '}
              <CodexWord name="Glimpse">Glimpse</CodexWord> of who one day they might become.
            </p>
          )}
        </NightPlate>
      </div>
    );
  }

  // Render current stage
  const renderStage = () => {
    switch (draft.current_stage) {
      case Stage.ORIGIN:
        return <OriginStage draft={draft} onStageSelect={handleStageSelect} />;
      case Stage.HERITAGE:
        return <HeritageStage draft={draft} onStageSelect={handleStageSelect} />;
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
        return <ReviewStage draft={draft} isStaff={isStaff} onStageSelect={handleStageSelect} />;
      default:
        return <OriginStage draft={draft} onStageSelect={handleStageSelect} />;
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

  const restartDoor = (
    <button type="button" onClick={() => setRestartDialogOpen(true)}>
      Restart character creation
    </button>
  );

  return (
    <div className="interview">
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
              {renderStage()}
            </StageErrorBoundary>
            {/* Stages that own their own PageTurn (Origin, Review) render nothing here.
              Lineage puts "Restart: Clear All Choices" between the two doors (#5146). */}
            {draft.current_stage === Stage.LINEAGE ? (
              <LineagePageTurn draft={draft} copy={copy} back={backDoor} next={nextDoor} />
            ) : (
              draft.current_stage !== Stage.ORIGIN &&
              draft.current_stage !== Stage.REVIEW && <PageTurn back={backDoor} next={nextDoor} />
            )}
          </div>
        </div>
      </PointsHint.Provider>

      <Dialog open={restartDialogOpen} onOpenChange={setRestartDialogOpen}>
        <DialogContent className="rounded-none">
          <DialogHeader>
            <DialogTitle className="theme-heading">Restart character creation</DialogTitle>
            <DialogDescription>
              {liveApplication
                ? 'This withdraws your application, deletes everything you have chosen so far ' +
                  'and starts a fresh character. This cannot be undone.'
                : 'This deletes everything you have chosen so far and starts a fresh character. ' +
                  'This cannot be undone.'}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              className="rounded-none"
              onClick={() => setRestartDialogOpen(false)}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              className="rounded-none"
              onClick={handleRestart}
              disabled={!applicationKnown || deleteDraft.isPending || createDraft.isPending}
            >
              {deleteDraft.isPending || createDraft.isPending ? 'Restarting…' : 'Restart'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
