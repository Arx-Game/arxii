/**
 * StoryDetailPage — player read-only view of a single story.
 *
 * Shows:
 *  1. Story header (title, owner badge, status, breadcrumb)
 *  2. "Change my GM" / "Offer to a GM" CTA (CHARACTER-owned, owned stories only)
 *  3. Current Episode Panel (beats)
 *  4. Story Log timeline
 *  5. Session request status
 *
 * The story is the page. Every other part asks for its own rows inside a `SideSection`,
 * so a request that fails says so in its place and the rest still shows (#5764).
 */

import type { ReactNode } from 'react';
import { QueryErrorResetBoundary } from '@tanstack/react-query';
import { ErrorBoundary as SectionBoundary } from 'react-error-boundary';
import { useParams, useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { Skeleton } from '@/components/ui/skeleton';
import { Button } from '@/components/ui/button';
import { useStory, useMyActiveStories } from '../queries';
import { OwnerBadge } from '../components/OwnerBadge';
import { StatusBadge } from '../components/StatusBadge';
import { CurrentEpisodePanel } from '../components/CurrentEpisodePanel';
import { StoryLog } from '../components/StoryLog';
import { SessionRequestStatusCard } from '../components/SessionRequestStatusCard';
import { ChangeMyGMDialog } from '../components/ChangeMyGMDialog';
import { SendStoryOOCDialog } from '../components/SendStoryOOCDialog';
import { MuteStoryToggle } from '../../narrative/components/MuteStoryToggle';
import { CrossoverInviteComposeDialog } from '@/crossover/components/CrossoverInviteComposeDialog';

// ---------------------------------------------------------------------------
// Loading skeleton for the header area
// ---------------------------------------------------------------------------

function HeaderSkeleton() {
  return (
    <div className="space-y-3">
      <Skeleton className="h-8 w-64" />
      <Skeleton className="h-4 w-48" />
      <Skeleton className="h-5 w-32" />
    </div>
  );
}

// ---------------------------------------------------------------------------
// One part of the page that may fail alone
// ---------------------------------------------------------------------------

function SideSection({ children }: { children: ReactNode }) {
  return (
    <QueryErrorResetBoundary>
      {({ reset }) => (
        <SectionBoundary
          onReset={reset}
          fallbackRender={({ resetErrorBoundary }) => (
            <p role="alert" className="text-sm text-muted-foreground">
              This part did not load.{' '}
              <button type="button" className="underline" onClick={resetErrorBoundary}>
                Try again
              </button>
            </p>
          )}
        >
          {children}
        </SectionBoundary>
      )}
    </QueryErrorResetBoundary>
  );
}

// ---------------------------------------------------------------------------
// Inner page (inside error boundary, receives parsed storyId)
// ---------------------------------------------------------------------------

interface StoryDetailInnerProps {
  storyId: number;
}

function StoryDetailInner({ storyId }: StoryDetailInnerProps) {
  const navigate = useNavigate();

  const { data: story, isLoading: storyLoading } = useStory(storyId);
  const { data: myActive } = useMyActiveStories({ optional: true });

  // Find this story's entry in the my-active dashboard for status/progress info.
  const allEntries = [
    ...(myActive?.character_stories ?? []),
    ...(myActive?.group_stories ?? []),
    ...(myActive?.global_stories ?? []),
  ];
  // The GM takes no part in the story, so the server puts the entry on the story for them.
  const playerEntry = allEntries.find((e) => e.story_id === storyId);
  const activeEntry = playerEntry ?? story?.progress;

  // The "Change my GM" CTA is visible only when:
  //   1. The story is CHARACTER-owned.
  //   2. This story appears in myActive.character_stories — this means the
  //      current user's character is the owner of this story.
  const isOwnedCharacterStory =
    story != null &&
    story.owner === 'character' &&
    (myActive?.character_stories ?? []).some((e) => e.story_id === storyId);

  // The "Send OOC notice" CTA is rendered optimistically when the story has an
  // attached GM table (primary_table != null). The API 403s if the caller is
  // not the Lead GM or staff — that case surfaces as a toast from the dialog.
  // This keeps the button accessible to staff browsing any story detail page
  // without requiring a separate /api/user/is-staff check.
  const canSendOOC = story != null && story.primary_table != null;

  if (storyLoading) {
    return (
      <div className="space-y-6">
        <HeaderSkeleton />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  }

  if (!story) {
    return (
      <div className="py-16 text-center">
        <p className="text-muted-foreground">Story not found.</p>
        <Button variant="outline" className="mt-4" onClick={() => navigate('/stories')}>
          Back to My Stories
        </Button>
      </div>
    );
  }

  // Build breadcrumb from active entry if available
  const breadcrumb =
    activeEntry?.chapter_order != null && activeEntry?.episode_order != null
      ? `Chapter ${activeEntry.chapter_order}: ${activeEntry.chapter_title ?? ''} • Episode ${activeEntry.episode_order}: ${activeEntry.current_episode_title ?? ''}`
      : null;

  return (
    <div className="space-y-6">
      {/* Back link */}
      <button
        onClick={() => navigate('/stories')}
        className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        My Stories
      </button>

      {/* Story header */}
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold">{story.title}</h1>
          <OwnerBadge owner={story.owner ?? 'character'} />
          <SideSection>
            <MuteStoryToggle storyId={storyId} />
          </SideSection>
        </div>

        {breadcrumb && <p className="text-sm text-muted-foreground">{breadcrumb}</p>}

        {activeEntry && (
          <StatusBadge status={activeEntry.status} label={activeEntry.status_label} />
        )}

        {/* "Change my GM" / "Offer to a GM" CTA */}
        {isOwnedCharacterStory && <ChangeMyGMDialog story={story} />}

        {/* "Send OOC notice" CTA — optimistic render; API 403s for non-Lead-GMs */}
        {canSendOOC && <SendStoryOOCDialog story={story} />}

        {/* "Invite Story to Crossover" CTA — visible to any GM viewing the story */}
        <SideSection>
          <CrossoverInviteComposeDialog currentStoryId={storyId} />
        </SideSection>
      </header>

      {/* Current episode panel */}
      {activeEntry?.current_episode_id != null ? (
        <SideSection>
          <CurrentEpisodePanel
            episodeId={activeEntry.current_episode_id}
            characterSheetId={story.character_sheet}
            tenureId={story.tenure_id}
          />
        </SideSection>
      ) : (
        <section className="rounded-lg border bg-card p-4">
          <p className="text-sm text-muted-foreground">No active episode at this time.</p>
        </section>
      )}

      {/* Session request status (Wave 4 — read-only display) */}
      {playerEntry && <SessionRequestStatusCard activeEntry={playerEntry} />}

      {/* Story log */}
      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Story Log</h2>
        <SideSection>
          <StoryLog storyId={storyId} />
        </SideSection>
      </section>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page export
// ---------------------------------------------------------------------------

export function StoryDetailPage() {
  const { id } = useParams<{ id: string }>();
  const parsed = id ? Number(id) : NaN;
  const storyId = Number.isFinite(parsed) && parsed > 0 ? parsed : 0;

  if (storyId === 0) {
    return (
      <div className="container mx-auto px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        <div className="py-16 text-center">
          <p className="text-muted-foreground">Story not found.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="container mx-auto px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <ErrorBoundary>
        <StoryDetailInner storyId={storyId} />
      </ErrorBoundary>
    </div>
  );
}
