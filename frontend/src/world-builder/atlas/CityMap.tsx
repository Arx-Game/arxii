/**
 * CityMap (#6002): the drawing of a whole city, dragged and zoomed. It draws what
 * `cityMapModel` works out and reports what was pressed; it dispatches nothing.
 *
 * Every room is a button. Only the picked one is in the tab order and the arrow keys walk
 * from room to room, so a city of several hundred rooms is one stop for the keyboard.
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react';

import { Button } from '@/components/ui/button';

import {
  floorName,
  inkOn,
  mapLabels,
  mapName,
  nameLines,
  ROOM_NAMES_FROM,
  SIDES,
  zoomView,
  type CityModel,
  type MapView,
  type PlacedRoom,
  type Side,
  type SideChoice,
} from './cityMapModel';

/** Drawing units for one square. */
const U = 100;
const DRAG_FROM = 6;
const ZOOM_STEP = 1.35;
const NO_ROUTE: PlacedRoom[] = [];
const WAY_LINE = 'stroke-sky-600 dark:stroke-sky-400';
/** Below this many pixels a square, the pluses would be too small to press. */
const PLUSES_FROM = 30;

export interface MapSize {
  width: number;
  height: number;
}

export interface CityMapProps {
  model: CityModel;
  floor: number;
  view: MapView;
  onView: (change: (view: MapView) => MapView) => void;
  onSize: (size: MapSize) => void;
  pickedId: number | null;
  onPick: (room: PlacedRoom) => void;
  /** Staff only: a double-click on a room. */
  onOpen?: (room: PlacedRoom) => void;
  /** Staff only: the pluses around the picked room, and what one does. */
  onSide?: (side: Side, choice: SideChoice) => void;
  /** Staff only: the star on the picked room, which makes a room inside it (#6095). */
  onInside?: (room: PlacedRoom) => void;
  /** Set while a room is being placed: pressing an open square reports it. */
  onSquare?: ((x: number, y: number) => void) | null;
  /** The room the character is in or by (#6062). */
  hereId?: number;
  /** The rooms of a way through the city, in order (#6062). */
  route?: PlacedRoom[];
  className?: string;
}

function pressKey(event: React.KeyboardEvent, act: () => void) {
  if (event.key !== 'Enter' && event.key !== ' ') return;
  event.preventDefault();
  event.stopPropagation();
  act();
}

export function CityMap({
  model,
  floor,
  view,
  onView,
  onSize,
  pickedId,
  onPick,
  onOpen,
  onSide,
  onInside,
  onSquare = null,
  hereId,
  route = NO_ROUTE,
  className = 'h-[70vh] min-h-[420px]',
}: CityMapProps) {
  const svgRef = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState<MapSize>({ width: 960, height: 600 });
  const pointers = useRef(new Map<number, [number, number]>());
  const dragged = useRef(false);
  const spread = useRef(0);

  useLayoutEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const measure = () => {
      if (!svg.clientWidth || !svg.clientHeight) return;
      const next = { width: svg.clientWidth, height: svg.clientHeight };
      setSize(next);
      onSize(next);
    };
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(svg);
    return () => observer.disconnect();
  }, [onSize]);

  // React's own wheel handler cannot stop the page from scrolling.
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      const box = svg.getBoundingClientRect();
      const dx = event.clientX - box.left - box.width / 2;
      const dy = event.clientY - box.top - box.height / 2;
      onView((now) => zoomView(now, Math.exp(-event.deltaY * 0.0015), dx, dy));
    };
    svg.addEventListener('wheel', wheel, { passive: false });
    return () => svg.removeEventListener('wheel', wheel);
  }, [onView]);

  const handleDown = (event: React.PointerEvent) => {
    if (pointers.current.size === 0) dragged.current = false;
    pointers.current.set(event.pointerId, [event.clientX, event.clientY]);
    spread.current = 0;
  };

  const handleMove = (event: React.PointerEvent) => {
    const last = pointers.current.get(event.pointerId);
    if (!last) return;
    const [dx, dy] = [event.clientX - last[0], event.clientY - last[1]];
    if (pointers.current.size === 2) {
      pointers.current.set(event.pointerId, [event.clientX, event.clientY]);
      const [a, b] = [...pointers.current.values()];
      const now = Math.hypot(a[0] - b[0], a[1] - b[1]);
      const box = svgRef.current?.getBoundingClientRect();
      if (spread.current && box) {
        const factor = now / spread.current;
        const middleX = (a[0] + b[0]) / 2 - box.left - box.width / 2;
        const middleY = (a[1] + b[1]) / 2 - box.top - box.height / 2;
        onView((was) => zoomView(was, factor, middleX, middleY));
      }
      spread.current = now;
      dragged.current = true;
      return;
    }
    if (!dragged.current && Math.hypot(dx, dy) < DRAG_FROM) return;
    if (!dragged.current) {
      dragged.current = true;
      svgRef.current?.setPointerCapture?.(event.pointerId);
    }
    pointers.current.set(event.pointerId, [event.clientX, event.clientY]);
    onView((was) => ({ ...was, x: was.x - dx / was.scale, y: was.y + dy / was.scale }));
  };

  const handleEnd = (event: React.PointerEvent) => {
    pointers.current.delete(event.pointerId);
    spread.current = 0;
  };

  /** A press counts only when the pointer did not drag the map. */
  const press = (act: () => void) => () => {
    if (!dragged.current) act();
  };

  const handleGround = (event: React.MouseEvent) => {
    if (!onSquare || dragged.current || !svgRef.current) return;
    const box = svgRef.current.getBoundingClientRect();
    const x = Math.round(view.x + (event.clientX - box.left - box.width / 2) / view.scale);
    const y = Math.round(view.y - (event.clientY - box.top - box.height / 2) / view.scale);
    onSquare(x, y);
  };

  const width = (size.width / view.scale) * U;
  const height = (size.height / view.scale) * U;
  const picked = pickedId == null ? undefined : model.roomById.get(pickedId);
  const here = hereId == null ? undefined : model.roomById.get(hereId);
  const wayIds = new Set(route.length > 1 ? route.map((room) => room.id) : []);
  const shown = model.rooms.filter((room) => room.floor === floor);
  const below = floor === 0 ? [] : model.rooms.filter((room) => room.floor === 0);
  const showNames = view.scale >= ROOM_NAMES_FROM;
  const stop = picked?.floor === floor ? picked.id : shown[0]?.id;

  const walk = (room: PlacedRoom, event: React.KeyboardEvent) => {
    const name = { ArrowUp: 'north', ArrowDown: 'south', ArrowLeft: 'west', ArrowRight: 'east' }[
      event.key
    ];
    const side = SIDES.find((each) => each.name === name);
    if (!side) return pressKey(event, () => onPick(room));
    event.preventDefault();
    const choice = model.sideOf(room, side);
    if (choice && choice.kind !== 'add') {
      onPick(choice.to);
      svgRef.current?.querySelector<SVGGElement>(`[data-room="${choice.to.id}"]`)?.focus();
    }
  };

  const streetLine = ({ a, b }: { a: PlacedRoom; b: PlacedRoom }) => (
    <line
      key={`${a.id}-${b.id}`}
      x1={a.x * U}
      y1={-a.y * U}
      x2={b.x * U}
      y2={-b.y * U}
      strokeWidth={5}
      className="stroke-foreground"
      opacity={0.6}
    />
  );

  const plusesOn =
    onSide && picked && picked.floor === floor && !onSquare && view.scale >= PLUSES_FROM
      ? picked
      : null;
  // A name under the pluses cannot be read; the picked room's panel says it.
  const labels = mapLabels(model, floor, view.scale).filter(
    ({ x, y }) => !plusesOn || Math.abs(x - plusesOn.x) > 1 || Math.abs(y - plusesOn.y) > 0
  );

  return (
    <svg
      ref={svgRef}
      viewBox={`${view.x * U - width / 2} ${-view.y * U - height / 2} ${width} ${height}`}
      className={`block ${className} w-full touch-none select-none border border-border bg-card ${
        onSquare ? 'cursor-crosshair' : 'cursor-grab'
      }`}
      role="application"
      aria-label="City map. Drag to move it and scroll to zoom. With a room picked, the arrow keys walk the streets."
      onPointerDown={handleDown}
      onPointerMove={handleMove}
      onPointerUp={handleEnd}
      onPointerCancel={handleEnd}
      onPointerLeave={(event) => {
        if (!dragged.current) handleEnd(event);
      }}
      onClick={handleGround}
      data-testid="city-map"
    >
      {below.length > 0 && (
        <g opacity={0.22} aria-hidden="true">
          {below.map((room) => (
            <rect
              key={room.id}
              x={room.x * U - 43}
              y={-room.y * U - 43}
              width={86}
              height={86}
              style={{ fill: model.fillOf(room.area_id) }}
            />
          ))}
        </g>
      )}
      <g aria-hidden="true">
        {model.streets.filter(({ a, b }) => a.floor === floor && b.floor === floor).map(streetLine)}
        {model.streetSquares
          .filter((square) => square.floor === floor && !model.roomAt(square.x, square.y, floor))
          .map((square) => (
            <rect
              key={`${square.x},${square.y},${square.across}`}
              x={square.x * U - (square.across ? 50 : 18)}
              y={-square.y * U - (square.across ? 18 : 50)}
              width={square.across ? 100 : 36}
              height={square.across ? 36 : 100}
              style={{ fill: model.fillOf(square.areaId) }}
              data-testid="street-square"
            />
          ))}
      </g>
      {/* Under the squares, so the way never crosses a room's name. */}
      <g aria-hidden="true">
        {route.slice(1).map((room, index) => {
          const from = route[index];
          if (from.id === room.id || from.floor !== floor || room.floor !== floor) return null;
          return (
            <line
              key={`${from.id}-${room.id}`}
              x1={from.x * U}
              y1={-from.y * U}
              x2={room.x * U}
              y2={-room.y * U}
              strokeWidth={18}
              className={WAY_LINE}
              data-testid="way"
            />
          );
        })}
      </g>
      {shown.map((room) => (
        <RoomSquare
          key={room.id}
          room={room}
          model={model}
          picked={room.id === pickedId}
          onWay={wayIds.has(room.id)}
          showName={showNames}
          tabIndex={room.id === stop ? 0 : -1}
          onPick={press(() => onPick(room))}
          onOpen={onOpen && press(() => onOpen(room))}
          onKeyDown={(event) => walk(room, event)}
        />
      ))}
      <Borders model={model} rooms={shown} floor={floor} />
      {here?.floor === floor && <Here room={here} />}
      <g aria-hidden="true" pointerEvents="none">
        {labels.map((label) => (
          <text
            key={label.id}
            x={label.x * U}
            y={-label.y * U}
            fontSize={(15 / view.scale) * U}
            strokeWidth={(5 / view.scale) * U}
            textAnchor="middle"
            dominantBaseline="middle"
            className={`fill-foreground stroke-card font-serif font-bold ${label.unfinished ? 'italic' : ''}`}
            style={{ paintOrder: 'stroke', strokeLinejoin: 'round' }}
          >
            {label.text}
          </text>
        ))}
      </g>
      {plusesOn && onSide && <Pluses model={model} room={plusesOn} press={press} onSide={onSide} />}
      {plusesOn && onInside && (
        <MapButton
          label={`Add a room inside ${plusesOn.name}`}
          testId="add-inside"
          onPress={press(() => onInside(plusesOn))}
          act={() => onInside(plusesOn)}
        >
          <RoundButton x={plusesOn.x * U + 43} y={-plusesOn.y * U - 43} sign="★" />
        </MapButton>
      )}
    </svg>
  );
}

interface MapControlsProps {
  model: CityModel;
  floor: number;
  onFloor: (floor: number) => void;
  onView: CityMapProps['onView'];
  onWhole: () => void;
}

/** Zoom, the whole city, and the level shown. */
export function MapControls({ model, floor, onFloor, onView, onWhole }: MapControlsProps) {
  const button = (label: string, act: () => void, name?: string) => (
    <Button type="button" variant="outline" size="sm" aria-label={name} onClick={act}>
      {label}
    </Button>
  );
  return (
    <>
      {button('−', () => onView((now) => zoomView(now, 1 / ZOOM_STEP)), 'Zoom out')}
      {button('+', () => onView((now) => zoomView(now, ZOOM_STEP)), 'Zoom in')}
      {button('Whole city', onWhole)}
      {model.floors.length > 1 && (
        <fieldset className="flex gap-1" aria-label="Level">
          {model.floors.map((each) => (
            <Button
              key={each}
              type="button"
              variant={each === floor ? 'default' : 'outline'}
              size="sm"
              aria-pressed={each === floor}
              onClick={() => onFloor(each)}
            >
              {floorName(each)}
            </Button>
          ))}
        </fieldset>
      )}
    </>
  );
}

interface RoomSquareProps {
  room: PlacedRoom;
  model: CityModel;
  picked: boolean;
  onWay: boolean;
  showName: boolean;
  tabIndex: number;
  onPick: () => void;
  onOpen?: () => void;
  onKeyDown: (event: React.KeyboardEvent) => void;
}

function RoomSquare({
  room,
  model,
  picked,
  onWay,
  showName,
  tabIndex,
  onPick,
  onOpen,
  onKeyDown,
}: RoomSquareProps) {
  const name = mapName(room.name);
  const lines = showName ? nameLines(name.text) : [];
  const color = model.areaById.get(room.area_id)?.map_color;
  const closed = room.published ? 0 : 3;
  let edge = closed;
  let line = 'stroke-foreground';
  if (onWay) [edge, line] = [7, WAY_LINE];
  if (picked) [edge, line] = [8, 'stroke-primary'];
  return (
    <g
      role="button"
      tabIndex={tabIndex}
      aria-label={room.published ? room.name : `${room.name}, not open to players`}
      aria-pressed={picked}
      className="cursor-pointer outline-none [&:focus-visible>rect]:stroke-ring"
      onClick={onPick}
      onDoubleClick={onOpen}
      onKeyDown={onKeyDown}
      data-room={room.id}
      data-testid={`city-room-${room.id}`}
    >
      <rect
        x={room.x * U - 43}
        y={-room.y * U - 43}
        width={86}
        height={86}
        style={{ fill: model.fillOf(room.area_id) }}
        className={line}
        strokeWidth={edge}
        strokeDasharray={picked || room.published ? undefined : '9 7'}
      />
      {lines.map((line, index) => (
        <text
          key={`${index}-${line}`}
          x={room.x * U}
          y={-room.y * U + (index - (lines.length - 1) / 2) * 16 + 5}
          fontSize={13.5}
          textAnchor="middle"
          className={`fill-foreground ${name.unfinished ? 'italic' : ''}`}
          style={color ? { fill: inkOn(color) } : undefined}
        >
          {line}
        </text>
      ))}
    </g>
  );
}

/** A dot on the corner of the room the character is in. */
function Here({ room }: { room: PlacedRoom }) {
  return (
    <circle
      cx={room.x * U + 30}
      cy={-room.y * U - 30}
      r={13}
      strokeWidth={4}
      className="fill-sky-600 stroke-card dark:fill-sky-400"
      pointerEvents="none"
      data-testid="you-are-here"
    >
      <title>You are here</title>
    </circle>
  );
}

/** A line wherever one area's land stops. */
function Borders({
  model,
  rooms,
  floor,
}: {
  model: CityModel;
  rooms: PlacedRoom[];
  floor: number;
}) {
  const squares = [
    ...rooms.map((room) => ({ x: room.x, y: room.y, areaId: room.area_id })),
    ...model.streetSquares.filter((square) => square.floor === floor),
  ];
  const held = new Map(squares.map((square) => [`${square.x},${square.y}`, square.areaId]));
  return (
    <g aria-hidden="true" pointerEvents="none" className="stroke-foreground" opacity={0.55}>
      {[...held].flatMap(([at, areaId]) => {
        const [x, y] = at.split(',').map(Number);
        return SIDES.filter((side) => held.get(`${x + side.dx},${y + side.dy}`) !== areaId).map(
          (side) => {
            const middleX = (x + side.dx / 2) * U;
            const middleY = -(y + side.dy / 2) * U;
            const [halfX, halfY] = [side.dy ? 50 : 0, side.dx ? 50 : 0];
            return (
              <line
                key={`${at}-${side.name}`}
                x1={middleX - halfX}
                y1={middleY - halfY}
                x2={middleX + halfX}
                y2={middleY + halfY}
                strokeWidth={4}
              />
            );
          }
        );
      })}
    </g>
  );
}

interface MapButtonProps {
  label: string;
  testId: string;
  onPress: () => void;
  act: () => void;
  children: React.ReactNode;
}

function MapButton({ label, testId, onPress, act, children }: MapButtonProps) {
  return (
    <g
      role="button"
      tabIndex={0}
      aria-label={label}
      className="cursor-pointer outline-none [&:focus-visible>circle]:stroke-ring [&:focus-visible>rect]:stroke-ring"
      onClick={onPress}
      onKeyDown={(event) => pressKey(event, act)}
      data-testid={testId}
    >
      <title>{label}</title>
      {children}
    </g>
  );
}

function RoundButton({
  x,
  y,
  sign,
  dashed = false,
}: {
  x: number;
  y: number;
  sign: string;
  dashed?: boolean;
}) {
  return (
    <>
      <circle
        cx={x}
        cy={y}
        r={15}
        className="fill-card stroke-primary"
        strokeWidth={3}
        strokeDasharray={dashed ? '6 5' : undefined}
      />
      <text x={x} y={y + 8} fontSize={24} textAnchor="middle" className="fill-primary font-bold">
        {sign}
      </text>
    </>
  );
}

interface PlusesProps {
  model: CityModel;
  room: PlacedRoom;
  press: (act: () => void) => () => void;
  onSide: NonNullable<CityMapProps['onSide']>;
}

function Pluses({ model, room, press, onSide }: PlusesProps) {
  return SIDES.map((side) => {
    const choice = model.sideOf(room, side);
    if (!choice) return null;
    const act = () => onSide(side, choice);
    const beside = choice.kind === 'add';
    const x = (room.x + side.dx * (beside ? 1 : 0.5)) * U;
    const y = -(room.y + side.dy * (beside ? 1 : 0.5)) * U;
    const label = {
      add: `Add a room to the ${side.name}`,
      insert: `Add a room between here and ${choice.kind === 'insert' ? choice.to.name : ''}`,
      join: `Join to ${choice.kind === 'join' ? choice.to.name : ''}`,
    }[choice.kind];
    return (
      <MapButton
        key={side.name}
        label={label}
        testId={`${choice.kind}-${side.name}`}
        onPress={press(act)}
        act={act}
      >
        {beside ? (
          <>
            <rect
              x={x - 36}
              y={y - 36}
              width={72}
              height={72}
              className="fill-card stroke-primary"
              strokeWidth={3}
              strokeDasharray="8 6"
            />
            <text
              x={x}
              y={y + 15}
              fontSize={46}
              textAnchor="middle"
              className="fill-primary font-bold"
            >
              +
            </text>
          </>
        ) : (
          <RoundButton
            x={x}
            y={y}
            sign={choice.kind === 'join' ? '=' : '+'}
            dashed={choice.kind === 'join'}
          />
        )}
      </MapButton>
    );
  });
}
