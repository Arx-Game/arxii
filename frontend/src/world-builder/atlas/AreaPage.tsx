/**
 * AreaPage (#3477 Task 4/5) — one Atlas page: an area's header, its children
 * as ledger rows, and the Lattice (Task 5) beneath them.
 *
 * "Children" branches on the area's own level (mirrors the prototype's
 * ward-vs-building split): an area above BUILDING can hold child areas
 * (fetched lazily here) *and* direct rooms of its own (open-air rooms sitting
 * right on the ward, not inside any building) — both render as ledger rows
 * *and* as Lattice tiles (`'areas'` mode). A BUILDING-level area holds only
 * rooms — no ledger, straight to the Lattice (`'rooms'` mode).
 *
 * The old disabled "⊕ add a building…" ledger row (Task 4 placeholder) is
 * gone — the Lattice's own empty-cell click is that affordance now, for real.
 *
 * A barony, a ward or a neighborhood is part of a city, and a city is one map (#6002): those
 * three show `CityPage`, which moves to this area, and no ledger.
 *
 * Per-child "unpublished"/room-total counts (a BUILDING child's own room
 * tally) cost one extra `useAreaManagerQuery` per BUILDING child currently
 * listed in this ledger — bounded by this area's own direct children, not
 * the whole tree, so it stays cheap; see `ChildAreaRow`.
 */
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';
import { Plate, PlateHead } from '@/components/folio';
import { cn } from '@/lib/utils';

import {
  useAreaManagerQuery,
  useMyGrantsQuery,
  useRegionMapsQuery,
  useWorldBuilderAction,
  useWorldBuilderAreasQuery,
} from '../queries';
import type { WorldBuilderActionKey, WorldBuilderArea, WorldBuilderRoom } from '../types';
import { useWorldBuilderActor } from '../useWorldBuilderActor';
import { CityPage } from './CityPage';
import { areaViewKind, BARONY_LEVEL, BUILDING_LEVEL, childLevelOf, hasCityMap } from './constants';
import { Lattice, type LatticeTile } from './Lattice';
import type { AtlasView, PickedRoom } from './useAtlasState';

export interface AreaPageProps {
  /** Open the region map on this area's footprint (#4242); absent where no map is wired. */
  onOpenMap?: (regionId: number, areaId: number) => void;
  areaId: number;
  onDescend: (next: AtlasView) => void;
  onOpenAreaDoc: (areaId: number) => void;
  /** A room picked on the city map, which stays open. */
  onPickRoom?: (room: PickedRoom) => void;
  /** A search hit landing here (#3477 Task 6) — passed straight through to the Lattice. */
  highlightRoomId?: number | null;
}

function areaToTile(area: WorldBuilderArea): LatticeTile {
  return {
    id: area.id,
    kind: 'area',
    name: area.name,
    kindLabel: area.level_display,
    unpublished: false,
    gridX: area.grid_x,
    gridY: area.grid_y,
    floor: 0,
    level: area.level,
  };
}

function roomToTile(room: WorldBuilderRoom, kindLabel: string): LatticeTile {
  return {
    id: room.id,
    kind: 'room',
    name: room.name,
    kindLabel,
    unpublished: !room.published_at,
    gridX: room.grid_x,
    gridY: room.grid_y,
    floor: room.floor,
  };
}

/**
 * The subtitle under an area's name: its room count once the leaf manager has
 * loaded, its child-area count for a branch, or just the level while loading.
 */
function areaKindMeta(
  area: { level_display: string; children_count: number },
  isLeaf: boolean,
  hasLeafManager: boolean,
  roomCount: number
): string {
  if (!isLeaf) {
    const children = area.children_count > 0 ? ` · ${area.children_count} areas` : '';
    return `${area.level_display}${children}`;
  }
  if (!hasLeafManager) return area.level_display;
  return `${area.level_display} · ${roomCount} room${roomCount === 1 ? '' : 's'}`;
}

export function AreaPage({
  areaId,
  onDescend,
  onOpenAreaDoc,
  onPickRoom,
  onOpenMap,
  highlightRoomId = null,
}: AreaPageProps) {
  const { data: manager, isLoading, isPlaceholderData } = useAreaManagerQuery(areaId, true);
  const area = manager?.area;
  const inCity = area != null && hasCityMap(area.level);
  const isBuilding = area?.level === BUILDING_LEVEL;
  const { data: regionMaps } = useRegionMapsQuery(Boolean(onOpenMap));
  // the region this area is the geography of (a continent's own map), else the first
  const firstRegionMap =
    regionMaps?.find((region) => region.area === areaId) ?? regionMaps?.[0] ?? null;

  const { data: childrenPage } = useWorldBuilderAreasQuery(
    { parent: areaId },
    area != null && !isBuilding && !inCity
  );
  const childAreas = childrenPage?.results ?? [];
  const rooms = manager?.rooms ?? [];

  const { data: myGrants } = useMyGrantsQuery();
  // The broadest ceiling across the caller's grants (#3534) — the UI reads
  // the most permissive one; per-target enforcement stays server-side.
  const maxBuildLevel =
    myGrants == null || myGrants.is_staff || myGrants.grants.length === 0
      ? null
      : Math.max(...myGrants.grants.map((grant) => grant.max_level));

  const characterId = useWorldBuilderActor();
  const { mutateAsync: runMutation } = useWorldBuilderAction(characterId ?? 0, areaId);
  // Resolves to the dispatch result (its `data` carries a created row's id so
  // the Lattice can chain a link or a dig) or to nothing when the dispatch was
  // refused outright; the mutation's own onError has already toasted.
  const runAction = async (key: string, kwargs: Record<string, unknown>) => {
    if (characterId == null) {
      toast.error(
        'Select a character to build as; builder actions dispatch through your played character.'
      );
      return undefined;
    }
    try {
      return await runMutation({ key: key as WorldBuilderActionKey, kwargs });
    } catch {
      return undefined;
    }
  };

  // The last area stays up while the next one loads only when both are drawn as a city's map.
  if (isLoading || !area || (isPlaceholderData && !inCity)) {
    return (
      <div className="p-8 text-sm text-muted-foreground" data-testid="area-page-loading">
        Loading…
      </div>
    );
  }

  const tiles: LatticeTile[] = isBuilding
    ? rooms.map((room) => roomToTile(room, 'room'))
    : [...childAreas.map(areaToTile), ...rooms.map((room) => roomToTile(room, 'open-air room'))];

  const handleLatticeOpen = (tile: LatticeTile) => {
    if (tile.kind === 'area') {
      onDescend({ kind: areaViewKind(tile.level ?? BUILDING_LEVEL), id: tile.id });
    } else {
      onDescend({ kind: 'roomdoc', id: tile.id });
    }
  };

  return (
    <section className={cn('px-4 py-6 sm:px-8', !inCity && 'max-w-5xl')} data-testid="area-page">
      <header className="flex items-baseline gap-3">
        <h2 className="theme-heading text-2xl font-semibold">{area.name}</h2>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="text-muted-foreground"
          onClick={() => onOpenAreaDoc(areaId)}
        >
          ✎ Edit
        </Button>
        {onOpenMap && area.level >= BARONY_LEVEL && firstRegionMap && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="text-muted-foreground"
            onClick={() => onOpenMap(firstRegionMap.id, areaId)}
            data-testid="area-on-the-map"
          >
            On the map
          </Button>
        )}
      </header>
      <p className="mt-1 font-serif text-sm italic text-muted-foreground">
        {area.description || 'Nothing written yet.'}
      </p>

      {!isBuilding && !inCity && (
        <Plate className="mt-4 divide-y p-0" role="list" data-testid="area-ledger">
          {childAreas.map((child) => (
            <ChildAreaRow key={`area-${child.id}`} area={child} onSelect={onDescend} />
          ))}
          {rooms.map((room) => (
            <LedgerRoomRow key={`room-${room.id}`} room={room} onSelect={onDescend} />
          ))}
        </Plate>
      )}

      {inCity && (
        <div className="mt-4">
          <CityPage
            areaId={areaId}
            onDescend={onDescend}
            runAction={runAction}
            maxBuildLevel={maxBuildLevel}
            highlightRoomId={highlightRoomId}
            onPickRoom={onPickRoom}
          />
        </div>
      )}

      {!inCity && (
        <div className="mt-6" data-testid="lattice-slot">
          <Lattice
            mode={isBuilding ? 'rooms' : 'areas'}
            nodeId={areaId}
            tiles={tiles}
            onOpen={handleLatticeOpen}
            runAction={runAction}
            childAreaLevel={isBuilding ? undefined : childLevelOf(area.level)}
            maxBuildLevel={maxBuildLevel}
            highlightTileId={highlightRoomId}
          />
        </div>
      )}
    </section>
  );
}

interface ChildAreaRowProps {
  area: WorldBuilderArea;
  onSelect: (next: AtlasView) => void;
}

function ChildAreaRow({ area, onSelect }: ChildAreaRowProps) {
  const isLeaf = area.level === BUILDING_LEVEL;
  const { data: leafManager } = useAreaManagerQuery(isLeaf ? area.id : null);
  const leafRooms = leafManager?.rooms ?? [];
  const unpublishedCount = isLeaf ? leafRooms.filter((room) => !room.published_at).length : null;

  const kindMeta = areaKindMeta(area, isLeaf, leafManager != null, leafRooms.length);

  const renderUnpublishedCount = () => {
    if (unpublishedCount == null) {
      return '';
    }
    if (unpublishedCount > 0) {
      return `${unpublishedCount} unpublished`;
    }
    return 'published';
  };

  return (
    <button
      type="button"
      className="grid w-full grid-cols-[1fr_auto_auto] items-baseline gap-4 px-3 py-2 text-left hover:bg-accent"
      onClick={() => onSelect({ kind: areaViewKind(area.level), id: area.id })}
      data-testid="ledger-area-row"
    >
      <span className="theme-heading text-base">{area.name}</span>
      <PlateHead as="span" data-testid="ledger-area-kind">
        {kindMeta}
      </PlateHead>
      <span className="font-serif text-xs italic text-muted-foreground">
        {renderUnpublishedCount()}
      </span>
    </button>
  );
}

interface LedgerRoomRowProps {
  room: WorldBuilderRoom;
  onSelect: (next: AtlasView) => void;
}

function LedgerRoomRow({ room, onSelect }: LedgerRoomRowProps) {
  const unpublished = !room.published_at;
  return (
    <button
      type="button"
      className={cn(
        'grid w-full grid-cols-[1fr_auto_auto] items-baseline gap-4 px-3 py-2 text-left hover:bg-accent',
        unpublished && 'text-muted-foreground'
      )}
      onClick={() => onSelect({ kind: 'roomdoc', id: room.id })}
      data-testid="ledger-room-row"
    >
      <span className="theme-heading text-base">{room.name}</span>
      <PlateHead as="span">open-air room</PlateHead>
      <span className="font-serif text-xs italic text-muted-foreground">
        {unpublished ? 'unpublished' : 'published'}
      </span>
    </button>
  );
}
