import { useState } from 'react';
import type { ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { Badge } from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { statusLabel, statusVariant } from '@/character-creation/utils';
import type { ApplicationStatus } from '@/character-creation/types';
import { NextPrevPagination, StatusFilterBar } from '@/staff/components/listControls';
import { StaffPageHeader } from '@/staff/components/StaffPageHeader';
import { useApplications, useRosterApplications } from '@/staff/queries';
import type { RosterApplicationStatus } from '@/staff/types';
import { STAFF_HOME } from '@/staff/utils';

interface StatusOption {
  label: string;
  value: string;
  /** The statuses this means for a new character's application; none is every one. */
  fresh: readonly ApplicationStatus[];
  /** The status this means for a roster character's; none is every one. */
  roster?: RosterApplicationStatus;
}

/** In progress comes first and is the default: an application a reviewer claimed and left,
 *  or one sent back to its player, is still unfinished and stays in view. */
const STATUS_OPTIONS: StatusOption[] = [
  {
    label: 'In progress',
    value: 'in_progress',
    fresh: ['submitted', 'in_review', 'revisions_requested'],
    roster: 'pending',
  },
  { label: 'Approved', value: 'approved', fresh: ['approved'], roster: 'approved' },
  { label: 'Denied', value: 'denied', fresh: ['denied'], roster: 'denied' },
  { label: 'Withdrawn', value: 'withdrawn', fresh: ['withdrawn'], roster: 'withdrawn' },
  { label: 'All', value: 'all', fresh: [] },
];

const STATUS_PARAM = 'status';

function rosterStatusVariant(status: string): 'default' | 'secondary' | 'outline' | 'destructive' {
  switch (status) {
    case 'pending':
      return 'default';
    case 'approved':
      return 'secondary';
    case 'denied':
      return 'destructive';
    default:
      return 'outline';
  }
}

function ApplicationRow({
  to,
  name,
  byline,
  badge,
}: {
  to: string;
  name: string;
  byline: string;
  badge: ReactNode;
}) {
  return (
    <Link to={to}>
      <Card className="cursor-pointer transition-colors hover:bg-muted/50">
        <CardContent className="flex items-center justify-between py-4">
          <div>
            <p className="font-medium">{name}</p>
            <p className="text-sm text-muted-foreground">{byline}</p>
          </div>
          {badge}
        </CardContent>
      </Card>
    </Link>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="space-y-3">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function NewCharacters({ statuses }: { statuses: readonly ApplicationStatus[] }) {
  const [page, setPage] = useState(1);
  const { data, isLoading } = useApplications(statuses, page);
  const applications = data?.results;
  if (isLoading) return <p className="text-muted-foreground">Loading...</p>;
  if (!applications?.length) return <p className="text-muted-foreground">No applications.</p>;
  return (
    <>
      <div className="space-y-3">
        {applications.map((app) => (
          <ApplicationRow
            key={app.id}
            to={`/staff/applications/${app.id}`}
            name={app.draft_name}
            byline={`by ${app.player_name} · ${new Date(app.submitted_at).toLocaleDateString()}`}
            badge={
              <div className="flex items-center gap-2">
                {app.reviewer_name && (
                  <span className="text-xs text-muted-foreground">{app.reviewer_name}</span>
                )}
                <Badge variant={statusVariant(app.status)}>{statusLabel(app.status)}</Badge>
              </div>
            }
          />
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
}

function RosterCharacters({ status }: { status?: RosterApplicationStatus }) {
  const [page, setPage] = useState(1);
  const { data, isLoading } = useRosterApplications(status, page);
  const applications = data?.results;
  if (isLoading) return <p className="text-muted-foreground">Loading...</p>;
  if (!applications?.length) return <p className="text-muted-foreground">No applications.</p>;
  return (
    <>
      <div className="space-y-3">
        {applications.map((app) => (
          <ApplicationRow
            key={app.id}
            to={`/staff/roster-applications/${app.id}`}
            name={app.character_name}
            byline={`by ${app.player_username} · ${new Date(app.applied_date).toLocaleDateString()}`}
            badge={<Badge variant={rosterStatusVariant(app.status)}>{app.status_display}</Badge>}
          />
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
}

/** Every character application in one place: characters a player made, and roster
 *  characters a player asked to take up. The status sits in the address, so Back from a
 *  review returns to the same list. */
export function StaffApplicationsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const selected =
    STATUS_OPTIONS.find((o) => o.value === searchParams.get(STATUS_PARAM)) ?? STATUS_OPTIONS[0];

  return (
    <div className="container mx-auto max-w-6xl px-4 py-8">
      <StaffPageHeader parents={[STAFF_HOME]} title="Character Applications" />

      <StatusFilterBar
        options={STATUS_OPTIONS.map((o) => ({ label: o.label, value: o.value }))}
        value={selected.value}
        onChange={(value) => setSearchParams({ [STATUS_PARAM]: value }, { replace: true })}
      />

      <div className="space-y-8">
        <Section title="New characters">
          {/* Keyed by filter so a new one starts on its first page. */}
          <NewCharacters key={selected.value} statuses={selected.fresh} />
        </Section>
        <Section title="Roster characters">
          {/* Keyed by filter so a new one starts on its first page. */}
          <RosterCharacters key={selected.value} status={selected.roster} />
        </Section>
      </div>
    </div>
  );
}
