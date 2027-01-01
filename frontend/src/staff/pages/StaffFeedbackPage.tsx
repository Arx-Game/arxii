import { useState } from 'react';
import { Link } from 'react-router-dom';

import { Badge } from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { CHAPTERS } from '@/character-creation/folio';
import { STAGE_LABELS, type Stage } from '@/character-creation/types';
import { NextPrevPagination, StatusFilterBar } from '@/staff/components/listControls';
import { useFeedbackList } from '@/staff/queries';
import type { SubmissionStatus } from '@/staff/types';
import { feedbackSender, STAFF_HOME, STATUS_OPTIONS, statusVariant } from '@/staff/utils';
import { StaffPageHeader } from '@/staff/components/StaffPageHeader';

const STEP_OPTIONS: { label: string; value: Stage | undefined }[] = [
  { label: 'Any step', value: undefined },
  ...CHAPTERS.map(({ stage }) => ({ label: STAGE_LABELS[stage], value: stage })),
];

export function StaffFeedbackPage() {
  const [statusFilter, setStatusFilter] = useState<SubmissionStatus | undefined>(undefined);
  const [step, setStep] = useState<Stage | undefined>(undefined);
  const [page, setPage] = useState(1);
  const { data, isLoading } = useFeedbackList(statusFilter, page, step);
  const items = data?.results;

  const renderItems = () => {
    if (isLoading) {
      return <p className="text-muted-foreground">Loading...</p>;
    }
    if (!items?.length) {
      return <p className="text-muted-foreground">No feedback found.</p>;
    }
    return (
      <>
        <div className="space-y-3">
          {items.map((item) => (
            <Link key={item.id} to={`/staff/feedback/${item.id}`}>
              <Card className="cursor-pointer transition-colors hover:bg-muted/50">
                <CardContent className="flex items-center justify-between py-4">
                  <div>
                    <p className="font-medium">
                      {item.description.length > 80
                        ? item.description.slice(0, 80) + '...'
                        : item.description}
                    </p>
                    <p className="text-sm text-muted-foreground">
                      {feedbackSender(item)}
                      {item.creation_stage &&
                        ` · ${STAGE_LABELS[item.creation_stage]}`} &middot;{' '}
                      {new Date(item.created_at).toLocaleDateString()}
                    </p>
                  </div>
                  <Badge variant={statusVariant(item.status)}>{item.status}</Badge>
                </CardContent>
              </Card>
            </Link>
          ))}
        </div>

        <NextPrevPagination
          page={page}
          hasPrevious={!!data?.previous}
          hasNext={!!data?.next}
          onPageChange={setPage}
        />
      </>
    );
  };

  return (
    <div className="container mx-auto max-w-6xl px-4 py-8">
      <StaffPageHeader parents={[STAFF_HOME]} title="Player Feedback" />

      <StatusFilterBar
        options={STATUS_OPTIONS}
        value={statusFilter}
        onChange={(value) => {
          setStatusFilter(value);
          setPage(1);
        }}
      />

      <StatusFilterBar
        options={STEP_OPTIONS}
        value={step}
        onChange={(value) => {
          setStep(value);
          setPage(1);
        }}
      />

      {renderItems()}
    </div>
  );
}
