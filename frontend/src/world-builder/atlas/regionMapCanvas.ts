/**
 * The region map's drawing and hit-testing, kept pure so it can be tested without a
 * canvas (#4242). A pip is a 10-mile square; `PIP_PX` is its size on the canvas at
 * zoom 1. World coordinates come from the server; the canvas is region-local, so
 * every world pip is shifted by the region's first pip before drawing.
 */
import type { LatticeView } from './latticeState';
import type { Label } from './mapViews';
import { applyNameStyle, NAME_STYLES, nameText } from './nameStyles';
import type { RegionMapFootprint, RegionMapPips, RegionMapSummary } from '../types';

export const PIP_PX = 6;
/** Zoomed out past this the per-cell lines would be a solid wash, so they are not drawn (#5009). */
export const MAP_CELL_LINES_HIDE_BELOW = 0.3;
/** A seat dot's radius on the names layer, in screen pixels at every zoom. */

/** Flat colour per terrain: the first pass the owner ruled; tile art is a later styling pass. */
export const TERRAIN_COLORS: Record<string, string> = {
  water: '#7d9ec4',
  lake: '#8fb3d6',
  plain: '#d9d6a3',
  forest: '#5f9a5a',
  hill: '#b6a66f',
  mountain: '#8d8781',
  marsh: '#6f9c86',
  desert: '#e3cf8e',
  tundra: '#b8a98c',
  glacier: '#e9f0f4',
};
const RIVER_COLOR = '#3f6ea8';
/** A river's line width on the canvas at zoom 1: a third of a pip. */
const RIVER_LINE_PX = 2;
/** Half the length of the dash a river pip with no river neighbour draws, in pips. */
const RIVER_DASH_HALF = 0.3;
const CELL_LINE_COLOR = 'rgba(40, 32, 20, 0.22)';
const COAST_COLOR = 'rgba(30, 50, 80, 0.45)';
const WATER_TERRAINS = new Set(['water', 'lake']);

export function pipKey(x: number, y: number): string {
  return `${x},${y}`;
}

export function regionBounds(region: RegionMapSummary) {
  const per = region.pips_per_cell;
  const x0 = region.anchor_x * per;
  const y0 = region.anchor_y * per;
  return {
    x0,
    y0,
    width: region.width_cells * per,
    height: region.height_cells * per,
    per,
  };
}

/**
 * The world pip under a pointer position. `rect` is the viewport's bounding box,
 * `view` the zoom and pan of the canvas inside it. `null` outside the region.
 */
export function pipAt(
  region: RegionMapSummary,
  view: LatticeView,
  rect: { left: number; top: number },
  clientX: number,
  clientY: number
): [number, number] | null {
  const b = regionBounds(region);
  const localX = (clientX - rect.left - view.panX) / view.zoom / PIP_PX;
  const localY = (clientY - rect.top - view.panY) / view.zoom / PIP_PX;
  const x = Math.floor(localX);
  const y = Math.floor(localY);
  if (x < 0 || y < 0 || x >= b.width || y >= b.height) return null;
  return [b.x0 + x, b.y0 + y];
}

/** A stable colour for a holder: hue from the org id; open and unclaimed land share a grey. */
export function holderColor(orgId: number | null, alpha = 0.45): string {
  if (orgId == null) return `rgba(120, 110, 100, ${alpha})`;
  const hue = (orgId * 137.508) % 360;
  return `hsla(${hue.toFixed(0)}, 62%, 42%, ${alpha})`;
}

/** The lowest-level footprint holding a pip, or null for open ground. */
export function footprintAt(
  footprints: RegionMapFootprint[],
  x: number,
  y: number
): RegionMapFootprint | null {
  const key = pipKey(x, y);
  let best: RegionMapFootprint | null = null;
  for (const footprint of footprints) {
    if (best && footprint.level >= best.level) continue;
    if (footprint.pips.some(([px, py]) => pipKey(px, py) === key)) best = footprint;
  }
  return best;
}

export function centroid(pips: [number, number][]): [number, number] {
  if (pips.length === 0) return [0, 0];
  let sx = 0;
  let sy = 0;
  for (const [x, y] of pips) {
    sx += x;
    sy += y;
  }
  return [sx / pips.length, sy / pips.length];
}

export interface DrawOptions {
  /** World pips being added or removed in a drag, drawn as a dashed outline. */
  pending?: Set<string>;
  pendingRemove?: boolean;
  selectedAreaId?: number | null;
  /**
   * Footprints to draw an edge around (#4905): the one being carved, or the one
   * selected. Every other footprint is shading only, so neighbours read as colour
   * fields while staff work.
   */
  outlineAreaIds?: ReadonlySet<number>;
  /**
   * Border lines by area id and width (#5056): the tier below the view's anchor, and in
   * Domain-Vassal every tier beneath, drawn after every fill so a neighbour's shading never
   * covers a line. A bordered footprint is not emphasised.
   */
  borderWidths?: ReadonlyMap<number, number>;
  /**
   * A title's Historical Charter (#4983): the union of its chartered fiefs' pips, drawn
   * as a dashed ghost outline over the de facto shading, never filled.
   */
  ghostPips?: ReadonlySet<string>;
  /** False hides the per-cell lines (zoomed far out, #5009); default true. */
  cellLines?: boolean;
  /**
   * Footprints under an open regional event (#5080): a blight, a war, a famine. Tinted
   * over the holder shading after every fill, so the strike reads whoever holds the land.
   */
  struckAreaIds?: ReadonlySet<number>;
}

/** The regional-event tint (#5080): ash over the holder's colour. */
export const STRIKE_COLOR = 'rgba(70, 20, 20, 0.45)';

/**
 * Draw the whole map at zoom 1 onto a canvas sized to the region. Terrain first,
 * then the coast, cell lines, footprints by holder, rivers over them, the charter ghost
 * and the drag preview. Seats and names are drawn by `drawNamesLayer` on a screen-space canvas
 * over the viewport (#5030), so they stay crisp and legible at every zoom.
 */
export function drawRegionMap(
  ctx: CanvasRenderingContext2D,
  data: RegionMapPips,
  options: DrawOptions = {}
): void {
  const b = regionBounds(data.region);
  const W = b.width * PIP_PX;
  const H = b.height * PIP_PX;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = TERRAIN_COLORS.water;
  ctx.fillRect(0, 0, W, H);

  const terrainAt = drawTerrain(ctx, data, b);
  drawCoast(ctx, data, b, terrainAt);
  if (options.cellLines !== false) drawCellLines(ctx, b);
  const footprints = [...data.footprints].sort((a, c) => c.level - a.level);
  drawFootprints(ctx, footprints, b, options);
  // #5189: over the holders' fills, or a river through held land is washed out
  drawRivers(ctx, data, b);
  drawStruck(ctx, footprints, b, options);
  drawGhost(ctx, b, options);
  drawPendingPips(ctx, b, options);
}

/** The county line (owner ruling 2026-12-07), in screen pixels at every zoom. */
export const COUNTY_LINE_PX = 1.5;
const COUNTY_LINE_COLOR = 'rgba(26, 20, 12, 0.85)';

/**
 * The outer edges of each footprint as flat `[x1, y1, x2, y2, ...]` segments on pip
 * corners (pip (x, y) spans x..x+1 and y..y+1), in world pips. An edge two of the
 * footprints share is listed once.
 */
export function edgeSegments(footprints: RegionMapFootprint[]): number[] {
  const out: number[] = [];
  const seen = new Set<string>();
  const push = (x1: number, y1: number, x2: number, y2: number) => {
    const key = `${x1},${y1},${x2},${y2}`;
    if (seen.has(key)) return;
    seen.add(key);
    out.push(x1, y1, x2, y2);
  };
  for (const footprint of footprints) {
    const own = new Set(footprint.pips.map(([x, y]) => pipKey(x, y)));
    for (const [x, y] of footprint.pips) {
      if (!own.has(pipKey(x, y - 1))) push(x, y, x + 1, y);
      if (!own.has(pipKey(x, y + 1))) push(x, y + 1, x + 1, y + 1);
      if (!own.has(pipKey(x - 1, y))) push(x, y, x, y + 1);
      if (!own.has(pipKey(x + 1, y))) push(x + 1, y, x + 1, y + 1);
    }
  }
  return out;
}

/** A seat marker in screen pixels: its centre and radius. */
export interface ScreenMarker {
  x: number;
  y: number;
  r: number;
}

/**
 * The names layer (#5030): a viewport-sized canvas over the map, untransformed, redrawn on
 * every view, zoom or pan change. `markers` and `labels` are already in screen pixels; a
 * capital's marker is larger than a plain barony's (#5157). `ghost` is the marker a seat
 * drag carries under the pointer. `countyEdges` are `edgeSegments` already in screen
 * pixels, stroked first so every marker and name lies over them.
 */
export function drawNamesLayer(
  ctx: CanvasRenderingContext2D,
  size: { width: number; height: number },
  markers: ScreenMarker[],
  labels: Label[],
  ghost: ScreenMarker | null = null,
  countyEdges: number[] = []
): void {
  ctx.clearRect(0, 0, size.width, size.height);
  if (countyEdges.length > 0) {
    ctx.strokeStyle = COUNTY_LINE_COLOR;
    ctx.lineWidth = COUNTY_LINE_PX;
    ctx.beginPath();
    for (let i = 0; i < countyEdges.length; i += 4) {
      ctx.moveTo(countyEdges[i], countyEdges[i + 1]);
      ctx.lineTo(countyEdges[i + 2], countyEdges[i + 3]);
    }
    ctx.stroke();
  }
  ctx.fillStyle = '#1a140c';
  ctx.strokeStyle = 'rgba(255, 250, 240, 0.9)';
  ctx.lineWidth = 1.5;
  for (const marker of markers) {
    ctx.beginPath();
    ctx.arc(marker.x, marker.y, marker.r, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  // the sprawl names first, largest first, so every smaller name lies over them
  const ordered = [...labels].sort((a, b) => NAME_STYLES[b.tier].px - NAME_STYLES[a.tier].px);
  for (const label of ordered) {
    const style = NAME_STYLES[label.tier];
    applyNameStyle(ctx, label.tier);
    const text = nameText(label.text, label.tier);
    ctx.lineWidth = style.haloWidth;
    ctx.strokeStyle = style.halo;
    ctx.fillStyle = style.fill;
    ctx.strokeText(text, label.x, label.y);
    ctx.fillText(text, label.x, label.y);
  }
  if ('letterSpacing' in ctx) ctx.letterSpacing = '0px';
  if (ghost) {
    ctx.fillStyle = 'rgba(26, 94, 42, 0.75)';
    ctx.beginPath();
    ctx.arc(ghost.x, ghost.y, ghost.r, 0, Math.PI * 2);
    ctx.fill();
  }
}

/** The outer edge of a set of pips, as a dashed line (#4983). */
function drawGhost(ctx: CanvasRenderingContext2D, b: RegionBounds, options: DrawOptions) {
  const ghost = options.ghostPips;
  if (!ghost || ghost.size === 0) return;
  ctx.save();
  ctx.setLineDash([4, 3]);
  ctx.strokeStyle = '#1a140c';
  ctx.lineWidth = 2;
  ctx.beginPath();
  for (const key of ghost) {
    const [x, y] = key.split(',').map(Number);
    const px = (x - b.x0) * PIP_PX;
    const py = (y - b.y0) * PIP_PX;
    if (!ghost.has(pipKey(x, y - 1))) {
      ctx.moveTo(px, py);
      ctx.lineTo(px + PIP_PX, py);
    }
    if (!ghost.has(pipKey(x, y + 1))) {
      ctx.moveTo(px, py + PIP_PX);
      ctx.lineTo(px + PIP_PX, py + PIP_PX);
    }
    if (!ghost.has(pipKey(x - 1, y))) {
      ctx.moveTo(px, py);
      ctx.lineTo(px, py + PIP_PX);
    }
    if (!ghost.has(pipKey(x + 1, y))) {
      ctx.moveTo(px + PIP_PX, py);
      ctx.lineTo(px + PIP_PX, py + PIP_PX);
    }
  }
  ctx.stroke();
  ctx.restore();
}

export type RegionBounds = ReturnType<typeof regionBounds>;

function drawTerrain(ctx: CanvasRenderingContext2D, data: RegionMapPips, b: RegionBounds) {
  const terrainAt = new Map<string, string>();
  for (const [x, y, terrain] of data.pips) {
    terrainAt.set(pipKey(x, y), terrain);
    ctx.fillStyle = TERRAIN_COLORS[terrain] ?? '#c0c0c0';
    ctx.fillRect((x - b.x0) * PIP_PX, (y - b.y0) * PIP_PX, PIP_PX, PIP_PX);
  }
  return terrainAt;
}

/** One piece of a river's line, between two pip centres: `[x1, y1, x2, y2]` in pips. */
export type RiverSegment = [number, number, number, number];

/**
 * The line that joins the river pips (#5189): a river is one unbroken line through the
 * middle of its pips, never a mark per pip. Each river pip joins the river pip to its
 * right and the one below it. It joins a diagonal neighbour only when neither pip
 * between the two is a river, so a bend draws as a corner and not as a filled triangle.
 * A river pip with no river neighbour draws a short dash, so it can still be seen and
 * erased.
 */
export function riverSegments(pips: readonly (readonly [number, number])[]): RiverSegment[] {
  const river = new Set(pips.map(([x, y]) => pipKey(x, y)));
  const has = (x: number, y: number) => river.has(pipKey(x, y));
  const out: RiverSegment[] = [];
  for (const [x, y] of pips) {
    const cx = x + 0.5;
    const cy = y + 0.5;
    const right = has(x + 1, y);
    const below = has(x, y + 1);
    const left = has(x - 1, y);
    if (right) out.push([cx, cy, cx + 1, cy]);
    if (below) out.push([cx, cy, cx, cy + 1]);
    const downRight = has(x + 1, y + 1) && !right && !below;
    const downLeft = has(x - 1, y + 1) && !left && !below;
    if (downRight) out.push([cx, cy, cx + 1, cy + 1]);
    if (downLeft) out.push([cx, cy, cx - 1, cy + 1]);
    const above = has(x, y - 1) || has(x - 1, y - 1) || has(x + 1, y - 1);
    const alone = !right && !below && !left && !above && !has(x + 1, y + 1) && !has(x - 1, y + 1);
    if (alone) out.push([cx - RIVER_DASH_HALF, cy, cx + RIVER_DASH_HALF, cy]);
  }
  return out;
}

function drawRivers(ctx: CanvasRenderingContext2D, data: RegionMapPips, b: RegionBounds) {
  const rivers = data.pips
    .filter(([, , , river]) => river)
    .map(([x, y]) => [x, y] as [number, number]);
  if (rivers.length === 0) return;
  ctx.save();
  ctx.strokeStyle = RIVER_COLOR;
  ctx.lineWidth = RIVER_LINE_PX;
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.beginPath();
  for (const [x1, y1, x2, y2] of riverSegments(rivers)) {
    ctx.moveTo((x1 - b.x0) * PIP_PX, (y1 - b.y0) * PIP_PX);
    ctx.lineTo((x2 - b.x0) * PIP_PX, (y2 - b.y0) * PIP_PX);
  }
  ctx.stroke();
  ctx.restore();
}

function drawCoast(
  ctx: CanvasRenderingContext2D,
  data: RegionMapPips,
  b: RegionBounds,
  terrainAt: Map<string, string>
) {
  // the coast: land pips with water to the east or south get an edge, read from neighbours
  ctx.strokeStyle = COAST_COLOR;
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (const [x, y, terrain] of data.pips) {
    const land = !WATER_TERRAINS.has(terrain);
    const east = terrainAt.get(pipKey(x + 1, y));
    const south = terrainAt.get(pipKey(x, y + 1));
    const px = (x - b.x0) * PIP_PX;
    const py = (y - b.y0) * PIP_PX;
    if (east !== undefined && land !== !WATER_TERRAINS.has(east)) {
      ctx.moveTo(px + PIP_PX, py);
      ctx.lineTo(px + PIP_PX, py + PIP_PX);
    }
    if (south !== undefined && land !== !WATER_TERRAINS.has(south)) {
      ctx.moveTo(px, py + PIP_PX);
      ctx.lineTo(px + PIP_PX, py + PIP_PX);
    }
  }
  ctx.stroke();
}

function drawCellLines(ctx: CanvasRenderingContext2D, b: RegionBounds) {
  const W = b.width * PIP_PX;
  const H = b.height * PIP_PX;
  // cell lines every ten pips
  ctx.strokeStyle = CELL_LINE_COLOR;
  ctx.beginPath();
  for (let cx = 0; cx <= b.width; cx += b.per) {
    ctx.moveTo(cx * PIP_PX + 0.5, 0);
    ctx.lineTo(cx * PIP_PX + 0.5, H);
  }
  for (let cy = 0; cy <= b.height; cy += b.per) {
    ctx.moveTo(0, cy * PIP_PX + 0.5);
    ctx.lineTo(W, cy * PIP_PX + 0.5);
  }
  ctx.stroke();
}

function drawFootprints(
  ctx: CanvasRenderingContext2D,
  footprints: RegionMapFootprint[],
  b: RegionBounds,
  options: DrawOptions
) {
  // footprints: largest first so a barony draws over its county
  for (const footprint of footprints) {
    const outlined = options.outlineAreaIds?.has(footprint.area_id) ?? false;
    const emphasised = outlined || options.selectedAreaId === footprint.area_id;
    ctx.fillStyle = holderColor(footprint.holder_org_id, emphasised ? 0.65 : 0.45);
    for (const [x, y] of footprint.pips) {
      ctx.fillRect((x - b.x0) * PIP_PX, (y - b.y0) * PIP_PX, PIP_PX, PIP_PX);
    }
    if (outlined) drawFootprintOutline(ctx, footprint, b);
  }
  // borders (#5056): lightest first, so a duchy's line sits over its counties' lines
  const bordered = footprints
    .filter((f) => options.borderWidths?.has(f.area_id))
    .sort((a, c) => options.borderWidths!.get(a.area_id)! - options.borderWidths!.get(c.area_id)!);
  for (const footprint of bordered) {
    drawFootprintOutline(ctx, footprint, b, options.borderWidths!.get(footprint.area_id)!);
  }
}

function drawStruck(
  ctx: CanvasRenderingContext2D,
  footprints: RegionMapFootprint[],
  b: RegionBounds,
  options: DrawOptions
) {
  const struck = options.struckAreaIds;
  if (!struck || struck.size === 0) return;
  // one tint per pip, whichever footprints under the event share it
  const done = new Set<string>();
  ctx.fillStyle = STRIKE_COLOR;
  for (const footprint of footprints) {
    if (!struck.has(footprint.area_id)) continue;
    for (const [x, y] of footprint.pips) {
      const key = pipKey(x, y);
      if (done.has(key)) continue;
      done.add(key);
      ctx.fillRect((x - b.x0) * PIP_PX, (y - b.y0) * PIP_PX, PIP_PX, PIP_PX);
    }
  }
}

function drawFootprintOutline(
  ctx: CanvasRenderingContext2D,
  footprint: RegionMapFootprint,
  b: RegionBounds,
  lineWidth = 2
) {
  const own = new Set(footprint.pips.map(([x, y]) => pipKey(x, y)));
  ctx.strokeStyle = '#1a140c';
  ctx.lineWidth = lineWidth;
  ctx.beginPath();
  for (const [x, y] of footprint.pips) {
    const px = (x - b.x0) * PIP_PX;
    const py = (y - b.y0) * PIP_PX;
    if (!own.has(pipKey(x, y - 1))) {
      ctx.moveTo(px, py);
      ctx.lineTo(px + PIP_PX, py);
    }
    if (!own.has(pipKey(x, y + 1))) {
      ctx.moveTo(px, py + PIP_PX);
      ctx.lineTo(px + PIP_PX, py + PIP_PX);
    }
    if (!own.has(pipKey(x - 1, y))) {
      ctx.moveTo(px, py);
      ctx.lineTo(px, py + PIP_PX);
    }
    if (!own.has(pipKey(x + 1, y))) {
      ctx.moveTo(px + PIP_PX, py);
      ctx.lineTo(px + PIP_PX, py + PIP_PX);
    }
  }
  ctx.stroke();
}

function drawPendingPips(ctx: CanvasRenderingContext2D, b: RegionBounds, options: DrawOptions) {
  // the drag in progress
  if (options.pending && options.pending.size > 0) {
    ctx.save();
    ctx.setLineDash([3, 2]);
    ctx.strokeStyle = options.pendingRemove ? '#a0121b' : '#1a5e2a';
    ctx.lineWidth = 2;
    for (const key of options.pending) {
      const [x, y] = key.split(',').map(Number);
      ctx.strokeRect((x - b.x0) * PIP_PX + 1, (y - b.y0) * PIP_PX + 1, PIP_PX - 2, PIP_PX - 2);
    }
    ctx.restore();
  }
}
