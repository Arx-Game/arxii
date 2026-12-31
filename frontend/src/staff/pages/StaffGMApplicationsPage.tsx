import { useState } from 'react';
import { Link } from 'react-router-dom';

import { Badge } from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { NextPrevPagination, StatusFilterBar } from '@/staff/components/listControls';
import { useGMApplicationList } from '@/staff/queries';
import type { GMApplicationStatus } from '@/staff/types';
import { StudioBreadcrumb } from '@/missions/components/StudioBreadcrumb';
import { STAFF_HOME } from '@/staff/utils';

const GM_STATUS_OPTIONS: { label: string; value: GMApplicationStatus | undefined }[] = [
  { label: 'All', value: undefined },
  { label: 'Pending', value: 'pending' },
  { label: 'Approved', value: 'approved' },
  { label: 'Denied', value: 'denied' },
  { label: 'Withdrawn', value: 'withdrawn' },
];

function gmStatusVariant(status: string): 'default' | 'secondary' | 'outline' | 'destructive' {
  switch (status) {
    case 'pending':
      return 'default';
    case 'approved':
      return 'secondary';
    case 'denied':
      return 'destructive';
    case 'withdrawn':
      return 'outline';
    default:
      return 'outline';
  }
}

export function StaffGMApplicationsPage() {
  const [statusFilter, setStatusFilter] = useState<GMApplicationStatus | undefined>(undefined);
  const [page, setPage] = useState(1);
  const { data, isLoading } = useGMApplicationList(statusFilter, page);
  const items = data?.results;

  const renderItems = () => {
    if (isLoading) {
      return <p className="text-muted-foreground">Loading...</p>;
    }
    if (!items?.length) {
      return <p className="text-muted-foreground">No GM applications found.</p>;
    }
    return (
      <>
        <div className="space-y-3">
          {items.map((item) => (
            <Link key={item.id} to={`/staff/gm-applications/${item.id}`}>
              <Card className="cursor-pointer transition-colors hover:bg-muted/50">
                <CardContent className="flex items-center justify-between py-4">
                  <div>
                    <p className="font-medium">
                      {item.application_text.length > 80
                        ? item.application_text.slice(0, 80) + '...'
                        : item.application_text}
                    </p>
                    <p className="text-sm text-muted-foreground">
                      {item.account_username} &middot;{' '}
                      {new Date(item.created_at).toLocaleDateString()}
                    </p>
                  </div>
                  <Badge variant={gmStatusVariant(item.status)}>{item.status}</Badge>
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
      <StudioBreadcrumb className="mb-2" crumbs={[STAFF_HOME, { label: 'GM Applications' }]} />
      <h1 className="mb-6 text-2xl font-bold">GM Applications</h1>

      <StatusFilterBar
        options={GM_STATUS_OPTIONS}
        value={statusFilter}
        onChange={(value) => {
          setStatusFilter(value);
          setPage(1);
        }}
      />

      {renderItems()}
    </div>
  );
}
