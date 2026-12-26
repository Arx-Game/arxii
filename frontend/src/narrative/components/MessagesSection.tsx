/**
 * Browseable history of one character's story messages.
 * Shown as a section on the character sheet page.
 */

import { useEffect, useRef, useState, type MutableRefObject } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { useMessageList } from '../queries';
import { MessageRow, MessageRowSkeleton } from './MessageRow';
import type { NarrativeCategory } from '../types';

type FilterTab = 'all' | 'unread' | NarrativeCategory;

const FILTER_TABS: { value: FilterTab; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'unread', label: 'Unread' },
  { value: 'story', label: 'Story' },
  { value: 'atmosphere', label: 'Atmosphere' },
  { value: 'visions', label: 'Visions' },
  { value: 'happenstance', label: 'Happenstance' },
  { value: 'system', label: 'System' },
  { value: 'covenant', label: 'Covenant' },
  { value: 'renown', label: 'Renown' },
  // #3412 hygiene fold-in: NarrativeCategoryEnum also carries these three —
  // the tab list had silently drifted behind the generated schema.
  { value: 'justice', label: 'Justice' },
  { value: 'weather', label: 'Weather' },
  { value: 'ability', label: 'Ability' },
];

function isNarrativeCategory(value: FilterTab): value is NarrativeCategory {
  return value !== 'all' && value !== 'unread';
}

export function MessagesSection({
  characterId,
  shownVisit,
}: {
  characterId: number;
  /** The visit already moved for. The page holds it: this section unmounts with its tab. */
  shownVisit: MutableRefObject<string | null>;
}) {
  const [activeFilter, setActiveFilter] = useState<FilterTab>('all');

  const queryParams = {
    ...(isNarrativeCategory(activeFilter) ? { category: activeFilter } : {}),
    ...(activeFilter === 'unread' ? { acknowledged: false as const } : {}),
  };

  const { data, isLoading, hasNextPage, fetchNextPage, isFetchingNextPage } = useMessageList(
    characterId,
    queryParams
  );

  // The numbers in the Hall and the header link to `#messages`, and the list is the last thing
  // on the sheet's Growth section. Each visit moves there once, when the list has its rows.
  const sectionRef = useRef<HTMLElement>(null);
  const { hash, key: visit } = useLocation();
  useEffect(() => {
    if (hash !== '#messages' || isLoading || shownVisit.current === visit) return;
    shownVisit.current = visit;
    sectionRef.current?.scrollIntoView({ block: 'start' });
  }, [hash, visit, isLoading, shownVisit]);

  const handleFilterChange = (value: string) => {
    setActiveFilter(value as FilterTab);
  };

  const results = data?.pages.flatMap((page) => page.results) ?? [];
  const totalCount = data?.pages[0]?.count ?? 0;

  const renderMessages = () => {
    if (isLoading) {
      return (
        <div className="space-y-2">
          {Array.from({ length: 3 }).map((_, i) => (
            <MessageRowSkeleton key={i} />
          ))}
        </div>
      );
    }
    if (results.length === 0) {
      return <p className="py-8 text-center text-muted-foreground">No messages yet.</p>;
    }
    return (
      <div className="space-y-2">
        {results.map((delivery) => (
          <MessageRow key={delivery.id} delivery={delivery} />
        ))}
        {hasNextPage && (
          <div className="mt-4 flex justify-center">
            <Button variant="outline" disabled={isFetchingNextPage} onClick={() => fetchNextPage()}>
              Load more ({totalCount - results.length})
            </Button>
          </div>
        )}
      </div>
    );
  };

  return (
    <section ref={sectionRef} aria-labelledby="messages-section-heading">
      <div className="mb-4 flex items-center justify-between">
        <h2 id="messages-section-heading" className="refsheet-heading">
          Messages
        </h2>
        <Link
          to="/narrative/mute-settings"
          className="text-sm text-muted-foreground hover:text-foreground"
          data-testid="manage-mutes-link"
        >
          Manage muted stories
        </Link>
      </div>

      <Tabs value={activeFilter} onValueChange={handleFilterChange} className="w-full">
        <TabsList className="mb-4 flex h-auto flex-wrap gap-1">
          {FILTER_TABS.map((tab) => (
            <TabsTrigger key={tab.value} value={tab.value} className="text-xs">
              {tab.label}
            </TabsTrigger>
          ))}
        </TabsList>

        {FILTER_TABS.map((tab) => (
          <TabsContent key={tab.value} value={tab.value}>
            {renderMessages()}
          </TabsContent>
        ))}
      </Tabs>
    </section>
  );
}
