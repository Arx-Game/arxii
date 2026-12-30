import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { store } from '@/store/store';
import type { WorldBuilderRoom } from '../../types';
import { Compass, type CompassNeighbor, type CompassProps } from '../Compass';
import { makeWorldBuilderRoom } from '@/test/utils/worldBuilderFixtures';

// `renderWithProviders`'s own `rerender` re-renders a bare element with no
// providers, which unmounts+remounts the whole tree (different root type) —
// fine for most tests, but it would also reset Compass's pendingRef, which
// is exactly what the dig-then-link test needs to survive a prop update.
// This keeps one stable provider tree across both calls.
const queryClient = new QueryClient();
function wrap(ui: React.ReactNode) {
  return (
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>{ui}</MemoryRouter>
      </QueryClientProvider>
    </Provider>
  );
}

// Compass's own tests care about its grid math and the dig-then-link
// deferral, not AddDialog's internal form mechanics (AddDialog.test.tsx
// already covers those) — a thin mock exposing onConfirm keeps this file
// focused, and lets us assert exactly what defaultNeighbor/roomOptions
// Compass computed.
vi.mock('../../atlas/AddDialog', () => ({
  AddDialog: ({
    open,
    onConfirm,
    defaultNeighbor,
    roomOptions,
  }: {
    open: boolean;
    onConfirm: (payload: unknown) => void;
    defaultNeighbor: { roomId: number; intoName: string; outName: string } | null;
    roomOptions: { id: number; name: string }[];
  }) =>
    open ? (
      <div data-testid="mock-add-dialog">
        <span data-testid="mock-default-neighbor">{JSON.stringify(defaultNeighbor)}</span>
        <span data-testid="mock-room-options">{roomOptions.map((o) => o.name).join(',')}</span>
        <button
          data-testid="mock-confirm-dig"
          onClick={() =>
            onConfirm({
              kind: 'room',
              name: 'The Undercroft',
              entrance: defaultNeighbor
                ? { roomId: defaultNeighbor.roomId, exitName: defaultNeighbor.intoName }
                : null,
              exit: defaultNeighbor
                ? { roomId: defaultNeighbor.roomId, exitName: defaultNeighbor.outName }
                : null,
            })
          }
        >
          confirm
        </button>
        <button
          data-testid="mock-confirm-free-standing"
          onClick={() =>
            onConfirm({ kind: 'room', name: 'The Undercroft', entrance: null, exit: null })
          }
        >
          confirm free-standing
        </button>
        <button
          data-testid="mock-confirm-redirected"
          onClick={() =>
            onConfirm({
              kind: 'room',
              name: 'The Undercroft',
              entrance: { roomId: 77, exitName: 'a side door' },
              exit: null,
            })
          }
        >
          confirm redirected
        </button>
      </div>
    ) : null,
}));

function unplacedRoom(overrides: Partial<WorldBuilderRoom> = {}): CompassNeighbor {
  const room = makeWorldBuilderRoom({
    name: 'City Center',
    is_outdoor: true,
    enclosure: 'open_air',
    grid_x: null,
    grid_y: null,
    published_at: '2026-01-01T00:00:00Z',
    ...overrides,
  });
  return { ...room, published: room.published_at != null };
}

const CURRENT_ROOM = { id: 1, name: 'The Grand Foyer', gridX: 0, gridY: 0, floor: 0 };

function baseProps(overrides: Partial<CompassProps> = {}): CompassProps {
  return {
    areaId: 5,
    currentRoom: CURRENT_ROOM,
    rooms: [],
    exits: [],
    onOpenRoom: vi.fn(),
    runAction: vi.fn(),
    ...overrides,
  };
}

describe('Compass', () => {
  it('renders the current room as the inert center cell', () => {
    renderWithProviders(<Compass {...baseProps()} />);
    expect(screen.getByTestId('compass-here')).toHaveTextContent('The Grand Foyer');
  });

  it('renders a placed neighbor as a clickable cell and opens it', async () => {
    const onOpenRoom = vi.fn();
    const neighbor = unplacedRoom({ id: 200, name: 'The Kitchen', grid_x: 1, grid_y: 0, floor: 0 });
    renderWithProviders(<Compass {...baseProps({ rooms: [neighbor], onOpenRoom })} />);

    const cell = screen.getByTestId('compass-neighbor-200');
    expect(cell).toHaveTextContent('The Kitchen');
    await userEvent.click(cell);
    expect(onOpenRoom).toHaveBeenCalledWith(200);
  });

  it('lists the ways that lead to no square shown, and opens their rooms (#6097)', async () => {
    const onOpenRoom = vi.fn();
    const neighbor = unplacedRoom({ id: 200, name: 'The Kitchen', grid_x: 1, grid_y: 0, floor: 0 });
    const upstairs = unplacedRoom({ id: 201, name: 'The Attic', grid_x: 0, grid_y: 0, floor: 1 });
    const exits = [
      { id: 1, name: 'east', to_room_id: 200, to_room_name: 'The Kitchen', can_open: true },
      { id: 2, name: 'up', to_room_id: 201, to_room_name: 'The Attic', can_open: true },
      { id: 3, name: 'in', to_room_id: 202, to_room_name: 'The Pantry', can_open: true },
      { id: 5, name: 'out', to_room_id: 203, to_room_name: 'The Lane', can_open: false },
      { id: 4, name: 'nowhere', to_room_id: null, to_room_name: null, can_open: false },
    ];
    renderWithProviders(
      <Compass {...baseProps({ rooms: [neighbor, upstairs], exits, onOpenRoom })} />
    );

    const ways = within(screen.getByTestId('compass-ways')).getAllByRole('button');
    expect(ways.map((way) => way.textContent)).toEqual([
      'up: The Attic',
      'in: The Pantry',
      'out: The Lane',
    ]);
    // A room outside a game master's grant is named, and there is no page of it to open.
    expect(ways[2]).toBeDisabled();
    await userEvent.click(ways[1]);
    expect(onOpenRoom).toHaveBeenCalledWith(202);
  });

  it('lists every way of a room that has no square (#6097)', () => {
    const outside = unplacedRoom({ id: 200, name: 'The Square', grid_x: 1, grid_y: 0, floor: 0 });
    renderWithProviders(
      <Compass
        {...baseProps({
          currentRoom: { ...CURRENT_ROOM, gridX: null, gridY: null },
          rooms: [outside],
          exits: [
            { id: 1, name: 'out', to_room_id: 200, to_room_name: 'The Square', can_open: true },
          ],
        })}
      />
    );
    expect(screen.getByRole('button', { name: 'out: The Square' })).toBeInTheDocument();
  });

  it('shows an unplaced note and no ⊕ affordances when the current room has no grid position', () => {
    renderWithProviders(
      <Compass {...baseProps({ currentRoom: { ...CURRENT_ROOM, gridX: null, gridY: null } })} />
    );
    expect(screen.getByTestId('compass-unplaced-note')).toBeInTheDocument();
    expect(screen.queryByLabelText('build a neighboring room here')).not.toBeInTheDocument();
  });

  it('⊕ on the cardinal-east cell computes east/west default connection names', async () => {
    renderWithProviders(<Compass {...baseProps()} />);
    await userEvent.click(screen.getByTestId('compass-add-1-0'));

    expect(screen.getByTestId('mock-default-neighbor')).toHaveTextContent(
      JSON.stringify({ roomId: 1, intoName: 'east', outName: 'west' })
    );
  });

  it('⊕ on a diagonal cell falls back to the fanciful exit name', async () => {
    renderWithProviders(<Compass {...baseProps()} />);
    await userEvent.click(screen.getByTestId('compass-add-1-1'));

    expect(screen.getByTestId('mock-default-neighbor')).toHaveTextContent(
      JSON.stringify({ roomId: 1, intoName: 'a fated passage', outName: 'a fated passage' })
    );
  });

  it('confirming a dig dispatches staff_dig_room at the targeted neighbor cell', async () => {
    const runAction = vi.fn();
    renderWithProviders(<Compass {...baseProps({ runAction })} />);
    await userEvent.click(screen.getByTestId('compass-add-1-0'));
    await userEvent.click(screen.getByTestId('mock-confirm-dig'));

    expect(runAction).toHaveBeenCalledWith('staff_dig_room', {
      area_id: 5,
      name: 'The Undercroft',
      floor: 0,
      grid_x: 1,
      grid_y: 0,
    });
  });

  it('links the new room back once it appears in the rooms list — never a silent no-op ⊕', async () => {
    const runAction = vi.fn();
    const { rerender } = render(wrap(<Compass {...baseProps({ runAction })} />));
    await userEvent.click(screen.getByTestId('compass-add-1-0'));
    await userEvent.click(screen.getByTestId('mock-confirm-dig'));

    // Not linked yet — the dug room hasn't shown up in `rooms` yet.
    expect(runAction).not.toHaveBeenCalledWith('staff_link_rooms', expect.anything());

    const dugRoom = unplacedRoom({
      id: 300,
      name: 'The Undercroft',
      grid_x: 1,
      grid_y: 0,
      floor: 0,
    });
    rerender(wrap(<Compass {...baseProps({ runAction, rooms: [dugRoom] })} />));

    expect(runAction).toHaveBeenCalledWith('staff_link_rooms', {
      room_a_id: 300,
      room_b_id: 1,
      name_ab: 'west',
      name_ba: 'east',
    });
  });

  it('removing both connection rows digs a genuinely free-standing room — no link', async () => {
    const runAction = vi.fn();
    const { rerender } = render(wrap(<Compass {...baseProps({ runAction })} />));
    await userEvent.click(screen.getByTestId('compass-add-1-0'));
    await userEvent.click(screen.getByTestId('mock-confirm-free-standing'));

    const dugRoom = unplacedRoom({
      id: 300,
      name: 'The Undercroft',
      grid_x: 1,
      grid_y: 0,
      floor: 0,
    });
    rerender(wrap(<Compass {...baseProps({ runAction, rooms: [dugRoom] })} />));

    expect(runAction).not.toHaveBeenCalledWith('staff_link_rooms', expect.anything());
  });

  it('a redirected entrance row links the room the dialog names, one-sided', async () => {
    const runAction = vi.fn();
    const { rerender } = render(wrap(<Compass {...baseProps({ runAction })} />));
    await userEvent.click(screen.getByTestId('compass-add-1-0'));
    await userEvent.click(screen.getByTestId('mock-confirm-redirected'));

    const dugRoom = unplacedRoom({
      id: 300,
      name: 'The Undercroft',
      grid_x: 1,
      grid_y: 0,
      floor: 0,
    });
    rerender(wrap(<Compass {...baseProps({ runAction, rooms: [dugRoom] })} />));

    expect(runAction).toHaveBeenCalledWith('staff_link_rooms', {
      room_a_id: 77,
      room_b_id: 300,
      name_ab: 'a side door',
      name_ba: 'a side door',
    });
    expect(runAction).toHaveBeenCalledTimes(2); // the dig + the one-sided link
  });

  it('links to the room the dig was made FROM, even after navigating before the refetch', async () => {
    const runAction = vi.fn();
    const { rerender } = render(wrap(<Compass {...baseProps({ runAction })} />));
    await userEvent.click(screen.getByTestId('compass-add-1-0'));
    await userEvent.click(screen.getByTestId('mock-confirm-dig'));

    // The viewer clicks through to another room before the manager refetch
    // lands; the pending link must keep pointing at room 1, not room 400.
    const elsewhere = { id: 400, name: 'The Cellars', gridX: 5, gridY: 5, floor: 0 };
    const dugRoom = unplacedRoom({
      id: 300,
      name: 'The Undercroft',
      grid_x: 1,
      grid_y: 0,
      floor: 0,
    });
    rerender(
      wrap(<Compass {...baseProps({ runAction, currentRoom: elsewhere, rooms: [dugRoom] })} />)
    );

    expect(runAction).toHaveBeenCalledWith('staff_link_rooms', {
      room_a_id: 300,
      room_b_id: 1,
      name_ab: 'west',
      name_ba: 'east',
    });
  });
});
