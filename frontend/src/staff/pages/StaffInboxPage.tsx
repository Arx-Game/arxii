import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { InboxItemLink } from '@/staff/components/InboxItemLink';
import { StaffCrumbs } from '@/staff/components/StaffCrumbs';
import { useStaffInbox } from '@/staff/queries';
import type { InboxItem, SubmissionCategory } from '@/staff/types';
import { STAFF_HOME, detailPath, opensInAdmin } from '@/staff/utils';

interface CategoryOption {
  label: string;
  /** The tag on one item's row. */
  singular: string;
  value: SubmissionCategory;
  color: string;
  /** The page listing every item of this kind, closed ones included. */
  listPath?: string;
}

const CATEGORY_OPTIONS: CategoryOption[] = [
  {
    label: 'Feedback',
    singular: 'Feedback',
    value: 'player_feedback',
    color: 'bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200',
    listPath: '/staff/feedback',
  },
  {
    label: 'Bug Reports',
    singular: 'Bug Report',
    value: 'bug_report',
    color: 'bg-amber-100 text-amber-800 dark:bg-amber-900 dark:text-amber-200',
    listPath: '/staff/bug-reports',
  },
  {
    label: 'Player Reports',
    singular: 'Player Report',
    value: 'player_report',
    color: 'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200',
    listPath: '/staff/player-reports',
  },
  {
    label: 'Applications',
    singular: 'Application',
    value: 'character_application',
    color: 'bg-teal-100 text-teal-800 dark:bg-teal-900 dark:text-teal-200',
    listPath: '/staff/roster-applications',
  },
  {
    label: 'GM Applications',
    singular: 'GM Application',
    value: 'gm_application',
    color: 'bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200',
    listPath: '/staff/gm-applications',
  },
  {
    label: 'System Errors',
    singular: 'System Error',
    value: 'system_error',
    color: 'bg-rose-100 text-rose-800 dark:bg-rose-900 dark:text-rose-200',
    listPath: '/staff/system-errors',
  },
  {
    label: 'Petitions',
    singular: 'Petition',
    value: 'petition',
    color: 'bg-orange-100 text-orange-800 dark:bg-orange-900 dark:text-orange-200',
  },
  {
    label: 'Catalog Suggestions',
    singular: 'Catalog Suggestion',
    value: 'catalog_suggestion',
    color: 'bg-indigo-100 text-indigo-800 dark:bg-indigo-900 dark:text-indigo-200',
    listPath: '/admin/arxii/catalogsuggestion/',
  },
  {
    label: 'Check Proposals',
    singular: 'Check Proposal',
    value: 'check_proposal',
    color: 'bg-lime-100 text-lime-800 dark:bg-lime-900 dark:text-lime-200',
  },
];

const CATEGORY_PARAM = 'category';

function findCategory(value: string | null): CategoryOption | undefined {
  return CATEGORY_OPTIONS.find((c) => c.value === value);
}

function timeAgo(dateString: string): string {
  const now = new Date();
  const date = new Date(dateString);
  const seconds = Math.floor((now.getTime() - date.getTime()) / 1000);
  if (seconds < 60) return 'just now';
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

function countTone(selected: boolean, count: number): string {
  if (selected) return '';
  return count === 0 ? 'text-muted-foreground/60' : 'text-muted-foreground';
}

function CategoryButton({
  label,
  count,
  selected,
  onClick,
}: {
  label: string;
  count: number | undefined;
  selected: boolean;
  onClick: () => void;
}) {
  return (
    <Button
      variant={selected ? 'default' : 'outline'}
      size="sm"
      aria-pressed={selected}
      onClick={onClick}
      className="gap-1.5"
    >
      {label}
      {count !== undefined && ' '}
      {count !== undefined && (
        <span className={`tabular-nums ${countTone(selected, count)}`}>{count}</span>
      )}
    </Button>
  );
}

function FullListLink({ path }: { path: string }) {
  const className = 'text-sm text-muted-foreground hover:text-foreground hover:underline';
  if (opensInAdmin(path)) {
    return (
      <a href={path} className={className}>
        Full list →
      </a>
    );
  }
  return (
    <Link to={path} className={className}>
      Full list →
    </Link>
  );
}

function InboxRow({ item }: { item: InboxItem }) {
  const category = findCategory(item.source_type);
  const opens = detailPath(item) !== null;
  return (
    <InboxItemLink item={item} className="block">
      <Card className={opens ? 'cursor-pointer transition-colors hover:bg-muted/50' : ''}>
        <CardContent className="flex items-center gap-3 py-4">
          <span
            className={`inline-flex shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${category?.color ?? ''}`}
          >
            {category?.singular ?? item.source_type}
          </span>
          <div className="min-w-0">
            <p className="truncate font-medium">{item.title}</p>
            <p className="text-sm text-muted-foreground">
              {item.reporter_summary} &middot; {timeAgo(item.created_at)}
              {item.sender_context && (
                <span className="ml-2 text-xs">
                  kudos {item.sender_context.kudos_total} &middot; actioned{' '}
                  {item.sender_context.actioned_count} &middot; dismissed{' '}
                  {item.sender_context.dismissed_count}
                  {item.sender_context.is_ignored && (
                    <span className="ml-1 font-semibold text-destructive">ignored</span>
                  )}
                </span>
              )}
            </p>
          </div>
        </CardContent>
      </Card>
    </InboxItemLink>
  );
}

export function StaffInboxPage() {
  // The chosen category lives in the address, so Back from an item returns to it
  // and a link to the inbox can open on one kind.
  const [searchParams, setSearchParams] = useSearchParams();
  const selected = findCategory(searchParams.get(CATEGORY_PARAM));
  const [page, setPage] = useState(1);
  const [includeIgnored, setIncludeIgnored] = useState(false);
  const [kudosSort, setKudosSort] = useState(false);

  const { data, isLoading, isPlaceholderData } = useStaffInbox(
    selected ? [selected.value] : undefined,
    page,
    includeIgnored
  );
  const counts = data?.category_counts;
  const total = counts ? Object.values(counts).reduce((sum, n) => sum + n, 0) : undefined;

  // Only petitions carry a sender's record, so the sender controls show only
  // while petitions are in view.
  const petitionsInView = !selected || selected.value === 'petition';

  // Kudos sort (#2288): senders with a real contribution record float to the
  // top of the current page; items without sender context keep recency order.
  const items =
    kudosSort && petitionsInView
      ? [...(data?.results ?? [])].sort(
          (a, b) => (b.sender_context?.kudos_total ?? -1) - (a.sender_context?.kudos_total ?? -1)
        )
      : (data?.results ?? []);

  function choose(category: SubmissionCategory | null) {
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (category) next.set(CATEGORY_PARAM, category);
        else next.delete(CATEGORY_PARAM);
        return next;
      },
      { replace: true }
    );
    setPage(1);
  }

  const renderItems = () => {
    if (isLoading) {
      return <p className="text-muted-foreground">Loading...</p>;
    }
    if (!items.length) {
      return (
        <p className="text-muted-foreground">
          {selected ? `No open ${selected.label.toLowerCase()}.` : 'No open items.'}
        </p>
      );
    }
    return (
      <>
        <div className={`space-y-3 ${isPlaceholderData ? 'opacity-60' : ''}`}>
          {items.map((item) => (
            <InboxRow key={`${item.source_type}-${item.source_pk}`} item={item} />
          ))}
        </div>

        {data && data.num_pages > 1 && (
          <div className="mt-6 flex items-center justify-center gap-4">
            <Button
              variant="outline"
              size="sm"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
            >
              Previous
            </Button>
            <span className="text-sm text-muted-foreground">
              Page {data.current_page} of {data.num_pages}
            </span>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= data.num_pages}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </Button>
          </div>
        )}
      </>
    );
  };

  return (
    <div className="container mx-auto max-w-6xl px-4 py-8">
      <StaffCrumbs trail={[STAFF_HOME]} current="Inbox" />
      <h1 className="mb-6 text-2xl font-bold">Staff Inbox</h1>

      <div role="group" aria-label="Category" className="mb-3 flex flex-wrap gap-2">
        <CategoryButton
          label="All"
          count={total}
          selected={!selected}
          onClick={() => choose(null)}
        />
        {CATEGORY_OPTIONS.map((opt) => (
          <CategoryButton
            key={opt.value}
            label={opt.label}
            count={counts?.[opt.value]}
            selected={selected?.value === opt.value}
            onClick={() => choose(opt.value)}
          />
        ))}
      </div>

      <div className="mb-6 flex min-h-8 flex-wrap items-center gap-2">
        {petitionsInView && (
          <>
            <Button
              variant={kudosSort ? 'secondary' : 'ghost'}
              size="sm"
              aria-pressed={kudosSort}
              onClick={() => setKudosSort((v) => !v)}
            >
              Sort by sender kudos
            </Button>
            <Button
              variant={includeIgnored ? 'secondary' : 'ghost'}
              size="sm"
              aria-pressed={includeIgnored}
              onClick={() => {
                setIncludeIgnored((v) => !v);
                setPage(1);
              }}
            >
              Show ignored senders
            </Button>
          </>
        )}
        {selected?.listPath && (
          <span className="ml-auto">
            <FullListLink path={selected.listPath} />
          </span>
        )}
      </div>

      {renderItems()}
    </div>
  );
}
