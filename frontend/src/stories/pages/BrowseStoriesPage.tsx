/**
 * BrowseStoriesPage — public directory of all stories the current user can see.
 *
 * Shows stories returned by GET /api/stories/ (backend-scoped per Wave 1).
 * Filter chips narrow by owner. Stories are grouped by owner under "All Visible".
 */

import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { NextPrevPagination } from '@/staff/components/listControls';
import { useBrowseStories } from '../queries';
import { OwnerBadge } from '../components/OwnerBadge';
import type { AssignableStoryOwner, StoryList, StoryOwner } from '../types';

// ---------------------------------------------------------------------------
// Filter chips
// ---------------------------------------------------------------------------

// Filter chips only cover assignable owners — unassigned stories are not
// runnable and never surface on this player-facing page, so the regenerated
// StoryOwner's 'unassigned' member is intentionally excluded here.
type OwnerFilter = 'all' | AssignableStoryOwner;

const FILTER_CHIPS: { value: OwnerFilter; label: string }[] = [
  { value: 'all', label: 'All Visible' },
  { value: 'character', label: 'Personal' },
  { value: 'group', label: 'Group' },
  { value: 'global', label: 'Global' },
];

const EMPTY_MESSAGES: Record<OwnerFilter, string> = {
  all: 'No stories right now.',
  character: 'No personal stories visible.',
  group: 'No group stories visible.',
  global: 'No global metaplot stories active right now.',
};

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function LoadingSkeletons() {
  return (
    <div className="space-y-3">
      {[0, 1, 2].map((i) => (
        <div
          key={i}
          className="animate-pulse rounded-lg border bg-card p-4"
          data-testid="browse-story-skeleton"
        >
          <div className="flex items-center gap-3">
            <Skeleton className="h-5 w-48" />
            <Skeleton className="h-5 w-16" />
          </div>
          <div className="mt-2">
            <Skeleton className="h-4 w-72" />
          </div>
        </div>
      ))}
    </div>
  );
}

interface StoryRowProps {
  story: StoryList;
}

function StoryRow({ story }: StoryRowProps) {
  const navigate = useNavigate();
  const owner = story.owner ?? 'character';
  const isCharacterOwner = owner === 'character';

  const ctaLabel = isCharacterOwner ? 'Open' : 'Browse';

  return (
    <div
      className="flex flex-col gap-2 rounded-lg border bg-card p-4 sm:flex-row sm:items-start sm:justify-between"
      data-testid="browse-story-row"
    >
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold">{story.title}</span>
          <OwnerBadge owner={owner as StoryOwner} />
        </div>
        <p className="text-xs text-muted-foreground">
          {story.participants_count} participant{story.participants_count !== 1 ? 's' : ''}
        </p>
      </div>
      <Button
        variant="outline"
        size="sm"
        className="shrink-0"
        onClick={() => navigate(`/stories/${story.id}`)}
      >
        {ctaLabel}
      </Button>
    </div>
  );
}

interface StorySectionProps {
  title: string;
  stories: StoryList[];
}

function StorySection({ title, stories }: StorySectionProps) {
  if (stories.length === 0) return null;
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold text-muted-foreground">{title}</h2>
      {stories.map((s) => (
        <StoryRow key={s.id} story={s} />
      ))}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Inner page (inside error boundary)
// ---------------------------------------------------------------------------

function BrowseStoriesInner() {
  const [ownerFilter, setOwnerFilter] = useState<OwnerFilter>('all');
  const [page, setPage] = useState(1);
  // When a specific owner chip is selected, pass it as a query param.
  // When 'all', no owner filter — backend returns everything visible.
  const { data, isLoading } = useBrowseStories(
    ownerFilter === 'all' ? undefined : ownerFilter,
    page
  );

  if (isLoading) return <LoadingSkeletons />;

  // A story that is not assigned yet has no section to stand in.
  const allStories = (data?.results ?? []).filter((story) => story.owner !== 'unassigned');

  // For "All Visible" — group by owner
  const byOwner = (s: StoryOwner) => allStories.filter((story) => story.owner === s);
  const characterStories = byOwner('character');
  const groupStories = byOwner('group');
  const globalStories = byOwner('global');

  const hasAny = allStories.length > 0;

  const renderAny = () => {
    if (!hasAny) {
      return (
        <p className="py-8 text-center text-muted-foreground">{EMPTY_MESSAGES[ownerFilter]}</p>
      );
    }
    if (ownerFilter === 'all') {
      return (
        <div className="space-y-6">
          <StorySection title="Personal Stories" stories={characterStories} />
          <StorySection title="Group Stories" stories={groupStories} />
          <StorySection title="Global Stories" stories={globalStories} />
        </div>
      );
    }
    return (
      <div className="space-y-2">
        {allStories.map((s) => (
          <StoryRow key={s.id} story={s} />
        ))}
      </div>
    );
  };

  return (
    <div className="space-y-6">
      {/* Filter chips */}
      <div className="flex flex-wrap gap-2">
        {FILTER_CHIPS.map((chip) => (
          <button
            key={chip.value}
            onClick={() => {
              setOwnerFilter(chip.value);
              setPage(1);
            }}
            className={`rounded-full border px-3 py-1 text-sm font-medium transition-colors ${
              ownerFilter === chip.value
                ? 'border-primary bg-primary text-primary-foreground'
                : 'border-border bg-background hover:bg-accent'
            }`}
          >
            {chip.label}
          </button>
        ))}
      </div>

      {/* Content */}
      {renderAny()}

      <NextPrevPagination
        page={page}
        hasPrevious={Boolean(data?.previous)}
        hasNext={Boolean(data?.next)}
        onPageChange={setPage}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page export
// ---------------------------------------------------------------------------

export function BrowseStoriesPage() {
  return (
    <div className="container mx-auto px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <h1 className="mb-6 text-2xl font-bold">Browse Stories</h1>
      <ErrorBoundary>
        <BrowseStoriesInner />
      </ErrorBoundary>
    </div>
  );
}
