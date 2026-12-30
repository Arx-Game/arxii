import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useDispatchPlayerAction } from '@/combat/queries';
import { apiFetch } from '@/evennia_replacements/api';
import { playerMap, TO_THE_TAPROOM } from '@/test/utils/playerMapFixture';
import { renderWithProviders } from '@/test/utils/renderWithProviders';

import { CityMapPanel } from '../CityMapPanel';

vi.mock('@/evennia_replacements/api', async (original) => ({
  ...(await original<typeof import('@/evennia_replacements/api')>()),
  apiFetch: vi.fn(),
}));
vi.mock('@/combat/queries', () => ({ useDispatchPlayerAction: vi.fn() }));

const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe('CityMapPanel (#6062)', () => {
  const mutate = vi.fn();
  beforeEach(() => {
    mutate.mockReset();
    vi.mocked(useDispatchPlayerAction).mockReturnValue({
      mutate,
      isPending: false,
    } as unknown as ReturnType<typeof useDispatchPlayerAction>);
    vi.mocked(apiFetch).mockImplementation(async (url) =>
      String(url).includes('/rooms/')
        ? answer({ results: [{ id: 21, name: 'Taproom', area_name: 'The Gilded Hare' }] })
        : answer(playerMap())
    );
  });

  const show = (props: Partial<React.ComponentProps<typeof CityMapPanel>> = {}) =>
    renderWithProviders(
      <CityMapPanel characterId={42} roomId={11} areaId={2} directions={null} {...props} />
    );

  it('lists the public buildings off a square and gives directions into one', async () => {
    const user = userEvent.setup();
    show();
    await user.click(await screen.findByRole('button', { name: 'Yard' }));
    const place = within(screen.getByTestId('picked-place'));
    expect(place.getByText('East Side')).toBeInTheDocument();
    expect(place.getByRole('heading', { name: 'The Gilded Hare' })).toBeInTheDocument();
    await user.click(place.getByRole('button', { name: 'Directions to Taproom' }));
    expect(mutate.mock.calls[0][0]).toEqual({
      ref: { backend: 'registry', registry_key: 'directions' },
      kwargs: { target: 21 },
    });
    // It is the Atlas's drawing without the Atlas's tools.
    expect(screen.queryByTestId('add-north')).not.toBeInTheDocument();
  });

  it('draws the way, says the next exit, and stops', async () => {
    const user = userEvent.setup();
    show({ directions: TO_THE_TAPROOM });
    expect(await screen.findAllByTestId('way')).toHaveLength(3);
    expect(screen.getByTestId('directions-line')).toHaveTextContent('Taproom: east, 4 rooms away');
    await user.click(screen.getByRole('button', { name: 'Stop directions' }));
    expect(mutate.mock.calls[0][0].ref.registry_key).toBe('stop_directions');
  });

  it('puts someone inside a building at its door', async () => {
    show({ roomId: 21, areaId: 4 });
    const dot = await screen.findByTestId('you-are-here');
    expect(dot.getAttribute('cx')).toBe('330');
  });

  it('lists a room inside a square, and puts someone in it at the square (#6095)', async () => {
    const user = userEvent.setup();
    show({ roomId: 31, areaId: 3 });
    expect((await screen.findByTestId('you-are-here')).getAttribute('cx')).toBe('230');
    await user.click(screen.getByRole('button', { name: 'Market' }));
    expect(screen.getByTestId('picked-place')).toHaveTextContent('Fountain CourtYou are here');
  });

  it('keeps the view when the character steps off the map, and when it grows', async () => {
    const user = userEvent.setup();
    const Walker = () => {
      const [roomId, setRoomId] = useState(14);
      return (
        <>
          <button onClick={() => setRoomId(99)}>Go in</button>
          <CityMapPanel characterId={42} roomId={roomId} areaId={3} directions={null} />
        </>
      );
    };
    renderWithProviders(<Walker />);
    const middle = () => {
      const [x, , width] = screen.getByTestId('city-map').getAttribute('viewBox')!.split(' ');
      return Math.round(Number(x) + Number(width) / 2);
    };
    await screen.findByTestId('city-map');
    expect(middle()).toBe(300);
    await user.click(screen.getByRole('button', { name: 'Go in' }));
    expect(middle()).toBe(300);
    await user.click(screen.getByRole('button', { name: 'Yard' }));
    await user.click(screen.getByRole('button', { name: 'Larger map' }));
    expect(within(screen.getByRole('dialog')).getByTestId('picked-place')).toBeInTheDocument();
    expect(middle()).toBe(300);
  });

  it('finds a place by name', async () => {
    const user = userEvent.setup();
    show();
    await user.type(screen.getByRole('searchbox', { name: 'Find a place' }), 'tap');
    const found = await screen.findByRole('list', { name: 'Places found' });
    expect(found).toHaveTextContent('Taproom, The Gilded Hare');
    expect(within(found).getByRole('button', { name: 'Directions to Taproom' })).toBeEnabled();
  });

  it('says when there is no city here', async () => {
    vi.mocked(apiFetch).mockResolvedValue(answer({ detail: 'Not found.' }, 404));
    show();
    expect(await screen.findByText('No city map here.')).toBeInTheDocument();
  });
});
