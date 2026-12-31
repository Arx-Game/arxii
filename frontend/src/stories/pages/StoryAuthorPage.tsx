/**
 * StoryAuthorPage — story author CRUD editor.
 *
 * Two-pane layout:
 *   Left:  sidebar listing user's stories (or all if staff)
 *   Right: selected story header + chapter/episode/beat tree OR DAG view
 *
 * The story's own row is staff's to make, edit and delete, so those three buttons are
 * shown to staff only (#5764). A GM writes the story's chapters, episodes and beats.
 *
 * Permission gating: the endpoint 403s for non-Lead-GM. Same throwOnError:false
 * pattern as GMQueuePage and StaffWorkloadPage.
 */

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useMatch, useNavigate } from 'react-router-dom';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { toast } from 'sonner';
import { Plus, Pencil, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { useAccount } from '@/store/hooks';
import { listStories, getStory } from '../api';
import { extractErrorMessage } from '@/lib/errors';
import { storiesKeys, useDeleteStory, useSetStoryNonLethal } from '../queries';
import type { Story, StoryList } from '../types';
import { OwnerBadge } from '../components/OwnerBadge';
import { OwnerAssignDialog } from '../components/OwnerAssignDialog';
import { StoryFormDialog } from '../components/StoryFormDialog';
import { GMNotesPanel } from '../components/GMNotesPanel';
import { ProtectedSubjectsPanel } from '../components/ProtectedSubjectsPanel';
import { ProgressStateBanner } from '../components/ProgressStateBanner';
import { StoryAuthorTree } from '../components/StoryAuthorTree';
import { EpisodeDAG } from '../components/EpisodeDAG';
import { EpisodeFormDialog } from '../components/EpisodeFormDialog';
import type { EpisodeLike } from '../components/EpisodeFormDialog';
import { TransitionFormDialog } from '../components/TransitionFormDialog';

// ---------------------------------------------------------------------------
// Access denied fallback
// ---------------------------------------------------------------------------

function AccessDeniedPage() {
  return (
    <div className="flex min-h-64 flex-col items-center justify-center text-center">
      <h2 className="text-xl font-semibold">Access Denied</h2>
      <p className="mt-2 max-w-md text-muted-foreground">
        This page is only accessible to Lead GMs and staff. Contact an administrator if you should
        have access.
      </p>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Loading skeleton
// ---------------------------------------------------------------------------

function LoadingSkeleton() {
  return (
    <div className="flex flex-col gap-4 md:flex-row md:gap-6" data-testid="author-loading">
      <div className="w-full space-y-2 md:w-56">
        <Skeleton className="h-8 w-full" />
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-10 w-full" />
        ))}
      </div>
      <div className="flex-1 space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-3/4" />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Story sidebar item
// ---------------------------------------------------------------------------

interface StoryListItemProps {
  story: StoryList;
  selected: boolean;
  onSelect: () => void;
}

function StoryListItem({ story, selected, onSelect }: StoryListItemProps) {
  return (
    <button
      type="button"
      className={`w-full rounded-md px-3 py-2 text-left text-sm transition-colors hover:bg-accent ${
        selected ? 'bg-accent font-medium' : ''
      }`}
      onClick={onSelect}
      data-testid="story-sidebar-item"
    >
      <span className="block truncate">{story.title}</span>
      <OwnerBadge owner={story.owner ?? 'character'} className="mt-0.5 text-xs" />
    </button>
  );
}

// ---------------------------------------------------------------------------
// Selected story main pane
// ---------------------------------------------------------------------------

interface StoryMainPaneProps {
  story: Story;
  onEdited: () => void;
  onDeleted: () => void;
}

function StoryMainPane({ story, onEdited, onDeleted }: StoryMainPaneProps) {
  const [editOpen, setEditOpen] = useState(false);
  const [dagEpisodeOpen, setDagEpisodeOpen] = useState(false);
  const [dagEpisode, setDagEpisode] = useState<EpisodeLike | null>(null);
  const [dagEditMode, setDagEditMode] = useState(false);
  const [pendingConnect, setPendingConnect] = useState<{
    sourceId: number;
    targetId: number;
  } | null>(null);
  const deleteMutation = useDeleteStory();
  const nonLethalMutation = useSetStoryNonLethal();
  const isStaff = useAccount()?.is_staff ?? false;

  function handleDelete() {
    deleteMutation.mutate(story.id, {
      onSuccess: () => {
        toast.success('Story deleted');
        onDeleted();
      },
      onError: () => toast.error('Failed to delete story'),
    });
  }

  function handleNonLethal(isNonLethal: boolean) {
    nonLethalMutation.mutate(
      { id: story.id, isNonLethal },
      { onError: (err: unknown) => toast.error(extractErrorMessage(err)) }
    );
  }

  function handleDagEpisodeClick(episode: EpisodeLike) {
    setDagEpisode(episode);
    setDagEpisodeOpen(true);
  }

  function handleConnectEpisodes(sourceId: number, targetId: number) {
    setPendingConnect({ sourceId, targetId });
  }

  // EpisodeFormDialog requires chapterId for the create path, but when
  // opening from the DAG (edit mode), the episode object is pre-populated.
  // Pass chapterId=0 — it is unused in edit mode (isEdit = episode !== undefined).
  const dagEpisodeChapterId = 0;

  return (
    <div className="min-w-0 flex-1" data-testid="story-main-pane">
      {/* Story header */}
      <div className="mb-6 flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-xl font-semibold">{story.title}</h2>
            {story.owner === 'unassigned' || !story.owner ? (
              // Unassigned: offer the owner-assign control. The server forbids
              // re-assigning an already-owned story, so assigned stories show
              // only the read-only owner badge below (no trigger).
              <OwnerAssignDialog storyId={story.id} />
            ) : (
              <OwnerBadge owner={story.owner} />
            )}
          </div>
          {story.description && (
            <p className="mt-1 text-sm text-muted-foreground">{story.description}</p>
          )}
          <div className="mt-2 flex items-center gap-2">
            <Switch
              id="story-non-lethal"
              checked={story.is_non_lethal ?? false}
              onCheckedChange={handleNonLethal}
              disabled={nonLethalMutation.isPending}
            />
            <Label htmlFor="story-non-lethal">Non-lethal: nobody can die, no Legend</Label>
          </div>
        </div>
        {isStaff && (
          <div className="flex shrink-0 items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              className="gap-1"
              onClick={() => setEditOpen(true)}
              data-testid="edit-story-btn"
            >
              <Pencil className="h-3.5 w-3.5" />
              Edit
            </Button>
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <Button
                  variant="outline"
                  size="sm"
                  className="gap-1 text-destructive hover:text-destructive"
                  data-testid="delete-story-btn"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Delete
                </Button>
              </AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>Delete Story?</AlertDialogTitle>
                  <AlertDialogDescription>
                    This will permanently delete &quot;{story.title}&quot; and all its chapters,
                    episodes, and beats. This action cannot be undone.
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>Cancel</AlertDialogCancel>
                  <AlertDialogAction
                    onClick={handleDelete}
                    className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
                    disabled={deleteMutation.isPending}
                  >
                    {deleteMutation.isPending ? 'Deleting…' : 'Delete Story'}
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </div>
        )}
      </div>

      {/* Inline progress-state context — always visible regardless of tab */}
      <ProgressStateBanner
        storyId={story.id}
        owner={story.owner ?? 'unassigned'}
        progress={story.progress}
      />

      {/* Tree / DAG tabs */}
      <Tabs defaultValue="tree" data-testid="author-view-tabs">
        <TabsList className="mb-4">
          <TabsTrigger value="tree" data-testid="tab-tree">
            Tree
          </TabsTrigger>
          <TabsTrigger value="dag" data-testid="tab-dag">
            DAG
          </TabsTrigger>
          <TabsTrigger value="gm-notes" data-testid="tab-gm-notes">
            GM Notes
          </TabsTrigger>
          <TabsTrigger value="protected-subjects" data-testid="tab-protected-subjects">
            Protected Subjects
          </TabsTrigger>
        </TabsList>

        <TabsContent value="tree">
          <StoryAuthorTree story={story} />
        </TabsContent>

        <TabsContent value="dag">
          <div className="mb-3 flex items-center gap-3">
            <Switch
              id="dag-edit-mode"
              checked={dagEditMode}
              onCheckedChange={setDagEditMode}
              data-testid="dag-edit-mode-toggle"
            />
            <Label htmlFor="dag-edit-mode" className="text-sm text-muted-foreground">
              {dagEditMode ? 'Edit mode: drag nodes to connect' : 'Read-only'}
            </Label>
          </div>
          <EpisodeDAG
            storyId={story.id}
            onEpisodeClick={handleDagEpisodeClick}
            editMode={dagEditMode}
            onConnectEpisodes={handleConnectEpisodes}
          />
        </TabsContent>

        <TabsContent value="gm-notes">
          <GMNotesPanel storyId={story.id} />
        </TabsContent>

        <TabsContent value="protected-subjects">
          <ProtectedSubjectsPanel storyId={story.id} />
        </TabsContent>
      </Tabs>

      <StoryFormDialog
        open={editOpen}
        onOpenChange={setEditOpen}
        story={story}
        onSuccess={onEdited}
      />

      {/* Episode form opened by clicking a node in the DAG */}
      {dagEpisode !== null && (
        <EpisodeFormDialog
          open={dagEpisodeOpen}
          onOpenChange={(open) => {
            setDagEpisodeOpen(open);
            if (!open) setDagEpisode(null);
          }}
          chapterId={dagEpisodeChapterId}
          episode={dagEpisode}
        />
      )}

      {/* Transition form opened by drag-to-connect in the DAG edit mode */}
      {pendingConnect !== null && (
        <TransitionFormDialog
          open={true}
          onOpenChange={(open) => {
            if (!open) setPendingConnect(null);
          }}
          sourceEpisodeId={pendingConnect.sourceId}
          defaultTargetEpisodeId={pendingConnect.targetId}
          storyId={story.id}
          onSuccess={() => setPendingConnect(null)}
        />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page export
// ---------------------------------------------------------------------------

export function StoryAuthorPage() {
  // The address holds the chosen story, so that a link to one opens it.
  const parsed = Number(useMatch('/stories/author/:storyId')?.params.storyId);
  const selectedStoryId = Number.isFinite(parsed) && parsed > 0 ? parsed : null;
  const navigate = useNavigate();
  const selectStory = (id: number | null) =>
    navigate(id === null ? '/stories/author' : `/stories/author/${id}`);
  const [createOpen, setCreateOpen] = useState(false);
  const [storyVersion, setStoryVersion] = useState(0);
  const isStaff = useAccount()?.is_staff ?? false;

  // Load story list — let API permission gating surface naturally.
  // Use throwOnError: false so we can render the 403 page ourselves.
  const { data, isLoading, error } = useQuery({
    queryKey: [...storiesKeys.storyList(), 'author'] as const,
    queryFn: () => listStories({ page_size: 100 }),
    throwOnError: false,
    retry: false,
  });

  // Load selected story detail to get the full Story type for the main pane.
  const { data: selectedStory, refetch: refetchSelected } = useQuery({
    queryKey: [...storiesKeys.story(selectedStoryId ?? 0), storyVersion] as const,
    queryFn: () => getStory(selectedStoryId!),
    enabled: selectedStoryId !== null,
    throwOnError: false,
  });

  let content: React.ReactNode;

  if (error) {
    const status = (error as Error & { status?: number }).status;
    if (status === 403) {
      content = <AccessDeniedPage />;
    } else {
      throw error;
    }
  } else if (isLoading) {
    content = <LoadingSkeleton />;
  } else if (data) {
    const stories = data.results;

    content = (
      <div className="flex flex-col gap-4 md:flex-row md:gap-6">
        {/* Sidebar */}
        <aside className="w-full shrink-0 md:w-56" data-testid="stories-sidebar">
          <div className="mb-3 flex items-center justify-between">
            <p className="text-sm font-medium text-muted-foreground">Stories</p>
            {isStaff && (
              <Button
                variant="ghost"
                size="sm"
                className="h-7 w-7 p-0"
                onClick={() => setCreateOpen(true)}
                aria-label="New Story"
                data-testid="new-story-btn"
              >
                <Plus className="h-4 w-4" />
              </Button>
            )}
          </div>

          {stories.length === 0 ? (
            <p className="text-sm italic text-muted-foreground" data-testid="stories-sidebar-empty">
              No stories yet.
            </p>
          ) : (
            <ul className="space-y-0.5" data-testid="stories-sidebar-list">
              {stories.map((story) => (
                <li key={story.id}>
                  <StoryListItem
                    story={story}
                    selected={selectedStoryId === story.id}
                    onSelect={() => selectStory(story.id)}
                  />
                </li>
              ))}
            </ul>
          )}
        </aside>

        {/* Main pane */}
        <main className="min-w-0 flex-1">
          {selectedStory ? (
            <StoryMainPane
              story={selectedStory}
              onEdited={() => {
                setStoryVersion((v) => v + 1);
                refetchSelected().catch(() => {});
              }}
              onDeleted={() => {
                selectStory(null);
              }}
            />
          ) : (
            <div
              className="flex min-h-48 items-center justify-center text-sm text-muted-foreground"
              data-testid="no-story-selected"
            >
              {isStaff
                ? 'Select a story from the sidebar or create a new one.'
                : 'Select a story from the sidebar.'}
            </div>
          )}
        </main>
      </div>
    );
  }

  return (
    <div className="container mx-auto px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <h1 className="mb-8 text-2xl font-bold">Story Author</h1>
      <ErrorBoundary>{content}</ErrorBoundary>

      <StoryFormDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        onSuccess={(story) => {
          selectStory(story.id);
        }}
      />
    </div>
  );
}
