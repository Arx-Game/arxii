import { useState } from 'react';

import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Textarea } from '@/components/ui/textarea';

import type { ApplicationComment, DraftApplicationDetail } from '../types';

interface ApplicationThreadProps {
  application: DraftApplicationDetail;
  /** Not needed when the thread is read-only. */
  onAddComment?: (text: string) => void;
  isAddingComment?: boolean;
  readOnly?: boolean;
}

function StatusChangeEntry({ comment }: { comment: ApplicationComment }) {
  return (
    <div className="flex items-center gap-2 py-2">
      <div className="flex-1 border-t" />
      <span className="text-xs text-muted-foreground">{comment.text}</span>
      <span className="text-xs text-muted-foreground">
        {new Date(comment.created_at).toLocaleDateString()}
      </span>
      <div className="flex-1 border-t" />
    </div>
  );
}

export function MessageEntry({ comment }: { comment: ApplicationComment }) {
  return (
    <Card>
      <CardContent className="pt-4">
        <div className="mb-2 flex items-center justify-between">
          <span className="text-sm font-medium">{comment.author_name ?? 'System'}</span>
          <span className="text-xs text-muted-foreground">
            {new Date(comment.created_at).toLocaleString()}
          </span>
        </div>
        <p className="whitespace-pre-wrap text-sm">{comment.text}</p>
      </CardContent>
    </Card>
  );
}

/**
 * What staff wrote when they sent the character back: the message that came with the request,
 * and any they added after it.
 */
export function sentBackNotes(
  application: DraftApplicationDetail | null | undefined
): ApplicationComment[] {
  if (application?.status !== 'revisions_requested' || !application.reviewed_at) return [];
  const fromStaff = application.comments.filter(
    (comment) =>
      comment.comment_type === 'message' && comment.author_name !== application.player_name
  );
  // The request's message is written just before `reviewed_at`. Later changes of status are the
  // player's own: a resubmission, or taking it back to edit.
  const sentBackAt = new Date(application.reviewed_at);
  const request = fromStaff
    .map((comment) => new Date(comment.created_at) <= sentBackAt)
    .lastIndexOf(true);
  return fromStaff.slice(Math.max(request, 0));
}

export function ApplicationThread({
  application,
  onAddComment,
  isAddingComment = false,
  readOnly = false,
}: ApplicationThreadProps) {
  const [commentText, setCommentText] = useState('');

  const handleSubmit = () => {
    if (!commentText.trim()) return;
    onAddComment?.(commentText);
    setCommentText('');
  };

  return (
    <div className="space-y-4">
      {application.submission_notes && (
        <Card>
          <CardContent className="pt-4">
            <p className="mb-1 text-sm text-muted-foreground">Submission Notes</p>
            <p className="text-sm">{application.submission_notes}</p>
          </CardContent>
        </Card>
      )}

      {application.comments.map((comment) =>
        comment.comment_type === 'status_change' ? (
          <StatusChangeEntry key={comment.id} comment={comment} />
        ) : (
          <MessageEntry key={comment.id} comment={comment} />
        )
      )}

      {!readOnly && (
        <div className="flex gap-2">
          <Textarea
            value={commentText}
            onChange={(e) => setCommentText(e.target.value)}
            placeholder="Add a comment..."
            className="min-h-[80px]"
          />
          <Button
            onClick={handleSubmit}
            disabled={!commentText.trim() || isAddingComment}
            className="self-end"
          >
            {isAddingComment ? 'Sending…' : 'Send'}
          </Button>
        </div>
      )}
    </div>
  );
}
