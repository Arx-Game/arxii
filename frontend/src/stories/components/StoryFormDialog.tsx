/**
 * StoryFormDialog — create or edit a Story.
 *
 * Fields: title, description (internal GM), summary ("The Story So Far",
 * player-facing), owner (CHARACTER / GROUP / GLOBAL), privacy (public /
 * private / invite_only). On edit, the current maturity is shown read-only
 * (promotion is a separate control).
 * Validation errors from DRF are surfaced inline next to their fields.
 */

import { useState } from 'react';
import { toast } from 'sonner';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { useCreateStory, useUpdateStory } from '../queries';
import type { Story, StoryPrivacy, StoryOwner } from '../types';
import { formSubmitLabel } from '../formSubmitLabel';

// ---------------------------------------------------------------------------
// DRF error shapes
// ---------------------------------------------------------------------------

interface DRFFieldErrors {
  title?: string[];
  description?: string[];
  summary?: string[];
  owner?: string[];
  privacy?: string[];
  non_field_errors?: string[];
  detail?: string;
}

// ---------------------------------------------------------------------------
// Privacy options - mirrors the backend's StoryPrivacy enum default (public).
// ---------------------------------------------------------------------------

const PRIVACY_OPTIONS: ReadonlyArray<{ value: StoryPrivacy; label: string }> = [
  { value: 'public', label: 'Public' },
  { value: 'private', label: 'Private' },
  { value: 'invite_only', label: 'Invite only' },
];

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface StoryFormDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** When provided, dialog operates in edit mode. */
  story?: Story;
  onSuccess?: (story: Story) => void;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function StoryFormDialog({ open, onOpenChange, story, onSuccess }: StoryFormDialogProps) {
  const isEdit = story !== undefined;
  const hasOwner = story?.owner !== undefined && story.owner !== 'unassigned';

  const [title, setTitle] = useState(story?.title ?? '');
  const [description, setDescription] = useState(story?.description ?? '');
  const [summary, setSummary] = useState(story?.summary ?? '');
  const [owner, setOwner] = useState<StoryOwner>(story?.owner ?? 'unassigned');
  const [privacy, setPrivacy] = useState<StoryPrivacy>(story?.privacy ?? 'public');
  const [fieldErrors, setFieldErrors] = useState<DRFFieldErrors>({});

  const createMutation = useCreateStory();
  const updateMutation = useUpdateStory();

  const isPending = createMutation.isPending || updateMutation.isPending;

  function resetForm() {
    setTitle(story?.title ?? '');
    setDescription(story?.description ?? '');
    setSummary(story?.summary ?? '');
    setOwner(story?.owner ?? 'unassigned');
    setPrivacy(story?.privacy ?? 'public');
    setFieldErrors({});
  }

  function handleOpenChange(next: boolean) {
    if (!next) resetForm();
    onOpenChange(next);
  }

  function handleError(err: unknown) {
    if (err && typeof err === 'object' && 'response' in err) {
      const response = (err as { response?: Response }).response;
      if (response) {
        void response
          .json()
          .then((data: unknown) => {
            if (data && typeof data === 'object') {
              setFieldErrors(data as DRFFieldErrors);
            }
          })
          .catch(() => toast.error('An error occurred. Please try again.'));
        return;
      }
    }
    const message = err instanceof Error ? err.message : 'An error occurred. Please try again.';
    toast.error(message);
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setFieldErrors({});

    const data = {
      title: title.trim(),
      description: description.trim(),
      summary: summary.trim(),
      ...(hasOwner && { owner }),
      privacy,
    };

    if (isEdit && story) {
      updateMutation.mutate(
        { id: story.id, data },
        {
          onSuccess: (updated) => {
            toast.success('Story updated');
            handleOpenChange(false);
            onSuccess?.(updated);
          },
          onError: handleError,
        }
      );
    } else {
      createMutation.mutate(data, {
        onSuccess: (created) => {
          toast.success('Story created');
          handleOpenChange(false);
          onSuccess?.(created);
        },
        onError: handleError,
      });
    }
  }

  const nonFieldErrors = fieldErrors.non_field_errors ?? [];
  const detailError = fieldErrors.detail ?? '';

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent {...NO_DESCRIPTION} className="sm:max-w-lg">
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>{isEdit ? 'Edit Story' : 'Create Story'}</DialogTitle>
          </DialogHeader>

          {/* Non-field errors */}
          {(nonFieldErrors.length > 0 || detailError) && (
            <div className="mt-4 rounded-md bg-destructive/10 px-4 py-3 text-sm text-destructive">
              {detailError && <p>{detailError}</p>}
              {nonFieldErrors.map((msg, i) => (
                <p key={i}>{msg}</p>
              ))}
            </div>
          )}

          <div className="mt-4 grid gap-4">
            {/* Title */}
            <div className="space-y-1.5">
              <Label htmlFor="story-title">
                Title <span className="text-destructive">*</span>
              </Label>
              <Input
                id="story-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Story title"
                required
              />
              {fieldErrors.title && (
                <p className="text-xs text-destructive">{fieldErrors.title.join(' ')}</p>
              )}
            </div>

            {/* Maturity (read-only, edit mode only) */}
            {isEdit && story?.maturity && (
              <div
                data-testid="story-maturity-indicator"
                className="inline-flex w-fit items-center rounded-md border bg-muted px-2 py-1 text-xs text-muted-foreground"
              >
                Maturity: <span className="ml-1 font-medium capitalize">{story.maturity}</span>
              </div>
            )}

            {/* Internal GM Description */}
            <div className="space-y-1.5">
              <Label htmlFor="story-description">Internal GM Description</Label>
              <Textarea
                id="story-description"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="GM-only notes about this story…"
                rows={3}
              />
              {fieldErrors.description && (
                <p className="text-xs text-destructive">{fieldErrors.description.join(' ')}</p>
              )}
            </div>

            {/* The Story So Far (player-facing summary) */}
            <div className="space-y-1.5">
              <Label htmlFor="story-summary">The Story So Far</Label>
              <Textarea
                id="story-summary"
                value={summary}
                onChange={(e) => setSummary(e.target.value)}
                placeholder="What players know so far…"
                rows={3}
              />
              {fieldErrors.summary && (
                <p className="text-xs text-destructive">{fieldErrors.summary.join(' ')}</p>
              )}
            </div>

            {/* Owner. A story with none gets it on its page, with the character or the
                table it needs (OwnerAssignDialog). */}
            {hasOwner && (
              <div className="space-y-2">
                <Label>Owner</Label>
                <RadioGroup
                  value={owner}
                  onValueChange={(val) => setOwner(val as StoryOwner)}
                  className="flex flex-col gap-2"
                >
                  {(
                    [
                      ['character', "Character: one character's personal story"],
                      ['group', "Group: a covenant or table's story"],
                      ['global', 'Global: affects the whole metaplot'],
                    ] as const
                  ).map(([value, label]) => (
                    <label
                      key={value}
                      className="flex cursor-pointer items-center gap-3 rounded-md border p-3 hover:bg-accent"
                    >
                      <RadioGroupItem value={value} id={`owner-${value}`} />
                      <span className="text-sm">{label}</span>
                    </label>
                  ))}
                </RadioGroup>
                {fieldErrors.owner && (
                  <p className="text-xs text-destructive">{fieldErrors.owner.join(' ')}</p>
                )}
              </div>
            )}

            {/* Privacy */}
            <div className="space-y-1.5">
              <Label htmlFor="story-privacy">Privacy</Label>
              <select
                id="story-privacy"
                value={privacy}
                onChange={(e) => setPrivacy(e.target.value as StoryPrivacy)}
                className="w-full rounded-md border bg-background px-3 py-2 text-sm"
              >
                {PRIVACY_OPTIONS.map(({ value, label }) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
              {fieldErrors.privacy && (
                <p className="text-xs text-destructive">{fieldErrors.privacy.join(' ')}</p>
              )}
            </div>
          </div>

          <DialogFooter className="mt-6">
            <Button
              type="button"
              variant="outline"
              onClick={() => handleOpenChange(false)}
              disabled={isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={isPending}>
              {formSubmitLabel(isPending, isEdit, 'Story')}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
