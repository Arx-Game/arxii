/**
 * The city around the character (#6062): every open street room, the public buildings off
 * each square, and the way to a place. It draws with the Atlas's `CityMap`; nothing here
 * moves the character.
 */
import { useDeferredValue, useEffect, useMemo, useState } from 'react';
import { Maximize2 } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import type { DirectionsBlock } from '@/hooks/types';
import { CityMap, type MapSize } from '@/world-builder/atlas/CityMap';
import {
  buildCityModel,
  floorName,
  frameRooms,
  zoomView,
  type MapView,
  type PlacedRoom,
} from '@/world-builder/atlas/cityMapModel';

import { DirectionsButton } from './DirectionsButton';
import { DirectionsLine } from './DirectionsLine';
import { useFoundRoomsQuery, usePlayerMapQuery, type PlayerMap } from './cityMapQueries';

const ZOOM_STEP = 1.3;
/** Close enough to read the names of the rooms around the character. */
const NEAR = 80;

interface CityMapPanelProps {
  characterId: number | null;
  roomId: number | null;
  /** The innermost area the room is in; null for a room in none. */
  areaId: number | null;
  directions: DirectionsBlock | null;
}

export function CityMapPanel({ characterId, roomId, areaId, directions }: CityMapPanelProps) {
  const [text, setText] = useState('');
  const [large, setLarge] = useState(false);
  const [pickedId, setPickedId] = useState<number | null>(null);
  const { data: map, isLoading, isError } = usePlayerMapQuery(areaId);

  let city = <p className="px-3 text-sm text-muted-foreground">No city map here.</p>;
  if (isLoading) city = <p className="px-3 text-sm text-muted-foreground">Loading…</p>;
  else if (isError) city = <p className="px-3 text-sm">The map did not load.</p>;
  else if (areaId != null && map && map.rooms.length > 0) {
    const drawing = (
      <CityDrawing
        map={map}
        characterId={characterId}
        roomId={roomId}
        directions={directions}
        pickedId={pickedId}
        onPick={setPickedId}
        large={large}
        onLarger={() => setLarge(true)}
      />
    );
    city = large ? (
      <Dialog open onOpenChange={setLarge}>
        <DialogContent className="max-h-[95vh] max-w-6xl overflow-y-auto" {...NO_DESCRIPTION}>
          <DialogHeader>
            <DialogTitle>Map</DialogTitle>
          </DialogHeader>
          {directions && <DirectionsLine directions={directions} characterId={characterId} />}
          {drawing}
        </DialogContent>
      </Dialog>
    ) : (
      drawing
    );
  }

  return (
    <div className="flex flex-col gap-2 pb-3 text-sm" data-testid="city-map-panel">
      {directions && <DirectionsLine directions={directions} characterId={characterId} />}
      <div className="px-3 pt-1">
        <Input
          type="search"
          placeholder="Find a place"
          aria-label="Find a place"
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <FoundRooms text={text} characterId={characterId} roomId={roomId} />
      </div>
      {city}
    </div>
  );
}

interface FoundRoomsProps {
  text: string;
  characterId: number | null;
  roomId: number | null;
}

function FoundRooms({ text, characterId, roomId }: FoundRoomsProps) {
  const sought = useDeferredValue(text.trim());
  const { data: found } = useFoundRoomsQuery(sought);
  if (sought.length < 2 || !found) return null;
  if (found.length === 0) return <p className="mt-2 text-muted-foreground">No such place.</p>;
  return (
    <ul className="mt-2 max-h-48 space-y-1 overflow-y-auto" aria-label="Places found">
      {found.map((room) => (
        <li key={room.id} className="flex items-baseline justify-between gap-2">
          <span className="min-w-0 break-words">
            {room.name}
            {room.area_name && (
              <span className="text-xs text-muted-foreground">, {room.area_name}</span>
            )}
          </span>
          {room.id === roomId ? (
            <span className="shrink-0 text-xs text-muted-foreground">You are here</span>
          ) : (
            <DirectionsButton characterId={characterId} roomId={room.id} place={room.name} />
          )}
        </li>
      ))}
    </ul>
  );
}

interface CityDrawingProps {
  map: PlayerMap;
  characterId: number | null;
  roomId: number | null;
  directions: DirectionsBlock | null;
  pickedId: number | null;
  onPick: (roomId: number) => void;
  large: boolean;
  onLarger: () => void;
}

function CityDrawing({
  map,
  characterId,
  roomId,
  directions,
  pickedId,
  onPick,
  large,
  onLarger,
}: CityDrawingProps) {
  const model = useMemo(
    () =>
      buildCityModel({
        ...map,
        rooms: map.rooms.map((room) => ({ ...room, published: true, leads_off: [] })),
      }),
    [map]
  );
  const [size, setSize] = useState<MapSize>({ width: 320, height: 256 });
  const [view, setView] = useState<MapView>({ scale: NEAR, x: 0, y: 0 });
  const [floor, setFloor] = useState(0);

  // Inside a building the character is shown on the square its door is on.
  const squareOf = (id: number | null) => {
    const door = map.buildings.find((each) => each.rooms.some((room) => room.id === id));
    return model.roomById.get(door ? door.room_id : (id ?? -1));
  };
  const here = squareOf(roomId);
  const start = here ?? model.rooms[0];

  // The map stays with the character as they walk, and is left alone between moves.
  useEffect(() => {
    setFloor(start.floor);
    setView((now) => ({ ...now, x: start.x, y: start.y }));
  }, [start.floor, start.x, start.y]);

  const route = [here, ...(directions?.steps ?? []).map((step) => squareOf(step.room_id))].filter(
    (room): room is PlacedRoom => room !== undefined
  );
  const picked = pickedId == null ? undefined : model.roomById.get(pickedId);

  const zoom = (factor: number) => setView((now) => zoomView(now, factor));
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-1 px-3">
        <Button
          size="sm"
          variant="outline"
          aria-label="Zoom out"
          onClick={() => zoom(1 / ZOOM_STEP)}
        >
          −
        </Button>
        <Button size="sm" variant="outline" aria-label="Zoom in" onClick={() => zoom(ZOOM_STEP)}>
          +
        </Button>
        <Button
          size="sm"
          variant="outline"
          onClick={() =>
            setView(
              frameRooms(
                model.rooms.filter((room) => room.floor === floor),
                size.width,
                size.height
              )
            )
          }
        >
          Whole city
        </Button>
        {model.floors.length > 1 &&
          model.floors.map((each) => (
            <Button
              key={each}
              size="sm"
              variant={each === floor ? 'default' : 'outline'}
              aria-pressed={each === floor}
              onClick={() => setFloor(each)}
            >
              {floorName(each)}
            </Button>
          ))}
        {!large && (
          <Button size="sm" variant="outline" aria-label="Larger map" onClick={onLarger}>
            <Maximize2 className="h-3 w-3" aria-hidden="true" />
          </Button>
        )}
      </div>
      <CityMap
        model={model}
        floor={floor}
        view={view}
        onView={setView}
        onSize={setSize}
        pickedId={pickedId}
        onPick={(room) => onPick(room.id)}
        hereId={here?.id}
        route={route}
        className={large ? 'h-[60vh]' : 'h-64'}
      />
      {picked && <PickedRoom map={map} room={picked} characterId={characterId} roomId={roomId} />}
    </div>
  );
}

interface PickedRoomProps {
  map: PlayerMap;
  room: PlacedRoom;
  characterId: number | null;
  roomId: number | null;
}

/** The square pressed: its neighborhood, and the public buildings off it. */
function PickedRoom({ map, room, characterId, roomId }: PickedRoomProps) {
  const buildings = map.buildings.filter((each) => each.room_id === room.id);
  const way = (id: number, name: string) =>
    id === roomId ? (
      <span className="shrink-0 text-xs text-muted-foreground">You are here</span>
    ) : (
      <DirectionsButton characterId={characterId} roomId={id} place={name} />
    );
  return (
    <section className="px-3" aria-label={room.name} data-testid="picked-place">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="font-semibold">{room.name}</h3>
        {way(room.id, room.name)}
      </div>
      <p className="text-xs text-muted-foreground">
        {map.areas.find((area) => area.id === room.area_id)?.name}
      </p>
      {buildings.map((building) => (
        <div key={building.area_id} className="mt-2">
          <h4 className="font-medium">{building.name}</h4>
          <ul className="space-y-0.5 pl-3">
            {building.rooms.map((inside) => (
              <li key={inside.id} className="flex items-baseline justify-between gap-2">
                {inside.name}
                {way(inside.id, inside.name)}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}
