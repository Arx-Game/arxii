/**
 * IndexRail (#3477 Task 4) — the Atlas's persistent scoped index: a
 * lazy-expand area tree that unfolds to where the viewer is, #6085 (mirrors `AreaTreePanel`'s expand-on-demand pattern —
 * roots up front, a node's children only once expanded), an "Unpublished
 * rooms" jump list, Pinned bookmarks, and Recent visits.
 *
 * The warrant scope blurb is copy-only in this task: the read API
 * (`world.areas.builder_views`) is still `IsAdminUser`-gated, so a non-staff
 * GM can't call it at all yet — actual GM-subtree read-scoping needs a
 * backend change outside this task's file list. `is_staff`/`is_gm` only pick
 * which sentence is shown here.
 *
 * "Unpublished rooms" is scoped to the CURRENTLY OPEN area's own direct rooms
 * (from the same `useAreaManagerQuery` the open `AreaPage` already fetches —
 * react-query dedups the request), not the whole warrant: `WorldBuilderArea`
 * carries no unpublished-room rollup, and computing one across an arbitrary
 * subtree would mean fetching every area's manager payload up front. A true
 * cross-area rollup needs a backend aggregate this task doesn't add.
 *
 * The rail's chrome is a single `Plate` (fix round 1) rather than a hand-rolled
 * bordered `<aside>`; section titles and inline level/status tags are all
 * `PlateHead` (as a heading for section titles, as an inline `span` — sized
 * down — for per-row tags) instead of four independently hand-rolled
 * uppercase/tracked/muted label recipes.
 */
import { useEffect, useRef, useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';

import { Plate, PlateHead } from '@/components/folio';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';
import { useAccount } from '@/store/hooks';

import {
  useAreaManagerQuery,
  useRegionMapsQuery,
  useUnfiledRoomsQuery,
  useWorldBuilderAction,
  useWorldBuilderAreasQuery,
} from '../queries';
import { useWorldBuilderActor } from '../useWorldBuilderActor';
import type { WorldBuilderArea, WorldBuilderGrant, WorldBuilderRoom } from '../types';
import { AREA_LEVELS } from '../types';
import { areaViewKind, BUILDING_LEVEL, childLevelOf, CONTINENT_LEVEL } from './constants';
import type { AtlasHistoryEntry, AtlasPlace, AtlasView } from './useAtlasState';

const NOWHERE: AtlasPlace = { areaIds: [], roomId: null };

/**
 * Brings a row into sight when the viewer gets there. It scrolls the rail and nothing else:
 * on a phone the rail sits above the map, and the page must not jump back up to it.
 */
function useShowInRail<T extends HTMLElement>(here: boolean) {
  const row = useRef<T>(null);
  useEffect(() => {
    const rail = row.current?.closest('[data-rail]');
    if (!here || !row.current || !rail) return;
    const box = row.current.getBoundingClientRect();
    const within = rail.getBoundingClientRect();
    if (box.top >= within.top && box.bottom <= within.bottom) return;
    rail.scrollTop += box.top - within.top - within.height / 2;
  }, [here]);
  return row;
}

export interface IndexRailProps {
  current: AtlasView | null;
  /** Where the viewer is: the tree unfolds down to it, and its row is marked. */
  place?: AtlasPlace;
  onSelect: (view: AtlasView, name: string) => void;
  pinned: AtlasHistoryEntry[];
  recents: AtlasHistoryEntry[];
  /** The caller's grants (#3534) — non-staff only; budgets render as used/total. */
  grants?: WorldBuilderGrant[];
}

export function IndexRail({
  current,
  place = NOWHERE,
  onSelect,
  pinned,
  recents,
  grants = [],
}: IndexRailProps) {
  const account = useAccount();
  const { data: rootsPage, isLoading } = useWorldBuilderAreasQuery({ hasParent: false });
  const roots = rootsPage?.results ?? [];

  const renderAccount = () => {
    if (account?.is_staff) {
      return 'Staff warrant: every area.';
    }
    if (account?.is_gm) {
      return "Your GM warrant roots at the areas you've been granted.";
    }
    return 'Read-only.';
  };

  return (
    <aside className="h-full" aria-label="Territory" data-testid="index-rail">
      <Plate className="flex h-full flex-col overflow-y-auto rounded-none" data-rail>
        <div className="border-b p-4">
          <h1 className="theme-heading text-base font-semibold">The Atlas</h1>
          <p
            className="mt-1 font-serif text-xs italic text-muted-foreground"
            data-testid="index-scope"
          >
            {renderAccount()}
          </p>
        </div>

        {grants.length > 0 && (
          <div className="border-b px-4 py-2" data-testid="index-warrant">
            {grants.map((grant) => (
              <button
                key={grant.area_id}
                type="button"
                className="block w-full text-left text-xs hover:text-primary"
                onClick={() =>
                  onSelect(
                    { kind: areaViewKind(grant.area_level), id: grant.area_id },
                    grant.area_name
                  )
                }
              >
                <span className="theme-heading">{grant.area_name}</span>
                <span className="ml-1 font-serif italic text-muted-foreground">
                  {grant.room_budget != null
                    ? `${grant.rooms_used} of ${grant.room_budget} rooms`
                    : `${grant.rooms_used} rooms, uncounted`}
                </span>
              </button>
            ))}
          </div>
        )}

        <div className="flex-1 py-2" data-testid="index-tree">
          {isLoading && <p className="px-4 text-xs text-muted-foreground">Loading…</p>}
          {roots.map((area) => (
            <TreeNode key={area.id} area={area} depth={0} place={place} onSelect={onSelect} />
          ))}
        </div>

        <UnpublishedJump current={current} onSelect={onSelect} />
        <UnfiledRooms current={current} onSelect={onSelect} />
        <MapsSection current={current} onSelect={onSelect} isStaff={Boolean(account?.is_staff)} />
        <IndexSection
          title="Pinned"
          testId="index-pinned"
          entries={pinned}
          onSelect={onSelect}
          empty="Nothing pinned yet."
        />
        <IndexSection
          title="Recent"
          testId="index-recent"
          entries={recents}
          onSelect={onSelect}
          empty="Nothing visited yet."
        />
      </Plate>
    </aside>
  );
}

interface TreeNodeProps {
  area: WorldBuilderArea;
  depth: number;
  place: AtlasPlace;
  onSelect: (view: AtlasView, name: string) => void;
}

function TreeNode({ area, depth, place, onSelect }: TreeNodeProps) {
  const [expanded, setExpanded] = useState(false);
  // Unfolds again only when the viewer goes somewhere, so a branch folded by hand stays folded.
  useEffect(() => {
    const at = place.areaIds.indexOf(area.id);
    if (at >= 0 && (at < place.areaIds.length - 1 || place.roomId != null)) setExpanded(true);
  }, [area.id, place]);
  const isLeaf = area.level === BUILDING_LEVEL;
  const { data: childAreasPage, isLoading: childrenLoading } = useWorldBuilderAreasQuery(
    { parent: area.id },
    expanded && !isLeaf
  );
  // Rooms sit at any level (a city square is a direct room of the city), so the
  // manager is read for every expanded node, not only buildings (2026-09-09).
  const { data: manager, isLoading: managerLoading } = useAreaManagerQuery(
    expanded ? area.id : null
  );
  const childAreas = childAreasPage?.results ?? [];
  const rooms = manager?.rooms ?? [];
  const nothingHere =
    expanded &&
    !childrenLoading &&
    !managerLoading &&
    childAreas.length === 0 &&
    rooms.length === 0;
  const childLevelLabel = isLeaf
    ? 'room'
    : (
        AREA_LEVELS.find((choice) => choice.value === childLevelOf(area.level))?.label ?? 'area'
      ).toLowerCase();
  const isCurrent = place.roomId == null && place.areaIds.at(-1) === area.id;
  const row = useShowInRail<HTMLDivElement>(isCurrent);

  return (
    <div>
      <div
        ref={row}
        className={cn(
          'flex items-center gap-1 border-l-2 border-transparent py-1 pr-2',
          isCurrent && 'border-l-primary bg-background'
        )}
        style={{ paddingLeft: 8 + depth * 14 }}
      >
        <button
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          className="flex h-4 w-4 shrink-0 items-center justify-center text-muted-foreground"
          aria-label={expanded ? `Collapse ${area.name}` : `Expand ${area.name}`}
          data-testid={`index-expand-${area.id}`}
        >
          {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
        </button>
        <button
          type="button"
          className="flex-1 truncate text-left text-sm"
          onClick={() => onSelect({ kind: areaViewKind(area.level), id: area.id }, area.name)}
          aria-current={isCurrent ? 'location' : undefined}
          data-testid="index-area-node"
          data-area-id={area.id}
        >
          {area.name}
          <PlateHead as="span" className="ml-1.5">
            {area.level_display}
          </PlateHead>
        </button>
      </div>
      {expanded && (
        <div>
          {nothingHere && (
            <p
              className="py-0.5 pr-2 font-serif text-xs italic text-muted-foreground"
              style={{ paddingLeft: 8 + (depth + 1) * 14 }}
              data-testid="index-empty-node"
            >
              nothing here yet: plan a square on {area.name}&apos;s map to add a {childLevelLabel}
              {isLeaf ? '' : ' or a room'}
            </p>
          )}
          {childAreas.map((child) => (
            <TreeNode
              key={child.id}
              area={child}
              depth={depth + 1}
              place={place}
              onSelect={onSelect}
            />
          ))}
          {rooms.map((room) => (
            <TreeRoom
              key={room.id}
              room={room}
              depth={depth + 1}
              here={room.id === place.roomId}
              onSelect={onSelect}
            />
          ))}
        </div>
      )}
    </div>
  );
}

interface TreeRoomProps {
  room: WorldBuilderRoom;
  depth: number;
  here: boolean;
  onSelect: (view: AtlasView, name: string) => void;
}

function TreeRoom({ room, depth, here, onSelect }: TreeRoomProps) {
  const row = useShowInRail<HTMLButtonElement>(here);
  return (
    <button
      ref={row}
      type="button"
      className={cn(
        'flex w-full items-center gap-1.5 border-l-2 border-transparent py-0.5 pr-2 text-left text-sm text-muted-foreground hover:text-foreground',
        here && 'border-l-primary bg-background text-foreground'
      )}
      style={{ paddingLeft: 8 + depth * 14 }}
      onClick={() => onSelect({ kind: 'roomdoc', id: room.id }, room.name)}
      aria-current={here ? 'location' : undefined}
      data-testid="index-room-node"
    >
      <span className="truncate">{room.name}</span>
      {!room.published_at && (
        <PlateHead
          as="span"
          className="text-[0.6rem] tracking-wide"
          data-testid="index-room-unpublished"
        >
          unpublished
        </PlateHead>
      )}
    </button>
  );
}

interface UnpublishedJumpProps {
  current: AtlasView | null;
  onSelect: (view: AtlasView, name: string) => void;
}

function UnpublishedJump({ current, onSelect }: UnpublishedJumpProps) {
  const areaId =
    current && (current.kind === 'area' || current.kind === 'roomgrid') ? current.id : null;
  const { data: manager } = useAreaManagerQuery(areaId);
  const unpublished = (manager?.rooms ?? []).filter((room) => !room.published_at);

  if (areaId == null || unpublished.length === 0) return null;

  return (
    <div className="border-t px-2 py-2" data-testid="index-unpublished">
      <PlateHead as="div" className="px-2">
        Unpublished rooms — {unpublished.length}
      </PlateHead>
      {unpublished.map((room) => (
        <button
          key={room.id}
          type="button"
          className="block w-full truncate px-2 py-1 text-left text-sm hover:bg-accent"
          onClick={() => onSelect({ kind: 'roomdoc', id: room.id }, room.name)}
          data-testid="index-unpublished-room"
        >
          {room.name}
        </button>
      ))}
    </div>
  );
}

interface UnfiledRoomsProps {
  current: AtlasView | null;
  onSelect: (view: AtlasView, name: string) => void;
}

/**
 * Rooms that belong to no area (#3860): Limbo, and anything minted outside the
 * builder. They sit on no grid, so this is how a staffer reaches one without
 * knowing to search. Staff only (a warrant covers areas, never an area-less
 * room), and absent when there are none.
 */
function UnfiledRooms({ current, onSelect }: UnfiledRoomsProps) {
  const account = useAccount();
  const isStaff = Boolean(account?.is_staff);
  const { data: rooms } = useUnfiledRoomsQuery(isStaff);
  if (!isStaff || !rooms || rooms.length === 0) return null;

  return (
    <div className="border-t px-2 py-2" data-testid="index-unfiled">
      <PlateHead as="div" className="px-2">
        Unfiled rooms — {rooms.length}
      </PlateHead>
      {rooms.map((room) => (
        <button
          key={room.id}
          type="button"
          className={cn(
            'block w-full truncate px-2 py-1 text-left text-sm hover:bg-accent',
            current?.kind === 'roomdoc' && current.id === room.id && 'bg-background'
          )}
          onClick={() => onSelect({ kind: 'roomdoc', id: room.id }, room.name)}
          data-testid="index-unfiled-room"
        >
          {room.name}
        </button>
      ))}
    </div>
  );
}

interface IndexSectionProps {
  title: string;
  testId: string;
  entries: AtlasHistoryEntry[];
  onSelect: (view: AtlasView, name: string) => void;
  empty: string;
}

function IndexSection({ title, testId, entries, onSelect, empty }: IndexSectionProps) {
  return (
    <div className="border-t px-2 py-2" data-testid={testId}>
      <PlateHead as="div" className="px-2">
        {title}
      </PlateHead>
      {entries.length === 0 && (
        <p className="px-2 py-1 font-serif text-xs italic text-muted-foreground">{empty}</p>
      )}
      {entries.map((entry) => (
        <button
          key={`${entry.kind}-${entry.id}`}
          type="button"
          className="block w-full truncate px-2 py-1 text-left text-sm hover:bg-accent"
          onClick={() => onSelect(entry, entry.name)}
        >
          {entry.name}
        </button>
      ))}
    </div>
  );
}

interface MapsSectionProps {
  current: AtlasView | null;
  onSelect: (view: AtlasView, name: string) => void;
  isStaff: boolean;
}

/** The continent choice on the New region form: a new rung by the region's name, an
 * existing continent's id, or none. */
const NEW_CONTINENT = 'new';

/** The world map's regions (#4242), and a form to place a new one. Staff only. */
function MapsSection({ current, onSelect, isStaff }: MapsSectionProps) {
  const { data: regions } = useRegionMapsQuery(isStaff);
  const { data: rootsPage } = useWorldBuilderAreasQuery({ hasParent: false }, isStaff);
  const continents = (rootsPage?.results ?? []).filter((area) => area.level === CONTINENT_LEVEL);
  const characterId = useWorldBuilderActor();
  const { mutateAsync: runAction } = useWorldBuilderAction(characterId ?? 0, null);
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [anchorX, setAnchorX] = useState('0');
  const [anchorY, setAnchorY] = useState('0');
  const [width, setWidth] = useState('20');
  const [continent, setContinent] = useState(NEW_CONTINENT);
  if (!isStaff) return null;
  const continentKwargs = () => {
    if (continent === NEW_CONTINENT) return { new_continent: true };
    if (continent) return { area_id: Number(continent) };
    return {};
  };
  const place = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      const result = await runAction({
        key: 'atlas_create_region_map',
        kwargs: {
          name,
          anchor_x: Number(anchorX),
          anchor_y: Number(anchorY),
          width_cells: Number(width),
          ...continentKwargs(),
        },
      });
      const regionId = result?.data?.region_id;
      if (typeof regionId === 'number') {
        setOpen(false);
        setName('');
        onSelect({ kind: 'regionmap', id: regionId }, name);
      }
    } catch {
      // toasted by the mutation
    }
  };
  return (
    <div className="border-t px-2 py-2" data-testid="index-maps">
      <div className="flex items-center justify-between px-2">
        <PlateHead as="div">Maps</PlateHead>
        <button
          type="button"
          className="text-xs text-muted-foreground hover:text-primary"
          onClick={() => setOpen((prev) => !prev)}
          aria-expanded={open}
        >
          {open ? 'Close' : 'New region'}
        </button>
      </div>
      {(regions ?? []).map((region) => (
        <button
          key={region.id}
          type="button"
          className={cn(
            'block w-full truncate px-2 py-1 text-left text-sm hover:bg-accent',
            current?.kind === 'regionmap' && current.id === region.id && 'bg-background'
          )}
          onClick={() => onSelect({ kind: 'regionmap', id: region.id }, region.name)}
        >
          {region.name}
          <span className="ml-1 font-serif text-xs italic text-muted-foreground">
            {region.width_cells} cells
          </span>
        </button>
      ))}
      {open && (
        <form className="grid gap-1 px-2 pt-1" onSubmit={place} data-testid="new-region-form">
          <Input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Name"
            aria-label="region name"
            className="h-7 text-xs"
          />
          <div className="flex gap-1">
            <Input
              value={anchorX}
              onChange={(event) => setAnchorX(event.target.value)}
              aria-label="anchor x"
              className="h-7 text-xs"
              inputMode="numeric"
            />
            <Input
              value={anchorY}
              onChange={(event) => setAnchorY(event.target.value)}
              aria-label="anchor y"
              className="h-7 text-xs"
              inputMode="numeric"
            />
            <Input
              value={width}
              onChange={(event) => setWidth(event.target.value)}
              aria-label="width in cells"
              className="h-7 text-xs"
              inputMode="numeric"
            />
          </div>
          <select
            className="h-7 rounded-md border bg-background px-2 text-xs"
            value={continent}
            onChange={(event) => setContinent(event.target.value)}
            aria-label="continent"
            data-testid="new-region-continent"
          >
            <option value={NEW_CONTINENT}>
              New continent{name.trim() ? `: ${name.trim()}` : ''}
            </option>
            {continents.map((area) => (
              <option key={area.id} value={String(area.id)}>
                {area.name}
              </option>
            ))}
            <option value="">No continent</option>
          </select>
          <Button type="submit" size="sm" variant="outline" disabled={!name.trim()}>
            Place
          </Button>
        </form>
      )}
    </div>
  );
}
