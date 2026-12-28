import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import type { WorldBuilderArea, WorldBuilderAreaManager, WorldBuilderRoom } from '../../types';
import { AreaPage } from '../AreaPage';
import type { LatticeProps } from '../Lattice';
import {
  makeWorldBuilderArea,
  makeWorldBuilderAreaManager,
  makeWorldBuilderRoom,
} from '@/test/utils/worldBuilderFixtures';

vi.mock('../../queries', () => ({
  useRegionMapsQuery: vi.fn(() => ({ data: [] })),
  useAreaManagerQuery: vi.fn(),
  useWorldBuilderAreasQuery: vi.fn(),
  useWorldBuilderAction: vi.fn(() => ({ mutate: vi.fn() })),
  useMyGrantsQuery: vi.fn(() => ({ data: { is_staff: true, grants: [] } })),
}));

vi.mock('../../useWorldBuilderActor', () => ({
  useWorldBuilderActor: () => 1,
}));

// AreaPage's own tests care about which tiles/mode it hands the Lattice, not
// the Lattice's own gesture mechanics (that's Lattice.test.tsx's job) — a
// thin stub keeps this file a unit test of AreaPage's wiring only.
vi.mock('../Lattice', () => ({
  Lattice: ({ mode, tiles, onOpen, highlightTileId }: LatticeProps) => (
    <div data-testid="lattice-mock" data-mode={mode} data-highlight-tile-id={highlightTileId ?? ''}>
      {tiles.map((tile) => (
        <button key={tile.id} data-testid={`mock-tile-${tile.id}`} onClick={() => onOpen(tile)}>
          {tile.name}
        </button>
      ))}
    </div>
  ),
}));

vi.mock('../CityPage', () => ({
  CityPage: ({ areaId, highlightRoomId }: { areaId: number; highlightRoomId: number | null }) => (
    <div data-testid="city-mock" data-area-id={areaId} data-highlight={highlightRoomId ?? ''} />
  ),
}));

const { useAreaManagerQuery, useWorldBuilderAreasQuery } = await import('../../queries');

function unplacedRoom(overrides: Partial<WorldBuilderRoom> = {}): WorldBuilderRoom {
  return makeWorldBuilderRoom({
    name: 'City Center',
    is_outdoor: true,
    enclosure: 'open_air',
    grid_x: null,
    grid_y: null,
    ...overrides,
  });
}

function areaManager(
  area: WorldBuilderArea,
  rooms: WorldBuilderRoom[] = []
): WorldBuilderAreaManager {
  return makeWorldBuilderAreaManager({
    area,
    rooms,
  });
}

const duchy = makeWorldBuilderArea({ name: 'The Duchy', level: 53, level_display: 'Duchy' });
const foyer = makeWorldBuilderArea({
  id: 2,
  name: 'The Grand Foyer',
  level: 10,
  parent: 1,
  children_count: 0,
});
const cityCenter = unplacedRoom({ id: 100, name: 'City Center', area_id: 1, published_at: null });
const foyerUnpublishedRoom = unplacedRoom({
  id: 200,
  name: 'Gallery Stair',
  area_id: 2,
  published_at: null,
});
const foyerPublishedRoom = unplacedRoom({
  id: 201,
  name: 'Fountain Court',
  area_id: 2,
  published_at: '2026-01-01T00:00:00Z',
});

function mockQueries({
  areaManagers,
  wardChildren,
}: {
  areaManagers: Record<number, WorldBuilderAreaManager | undefined>;
  wardChildren: WorldBuilderArea[];
}) {
  vi.mocked(useAreaManagerQuery).mockImplementation((areaId) => {
    if (areaId == null) return { data: undefined, isLoading: false } as never;
    return { data: areaManagers[areaId], isLoading: false } as never;
  });
  vi.mocked(useWorldBuilderAreasQuery).mockImplementation((params = {}, enabled) => {
    if (params.parent === 1 && enabled !== false) {
      return {
        data: { results: wardChildren, count: wardChildren.length },
        isLoading: false,
      } as never;
    }
    return { data: { results: [], count: 0 }, isLoading: false } as never;
  });
}

describe('AreaPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders children (sub-areas and direct rooms) as ledger rows, and both as Lattice tiles', () => {
    mockQueries({
      areaManagers: { 1: areaManager(duchy, [cityCenter]) },
      wardChildren: [foyer],
    });

    renderWithProviders(<AreaPage areaId={1} onDescend={vi.fn()} onOpenAreaDoc={vi.fn()} />);

    const rows = screen.getAllByTestId('ledger-area-row');
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent('The Grand Foyer');

    const roomRows = screen.getAllByTestId('ledger-room-row');
    expect(roomRows).toHaveLength(1);
    expect(roomRows[0]).toHaveTextContent('City Center');
    expect(roomRows[0]).toHaveTextContent('unpublished');

    expect(screen.getByTestId('lattice-mock')).toHaveAttribute('data-mode', 'areas');
    expect(screen.getByTestId('mock-tile-2')).toHaveTextContent('The Grand Foyer');
    expect(screen.getByTestId('mock-tile-100')).toHaveTextContent('City Center');
  });

  it('descends into a child area on click', async () => {
    mockQueries({ areaManagers: { 1: areaManager(duchy, []) }, wardChildren: [foyer] });
    const onDescend = vi.fn();

    renderWithProviders(<AreaPage areaId={1} onDescend={onDescend} onOpenAreaDoc={vi.fn()} />);
    await userEvent.click(screen.getByTestId('ledger-area-row'));

    expect(onDescend).toHaveBeenCalledWith({ kind: 'roomgrid', id: 2 });
  });

  it('opens a direct room as a room document on click', async () => {
    mockQueries({ areaManagers: { 1: areaManager(duchy, [cityCenter]) }, wardChildren: [] });
    const onDescend = vi.fn();

    renderWithProviders(<AreaPage areaId={1} onDescend={onDescend} onOpenAreaDoc={vi.fn()} />);
    await userEvent.click(screen.getByTestId('ledger-room-row'));

    expect(onDescend).toHaveBeenCalledWith({ kind: 'roomdoc', id: 100 });
  });

  it("shows a BUILDING child's own room total alongside its unpublished count", () => {
    mockQueries({
      areaManagers: {
        1: areaManager(duchy, []),
        2: areaManager(foyer, [foyerUnpublishedRoom, foyerPublishedRoom]),
      },
      wardChildren: [foyer],
    });

    renderWithProviders(<AreaPage areaId={1} onDescend={vi.fn()} onOpenAreaDoc={vi.fn()} />);
    const row = screen.getByTestId('ledger-area-row');
    expect(row).toHaveTextContent('1 unpublished');
    expect(screen.getByTestId('ledger-area-kind')).toHaveTextContent('2 rooms');
  });

  it('calls onOpenAreaDoc from the ✎ Edit affordance', async () => {
    mockQueries({ areaManagers: { 1: areaManager(duchy, []) }, wardChildren: [] });
    const onOpenAreaDoc = vi.fn();

    renderWithProviders(<AreaPage areaId={1} onDescend={vi.fn()} onOpenAreaDoc={onOpenAreaDoc} />);
    await userEvent.click(screen.getByText('✎ Edit'));

    expect(onOpenAreaDoc).toHaveBeenCalledWith(1);
  });

  it('skips the ledger entirely for a BUILDING-level area — rooms belong to the lattice', () => {
    mockQueries({
      areaManagers: { 2: areaManager(foyer, [foyerUnpublishedRoom]) },
      wardChildren: [],
    });

    renderWithProviders(<AreaPage areaId={2} onDescend={vi.fn()} onOpenAreaDoc={vi.fn()} />);

    expect(screen.queryByTestId('area-ledger')).not.toBeInTheDocument();
    expect(screen.getByTestId('lattice-mock')).toHaveAttribute('data-mode', 'rooms');
    expect(screen.getByTestId('mock-tile-200')).toHaveTextContent('Gallery Stair');
  });

  it('opens a Lattice room tile as a room document', async () => {
    mockQueries({
      areaManagers: { 2: areaManager(foyer, [foyerUnpublishedRoom]) },
      wardChildren: [],
    });
    const onDescend = vi.fn();

    renderWithProviders(<AreaPage areaId={2} onDescend={onDescend} onOpenAreaDoc={vi.fn()} />);
    await userEvent.click(screen.getByTestId('mock-tile-200'));

    expect(onDescend).toHaveBeenCalledWith({ kind: 'roomdoc', id: 200 });
  });

  it('passes highlightRoomId through to the Lattice as highlightTileId', () => {
    mockQueries({ areaManagers: { 1: areaManager(duchy, [cityCenter]) }, wardChildren: [] });

    renderWithProviders(
      <AreaPage areaId={1} onDescend={vi.fn()} onOpenAreaDoc={vi.fn()} highlightRoomId={100} />
    );

    expect(screen.getByTestId('lattice-mock')).toHaveAttribute('data-highlight-tile-id', '100');
  });

  it('opens a Lattice area tile at its own level', async () => {
    mockQueries({
      areaManagers: { 1: areaManager(duchy, []) },
      wardChildren: [foyer],
    });
    const onDescend = vi.fn();

    renderWithProviders(<AreaPage areaId={1} onDescend={onDescend} onOpenAreaDoc={vi.fn()} />);
    await userEvent.click(screen.getByTestId('mock-tile-2'));

    expect(onDescend).toHaveBeenCalledWith({ kind: 'roomgrid', id: 2 });
  });

  it.each([20, 30, 40] as const)(
    'shows the city map for an area at level %i, and no ledger',
    (level) => {
      const part = makeWorldBuilderArea({ level });
      mockQueries({ areaManagers: { 1: areaManager(part, [cityCenter]) }, wardChildren: [] });

      renderWithProviders(
        <AreaPage areaId={1} onDescend={vi.fn()} onOpenAreaDoc={vi.fn()} highlightRoomId={100} />
      );

      expect(screen.getByTestId('city-mock')).toHaveAttribute('data-area-id', '1');
      expect(screen.getByTestId('city-mock')).toHaveAttribute('data-highlight', '100');
      expect(screen.queryByTestId('area-ledger')).not.toBeInTheDocument();
      expect(screen.queryByTestId('lattice-mock')).not.toBeInTheDocument();
    }
  );
});
