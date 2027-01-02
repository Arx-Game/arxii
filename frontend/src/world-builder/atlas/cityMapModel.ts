/**
 * A city's map as shapes to draw (#6002). Pure: `CityMap.tsx` draws what this works out and
 * `CityPage.tsx` decides what a click does.
 *
 * Squares are the server's: north is a higher `y`. The drawing flips it, since a screen's `y`
 * runs down.
 */
import type { CityMap, CityMapArea, CityMapRoom } from '../types';

export interface PlacedRoom extends CityMapRoom {
  x: number;
  y: number;
}

export type SideName = 'north' | 'east' | 'south' | 'west';

export interface Side {
  name: SideName;
  opposite: SideName;
  dx: number;
  dy: number;
}

export const SIDES: Side[] = [
  { name: 'north', opposite: 'south', dx: 0, dy: 1 },
  { name: 'east', opposite: 'west', dx: 1, dy: 0 },
  { name: 'south', opposite: 'north', dx: 0, dy: -1 },
  { name: 'west', opposite: 'east', dx: -1, dy: 0 },
];

/** Two joined rooms, once, whichever way the exits run. */
export interface Street {
  a: PlacedRoom;
  b: PlacedRoom;
}

/** A square a longer street passes over between its two rooms. */
export interface StreetSquare {
  x: number;
  y: number;
  floor: number;
  areaId: number;
  across: boolean;
}

export interface CityModel {
  rooms: PlacedRoom[];
  roomById: Map<number, PlacedRoom>;
  areaById: Map<number, CityMapArea>;
  streets: Street[];
  streetSquares: StreetSquare[];
  floors: number[];
  roomAt: (x: number, y: number, floor: number) => PlacedRoom | undefined;
  /** What the map can do on one side of a room; null when that side is taken. */
  sideOf: (room: PlacedRoom, side: Side) => SideChoice | null;
  fillOf: (areaId: number) => string;
}

export type SideChoice =
  | { kind: 'add' }
  /** The street on that side leads to `to`; a room can be slipped in between. */
  | { kind: 'insert'; to: PlacedRoom }
  /** `to` stands on that side and no street joins the two. */
  | { kind: 'join'; to: PlacedRoom };

const PLACEHOLDER = /^\s*\[PLACEHOLDER\]\s*/i;

/** The name as the map shows it: the marker is left out and the name is set in italics. */
export function mapName(name: string): { text: string; unfinished: boolean } {
  const text = name.replace(PLACEHOLDER, '');
  return { text: text || name, unfinished: text !== name };
}

const DEFAULT_COLORS = [
  '#3f8f5f',
  '#9a4f86',
  '#c28a1e',
  '#4d7ea8',
  '#b5583a',
  '#6f5fb0',
  '#5f7a2e',
  '#7a7468',
];
const SHADES = [22, 34, 46, 28, 40];

/**
 * Each area's fill. A color set by hand is used as it is. Otherwise the land takes a shade of
 * its owner's main color, or of a default color its ward shares while the owner has none.
 */
function areaFills(areas: CityMapArea[]): Map<number, string> {
  const families: string[] = [];
  const members = new Map<string, number>();
  const fills = new Map<number, string>();
  for (const area of areas) {
    if (area.map_color) {
      fills.set(area.id, area.map_color);
      continue;
    }
    const family = area.owner_color || `ward:${area.parent_id ?? area.id}`;
    if (!area.owner_color && !families.includes(family)) families.push(family);
    const base =
      area.owner_color || DEFAULT_COLORS[families.indexOf(family) % DEFAULT_COLORS.length];
    const nth = members.get(family) ?? 0;
    members.set(family, nth + 1);
    const shade = SHADES[nth % SHADES.length];
    fills.set(area.id, `color-mix(in srgb, ${base} ${shade}%, hsl(var(--card)))`);
  }
  return fills;
}

/** Black or white, whichever reads better on a color set by hand. */
export function inkOn(hex: string): string {
  const [r, g, b] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16));
  return r * 0.3 + g * 0.59 + b * 0.11 > 140 ? '#1b1618' : '#ffffff';
}

/** The `#rrggbb` a fill comes out as on the page, or null where styles are not computed. */
export function shownHex(fill: string): string | null {
  const probe = document.createElement('span');
  probe.style.color = fill;
  document.body.append(probe);
  const shown = getComputedStyle(probe).color;
  probe.remove();
  const parts = shown.match(/[\d.]+/g)?.slice(0, 3);
  if (parts?.length !== 3) return null;
  // `color-mix` comes back as `color(srgb r g b)`, from 0 to 1.
  const scale = shown.startsWith('color(') ? 255 : 1;
  const hex = parts.map((part) =>
    Math.round(Number(part) * scale)
      .toString(16)
      .padStart(2, '0')
  );
  return `#${hex.join('')}`;
}

const key = (x: number, y: number, floor: number) => `${x},${y},${floor}`;

function squaresBetween(a: PlacedRoom, b: PlacedRoom): StreetSquare[] {
  if (a.floor !== b.floor || (a.x !== b.x && a.y !== b.y)) return [];
  const across = a.y === b.y;
  const [low, high] = across
    ? [Math.min(a.x, b.x), Math.max(a.x, b.x)]
    : [Math.min(a.y, b.y), Math.max(a.y, b.y)];
  const aStarts = across ? a.x === low : a.y === low;
  const near = aStarts ? a : b;
  return Array.from({ length: Math.max(0, high - low - 1) }, (_, step) => {
    const at = low + step + 1;
    return {
      x: across ? at : a.x,
      y: across ? a.y : at,
      floor: a.floor,
      areaId: near.area_id,
      across,
    };
  });
}

function isPlaced(room: CityMapRoom): room is PlacedRoom {
  return room.x != null && room.y != null;
}

/** Whether `to` lies straight along `side` from `from`, at any distance. */
function liesAlong(from: PlacedRoom, to: PlacedRoom, side: Side): boolean {
  const far = (to.x - from.x) * side.dx + (to.y - from.y) * side.dy;
  return (
    from.floor === to.floor &&
    far > 0 &&
    to.x === from.x + side.dx * far &&
    to.y === from.y + side.dy * far
  );
}

export function buildCityModel(map: Pick<CityMap, 'areas' | 'rooms' | 'exits'>): CityModel {
  const rooms = map.rooms.filter(isPlaced);
  const roomById = new Map(rooms.map((room) => [room.id, room]));
  const areaById = new Map(map.areas.map((area) => [area.id, area]));
  const squares = new Map(rooms.map((room) => [key(room.x, room.y, room.floor), room]));
  // Which room each room's streets lead to, by the side they leave from.
  const leads = new Map<string, PlacedRoom>();
  // Sides whose exit goes somewhere the map cannot draw, so nothing can be added there.
  const taken = new Set(
    map.rooms.flatMap((room) => room.leads_off.map((side) => `${room.id}:${side}`))
  );
  const streets = new Map<string, Street>();
  for (const exit of map.exits) {
    const from = roomById.get(exit.from_room_id);
    const to = roomById.get(exit.to_room_id);
    if (from && !to) taken.add(`${from.id}:${exit.name.trim().toLowerCase()}`);
    if (!from || !to || from === to) continue;
    streets.set(`${Math.min(from.id, to.id)}-${Math.max(from.id, to.id)}`, { a: from, b: to });
    const side = SIDES.find((each) => each.name === exit.name.trim().toLowerCase());
    if (!side) continue;
    leads.set(`${from.id}:${side.name}`, to);
    // A one-way street still takes up the side it arrives on.
    if (!leads.has(`${to.id}:${side.opposite}`)) leads.set(`${to.id}:${side.opposite}`, from);
  }
  const fills = areaFills(map.areas);
  const roomAt = (x: number, y: number, floor: number) => squares.get(key(x, y, floor));
  return {
    rooms,
    roomById,
    areaById,
    streets: [...streets.values()],
    streetSquares: [...streets.values()].flatMap(({ a, b }) => squaresBetween(a, b)),
    floors: [...new Set([0, ...rooms.map((room) => room.floor)])].sort((a, b) => a - b),
    roomAt,
    sideOf: (room, side) => {
      const to = leads.get(`${room.id}:${side.name}`);
      if (to) return liesAlong(room, to, side) ? { kind: 'insert', to } : null;
      if (taken.has(`${room.id}:${side.name}`)) return null;
      const beside = roomAt(room.x + side.dx, room.y + side.dy, room.floor);
      // The room beside this one may already have a way out on the side they would meet.
      const facing = beside && `${beside.id}:${side.opposite}`;
      if (facing && (leads.has(facing) || taken.has(facing))) return null;
      return beside ? { kind: 'join', to: beside } : { kind: 'add' };
    },
    fillOf: (areaId) => fills.get(areaId) ?? 'hsl(var(--muted))',
  };
}

export interface MapView {
  /** Pixels for one square. */
  scale: number;
  /** The square in the middle of the window, in map squares. */
  x: number;
  y: number;
}

export const MIN_SCALE = 10;
export const MAX_SCALE = 150;
/** From this scale up each room carries its name; below it neighborhoods do, then wards. */
export const ROOM_NAMES_FROM = 74;
export const AREA_NAMES_FROM = 30;

const clampScale = (scale: number) => Math.min(MAX_SCALE, Math.max(MIN_SCALE, scale));

/** The view that shows all of `rooms` in a window of `width` by `height` pixels. */
export function frameRooms(
  rooms: Pick<PlacedRoom, 'x' | 'y'>[],
  width: number,
  height: number,
  margin = 1.5
): MapView {
  if (rooms.length === 0) return { scale: ROOM_NAMES_FROM, x: 0, y: 0 };
  const xs = rooms.map((room) => room.x);
  const ys = rooms.map((room) => room.y);
  const [left, right] = [Math.min(...xs), Math.max(...xs)];
  const [bottom, top] = [Math.min(...ys), Math.max(...ys)];
  return {
    scale: Math.min(
      110,
      clampScale(
        Math.min(width / (right - left + 1 + margin), height / (top - bottom + 1 + margin))
      )
    ),
    x: (left + right) / 2,
    y: (bottom + top) / 2,
  };
}

/** Zoom while the point `dx`, `dy` pixels from the middle stays under the cursor. */
export function zoomView(view: MapView, factor: number, dx = 0, dy = 0): MapView {
  const scale = clampScale(view.scale * factor);
  return {
    scale,
    x: view.x + dx / view.scale - dx / scale,
    y: view.y - (dy / view.scale - dy / scale),
  };
}

export interface MapLabel {
  id: number;
  text: string;
  unfinished: boolean;
  x: number;
  y: number;
}

/** The nearest room to the middle of a group. */
export const middleRoom = (rooms: PlacedRoom[]): PlacedRoom => fromTheMiddle(rooms)[0];

/** Pixels a letter and a line of a name take on the map, with its outline. */
const LETTER = 9;
const LINE = 20;

/** The rooms of a group from its middle outward, so a bent neighborhood's name lands inside it. */
function fromTheMiddle(rooms: PlacedRoom[]): PlacedRoom[] {
  const x = rooms.reduce((sum, room) => sum + room.x, 0) / rooms.length;
  const y = rooms.reduce((sum, room) => sum + room.y, 0) / rooms.length;
  const away = (room: PlacedRoom) => Math.hypot(room.x - x, room.y - y);
  return [...rooms].sort((a, b) => away(a) - away(b));
}

/**
 * The names drawn over the map at this zoom: neighborhoods, then the areas they are in once
 * the map is too small to read those. Empty while the rooms carry their own names. The
 * largest group is named first. A name that would be drawn over one already there moves to
 * another room of its group, and is left out when none has the space.
 */
export function mapLabels(model: CityModel, floor: number, scale: number): MapLabel[] {
  if (scale >= ROOM_NAMES_FROM) return [];
  const groups = new Map<number, PlacedRoom[]>();
  for (const room of model.rooms) {
    if (room.floor !== floor) continue;
    const area = model.areaById.get(room.area_id);
    const parent = area?.parent_id == null ? undefined : model.areaById.get(area.parent_id);
    // A neighborhood right under the city keeps its own name at every zoom.
    const wide =
      scale < AREA_NAMES_FROM && parent && parent.parent_id !== null && parent.level < 40;
    const id = wide ? parent.id : room.area_id;
    groups.set(id, [...(groups.get(id) ?? []), room]);
  }
  const labels: MapLabel[] = [];
  for (const [id, rooms] of [...groups].sort(([, a], [, b]) => b.length - a.length)) {
    const name = mapName(model.areaById.get(id)?.name ?? '');
    const place = fromTheMiddle(rooms).find((room) =>
      labels.every(
        (label) =>
          Math.abs(label.x - room.x) * scale >=
            ((label.text.length + name.text.length) / 2) * LETTER ||
          Math.abs(label.y - room.y) * scale >= LINE
      )
    );
    if (place) labels.push({ id, ...name, x: place.x, y: place.y });
  }
  return labels;
}

/** A name in up to four short lines, for a square. */
export function nameLines(name: string, width = 10): string[] {
  const lines = [''];
  for (const word of name.split(/\s+/)) {
    const last = lines.at(-1);
    if (last && `${last} ${word}`.length > width) lines.push(word);
    else lines[lines.length - 1] = `${last} ${word}`.trim();
  }
  if (lines.length <= 4) return lines;
  return [...lines.slice(0, 3), `${lines[3]}…`];
}

export function floorName(floor: number): string {
  if (floor === 0) return 'Ground';
  const name = floor > 0 ? 'Upper level' : 'Lower level';
  return Math.abs(floor) === 1 ? name : `${name} ${Math.abs(floor)}`;
}
