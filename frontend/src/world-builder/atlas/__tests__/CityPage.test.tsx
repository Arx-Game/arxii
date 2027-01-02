import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import type { CityMap } from '../../types';
import { CityPage, type CityPageProps } from '../CityPage';
import { buildCityModel, frameRooms, mapLabels, mapName, SIDES, zoomView } from '../cityMapModel';

vi.mock('../../queries', () => ({ useCityMapQuery: vi.fn() }));
const { useCityMapQuery } = await import('../../queries');

const [NORTH, EAST, SOUTH, WEST] = SIDES;

/**
 * old(0,1)
 * gate(0,0)  lane(1,0)  .  yard(3,0)      loft(1,0) on the upper level
 *            cellar(1,-1), joined to nothing
 */
function city(overrides: Partial<CityMap> = {}): CityMap {
  const area = (id: number, name: string, level: number, parent_id: number | null) => ({
    id,
    name,
    level,
    parent_id,
    map_color: '',
    owner_color: '',
  });
  const room = (
    id: number,
    name: string,
    area_id: number,
    x: number | null,
    y: number | null,
    floor = 0
  ) => ({
    id,
    name,
    area_id,
    x,
    y,
    floor,
    published: true,
    leads_off: [] as string[],
    inside_id: null as number | null,
  });
  const exit = (id: number, name: string, from_room_id: number, to_room_id: number) => ({
    id,
    name,
    from_room_id,
    to_room_id,
  });
  return {
    areas: [
      area(1, 'Harbor City', 40, null),
      area(2, 'Old Town', 30, 1),
      area(3, 'West Side', 20, 2),
      area(4, '[PLACEHOLDER] East Side', 20, 2),
    ],
    rooms: [
      room(10, 'Gate', 3, 0, 0),
      room(11, 'Old Street', 3, 0, 1),
      room(12, 'Lane', 4, 1, 0),
      room(13, 'Yard', 4, 3, 0),
      room(14, 'Cellar Row', 4, 1, -1),
      room(15, 'Loft', 4, 1, 0, 1),
      room(16, 'Lost Court', 4, null, null),
    ],
    exits: [
      exit(1, 'north', 10, 11),
      exit(2, 'south', 11, 10),
      exit(3, 'east', 10, 12),
      exit(4, 'west', 12, 10),
      exit(5, 'east', 12, 13),
    ],
    doors: [{ room_id: 12, area_id: 50, name: 'Lane House' }],
    loose_buildings: [{ id: 51, name: 'Shed' }],
    ...overrides,
  };
}

describe('the city map model', () => {
  it('offers each side what stands there', () => {
    const model = buildCityModel(city());
    const side = (id: number, at: (typeof SIDES)[number]) => {
      const choice = model.sideOf(model.roomById.get(id)!, at);
      return choice && choice.kind === 'add' ? 'add' : choice && [choice.kind, choice.to.name];
    };
    expect(side(10, NORTH)).toEqual(['insert', 'Old Street']);
    expect(side(10, EAST)).toEqual(['insert', 'Lane']);
    expect(side(10, WEST)).toBe('add');
    expect(side(12, SOUTH)).toEqual(['join', 'Cellar Row']);
    // A longer street, and the far end of a one-way street, still lead to a room.
    expect(side(12, EAST)).toEqual(['insert', 'Yard']);
    expect(side(13, WEST)).toEqual(['insert', 'Lane']);
  });

  it('offers nothing on a side that already has a way out', () => {
    const map = city();
    // The gate's west door goes into a building; the cellar's north way leaves the map.
    const off: Record<number, string[]> = { 10: ['west'], 14: ['north'] };
    const rooms = map.rooms.map((room) => ({ ...room, leads_off: off[room.id] ?? [] }));
    // The yard's north way goes to a room that has no square yet.
    const exits = [...map.exits, { id: 9, name: 'north', from_room_id: 13, to_room_id: 16 }];
    const model = buildCityModel({ ...map, rooms, exits });
    expect(model.sideOf(model.roomById.get(10)!, WEST)).toBeNull();
    expect(model.sideOf(model.roomById.get(12)!, SOUTH)).toBeNull();
    expect(model.sideOf(model.roomById.get(13)!, NORTH)).toBeNull();
    expect(model.sideOf(model.roomById.get(13)!, SOUTH)).toEqual({ kind: 'add' });
  });

  it('fills the square a longer street passes over with the near neighborhood', () => {
    const { streetSquares } = buildCityModel(city());
    expect(streetSquares).toEqual([{ x: 2, y: 0, floor: 0, areaId: 4, across: true }]);
  });

  it('shades land by its owner, and a color set by hand wins', () => {
    const plain = buildCityModel(city());
    expect(plain.fillOf(3)).not.toEqual(plain.fillOf(4));
    const owned = city();
    owned.areas[2] = { ...owned.areas[2], owner_color: '#7a1f35' };
    owned.areas[3] = { ...owned.areas[3], owner_color: '#7a1f35', map_color: '#2f6f4f' };
    const model = buildCityModel(owned);
    expect(model.fillOf(3)).toContain('#7a1f35');
    expect(model.fillOf(4)).toBe('#2f6f4f');
  });

  it('names neighborhoods, then wards, as the map gets smaller', () => {
    const model = buildCityModel(city());
    const names = (scale: number) => mapLabels(model, 0, scale).map((label) => label.text);
    expect(names(100)).toEqual([]);
    expect(names(50).sort()).toEqual(['East Side', 'West Side']);
    expect(names(15)).toEqual(['Old Town']);
    expect(mapName('[PLACEHOLDER] East Side')).toEqual({ text: 'East Side', unfinished: true });
  });

  // Regression for #6277: the names of neighborhoods side by side were drawn over each other.
  it('never draws one name over another', () => {
    const model = buildCityModel(city());
    for (let scale = 10; scale < 74; scale += 4) {
      const labels = mapLabels(model, 0, scale);
      for (const [index, one] of labels.entries()) {
        for (const other of labels.slice(index + 1)) {
          // Bold 15px letters are over 7px wide and a line is over 16px high.
          const wide = ((one.text.length + other.text.length) / 2) * 7;
          const apart =
            Math.abs(one.x - other.x) * scale >= wide || Math.abs(one.y - other.y) * scale >= 16;
          expect(apart, `${one.text} and ${other.text} at ${scale}`).toBe(true);
        }
      }
    }
  });

  it('leaves out the smaller name when there is no room for both', () => {
    const map = city();
    const model = buildCityModel({ ...map, rooms: map.rooms.filter((room) => room.id !== 11) });
    expect(mapLabels(model, 0, 40).map((label) => label.text)).toEqual(['East Side']);
  });

  it('keeps the point under the cursor while zooming, and frames every room', () => {
    const view = { scale: 50, x: 4, y: 2 };
    const near = zoomView(view, 2, 100, 50);
    expect(near.x + 100 / near.scale).toBeCloseTo(view.x + 100 / view.scale);
    expect(near.y - 50 / near.scale).toBeCloseTo(view.y - 50 / view.scale);
    const framed = frameRooms(buildCityModel(city()).rooms, 550, 450);
    expect([framed.x, framed.y]).toEqual([1.5, 0]);
    expect(framed.scale).toBe(100);
  });
});

function show(overrides: Partial<CityPageProps> = {}, map = city()) {
  vi.mocked(useCityMapQuery).mockReturnValue({ data: map, isPlaceholderData: false } as never);
  const runAction = vi.fn(async () => ({ success: true, message: '', data: { room_id: 99 } }));
  const props = {
    areaId: 3,
    onDescend: vi.fn(),
    runAction: runAction as unknown as CityPageProps['runAction'],
    maxBuildLevel: null,
    ...overrides,
  };
  renderWithProviders(<CityPage {...props} />);
  return { ...props, runAction };
}

const pick = (name: string) => fireEvent.click(screen.getByRole('button', { name }));

describe('CityPage', () => {
  it('opens on a neighborhood with the land around it still there', () => {
    show();
    expect(screen.getByRole('button', { name: 'Gate' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: 'Yard' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Loft' })).not.toBeInTheDocument();
  });

  it('opens a room on a double-click, and only picks it on a single click', async () => {
    // Regression for #6085.
    const { onDescend, onPickRoom } = show({ onPickRoom: vi.fn() });
    await userEvent.click(screen.getByRole('button', { name: 'Yard' }));
    expect(onPickRoom).toHaveBeenCalledWith({ id: 13, areaId: 4 });
    expect(onDescend).not.toHaveBeenCalled();
    await userEvent.dblClick(screen.getByRole('button', { name: 'Lane' }));
    expect(onDescend).toHaveBeenCalledExactlyOnceWith({ kind: 'roomdoc', id: 12 });
  });

  it('reports a room it just added, a floor and a search hit as picked too', async () => {
    const { onPickRoom } = show({ onPickRoom: vi.fn(), highlightRoomId: 13 });
    expect(onPickRoom).toHaveBeenLastCalledWith({ id: 13, areaId: 4 });
    pick('Gate');
    fireEvent.click(screen.getByRole('button', { name: 'Add a room to the west' }));
    await userEvent.type(screen.getByLabelText('Name'), 'Wharf{Enter}');
    await waitFor(() => expect(onPickRoom).toHaveBeenLastCalledWith({ id: 99, areaId: 3 }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    await userEvent.click(screen.getByRole('button', { name: 'Upper level' }));
    expect(onPickRoom).toHaveBeenLastCalledWith({ id: 15, areaId: 4 });
  });

  it('follows a room moved to another neighborhood, and not one the server refused', async () => {
    const { runAction, onPickRoom } = show({ onPickRoom: vi.fn() });
    const panel = within(screen.getByTestId('city-room-panel'));
    runAction.mockResolvedValueOnce({ success: false, message: 'No.', data: { room_id: 10 } });
    await userEvent.selectOptions(panel.getByLabelText('Neighborhood'), '4');
    expect(runAction).toHaveBeenLastCalledWith('staff_move_room', { room_id: 10, area_id: 4 });
    expect(onPickRoom).not.toHaveBeenCalled();
    await userEvent.selectOptions(panel.getByLabelText('Neighborhood'), '4');
    await waitFor(() => expect(onPickRoom).toHaveBeenCalledWith({ id: 10, areaId: 4 }));
  });

  it('adds a room beside the picked one, in the neighborhood chosen', async () => {
    const { runAction } = show();
    fireEvent.click(screen.getByRole('button', { name: 'Add a room to the west' }));
    expect(screen.queryByLabelText('Open it to players now')).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Name'), 'Wharf');
    await userEvent.selectOptions(
      within(screen.getByRole('dialog')).getByLabelText('Neighborhood'),
      '4'
    );
    await userEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(runAction).toHaveBeenCalledWith('staff_dig_room', {
      area_id: 4,
      name: 'Wharf',
      from_room_id: 10,
      direction: 'west',
    });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('slips a room into a street, open to players as the street is', async () => {
    const { runAction } = show();
    fireEvent.click(screen.getByRole('button', { name: 'Add a room between here and Lane' }));
    expect(screen.getByLabelText('Open it to players now')).toBeChecked();
    await userEvent.type(screen.getByLabelText('Name'), 'Bridge{Enter}');
    expect(runAction).toHaveBeenCalledWith('staff_insert_room', {
      room_a_id: 10,
      room_b_id: 12,
      area_id: 3,
      name: 'Bridge',
      publish: true,
    });
  });

  it('keeps what was typed when the server refuses', async () => {
    const refuse = vi.fn(async () => ({ success: false, message: 'No.' }));
    show({ runAction: refuse as unknown as CityPageProps['runAction'] });
    fireEvent.click(screen.getByRole('button', { name: 'Add a room to the west' }));
    await userEvent.type(screen.getByLabelText('Name'), 'Wharf{Enter}');
    expect(screen.getByLabelText('Name')).toHaveValue('Wharf');
  });

  it('joins two rooms that stand side by side', () => {
    const { runAction } = show();
    pick('Lane');
    fireEvent.click(screen.getByRole('button', { name: 'Join to Cellar Row' }));
    expect(runAction).toHaveBeenCalledWith('staff_link_rooms', {
      room_a_id: 12,
      room_b_id: 14,
      name_ab: 'south',
      name_ba: 'north',
    });
  });

  it('walks the streets with the arrow keys', () => {
    show();
    fireEvent.keyDown(screen.getByRole('button', { name: 'Gate' }), { key: 'ArrowRight' });
    expect(screen.getByRole('button', { name: 'Lane' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: 'Lane' })).toHaveFocus();
  });

  it('opens a building from its street room, and the room itself', async () => {
    const { onDescend } = show();
    pick('Lane');
    await userEvent.click(screen.getByRole('button', { name: 'Lane House' }));
    expect(onDescend).toHaveBeenCalledWith({ kind: 'roomgrid', id: 50 });
    await userEvent.click(screen.getByRole('button', { name: 'Open the room' }));
    expect(onDescend).toHaveBeenCalledWith({ kind: 'roomdoc', id: 12 });
  });

  it('makes a building with its first room behind a door', async () => {
    const runAction = vi.fn(async (key: string) => ({
      success: true,
      message: '',
      data: key === 'create_area' ? { area_id: 60 } : { room_id: 61 },
    }));
    show({ runAction: runAction as unknown as CityPageProps['runAction'] });
    await userEvent.click(screen.getByRole('button', { name: 'Add a building here' }));
    await userEvent.type(screen.getByLabelText('Name'), 'Old Mill{Enter}');
    await waitFor(() =>
      expect(runAction.mock.calls).toEqual([
        ['create_area', { name: 'Old Mill', slug: 'old-mill', level: 10, parent_id: 3 }],
        ['staff_dig_room', { area_id: 60, name: 'Entry', floor: 0, grid_x: 0, grid_y: 0 }],
        ['staff_link_rooms', { room_a_id: 10, room_b_id: 61, name_ab: 'Old Mill', name_ba: 'out' }],
      ])
    );
  });

  it('makes a room inside the picked one (#6095)', async () => {
    const { runAction } = show();
    fireEvent.click(screen.getByRole('button', { name: 'Add a room inside Gate' }));
    await userEvent.type(screen.getByLabelText('Name'), 'Fountain Court{Enter}');
    expect(runAction.mock.calls).toEqual([
      ['staff_dig_room', { area_id: 3, name: 'Fountain Court', from_room_id: 10, direction: 'in' }],
    ]);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('lists a room inside a square at that square and nowhere else (#6095)', async () => {
    const map = city();
    map.rooms[6] = { ...map.rooms[6], inside_id: 12, published: false };
    const { onDescend } = show({ highlightRoomId: 16 }, map);
    expect(screen.getByRole('button', { name: 'Lane' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByText('Rooms not on the map')).not.toBeInTheDocument();
    const panel = within(screen.getByTestId('city-room-panel'));
    expect(panel.getAllByText('Not open to players')).toHaveLength(1);
    await userEvent.click(panel.getByRole('button', { name: 'Lost Court' }));
    expect(onDescend).toHaveBeenCalledWith({ kind: 'roomdoc', id: 16 });
  });

  it('sets a neighborhood color and puts it back', async () => {
    const map = city();
    map.areas[2] = { ...map.areas[2], map_color: '#2f6f4f' };
    const { runAction } = show({}, map);
    fireEvent.change(screen.getByLabelText('Color of West Side'), { target: { value: '#112233' } });
    await userEvent.click(screen.getByRole('button', { name: 'Use this color' }));
    expect(runAction).toHaveBeenCalledWith('edit_area', { area_id: 3, map_color: '#112233' });
    await userEvent.click(screen.getByRole('button', { name: 'Back to its own shade' }));
    expect(runAction).toHaveBeenCalledWith('edit_area', { area_id: 3, map_color: '' });
  });

  it('places a room that has no spot on the square pressed', async () => {
    const { runAction } = show();
    fireEvent.click(screen.getByRole('button', { name: 'Place Lost Court' }));
    expect(screen.getByRole('status')).toHaveTextContent('Click the square where Lost Court goes.');
    fireEvent.click(screen.getByTestId('city-map'), { clientX: 0, clientY: 0 });
    expect(runAction).toHaveBeenCalledWith(
      'staff_place_room',
      expect.objectContaining({ room_id: 16, floor: 0 })
    );
    await waitFor(() => expect(screen.queryByRole('status')).not.toBeInTheDocument());
  });

  it('shows another level, and offers nothing above what a game master may build', async () => {
    show({ maxBuildLevel: 10 });
    expect(screen.queryByRole('button', { name: 'New neighborhood' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Upper level' }));
    expect(screen.getByRole('button', { name: 'Loft' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByRole('button', { name: 'Yard' })).not.toBeInTheDocument();
  });

  it('picks the room a search landed on', () => {
    show({ highlightRoomId: 13 });
    expect(screen.getByRole('button', { name: 'Yard' })).toHaveAttribute('aria-pressed', 'true');
  });
});
