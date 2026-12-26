/**
 * TableDetailPage — full detail view for a single GM table.
 *
 * Route: /tables/:id (wired by Wave 11)
 *
 * Tabs:
 *  - Stories: role-aware story list
 *  - Members: role-aware member roster
 *  - Bulletin: placeholder ("Bulletin board coming soon")
 *  - Recruitment (GM/staff only, #3268): roster invites + application queue
 *  - Hooks (GM/staff only, #4397): each member's hooks and the truths under them
 *  - Beings (GM/staff only, #4333): beings the table stewards, their pledge types and
 *    answers, and closed pledges waiting on the GM's answer. `?tab=beings` opens it.
 *
 * GM/staff viewers see all content + admin actions.
 * Member/guest viewers see scoped content and no admin actions.
 *
 * Dialogs mounted here: Edit, Invite, Remove member, Remove story, Leave, Archive (staff only).
 */

import { useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { Skeleton } from '@/components/ui/skeleton';
import { Button } from '@/components/ui/button';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Badge } from '@/components/ui/badge';
import { useAccount } from '@/store/hooks';
import { useTable } from '../queries';
import { TableStoryRoster } from '../components/TableStoryRoster';
import { TableMemberRoster } from '../components/TableMemberRoster';
import { TableFormDialog } from '../components/TableFormDialog';
import { InviteToTableDialog } from '../components/InviteToTableDialog';
import { RemoveFromTableDialog } from '../components/RemoveFromTableDialog';
import { RemoveStoryDialog } from '../components/RemoveStoryDialog';
import { LeaveTableDialog } from '../components/LeaveTableDialog';
import { ArchiveTableDialog } from '../components/ArchiveTableDialog';
import { TableBulletin } from '../components/TableBulletin';
import { RecruitmentTab } from '../components/RecruitmentTab';
import { TableHooks } from '../components/TableHooks';
import { TableBeings } from '../components/TableBeings';

// ---------------------------------------------------------------------------
// Inner detail (inside error boundary)
// ---------------------------------------------------------------------------

function TableDetailInner({ tableId }: { tableId: number }) {
  const { data: table, isLoading } = useTable(tableId);
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  // Only staff archive a table; a staff member who is its GM reads as `gm` in viewer_role.
  const isStaff = useAccount()?.is_staff ?? false;

  // Dialog state
  const [removeOpen, setRemoveOpen] = useState(false);
  const [removeMembership, setRemoveMembership] = useState<{
    id: number;
    name: string;
  } | null>(null);
  const [removeStory, setRemoveStory] = useState<{ id: number; title: string } | null>(null);
  const [leaveOpen, setLeaveOpen] = useState(false);
  const [archiveOpen, setArchiveOpen] = useState(false);

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-4 w-48" />
        <div className="flex gap-4">
          <Skeleton className="h-16 w-28 rounded-lg" />
          <Skeleton className="h-16 w-28 rounded-lg" />
        </div>
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (!table) {
    return <p className="py-8 text-center text-muted-foreground">Table not found.</p>;
  }

  const isGMOrStaff = table.viewer_role === 'gm' || table.viewer_role === 'staff';
  const ownSeats = table.viewer_memberships ?? [];

  function handleRemoveMember(membershipId: number, personaName: string) {
    setRemoveMembership({ id: membershipId, name: personaName });
    setRemoveOpen(true);
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold">{table.name}</h1>
            {table.status === 'archived' && (
              <Badge variant="outline" className="bg-gray-100 text-gray-500">
                Archived
              </Badge>
            )}
          </div>
          <p className="mt-1 text-muted-foreground">GM: {table.gm_username}</p>
          {table.description && (
            <p className="mt-2 text-sm text-muted-foreground">{table.description}</p>
          )}
        </div>

        {/* Admin actions (GM/staff only) */}
        {isGMOrStaff && (
          <div className="flex flex-wrap gap-2">
            <TableFormDialog mode="edit" table={table}>
              <Button variant="outline" size="sm">
                Edit
              </Button>
            </TableFormDialog>
            <InviteToTableDialog table={table}>
              <Button variant="outline" size="sm">
                Invite
              </Button>
            </InviteToTableDialog>
            {isStaff && table.status === 'active' && (
              <Button
                variant="outline"
                size="sm"
                className="text-destructive hover:bg-destructive/10"
                onClick={() => setArchiveOpen(true)}
              >
                Archive
              </Button>
            )}
          </div>
        )}

        {/* Leave button: a guest has a story here but no seat to give up */}
        {!isGMOrStaff && ownSeats.length > 0 && (
          <Button
            variant="outline"
            size="sm"
            className="text-destructive hover:bg-destructive/10"
            onClick={() => setLeaveOpen(true)}
          >
            Leave Table
          </Button>
        )}
      </div>

      {/* Stats strip */}
      <div className="flex flex-wrap gap-4">
        <div className="rounded-lg border bg-card px-4 py-3 text-center">
          <p className="text-2xl font-bold">{table.member_count}</p>
          <p className="text-xs text-muted-foreground">
            {table.member_count === 1 ? 'Member' : 'Members'}
          </p>
        </div>
        <div className="rounded-lg border bg-card px-4 py-3 text-center">
          <p className="text-2xl font-bold">{table.story_count}</p>
          <p className="text-xs text-muted-foreground">
            {table.story_count === 1 ? 'Story' : 'Stories'}
          </p>
        </div>
      </div>

      {/* Tabs — overflow-x-auto so tab bar scrolls horizontally on very narrow screens */}
      <Tabs defaultValue={isGMOrStaff ? (searchParams.get('tab') ?? 'stories') : 'stories'}>
        <div className="overflow-x-auto">
          <TabsList>
            <TabsTrigger value="stories">Stories</TabsTrigger>
            <TabsTrigger value="members">Members</TabsTrigger>
            <TabsTrigger value="bulletin">Bulletin</TabsTrigger>
            {isGMOrStaff && <TabsTrigger value="recruitment">Recruitment</TabsTrigger>}
            {isGMOrStaff && <TabsTrigger value="hooks">Hooks</TabsTrigger>}
            {isGMOrStaff && <TabsTrigger value="beings">Beings</TabsTrigger>}
          </TabsList>
        </div>

        <TabsContent value="stories" className="mt-4">
          <TableStoryRoster
            table={table}
            onRemove={
              isGMOrStaff
                ? (storyId, storyTitle) => setRemoveStory({ id: storyId, title: storyTitle })
                : undefined
            }
          />
        </TabsContent>

        <TabsContent value="members" className="mt-4">
          <TableMemberRoster
            table={table}
            onRemove={isGMOrStaff ? handleRemoveMember : undefined}
          />

          {/* TODO: "Other personas in stories I'm in": cross-reference StoryParticipation (Wave 5) */}
        </TabsContent>

        <TabsContent value="bulletin" className="mt-4">
          <TableBulletin table={table} />
        </TabsContent>

        {isGMOrStaff && (
          <TabsContent value="recruitment" className="mt-4">
            <RecruitmentTab table={table} />
          </TabsContent>
        )}

        {isGMOrStaff && (
          <TabsContent value="hooks" className="mt-4">
            <TableHooks table={table} />
          </TabsContent>
        )}

        {isGMOrStaff && (
          <TabsContent value="beings" className="mt-4">
            <TableBeings table={table} />
          </TabsContent>
        )}
      </Tabs>

      {/* Dialogs */}
      {removeMembership && (
        <RemoveFromTableDialog
          tableId={table.id}
          tableName={table.name}
          membershipId={removeMembership.id}
          personaName={removeMembership.name}
          open={removeOpen}
          onOpenChange={(next) => {
            setRemoveOpen(next);
            if (!next) setRemoveMembership(null);
          }}
        />
      )}

      {removeStory && (
        <RemoveStoryDialog
          storyId={removeStory.id}
          storyTitle={removeStory.title}
          tableName={table.name}
          onClose={() => setRemoveStory(null)}
        />
      )}

      <LeaveTableDialog
        tableId={table.id}
        tableName={table.name}
        memberships={ownSeats}
        open={leaveOpen}
        onOpenChange={setLeaveOpen}
        onLeft={() => navigate('/tables')}
      />

      <ArchiveTableDialog
        tableId={table.id}
        tableName={table.name}
        open={archiveOpen}
        onOpenChange={setArchiveOpen}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page export
// ---------------------------------------------------------------------------

export function TableDetailPage() {
  const { id } = useParams<{ id: string }>();
  const tableId = id ? parseInt(id, 10) : 0;

  if (!tableId || isNaN(tableId)) {
    return (
      <div className="container mx-auto px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        <p className="text-muted-foreground">Invalid table ID.</p>
      </div>
    );
  }

  return (
    <div className="container mx-auto px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <ErrorBoundary>
        <TableDetailInner tableId={tableId} />
      </ErrorBoundary>
    </div>
  );
}
