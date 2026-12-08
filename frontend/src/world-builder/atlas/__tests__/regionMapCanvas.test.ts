import { describe, expect, it, vi } from 'vitest';

import type { RegionMapFootprint, RegionMapPips, RegionMapSummary } from '../../types';
import { DEFAULT_VIEW } from '../latticeState';
import type { Label } from '../mapViews';
import {
  centroid,
  COUNTY_LINE_PX,
  drawNamesLayer,
  drawRegionMap,
  edgeSegments,
  TERRAIN_COLORS,
  footprintAt,
  holderColor,
  PIP_PX,
  pipAt,
  regionBounds,
  riverSegments,
  STRIKE_COLOR,
} from '../regionMapCanvas';

const region: RegionMapSummary = {
  id: 1,
  name: 'Catenys',
  area: null,
  area_name: '',
  anchor_x: 5,
  anchor_y: 3,
  width_cells: 2,
  height_cells: 2,
  pips_per_cell: 10,
  created_at: '',
  latest_upload: null,
};

const footprints: RegionMapFootprint[] = [
  {
    area_id: 10,
    name: 'County',
    level: 53,
    level_display: 'County',
    parent_id: null,
    realm_id: 1,
    holder_org_id: 4,
    holder_name: 'House A',
    title_id: 100,
    seat: [52, 31],
    pips: [
      [51, 31],
      [52, 31],
      [51, 32],
    ],
    charters: [],
  },
  {
    area_id: 11,
    name: 'Barony',
    level: 40,
    level_display: 'Barony',
    parent_id: 10,
    realm_id: 1,
    holder_org_id: 4,
    holder_name: 'House A',
    title_id: 101,
    seat: [52, 31],
    pips: [[52, 31]],
    charters: [],
  },
];

describe('regionMapCanvas', () => {
  it('shifts the region to its first world pip', () => {
    expect(regionBounds(region)).toEqual({ x0: 50, y0: 30, width: 20, height: 20, per: 10 });
  });

  it('finds the world pip under a pointer, through zoom and pan', () => {
    const rect = { left: 100, top: 200 };
    expect(pipAt(region, DEFAULT_VIEW, rect, 100 + PIP_PX * 2.5, 200 + PIP_PX * 1.5)).toEqual([
      52, 31,
    ]);
    const view = { zoom: 2, panX: 10, panY: 20 };
    expect(
      pipAt(region, view, rect, 100 + 10 + PIP_PX * 2 * 3.5, 200 + 20 + PIP_PX * 2 * 0.5)
    ).toEqual([53, 30]);
    expect(pipAt(region, DEFAULT_VIEW, rect, 99, 200)).toBeNull();
    expect(pipAt(region, DEFAULT_VIEW, rect, 100 + PIP_PX * 20, 200)).toBeNull();
  });

  it('answers the lowest footprint holding a pip, or open ground', () => {
    expect(footprintAt(footprints, 52, 31)?.name).toBe('Barony');
    expect(footprintAt(footprints, 51, 31)?.name).toBe('County');
    expect(footprintAt(footprints, 60, 40)).toBeNull();
  });

  it('colours holders stably and open ground grey', () => {
    expect(holderColor(4)).toBe(holderColor(4));
    expect(holderColor(4)).not.toBe(holderColor(5));
    expect(holderColor(null)).toContain('rgba(120, 110, 100');
  });

  it('centres a label on the footprint', () => {
    expect(centroid(footprints[0].pips)).toEqual([51 + 1 / 3, 31 + 1 / 3]);
    expect(centroid([])).toEqual([0, 0]);
  });
});

function recordingCanvas() {
  const paints: { style: string; rect: number[] }[] = [];
  const context = {
    fillStyle: '',
    strokeStyle: '',
    lineWidth: 1,
    font: '',
    textAlign: 'start',
    textBaseline: 'alphabetic',
    clearRect: vi.fn(),
    fillRect: vi.fn(),
    beginPath: vi.fn(),
    moveTo: vi.fn(),
    lineTo: vi.fn(),
    stroke: vi.fn(),
    arc: vi.fn(),
    fill: vi.fn(),
    strokeText: vi.fn(),
    fillText: vi.fn(),
    save: vi.fn(),
    restore: vi.fn(),
    setLineDash: vi.fn(),
    strokeRect: vi.fn(),
  };
  context.fillRect.mockImplementation((...rect: number[]) => {
    paints.push({ style: context.fillStyle, rect });
  });
  return { context, paints, ctx: context as unknown as CanvasRenderingContext2D };
}

const drawingData: RegionMapPips = {
  region,
  terrains: ['plain', 'water'],
  pips: [
    [51, 31, 'plain', true],
    [52, 31, 'water', false],
  ],
  // Deliberately child first: painting must still put its county underneath.
  footprints: [footprints[1], footprints[0]],
  landless_titles: [],
};

describe('riverSegments (#5189)', () => {
  it('joins a straight run into one unbroken line', () => {
    expect(
      riverSegments([
        [2, 5],
        [3, 5],
        [4, 5],
      ])
    ).toEqual([
      [2.5, 5.5, 3.5, 5.5],
      [3.5, 5.5, 4.5, 5.5],
    ]);
  });

  it('draws a bend as a corner, with no line across it', () => {
    // (2,5) -> (3,5) -> (3,6): the diagonal (2,5)-(3,6) would close a triangle
    const segments = riverSegments([
      [2, 5],
      [3, 5],
      [3, 6],
    ]);
    expect(segments).toEqual([
      [2.5, 5.5, 3.5, 5.5],
      [3.5, 5.5, 3.5, 6.5],
    ]);
  });

  it('joins a diagonal step either way when nothing lies between', () => {
    expect(
      riverSegments([
        [2, 5],
        [3, 6],
      ])
    ).toEqual([[2.5, 5.5, 3.5, 6.5]]);
    expect(
      riverSegments([
        [3, 5],
        [2, 6],
      ])
    ).toEqual([[3.5, 5.5, 2.5, 6.5]]);
  });

  it('gives a river pip with no river neighbour a short dash', () => {
    const [[x1, y1, x2, y2]] = riverSegments([[2, 5]]);
    expect([y1, y2]).toEqual([5.5, 5.5]);
    expect(x1).toBeCloseTo(2.2);
    expect(x2).toBeCloseTo(2.8);
    // and none to a pip that has one
    expect(
      riverSegments([
        [2, 5],
        [2, 6],
      ])
    ).toEqual([[2.5, 5.5, 2.5, 6.5]]);
  });
});

describe('region map drawing', () => {
  it('paints terrain, rivers, parent holdings and selected child holdings in order', () => {
    const { ctx, context, paints } = recordingCanvas();
    drawRegionMap(ctx, drawingData, { selectedAreaId: 11 });
    expect(context.clearRect).toHaveBeenCalledWith(0, 0, 120, 120);
    expect(paints[0]).toEqual({ style: TERRAIN_COLORS.water, rect: [0, 0, 120, 120] });
    expect(paints[1]).toEqual({ style: TERRAIN_COLORS.plain, rect: [6, 6, 6, 6] });
    expect(paints[2].style).toBe(TERRAIN_COLORS.water);
    // #5189: the river is a stroked line, never a filled mark; this lone river pip at
    // region pip (1, 1) is a short dash through its centre, 9px in at 6px a pip
    expect(paints.some((paint) => paint.style === '#3f6ea8')).toBe(false);
    // and it is the last line drawn, over the holders' fills
    const from = context.moveTo.mock.calls.at(-1) as number[];
    const to = context.lineTo.mock.calls.at(-1) as number[];
    expect(from[0]).toBeCloseTo(7.2);
    expect(from[1]).toBeCloseTo(9);
    expect(to[0]).toBeCloseTo(10.8);
    expect(to[1]).toBeCloseTo(9);
    expect(context.stroke.mock.invocationCallOrder.at(-1)).toBeGreaterThan(
      context.fillRect.mock.invocationCallOrder.at(-1) as number
    );
    expect(paints.slice(3, 6).map((paint) => paint.style)).toEqual([
      holderColor(4),
      holderColor(4),
      holderColor(4),
    ]);
    expect(paints[6]).toEqual({ style: holderColor(4, 0.65), rect: [12, 6, 6, 6] });
    // seats and names live on the screen-space names layer now (#5030)
    expect(context.arc).not.toHaveBeenCalled();
    expect(context.fillText).not.toHaveBeenCalled();
  });

  it('hides the cell lines when asked (#5009)', () => {
    const lined = recordingCanvas();
    drawRegionMap(lined.ctx, drawingData, {});
    // the river, the coast and the cell lines
    expect(lined.context.stroke).toHaveBeenCalledTimes(3);
    const bare = recordingCanvas();
    drawRegionMap(bare.ctx, drawingData, { cellLines: false });
    expect(bare.context.stroke).toHaveBeenCalledTimes(2);
  });

  it('outlines only the footprints asked for', () => {
    // the river, the coast and the cell lines are the strokes this map always draws
    const plain = recordingCanvas();
    drawRegionMap(plain.ctx, drawingData, { selectedAreaId: 11 });
    expect(plain.context.stroke).toHaveBeenCalledTimes(3);
    const outlined = recordingCanvas();
    drawRegionMap(outlined.ctx, drawingData, { outlineAreaIds: new Set([10]) });
    expect(outlined.context.stroke).toHaveBeenCalledTimes(4);
    // an outlined footprint fills at the emphasised alpha, like a selected one
    expect(outlined.paints[3]).toEqual({ style: holderColor(4, 0.65), rect: [6, 6, 6, 6] });
  });

  it('draws border lines around the footprints asked for, at their widths, after the fills (#5056)', () => {
    const bordered = recordingCanvas();
    const widths: number[] = [];
    bordered.context.stroke.mockImplementation(() => widths.push(bordered.context.lineWidth));
    drawRegionMap(bordered.ctx, drawingData, { borderWidths: new Map([[11, 0.5]]) });
    // the coast, the cell lines, the border, then the river over all of it
    expect(widths).toEqual([1, 1, 0.5, 2]);
    // a bordered footprint is not emphasised: it fills at the plain alpha
    expect(bordered.paints[3]).toEqual({ style: holderColor(4, 0.45), rect: [6, 6, 6, 6] });
  });

  it('draws a charter ghost as a dashed outline over the union, with no fill', () => {
    const plain = recordingCanvas();
    drawRegionMap(plain.ctx, drawingData, {});
    const { ctx, context, paints } = recordingCanvas();
    drawRegionMap(ctx, drawingData, { ghostPips: new Set(['51,31', '52,31']) });
    // coast, cell lines, river, then the ghost
    expect(context.stroke).toHaveBeenCalledTimes(4);
    expect(context.setLineDash).toHaveBeenCalledWith([4, 3]);
    // the ghost is an outline only: every fill is the one the plain draw made
    expect(paints).toEqual(plain.paints);
  });

  it('tints the land under a regional event once per pip, after the holders (#5080)', () => {
    const plain = recordingCanvas();
    drawRegionMap(plain.ctx, drawingData, {});
    const { ctx, context, paints } = recordingCanvas();
    // the county and its barony share a pip: three pips struck, not four fills
    drawRegionMap(ctx, drawingData, { struckAreaIds: new Set([10, 11]) });
    expect(paints.slice(0, plain.paints.length)).toEqual(plain.paints);
    const tint = paints.slice(plain.paints.length);
    expect(tint).toHaveLength(3);
    expect(tint.every((paint) => paint.style === STRIKE_COLOR)).toBe(true);
    expect(context.stroke).toHaveBeenCalledTimes(plain.context.stroke.mock.calls.length);
  });

  it('draws a removal preview after the holdings', () => {
    const { ctx, context } = recordingCanvas();
    drawRegionMap(ctx, drawingData, { pending: new Set(['51,31']), pendingRemove: true });
    // once for the river's line, once for the preview
    expect(context.save).toHaveBeenCalledTimes(2);
    expect(context.setLineDash).toHaveBeenCalledWith([3, 2]);
    expect(context.strokeStyle).toBe('#a0121b');
    expect(context.strokeRect).toHaveBeenCalledWith(7, 7, 4, 4);
    expect(context.strokeRect.mock.invocationCallOrder[0]).toBeGreaterThan(
      context.fillRect.mock.invocationCallOrder[0]
    );
    expect(context.restore).toHaveBeenCalledTimes(2);
  });

  it('the names layer clears the viewport, draws each marker at its size, writes the placed names and the drag ghost (#5030, #5157)', () => {
    const { ctx, context } = recordingCanvas();
    drawNamesLayer(
      ctx,
      { width: 300, height: 200 },
      [
        { x: 30, y: 40, r: 3 },
        { x: 90, y: 40, r: 6 },
      ],
      [{ text: 'Aberwen', x: 50, y: 60, w: 50, h: 16, areaId: 10, tier: 'barony' }],
      { x: 120, y: 80, r: 3 }
    );
    expect(context.clearRect).toHaveBeenCalledWith(0, 0, 300, 200);
    expect(context.arc).toHaveBeenCalledWith(30, 40, 3, 0, Math.PI * 2);
    expect(context.arc).toHaveBeenCalledWith(90, 40, 6, 0, Math.PI * 2);
    expect(context.arc).toHaveBeenCalledWith(120, 80, 3, 0, Math.PI * 2);
    expect(context.font).toContain('13px');
    expect(context.strokeText).toHaveBeenCalledWith('Aberwen', 50, 60);
    expect(context.fillText).toHaveBeenCalledWith('Aberwen', 50, 60);
  });

  it('lists the outer edges of footprints on pip corners, an edge two of them share once', () => {
    const side = (area_id: number, x: number): RegionMapFootprint => ({
      ...footprints[0],
      area_id,
      pips: [[x, 0]],
    });
    // two one-pip counties side by side: four edges each, the shared one between them once
    const edges = edgeSegments([side(1, 0), side(2, 1)]);
    expect(edges).toHaveLength(7 * 4);
    const segments = Array.from({ length: edges.length / 4 }, (_, i) =>
      edges.slice(i * 4, i * 4 + 4).join(',')
    );
    expect(segments).toContain('1,0,1,1');
    expect(segments.filter((s) => s === '1,0,1,1')).toHaveLength(1);
    expect(edgeSegments([])).toEqual([]);
  });

  it('strokes the county lines at one width before any marker or name (owner ruling 2026-12-07)', () => {
    const { ctx, context } = recordingCanvas();
    let widthAtStroke = 0;
    context.stroke.mockImplementation(() => {
      widthAtStroke = widthAtStroke || context.lineWidth;
    });
    drawNamesLayer(
      ctx,
      { width: 300, height: 200 },
      [{ x: 30, y: 40, r: 3 }],
      [{ text: 'Aberwen', x: 50, y: 60, w: 50, h: 16, areaId: 10, tier: 'county' }],
      null,
      [0, 0, 10, 0, 10, 0, 10, 10]
    );
    expect(context.moveTo).toHaveBeenCalledWith(0, 0);
    expect(context.lineTo).toHaveBeenCalledWith(10, 0);
    expect(context.moveTo).toHaveBeenCalledWith(10, 0);
    expect(context.lineTo).toHaveBeenCalledWith(10, 10);
    expect(widthAtStroke).toBe(COUNTY_LINE_PX);
    expect(context.stroke.mock.invocationCallOrder[0]).toBeLessThan(
      context.arc.mock.invocationCallOrder[0]
    );
    expect(context.stroke.mock.invocationCallOrder[0]).toBeLessThan(
      context.fillText.mock.invocationCallOrder[0]
    );
  });

  it('writes each tier in its own style, sprawl names first and in capitals (owner ruling 2026-12-07)', () => {
    const { ctx, context } = recordingCanvas();
    const fonts: string[] = [];
    const fills: string[] = [];
    context.fillText.mockImplementation(() => {
      fonts.push(context.font);
      fills.push(context.fillStyle);
    });
    const label = (text: string, tier: Label['tier']): Label => ({
      text,
      x: 0,
      y: 0,
      w: 10,
      h: 10,
      areaId: 1,
      tier,
    });
    drawNamesLayer(
      ctx,
      { width: 300, height: 200 },
      [],
      [
        label('Seat', 'barony'),
        label('Aberwen', 'county'),
        label('Carradyn', 'duchy'),
        label('Vestyr', 'kingdom'),
        label('The Umbral Empire', 'empire'),
      ]
    );
    expect(context.fillText.mock.calls.map((call) => call[0])).toEqual([
      'THE UMBRAL EMPIRE',
      'VESTYR',
      'Carradyn',
      'Aberwen',
      'Seat',
    ]);
    const sizes = fonts.map((font) => Number(/(\d+)px/.exec(font)![1]));
    for (let i = 1; i < sizes.length; i += 1) expect(sizes[i]).toBeLessThan(sizes[i - 1]);
    expect(fonts[3]).toContain('italic');
    expect(new Set(fills).size).toBe(5);
  });
});
