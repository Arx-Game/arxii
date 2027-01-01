import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Textarea } from '@/components/ui/textarea';
import { ApplicationThread } from '@/character-creation/components/ApplicationThread';
import { STAT_CATEGORIES } from '@/character-creation/constants';
import { capitalize, statusLabel } from '@/character-creation/utils';
import { extractErrorMessage } from '@/lib/errors';
import {
  useAddStaffComment,
  useApplicationDetail,
  useApproveApplication,
  useClaimApplication,
  useDenyApplication,
  useRequestRevisions,
} from '@/staff/queries';
import { StaffPageHeader } from '@/staff/components/StaffPageHeader';
import { STAFF_HOME } from '@/staff/utils';

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-2">
      <span className="min-w-24 font-medium text-muted-foreground">{label}</span>
      <span>{value}</span>
    </div>
  );
}

/** The stats in the order the Attributes stage lists them, any other after. */
function statLine(stats: Record<string, number>): string {
  const order: string[] = STAT_CATEGORIES.flatMap((c) => c.stats);
  return [
    ...order.filter((name) => name in stats),
    ...Object.keys(stats).filter((name) => !order.includes(name)),
  ]
    .map((name) => `${capitalize(name)} ${stats[name]}`)
    .join(', ');
}

export function StaffApplicationDetailPage() {
  const navigate = useNavigate();
  const { id } = useParams<{ id: string }>();
  const appId = id ? parseInt(id, 10) : undefined;
  const { data: application, isLoading } = useApplicationDetail(appId);

  const claim = useClaimApplication();
  const approve = useApproveApplication();
  const requestRevisions = useRequestRevisions();
  const deny = useDenyApplication();
  const addComment = useAddStaffComment();

  const [actionComment, setActionComment] = useState('');

  if (isLoading) return <p className="p-8 text-muted-foreground">Loading...</p>;
  if (!application) return <p className="p-8 text-muted-foreground">Application not found.</p>;

  const summary = application.draft_summary;
  // The answer to the last thing staff pressed, when the server refused it (#5773).
  const lastAction = [claim, approve, requestRevisions, deny].reduce(
    (last, action) => (action.submittedAt > last.submittedAt ? action : last),
    claim
  );
  const isTerminal = ['approved', 'denied', 'withdrawn'].includes(application.status);
  const characterName = summary.first_name || 'Unnamed Character';

  return (
    <div className="container mx-auto max-w-4xl space-y-6 px-4 py-8">
      <StaffPageHeader
        className=""
        parents={[STAFF_HOME, { label: 'Character Applications', to: '/staff/applications' }]}
        title="Application Review"
      />

      {/* Draft Summary */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center justify-between">
            {/* The sheet is served only while the application is open (#5206). */}
            {isTerminal ? (
              <span>{characterName}</span>
            ) : (
              <Link
                to={`/characters/create/sheet?draft=${application.draft}`}
                className="hover:underline"
              >
                {characterName}
              </Link>
            )}
            <Badge>{statusLabel(application.status)}</Badge>
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          {summary.species && <InfoRow label="Species" value={summary.species} />}
          {summary.area && <InfoRow label="Homeland" value={summary.area} />}
          {summary.beginnings && <InfoRow label="Beginnings" value={summary.beginnings} />}
          {summary.family && <InfoRow label="Family" value={summary.family} />}
          {summary.gender && <InfoRow label="Gender" value={summary.gender} />}
          {summary.age && <InfoRow label="Age" value={String(summary.age)} />}
          {summary.path && <InfoRow label="Path" value={summary.path} />}
          {summary.tradition && <InfoRow label="Tradition" value={summary.tradition} />}
          {summary.gift && <InfoRow label="Gift" value={summary.gift} />}
          {summary.techniques.length > 0 && (
            <InfoRow label="Techniques" value={summary.techniques.join(', ')} />
          )}
          {Object.keys(summary.stats).length > 0 && (
            <InfoRow label="Stats" value={statLine(summary.stats)} />
          )}
          {summary.skills.length > 0 && (
            <InfoRow
              label="Skills"
              value={summary.skills.map((s) => `${s.name} ${s.value}`).join(', ')}
            />
          )}
          {summary.cards.length > 0 && (
            <InfoRow
              label="Cards"
              value={summary.cards
                .map((c) => (c.rank > 1 ? `${c.name} (rank ${c.rank})` : c.name))
                .join(', ')}
            />
          )}
          {summary.concept && <InfoRow label="Concept" value={summary.concept} />}
          {summary.quote && <InfoRow label="Quote" value={summary.quote} />}
          {summary.description && (
            <div>
              <p className="font-medium text-muted-foreground">Description</p>
              <p className="whitespace-pre-wrap">{summary.description}</p>
            </div>
          )}
          {summary.background && (
            <div>
              <p className="font-medium text-muted-foreground">Background</p>
              <p className="whitespace-pre-wrap">{summary.background}</p>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Action buttons */}
      {!isTerminal && (
        <Card>
          <CardContent className="space-y-4 pt-4">
            <Textarea
              value={actionComment}
              onChange={(e) => setActionComment(e.target.value)}
              placeholder="Comment"
              className="min-h-[100px]"
            />
            <div className="flex flex-wrap gap-2">
              {application.status === 'submitted' && (
                <Button onClick={() => claim.mutate(application.id)}>Claim for Review</Button>
              )}
              {application.status === 'in_review' && (
                <>
                  <Button
                    onClick={() => {
                      approve.mutate(
                        { id: application.id, comment: actionComment },
                        {
                          onSuccess: () => {
                            setActionComment('');
                            navigate('/staff/applications');
                          },
                        }
                      );
                    }}
                  >
                    Approve
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => {
                      if (!actionComment.trim()) {
                        alert('Please provide feedback for the player.');
                        return;
                      }
                      requestRevisions.mutate(
                        {
                          id: application.id,
                          comment: actionComment,
                        },
                        { onSuccess: () => setActionComment('') }
                      );
                    }}
                  >
                    Request Revisions
                  </Button>
                  <Button
                    variant="destructive"
                    onClick={() => {
                      if (!actionComment.trim()) {
                        alert('Please provide a reason for denial.');
                        return;
                      }
                      deny.mutate(
                        { id: application.id, comment: actionComment },
                        {
                          onSuccess: () => {
                            setActionComment('');
                            navigate('/staff/applications');
                          },
                        }
                      );
                    }}
                  >
                    Deny
                  </Button>
                </>
              )}
            </div>
            {lastAction.isError && (
              <p role="alert" className="text-sm text-destructive">
                {extractErrorMessage(lastAction.error)}
              </p>
            )}
          </CardContent>
        </Card>
      )}

      {/* Conversation thread */}
      <ApplicationThread
        application={application}
        onAddComment={(text) => addComment.mutate({ id: application.id, text })}
        isAddingComment={addComment.isPending}
        readOnly={isTerminal}
      />
    </div>
  );
}
