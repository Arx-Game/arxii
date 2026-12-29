/**
 * CityPage (#6002): the map of a whole city, and what staff do on it.
 *
 * Opening a ward or a neighborhood moves the map there; the land around it stays in view.
 * Everything starts from a picked room: a plus on an open side makes the next room, a round
 * plus on a street slips one in between, and a round = joins two rooms that stand side by side
 * unjoined. The star on the picked room makes one inside it (#6095). The panel beside the map holds the rest of what a room can do, and the list under
 * it holds what the map cannot show: rooms with no spot, buildings with no door and
 * neighborhoods with no rooms.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { PlateHead } from '@/components/folio';

import { useCityMapQuery } from '../queries';
import type { DispatchResult } from '../api';
import type { CityMap as CityMapData, CityMapArea, CityMapRoom } from '../types';
import { CityMap, MapControls, type MapSize } from './CityMap';
import {
  buildCityModel,
  frameRooms,
  mapName,
  middleRoom,
  shownHex,
  type CityModel,
  type MapView,
  type PlacedRoom,
  type Side,
  type SideChoice,
} from './cityMapModel';
import { MapNameDialog, type MapNameDialogProps } from './MapNameDialog';
import { BUILDING_LEVEL, slugify } from './constants';
import type { AtlasView, PickedRoom } from './useAtlasState';

const NEIGHBORHOOD_LEVEL = 20;

type RunAction = (
  key: string,
  kwargs: Record<string, unknown>
) => Promise<DispatchResult | undefined>;

export interface CityPageProps {
  areaId: number;
  onDescend: (next: AtlasView) => void;
  runAction: RunAction;
  /** The highest level the viewer may build; null is no limit. */
  maxBuildLevel: number | null;
  /** A search hit: the map picks this room and moves to it. */
  highlightRoomId?: number | null;
  /** Told when a room is picked on the map. */
  onPickRoom?: (room: PickedRoom) => void;
}

function returnedId(result: DispatchResult | undefined, field: string): number | null {
  if (!result || result.success === false) return null;
  const value = result.data?.[field];
  return typeof value === 'number' ? value : null;
}

/** An area and everything in it, by walking up from each area on the map. */
function areasWithin(map: CityMapData, areaId: number): Set<number> {
  const parents = new Map(map.areas.map((area) => [area.id, area.parent_id]));
  const within = map.areas.filter((area) => {
    let at: number | null | undefined = area.id;
    while (at != null && at !== areaId) at = parents.get(at);
    return at === areaId;
  });
  return new Set(within.map((area) => area.id));
}

/** An area's name with the ward it is in, for lists where two could be called the same. */
function areaLabel(area: CityMapArea, model: CityModel): string {
  const parent = area.parent_id == null ? undefined : model.areaById.get(area.parent_id);
  return parent && parent.parent_id !== null ? `${area.name} (${parent.name})` : area.name;
}

type OpenDialog = Omit<MapNameDialogProps, 'onClose'>;

export function CityPage({
  areaId,
  onDescend,
  runAction,
  maxBuildLevel,
  highlightRoomId = null,
  onPickRoom,
}: CityPageProps) {
  const { data: map, isPlaceholderData, isError } = useCityMapQuery(areaId);
  const model = useMemo(() => (map ? buildCityModel(map) : null), [map]);
  const [view, setView] = useState<MapView>({ scale: 60, x: 0, y: 0 });
  const [floor, setFloor] = useState(0);
  const [pickedId, setPickedId] = useState<number | null>(null);
  /** The room being given a spot: the next open square pressed is where it goes. */
  const [placingId, setPlacingId] = useState<number | null>(null);
  const [dialog, setDialog] = useState<OpenDialog | null>(null);
  const size = useRef<MapSize>({ width: 960, height: 600 });
  const framedFor = useRef<string | null>(null);

  const frame = useCallback((rooms: PlacedRoom[], margin?: number) => {
    setView(frameRooms(rooms, size.current.width, size.current.height, margin));
  }, []);

  /** Every pick a person makes; the one that frames an area just opened is the map's own. */
  const pickRoom = useCallback(
    (id: number, roomAreaId: number) => {
      setPickedId(id);
      onPickRoom?.({ id, areaId: roomAreaId });
    },
    [onPickRoom]
  );

  const goTo = useCallback(
    (room: PlacedRoom) => {
      setFloor(room.floor);
      pickRoom(room.id, room.area_id);
      setView((now) => ({ scale: Math.max(now.scale, 80), x: room.x, y: room.y }));
    },
    [pickRoom]
  );

  const frameArea = useCallback(
    (id: number) => {
      if (!map || !model) return;
      const within = areasWithin(map, id);
      const inside = model.rooms.filter((room) => within.has(room.area_id));
      if (inside.length === 0) {
        frame(model.rooms.filter((room) => room.floor === 0));
        return;
      }
      const middle = middleRoom(inside);
      setFloor(middle.floor);
      setPickedId(middle.id);
      frame(
        inside.filter((room) => room.floor === middle.floor),
        2.5
      );
    },
    [frame, map, model]
  );

  // Move the map once for each area opened. A later refetch of the same map leaves it alone.
  useEffect(() => {
    if (!model || isPlaceholderData) return;
    const opened = `${areaId}`;
    if (framedFor.current === opened) return;
    framedFor.current = opened;
    frameArea(areaId);
  }, [areaId, frameArea, isPlaceholderData, model]);

  useEffect(() => {
    if (highlightRoomId == null || isPlaceholderData) return;
    const found = map?.rooms.find((each) => each.id === highlightRoomId);
    const room = model?.roomById.get(found?.inside_id ?? highlightRoomId);
    if (room) goTo(room);
  }, [goTo, highlightRoomId, isPlaceholderData, map, model]);

  const onSize = useCallback((next: MapSize) => {
    size.current = next;
  }, []);

  if (!map || !model) {
    return (
      <p className="text-sm text-muted-foreground" data-testid="city-map-loading">
        {isError ? 'The city map did not load. Reload the page to try again.' : 'Loading the map…'}
      </p>
    );
  }

  const picked = pickedId == null ? undefined : model.roomById.get(pickedId);
  const roomAreas = map.areas.map((area) => ({ value: area.id, label: areaLabel(area, model) }));
  const placing = placingId == null ? undefined : map.rooms.find((room) => room.id === placingId);
  const mayBuild = (level: number) => maxBuildLevel == null || maxBuildLevel >= level;

  const askForRoom = (side: Side, choice: SideChoice) => {
    if (!picked) return;
    if (choice.kind === 'join') {
      void runAction('staff_link_rooms', {
        room_a_id: picked.id,
        room_b_id: choice.to.id,
        name_ab: side.name,
        name_ba: side.opposite,
      });
      return;
    }
    const insert = choice.kind === 'insert' ? choice.to : null;
    setDialog({
      title: insert
        ? `A room between ${picked.name} and ${insert.name}`
        : `A room ${side.name} of ${picked.name}`,
      choiceLabel: 'Neighborhood',
      choices: roomAreas,
      initialChoice: picked.area_id,
      // A street players use would close until the new room opens.
      openNow: insert ? picked.published && insert.published : undefined,
      onConfirm: async ({ name, choice: roomAreaId, openNow }) => {
        const result = insert
          ? await runAction('staff_insert_room', {
              room_a_id: picked.id,
              room_b_id: insert.id,
              area_id: roomAreaId,
              name,
              publish: openNow,
            })
          : await runAction('staff_dig_room', {
              area_id: roomAreaId,
              name,
              from_room_id: picked.id,
              direction: side.name,
            });
        const roomId = returnedId(result, 'room_id');
        if (roomId != null) pickRoom(roomId, roomAreaId);
        return roomId != null;
      },
    });
  };

  const askForRoomInside = (room: PlacedRoom) =>
    setDialog({
      title: `A room inside ${room.name}`,
      onConfirm: async ({ name }) => {
        const insideId = returnedId(
          await runAction('staff_dig_room', { area_id: room.area_id, name }),
          'room_id'
        );
        if (insideId == null) return false;
        await runAction('staff_link_rooms', {
          room_a_id: room.id,
          room_b_id: insideId,
          name_ab: name,
          name_ba: 'out',
        });
        return true;
      },
    });

  const askForBuilding = (room: PlacedRoom) =>
    setDialog({
      title: `A building on ${room.name}`,
      extraLabel: 'First room',
      initialExtra: 'Entry',
      onConfirm: async ({ name, extra }) => {
        const buildingId = returnedId(
          await runAction('create_area', {
            name,
            slug: slugify(name),
            level: BUILDING_LEVEL,
            parent_id: room.area_id,
          }),
          'area_id'
        );
        if (buildingId == null) return false;
        const entryId = returnedId(
          await runAction('staff_dig_room', {
            area_id: buildingId,
            name: extra,
            floor: 0,
            grid_x: 0,
            grid_y: 0,
          }),
          'room_id'
        );
        if (entryId == null) return true;
        await runAction('staff_link_rooms', {
          room_a_id: room.id,
          room_b_id: entryId,
          name_ab: name,
          name_ba: 'out',
        });
        return true;
      },
    });

  const askForNeighborhood = () => {
    const wards = map.areas.filter((area) => area.level > NEIGHBORHOOD_LEVEL);
    const home = picked && model.areaById.get(picked.area_id);
    const under = home && home.level > NEIGHBORHOOD_LEVEL ? home.id : home?.parent_id;
    setDialog({
      title: 'A new neighborhood',
      choiceLabel: 'In',
      choices: wards.map((area) => ({ value: area.id, label: areaLabel(area, model) })),
      initialChoice: wards.find((area) => area.id === under)?.id ?? wards[0]?.id,
      onConfirm: async ({ name, choice: parentId }) => {
        const made = await runAction('create_area', {
          name,
          slug: slugify(name),
          level: NEIGHBORHOOD_LEVEL,
          parent_id: parentId,
        });
        return returnedId(made, 'area_id') != null;
      },
    });
  };

  const askForFirstRoom = () =>
    setDialog({
      title: 'The first room',
      choiceLabel: 'Neighborhood',
      choices: roomAreas,
      initialChoice: areaId,
      onConfirm: async ({ name, choice: roomAreaId }) => {
        const made = await runAction('staff_dig_room', {
          area_id: roomAreaId,
          name,
          floor: 0,
          grid_x: 0,
          grid_y: 0,
        });
        const roomId = returnedId(made, 'room_id');
        if (roomId != null) pickRoom(roomId, roomAreaId);
        return roomId != null;
      },
    });

  const startPlacing = (roomId: number) => {
    setPlacingId(roomId);
    setPickedId(null);
  };

  const place = async (x: number, y: number) => {
    if (!placing) return;
    const result = await runAction('staff_place_room', {
      room_id: placing.id,
      grid_x: x,
      grid_y: y,
      floor,
    });
    if (!result || result.success === false) return;
    pickRoom(placing.id, placing.area_id);
    setPlacingId(null);
  };

  const moveToArea = async (roomId: number, toAreaId: number) => {
    const result = await runAction('staff_move_room', { room_id: roomId, area_id: toAreaId });
    if (result && result.success !== false) pickRoom(roomId, toAreaId);
  };

  const showFloor = (next: number) => {
    setFloor(next);
    if (next === 0) return;
    const rooms = model.rooms.filter((room) => room.floor === next);
    if (rooms.length > 0) {
      const middle = middleRoom(rooms);
      pickRoom(middle.id, middle.area_id);
      frame(rooms, 4);
    }
  };

  return (
    <div data-testid="city-page">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Label htmlFor="city-go-to">Go to</Label>
        <select
          id="city-go-to"
          className="h-9 max-w-full rounded-md border border-input bg-background px-2 text-sm"
          value={areaId}
          onChange={(event) => {
            const id = Number(event.target.value);
            if (id === areaId) frameArea(id);
            else onDescend({ kind: 'area', id });
          }}
        >
          {map.areas.map((area) => (
            <option key={area.id} value={area.id}>
              {areaLabel(area, model)}
            </option>
          ))}
        </select>
        <MapControls
          model={model}
          floor={floor}
          onFloor={showFloor}
          onView={setView}
          onWhole={() => {
            setFloor(0);
            frame(model.rooms.filter((room) => room.floor === 0));
          }}
        />
        {mayBuild(NEIGHBORHOOD_LEVEL) &&
          map.areas.some((area) => area.level > NEIGHBORHOOD_LEVEL) && (
            <Button type="button" variant="outline" size="sm" onClick={askForNeighborhood}>
              New neighborhood
            </Button>
          )}
        {model.rooms.length === 0 && (
          <Button type="button" size="sm" onClick={askForFirstRoom}>
            Add the first room
          </Button>
        )}
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="min-w-0">
          {placing && (
            <output className="mb-2 flex flex-wrap items-center gap-2 text-sm">
              Click the square where {placing.name} goes.
              <Button type="button" variant="ghost" size="sm" onClick={() => setPlacingId(null)}>
                Cancel
              </Button>
            </output>
          )}
          <CityMap
            model={model}
            floor={floor}
            view={view}
            onView={setView}
            onSize={onSize}
            pickedId={pickedId}
            onPick={(room) => {
              if (placingId != null) return;
              pickRoom(room.id, room.area_id);
            }}
            onOpen={(room) => {
              if (placingId == null) onDescend({ kind: 'roomdoc', id: room.id });
            }}
            onSide={askForRoom}
            onInside={askForRoomInside}
            onSquare={placingId == null ? null : (x, y) => void place(x, y)}
          />
          <p className="mt-1 text-xs text-muted-foreground">
            Dashed outline: not open to players. Italics: name still a placeholder.
          </p>
        </div>
        {picked && (
          <RoomPanel
            key={picked.id}
            room={picked}
            map={map}
            model={model}
            areas={roomAreas}
            onDescend={onDescend}
            onArea={(id) => void moveToArea(picked.id, id)}
            onMove={() => setPlacingId(picked.id)}
            onPlace={startPlacing}
            onAddBuilding={
              mayBuild(BUILDING_LEVEL) && picked.floor === floor
                ? () => askForBuilding(picked)
                : null
            }
            runAction={runAction}
          />
        )}
      </div>

      <OffTheMap map={map} onDescend={onDescend} onPlace={startPlacing} />

      {dialog && <MapNameDialog {...dialog} onClose={() => setDialog(null)} />}
    </div>
  );
}

interface RoomPanelProps {
  room: PlacedRoom;
  map: CityMapData;
  model: CityModel;
  areas: { value: number; label: string }[];
  onDescend: (next: AtlasView) => void;
  onArea: (areaId: number) => void;
  onMove: () => void;
  onPlace: (roomId: number) => void;
  onAddBuilding: (() => void) | null;
  runAction: RunAction;
}

function RoomPanel({
  room,
  map,
  model,
  areas,
  onDescend,
  onArea,
  onMove,
  onPlace,
  onAddBuilding,
  runAction,
}: RoomPanelProps) {
  const area = model.areaById.get(room.area_id);
  const names = new Map(map.rooms.map((each) => [each.id, each.name]));
  const exits = map.exits.filter((exit) => exit.from_room_id === room.id);
  const doors = map.doors.filter((door) => door.room_id === room.id);
  const inside = map.rooms.filter((each) => each.inside_id === room.id);
  return (
    <aside className="space-y-4 text-sm" aria-label="Picked room" data-testid="city-room-panel">
      <div>
        <h3 className="theme-heading text-lg">{room.name}</h3>
        {!room.published && <p className="text-muted-foreground">Not open to players</p>}
        <div className="mt-2 flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            onClick={() => onDescend({ kind: 'roomdoc', id: room.id })}
          >
            Open the room
          </Button>
          <Button type="button" variant="outline" size="sm" onClick={onMove}>
            Move it
          </Button>
        </div>
      </div>
      <div>
        <Label htmlFor="city-room-area">Neighborhood</Label>
        <select
          id="city-room-area"
          className="mt-1 h-9 w-full rounded-md border border-input bg-background px-2"
          value={room.area_id}
          onChange={(event) => onArea(Number(event.target.value))}
        >
          {areas.map((each) => (
            <option key={each.value} value={each.value}>
              {each.label}
            </option>
          ))}
        </select>
      </div>
      <div>
        <PlateHead as="h4">Ways out</PlateHead>
        <ul className="mt-1 space-y-1">
          {exits.map((exit) => (
            <li key={exit.id}>
              {exit.name} to {names.get(exit.to_room_id)}
            </li>
          ))}
          {exits.length === 0 && <li className="text-muted-foreground">None</li>}
        </ul>
      </div>
      {inside.length > 0 && (
        <div>
          <PlateHead as="h4">Rooms inside</PlateHead>
          <ul className="mt-1 space-y-1">
            {inside.map((each) => (
              <UnplacedRoom key={each.id} room={each} onDescend={onDescend} onPlace={onPlace}>
                {!each.published && 'Not open to players'}
              </UnplacedRoom>
            ))}
          </ul>
        </div>
      )}
      <div>
        <PlateHead as="h4">Buildings</PlateHead>
        <ul className="mt-1 space-y-1">
          {doors.map((door) => (
            <li key={door.area_id}>
              <button
                type="button"
                className="text-left underline-offset-2 hover:underline"
                onClick={() => onDescend({ kind: 'roomgrid', id: door.area_id })}
              >
                {door.name}
              </button>
            </li>
          ))}
          {doors.length === 0 && <li className="text-muted-foreground">None</li>}
        </ul>
        {onAddBuilding && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="mt-2"
            onClick={onAddBuilding}
          >
            Add a building here
          </Button>
        )}
      </div>
      {area && (
        <AreaColor
          key={`${area.id}-${model.fillOf(area.id)}`}
          area={area}
          fill={model.fillOf(area.id)}
          runAction={runAction}
        />
      )}
    </aside>
  );
}

/** The picked room's neighborhood: its color set by hand, or back to its own shade. */
function AreaColor({
  area,
  fill,
  runAction,
}: {
  area: CityMapArea;
  fill: string;
  runAction: RunAction;
}) {
  const [own] = useState(() => area.map_color || shownHex(fill) || '#888888');
  const [color, setColor] = useState(own);
  const changed = color !== own;
  return (
    <div>
      <Label htmlFor="city-area-color">Color of {mapName(area.name).text}</Label>
      <div className="mt-1 flex flex-wrap items-center gap-2">
        <input
          id="city-area-color"
          type="color"
          className="h-9 w-14 cursor-pointer rounded-md border border-input bg-background p-1"
          value={color}
          onChange={(event) => setColor(event.target.value)}
        />
        {changed && (
          <Button
            type="button"
            size="sm"
            onClick={() => void runAction('edit_area', { area_id: area.id, map_color: color })}
          >
            Use this color
          </Button>
        )}
        {area.map_color && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void runAction('edit_area', { area_id: area.id, map_color: '' })}
          >
            Back to its own shade
          </Button>
        )}
      </div>
    </div>
  );
}

interface UnplacedRoomProps {
  room: CityMapRoom;
  onDescend: (next: AtlasView) => void;
  onPlace: (roomId: number) => void;
  children: React.ReactNode;
}

/** A room with no square of its own: opened by its name, or given a square. */
function UnplacedRoom({ room, onDescend, onPlace, children }: UnplacedRoomProps) {
  return (
    <li className="flex flex-wrap items-center gap-2">
      <button
        type="button"
        className="text-left underline-offset-2 hover:underline"
        onClick={() => onDescend({ kind: 'roomdoc', id: room.id })}
      >
        {room.name}
      </button>
      <span className="text-muted-foreground">{children}</span>
      <Button
        type="button"
        variant="outline"
        size="sm"
        aria-label={`Place ${room.name}`}
        onClick={() => onPlace(room.id)}
      >
        Place it
      </Button>
    </li>
  );
}

interface OffTheMapProps {
  map: CityMapData;
  onDescend: (next: AtlasView) => void;
  onPlace: (roomId: number) => void;
}

function OffTheMap({ map, onDescend, onPlace }: OffTheMapProps) {
  const rooms = map.rooms.filter(
    (room) => (room.x == null || room.y == null) && room.inside_id == null
  );
  const held = new Set(map.rooms.map((room) => room.area_id));
  const parents = new Set(map.areas.map((area) => area.parent_id));
  const empty = map.areas.filter((area) => !held.has(area.id) && !parents.has(area.id));
  const areaNames = new Map(map.areas.map((area) => [area.id, area.name]));
  if (rooms.length + map.loose_buildings.length + empty.length === 0) return null;
  return (
    <div className="mt-6 grid gap-6 text-sm md:grid-cols-3" data-testid="off-the-map">
      {rooms.length > 0 && (
        <div>
          <PlateHead as="h3">Rooms not on the map</PlateHead>
          <ul className="mt-1 space-y-1">
            {rooms.map((room) => (
              <UnplacedRoom key={room.id} room={room} onDescend={onDescend} onPlace={onPlace}>
                {areaNames.get(room.area_id)}
              </UnplacedRoom>
            ))}
          </ul>
        </div>
      )}
      {map.loose_buildings.length > 0 && (
        <div>
          <PlateHead as="h3">Buildings with no door on a street</PlateHead>
          <ul className="mt-1 space-y-1">
            {map.loose_buildings.map((building) => (
              <li key={building.id}>
                <button
                  type="button"
                  className="text-left underline-offset-2 hover:underline"
                  onClick={() => onDescend({ kind: 'roomgrid', id: building.id })}
                >
                  {building.name}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {empty.length > 0 && (
        <div>
          <PlateHead as="h3">Neighborhoods with no rooms</PlateHead>
          <ul className="mt-1 space-y-1">
            {empty.map((area) => (
              <li key={area.id}>{area.name}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
