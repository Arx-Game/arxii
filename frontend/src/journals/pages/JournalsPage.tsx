/**
 * The Reading Room — `/journals` (#3941).
 *
 * One route, four screens, no rail: a centred stream of writing, newest first.
 * `?writer=<sheetId>` is one writer's journal, `?mine=1` is your own, and
 * everything else is the stream. Search drops down beside Write with the index
 * under it; closing it always returns you to the stream, because Search is a
 * panel and never a mode.
 *
 * The visit mark is stamped exactly once per visit: the stream asks
 * `useJournalEntries` for it, and the hook puts it on its first fetch and on no
 * later one, so "since your last visit" keeps meaning the last visit rather than
 * the last thing the reader clicked.
 *
 * Interface copy here is plain and short by ruling: no help text, no
 * explanation of what a white or a black journal is. The page is furniture;
 * the writing is the point.
 */
import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';
import { useAppSelector } from '@/store/hooks';

import type { JournalEntryListFilters, JournalEntrySummary } from '../api';
import { QUIET_BUTTON_CLASS, PRIMARY_BUTTON_CLASS } from '../fieldClasses';
import { useJournalEntries, useMyJournalEntries } from '../queries';
import { subjectsOf, type AboutSubject } from '../rows';
import { JournalDesk } from '../components/JournalDesk';
import { JournalRow, type RowViewer } from '../components/JournalRow';
import { SearchPanel } from '../components/SearchPanel';
import { WriterPlate, type WriterFilter } from '../components/WriterPlate';
import { YourJournalHeader } from '../components/YourJournalHeader';
import '../journals.css';

interface StreamProps {
  rows: JournalEntrySummary[];
  viewer: RowViewer;
  openId: number | null;
  onToggleRow: (id: number) => void;
  isLoading: boolean;
}

/** The stream itself: the rows, and what to say when there are none. */
function Stream({ rows, viewer, openId, onToggleRow, isLoading }: StreamProps) {
  if (isLoading) {
    return <p className="jr-sans text-[.875rem] text-muted-foreground">Loading…</p>;
  }
  if (rows.length === 0) {
    return <p className="jr-sans text-[.875rem] text-muted-foreground">No entries yet.</p>;
  }
  return (
    <div>
      {rows.map((row) => (
        <JournalRow
          key={row.id}
          entry={row}
          open={openId === row.id}
          onToggle={() => onToggleRow(row.id)}
          viewer={viewer}
        />
      ))}
    </div>
  );
}

function Pages({
  page,
  hasPrevious,
  hasNext,
  onPage,
}: {
  page: number;
  hasPrevious: boolean;
  hasNext: boolean;
  onPage: (page: number) => void;
}) {
  if (!hasPrevious && !hasNext) return null;
  return (
    <div className="jr-sans flex items-center gap-3 border-t pt-4 text-[.8125rem]">
      <button
        type="button"
        className={QUIET_BUTTON_CLASS}
        disabled={!hasPrevious}
        onClick={() => onPage(page - 1)}
      >
        Newer entries
      </button>
      <span className="text-muted-foreground">Page {page}</span>
      <button
        type="button"
        className={QUIET_BUTTON_CLASS}
        disabled={!hasNext}
        onClick={() => onPage(page + 1)}
      >
        Older entries
      </button>
    </div>
  );
}

function scrollEntryIntoView(id: number) {
  const element = document.querySelector(`[data-entry-id="${id}"]`);
  element?.scrollIntoView?.({ block: 'start', behavior: 'smooth' });
}

/** What the stream looked like when the reader arrived, kept from the first response. */
interface LastVisit {
  /** The mark as it stood before this visit advanced it; null on a first visit. */
  at: string | null;
  /** How many entries were newer than that mark. */
  count: number;
}

interface BodyProps {
  viewer: RowViewer;
  openId: number | null;
  onOpenRow: (id: number | null) => void;
}

/** Screen 1 — everything the reader may see, newest first, with Search over it. */
function StreamBody({
  viewer,
  openId,
  onOpenRow,
  searchOpen,
  onCloseSearch,
}: BodyProps & { searchOpen: boolean; onCloseSearch: () => void }) {
  const [filters, setFilters] = useState<JournalEntryListFilters>({});
  const [page, setPage] = useState(1);
  const [lastVisit, setLastVisit] = useState<LastVisit | null>(null);
  // `mark_visit` stays out of these filters, and so out of the query key: the hook
  // stamps the mark on its first fetch and never again.
  const query = useJournalEntries({ ...filters, page }, true);

  const rows = query.data?.results ?? [];

  // The reader's previous visit is only knowable from the FIRST response: that request
  // moved the mark to now, so every response after it reports a mark of a moment ago and
  // a count of nothing. Held here, so pressing "Since last visit" three filters
  // later still means the visit before this one.
  const data = query.data;
  useEffect(() => {
    if (lastVisit !== null || data === undefined) return;
    setLastVisit({ at: data.visited_at ?? null, count: data.since_visit_count ?? 0 });
  }, [data, lastVisit]);

  return (
    <>
      <SearchPanel
        open={searchOpen}
        filters={filters}
        onFiltersChange={(next) => {
          setFilters(next);
          setPage(1);
        }}
        rows={rows}
        onOpenEntry={(id) => {
          onCloseSearch();
          onOpenRow(id);
          scrollEntryIntoView(id);
        }}
        isStaff={viewer.isStaff}
        sinceVisitCount={lastVisit?.count ?? 0}
        visitedAt={lastVisit?.at ?? null}
        totalCount={query.data?.count}
      />
      <Stream
        rows={rows}
        viewer={viewer}
        openId={openId}
        onToggleRow={(id) => onOpenRow(openId === id ? null : id)}
        isLoading={query.isLoading}
      />
      <Pages
        page={page}
        hasPrevious={!!query.data?.previous}
        hasNext={!!query.data?.next}
        onPage={setPage}
      />
    </>
  );
}

/**
 * What the writer's three pills ask for: one face while reading what they wrote
 * about it, the writer while reading what was written about them, and nothing at
 * all for their whole journal.
 */
function aboutFilter(
  filter: WriterFilter,
  writerId: number
): Pick<JournalEntryListFilters, 'about' | 'about_persona'> {
  if (filter.kind === 'about') return { about_persona: filter.aboutId };
  if (filter.kind === 'reverse') return { about: writerId };
  return {};
}

/** Screen 2 — one writer, under their plate, cut three ways. */
function WriterBody({ writerId, viewer, openId, onOpenRow }: BodyProps & { writerId: number }) {
  const [filter, setFilter] = useState<WriterFilter>({ kind: 'all' });
  const [page, setPage] = useState(1);
  const [subjects, setSubjects] = useState<AboutSubject[]>([]);

  const reverse = filter.kind === 'reverse';
  const query = useJournalEntries({
    author: reverse ? undefined : writerId,
    ...aboutFilter(filter, writerId),
    page,
  });

  // The "Written about them" pill's count is the reverse cut's total, which the
  // unfiltered fetch above never carries (that one is the writer's OWN entries,
  // never what others wrote about them) — so it gets its own one-row probe.
  const reverseCountQuery = useJournalEntries({ about: writerId, page_size: 1 });

  const rows = useMemo(() => query.data?.results ?? [], [query.data]);
  const fresh = useMemo(() => subjectsOf(rows), [rows]);

  // The About pills describe the writer, not the cut currently being read, so
  // they are remembered from the unfiltered view rather than recomputed from a
  // page that has already been narrowed to one subject.
  useEffect(() => {
    if (filter.kind === 'all' && fresh.length > 0) setSubjects(fresh);
  }, [filter.kind, fresh]);

  const name =
    rows.find((row) => row.author === writerId)?.author_name ??
    rows.find((row) => row.about === writerId)?.about_name ??
    null;

  return (
    <>
      <WriterPlate
        writerId={writerId}
        name={name}
        counts={{
          entries: query.data?.count ?? 0,
          // Only this page's rows can be counted, so the black tally is shown only when
          // the page IS the whole journal. Otherwise it would read as a total and be one.
          black:
            query.data !== undefined && query.data.count === rows.length
              ? rows.filter((row) => !row.is_public && !row.revealed_at).length
              : null,
        }}
        subjects={subjects}
        filter={filter}
        onFilter={(next) => {
          setFilter(next);
          setPage(1);
        }}
        reverseCount={reverseCountQuery.data?.count}
      />
      <Stream
        rows={rows}
        viewer={viewer}
        openId={openId}
        onToggleRow={(id) => onOpenRow(openId === id ? null : id)}
        isLoading={query.isLoading}
      />
      <Pages
        page={page}
        hasPrevious={!!query.data?.previous}
        hasNext={!!query.data?.next}
        onPage={setPage}
      />
    </>
  );
}

/** Screen 4 — your own, white and black together. */
function MineBody({ viewer, openId, onOpenRow }: BodyProps) {
  const [page, setPage] = useState(1);
  const query = useMyJournalEntries(page);
  const rows = query.data?.results ?? [];

  return (
    <>
      <Stream
        rows={rows}
        viewer={viewer}
        openId={openId}
        onToggleRow={(id) => onOpenRow(openId === id ? null : id)}
        isLoading={query.isLoading}
      />
      <Pages
        page={page}
        hasPrevious={!!query.data?.previous}
        hasNext={!!query.data?.next}
        onPage={setPage}
      />
    </>
  );
}

export function JournalsPage() {
  const [searchParams] = useSearchParams();
  const identity = useBrowsingIdentity();
  const isStaff = useAppSelector((state) => state.auth.account?.is_staff) ?? false;
  const [searchOpen, setSearchOpen] = useState(false);
  const [deskOpen, setDeskOpen] = useState(false);
  const [openId, setOpenId] = useState<number | null>(null);

  const mine = searchParams.get('mine') === '1';
  const writerParam = searchParams.get('writer');
  const writerId = writerParam ? Number(writerParam) : null;
  const docked = identity.entry !== null;

  const viewer: RowViewer = useMemo(
    () => ({
      sheetId: identity.entry?.character_id ?? null,
      // The face the player is wearing (#981), never the PRIMARY persona directly.
      personaId: identity.entry?.active_persona_id ?? identity.entry?.primary_persona_id ?? null,
      isStaff,
    }),
    [identity.entry, isStaff]
  );

  const body = () => {
    if (mine) {
      return <MineBody viewer={viewer} openId={openId} onOpenRow={setOpenId} />;
    }
    if (writerId !== null && !Number.isNaN(writerId)) {
      // Keyed by writer: another writer's journal starts on all their entries, page one.
      return (
        <WriterBody
          key={writerId}
          writerId={writerId}
          viewer={viewer}
          openId={openId}
          onOpenRow={setOpenId}
        />
      );
    }
    return (
      <StreamBody
        viewer={viewer}
        openId={openId}
        onOpenRow={setOpenId}
        searchOpen={searchOpen}
        onCloseSearch={() => setSearchOpen(false)}
      />
    );
  };

  const onStream = !mine && (writerId === null || Number.isNaN(writerId));
  // Screen 2's plate stands as its own header (demo screen 2 never shows a page-level
  // heading or the Search/Write/Own journal row above it), so the writer view renders
  // no `<header>` at all — same treatment `mine` already gets via `YourJournalHeader`.
  const isWriterView = writerId !== null && !Number.isNaN(writerId);

  const header = (() => {
    if (isWriterView) return null;
    if (mine) {
      return (
        <header className="mb-4">
          <YourJournalHeader
            name={identity.name ?? ''}
            onWrite={docked ? () => setDeskOpen((previous) => !previous) : undefined}
          />
        </header>
      );
    }
    return (
      <header className="mb-4 flex flex-wrap items-baseline justify-between gap-4">
        <h1 className="m-0 font-serif text-[1.6rem] font-semibold">Journals</h1>
        <div className="flex flex-wrap items-center gap-2">
          {onStream ? (
            <button
              type="button"
              className={QUIET_BUTTON_CLASS}
              aria-expanded={searchOpen}
              aria-controls="journal-search"
              onClick={() => setSearchOpen((previous) => !previous)}
            >
              Search
            </button>
          ) : null}
          {docked ? (
            <button
              type="button"
              className={PRIMARY_BUTTON_CLASS}
              onClick={() => setDeskOpen((previous) => !previous)}
            >
              Write
            </button>
          ) : null}
          {docked ? (
            <Link to="/journals?mine=1" className={`${PRIMARY_BUTTON_CLASS} no-underline`}>
              Own journal
            </Link>
          ) : null}
        </div>
      </header>
    );
  })();

  return (
    <div className="journals min-h-screen px-4 py-8">
      <div className="mx-auto max-w-[54rem]">
        {header}

        {deskOpen && docked ? (
          <JournalDesk onPosted={() => setDeskOpen(false)} onDiscard={() => setDeskOpen(false)} />
        ) : null}

        {body()}
      </div>
    </div>
  );
}
