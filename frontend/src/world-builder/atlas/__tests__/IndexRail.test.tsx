import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import type { WorldBuilderRoom } from '../../types';
import { IndexRail } from '../IndexRail';
import type { AtlasPlace } from '../useAtlasState';
import {
  makeWorldBuilderArea,
  makeWorldBuilderAreaManager,
  makeWorldBuilderRoom,
} from '@/test/utils/worldBuilderFixtures';

interface MockAccount {
  is_staff?: boolean;
  is_gm?: boolean;
}

let mockAccount: MockAccount | null = null;

vi.mock('@/store/hooks', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/store/hooks')>();
  return {
    ...actual,
    useAccount: () => mockAccount,
  };
});

vi.mock('../../useWorldBuilderActor', () => ({
  useWorldBuilderActor: () => 7,
}));

vi.mock('../../queries', () => ({
  useRegionMapsQuery: vi.fn(() => ({ data: [] })),
  useWorldBuilderAction: vi.fn(() => ({ mutateAsync: vi.fn() })),
  useWorldBuilderAreasQuery: vi.fn(),
  useAreaManagerQuery: vi.fn(),
  useUnfiledRoomsQuery: vi.fn(),
}));

const {
  useWorldBuilderAreasQuery,
  useWorldBuilderAction,
  useAreaManagerQuery,
  useUnfiledRoomsQuery,
} = await import('../../queries');

function unplacedRoom(overrides: Partial<WorldBuilderRoom> = {}): WorldBuilderRoom {
  return makeWorldBuilderRoom({
    id: 200,
    name: 'Gallery Stair',
    enclosure: 'roofed',
    grid_x: null,
    grid_y: null,
    area_id: 2,
    ...overrides,
  });
}

const ward = makeWorldBuilderArea();
const foyer = makeWorldBuilderArea({
  id: 2,
  name: 'The Grand Foyer',
  level: 10,
  parent: 1,
  children_count: 0,
});
const unpublishedRoom = unplacedRoom({
  id: 200,
  name: 'Gallery Stair',
  area_id: 2,
  published_at: null,
});
const publishedRoom = unplacedRoom({
  id: 201,
  name: 'Fountain Court',
  area_id: 2,
  published_at: '2026-01-01T00:00:00Z',
});
// A square that sits directly on the ward, beside its building (rooms live at any level).
const wardSquare = unplacedRoom({
  id: 202,
  name: 'Sentry Post',
  area_id: 1,
  published_at: null,
});
// A ward with neither buildings nor squares: the rail says what to plot on it.
const emptyWard = makeWorldBuilderArea({ id: 3, name: 'Eastern Ward', children_count: 0 });

function mockQueries() {
  vi.mocked(useUnfiledRoomsQuery).mockReturnValue({ data: [] } as never);
  vi.mocked(useWorldBuilderAreasQuery).mockImplementation((params = {}, enabled) => {
    if (params.hasParent === false) {
      return { data: { results: [ward, emptyWard], count: 2 }, isLoading: false } as never;
    }
    if (params.parent === 1 && enabled !== false) {
      return { data: { results: [foyer], count: 1 }, isLoading: false } as never;
    }
    return { data: { results: [], count: 0 }, isLoading: false } as never;
  });
  vi.mocked(useAreaManagerQuery).mockImplementation((areaId) => {
    if (areaId === 2) {
      return {
        data: makeWorldBuilderAreaManager({
          area: foyer,
          rooms: [unpublishedRoom, publishedRoom],
        }),
        isLoading: false,
      } as never;
    }
    if (areaId === 1) {
      return {
        data: makeWorldBuilderAreaManager({
          area: ward,
          rooms: [wardSquare],
        }),
        isLoading: false,
      } as never;
    }
    if (areaId === 3) {
      return {
        data: makeWorldBuilderAreaManager({
          area: emptyWard,
        }),
        isLoading: false,
      } as never;
    }
    return { data: undefined, isLoading: false } as never;
  });
}

describe('IndexRail', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockAccount = { is_staff: true, is_gm: false };
    mockQueries();
  });

  it('lists unfiled rooms for staff and opens one as its document (#3860)', async () => {
    vi.mocked(useUnfiledRoomsQuery).mockReturnValue({
      data: [
        { id: 900, name: 'Limbo', area_id: null, area_name: null, floor: 0, fixture_key: null },
      ],
    } as never);
    const onSelect = vi.fn();
    renderWithProviders(<IndexRail current={null} onSelect={onSelect} pinned={[]} recents={[]} />);

    expect(screen.getByTestId('index-unfiled')).toHaveTextContent('Unfiled rooms — 1');
    await userEvent.click(screen.getByTestId('index-unfiled-room'));
    expect(onSelect).toHaveBeenCalledWith({ kind: 'roomdoc', id: 900 }, 'Limbo');
  });

  it('shows no unfiled section when there are none, and never to a non-staff warrant (#3860)', () => {
    renderWithProviders(<IndexRail current={null} onSelect={vi.fn()} pinned={[]} recents={[]} />);
    expect(screen.queryByTestId('index-unfiled')).toBeNull();

    mockAccount = { is_staff: false, is_gm: true };
    vi.mocked(useUnfiledRoomsQuery).mockReturnValue({
      data: [
        { id: 900, name: 'Limbo', area_id: null, area_name: null, floor: 0, fixture_key: null },
      ],
    } as never);
    renderWithProviders(<IndexRail current={null} onSelect={vi.fn()} pinned={[]} recents={[]} />);
    expect(screen.queryByTestId('index-unfiled')).toBeNull();
  });

  it('renders the warrant-scoped tree, expanding a building to show unpublished rooms', async () => {
    renderWithProviders(<IndexRail current={null} onSelect={vi.fn()} pinned={[]} recents={[]} />);

    expect(screen.getByText('Central Ward')).toBeInTheDocument();
    expect(screen.getByTestId('index-scope')).toHaveTextContent('Staff warrant');

    await userEvent.click(screen.getByTestId('index-expand-1'));
    expect(await screen.findByText('The Grand Foyer')).toBeInTheDocument();
    // The ward's own square is listed beside its building, not only under buildings.
    expect(
      screen.getByText('Sentry Post').closest('[data-testid="index-room-node"]')
    ).not.toBeNull();
    expect(screen.queryByTestId('index-empty-node')).not.toBeInTheDocument();

    await userEvent.click(screen.getByTestId('index-expand-2'));
    const galleryStair = await screen.findByText('Gallery Stair');
    expect(galleryStair.closest('[data-testid="index-room-node"]')).toHaveTextContent(
      'unpublished'
    );

    const fountainCourt = screen.getByText('Fountain Court');
    expect(fountainCourt.closest('[data-testid="index-room-node"]')).not.toHaveTextContent(
      'unpublished'
    );
  });

  it('unfolds down to where the map is, and leaves a branch staff fold alone', async () => {
    // Regression for #6085.
    function Rail() {
      const [place, setPlace] = useState<AtlasPlace>({ areaIds: [1], roomId: null });
      return (
        <>
          <button onClick={() => setPlace({ areaIds: [1, 2], roomId: 201 })}>pick</button>
          <IndexRail
            current={{ kind: 'area', id: 1 }}
            place={place}
            onSelect={vi.fn()}
            pinned={[]}
            recents={[]}
          />
        </>
      );
    }
    renderWithProviders(<Rail />);
    const ward = screen.getByRole('button', { name: /^Central Ward/ });
    // The open area is marked, not unfolded.
    expect(ward).toHaveAttribute('aria-current', 'location');
    expect(screen.queryByText('The Grand Foyer')).not.toBeInTheDocument();

    await userEvent.click(screen.getByText('pick'));
    const court = { name: 'Fountain Court' };
    expect(screen.getByRole('button', court)).toHaveAttribute('aria-current', 'location');
    expect(ward).not.toHaveAttribute('aria-current');

    await userEvent.click(screen.getByRole('button', { name: 'Collapse The Grand Foyer' }));
    expect(screen.queryByRole('button', court)).not.toBeInTheDocument();
    // Going to a place unfolds it again, the same place included.
    await userEvent.click(screen.getByText('pick'));
    expect(screen.getByRole('button', court)).toBeInTheDocument();
  });

  it('shows GM-scoped copy for a non-staff GM account', () => {
    mockAccount = { is_staff: false, is_gm: true };
    renderWithProviders(<IndexRail current={null} onSelect={vi.fn()} pinned={[]} recents={[]} />);
    expect(screen.getByTestId('index-scope')).toHaveTextContent('granted');
  });

  it('selects an area node', async () => {
    const onSelect = vi.fn();
    renderWithProviders(<IndexRail current={null} onSelect={onSelect} pinned={[]} recents={[]} />);

    await userEvent.click(screen.getAllByTestId('index-area-node')[0]);
    expect(onSelect).toHaveBeenCalledWith({ kind: 'area', id: 1 }, 'Central Ward');
  });

  it('an expanded node with no areas and no rooms says what to plot on its map', async () => {
    renderWithProviders(<IndexRail current={null} onSelect={vi.fn()} pinned={[]} recents={[]} />);

    await userEvent.click(screen.getByTestId('index-expand-3'));
    expect(await screen.findByTestId('index-empty-node')).toHaveTextContent(
      "nothing here yet: plan a square on Eastern Ward's map to add a neighborhood or a room"
    );
  });

  it("jumps to a room from the current area's unpublished list", async () => {
    const onSelect = vi.fn();
    renderWithProviders(
      <IndexRail current={{ kind: 'area', id: 1 }} onSelect={onSelect} pinned={[]} recents={[]} />
    );

    expect(screen.getByTestId('index-unpublished')).toHaveTextContent('Unpublished rooms — 1');
    await userEvent.click(screen.getByTestId('index-unpublished-room'));
    expect(onSelect).toHaveBeenCalledWith({ kind: 'roomdoc', id: 202 }, 'Sentry Post');
  });

  it('renders Pinned and Recent sections, with empty-state copy when there is nothing yet', () => {
    renderWithProviders(<IndexRail current={null} onSelect={vi.fn()} pinned={[]} recents={[]} />);
    expect(screen.getByTestId('index-pinned')).toHaveTextContent('Nothing pinned yet.');
    expect(screen.getByTestId('index-recent')).toHaveTextContent('Nothing visited yet.');
  });

  it('lists pinned and recent entries and navigates on click', async () => {
    const onSelect = vi.fn();
    renderWithProviders(
      <IndexRail
        current={null}
        onSelect={onSelect}
        pinned={[{ kind: 'area', id: 1, name: 'Central Ward', visitedAt: '2026-01-01T00:00:00Z' }]}
        recents={[
          { kind: 'roomdoc', id: 200, name: 'Gallery Stair', visitedAt: '2026-01-01T00:00:00Z' },
        ]}
      />
    );

    await userEvent.click(screen.getByTestId('index-pinned').querySelector('button')!);
    expect(onSelect).toHaveBeenCalledWith(
      { kind: 'area', id: 1, name: 'Central Ward', visitedAt: '2026-01-01T00:00:00Z' },
      'Central Ward'
    );
  });

  it('a grant renders its budget as used/total and jumps to the grant area (#3534)', async () => {
    const onSelect = vi.fn();
    renderWithProviders(
      <IndexRail
        current={null}
        onSelect={onSelect}
        pinned={[]}
        recents={[]}
        grants={[
          {
            area_id: 5,
            area_name: 'Central Ward',
            area_level: 30,
            max_level: 10,
            room_budget: 8,
            rooms_used: 3,
          },
        ]}
      />
    );

    const block = screen.getByTestId('index-warrant');
    expect(block).toHaveTextContent('3 of 8 rooms');
    await userEvent.click(within(block).getByText('Central Ward'));
    expect(onSelect).toHaveBeenCalledWith({ kind: 'area', id: 5 }, 'Central Ward');
  });

  it('places a new region as the geography of a new continent by default (#4242)', async () => {
    const mutateAsync = vi.fn().mockResolvedValue({ success: true, data: { region_id: 11 } });
    vi.mocked(useWorldBuilderAction).mockReturnValue({ mutateAsync } as never);
    const onSelect = vi.fn();
    renderWithProviders(<IndexRail current={null} onSelect={onSelect} pinned={[]} recents={[]} />);

    await userEvent.click(within(screen.getByTestId('index-maps')).getByText('New region'));
    await userEvent.type(screen.getByLabelText('region name'), 'Catenys');
    expect(screen.getByTestId('new-region-continent')).toHaveValue('new');
    await userEvent.click(screen.getByText('Place'));

    expect(mutateAsync).toHaveBeenCalledWith({
      key: 'atlas_create_region_map',
      kwargs: { name: 'Catenys', anchor_x: 0, anchor_y: 0, width_cells: 20, new_continent: true },
    });
    expect(onSelect).toHaveBeenCalledWith({ kind: 'regionmap', id: 11 }, 'Catenys');
  });

  it('offers the continents already on the ladder and links the picked one (#4242)', async () => {
    const continent = makeWorldBuilderArea({
      id: 9,
      name: 'Catenys',
      level: 70,
      level_display: 'Continent',
    });
    vi.mocked(useWorldBuilderAreasQuery).mockImplementation(
      (params = {}) =>
        (params.hasParent === false
          ? { data: { results: [continent, ward], count: 2 }, isLoading: false }
          : { data: { results: [], count: 0 }, isLoading: false }) as never
    );
    const mutateAsync = vi.fn().mockResolvedValue({ success: true, data: { region_id: 12 } });
    vi.mocked(useWorldBuilderAction).mockReturnValue({ mutateAsync } as never);
    renderWithProviders(<IndexRail current={null} onSelect={vi.fn()} pinned={[]} recents={[]} />);

    await userEvent.click(within(screen.getByTestId('index-maps')).getByText('New region'));
    await userEvent.type(screen.getByLabelText('region name'), 'The Deadlands');
    const picker = screen.getByTestId('new-region-continent');
    expect(
      within(picker)
        .getAllByRole('option')
        .map((o) => o.textContent)
    ).toEqual(['New continent: The Deadlands', 'Catenys', 'No continent']);
    await userEvent.selectOptions(picker, '9');
    await userEvent.click(screen.getByText('Place'));

    expect(mutateAsync).toHaveBeenCalledWith({
      key: 'atlas_create_region_map',
      kwargs: { name: 'The Deadlands', anchor_x: 0, anchor_y: 0, width_cells: 20, area_id: 9 },
    });
  });
});
