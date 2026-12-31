import { fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { ApartmentBlock } from './ApartmentBlock';

const mockDispatch = vi.fn((..._args: unknown[]) =>
  Promise.resolve({ message: '', success: true })
);

vi.mock('@/buildings/api', () => ({
  dispatchRoomBuilder: (...args: unknown[]) => mockDispatch(...args),
}));

describe('ApartmentBlock', () => {
  afterEach(() => vi.clearAllMocks());

  // Regression for #6125: the room was described twice, by the walk and by a second look.
  it('takes the viewer to a listed room, which then shows itself', async () => {
    const onDone = vi.fn();
    renderWithProviders(
      <ApartmentBlock
        characterId={7}
        entries={[{ room_id: 3, name: 'Ysmay' }]}
        residentRoom={null}
        onDone={onDone}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: 'Ysmay' }));

    await waitFor(() => expect(mockDispatch).toHaveBeenCalledWith(7, 'visit', { room_id: 3 }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Ysmay' })).toBeEnabled());
    expect(onDone).not.toHaveBeenCalled();
  });

  it('offers a resident the door and the restore controls', async () => {
    renderWithProviders(
      <ApartmentBlock
        characterId={7}
        entries={[]}
        residentRoom={{ exit_id: 9, allows_forcing: false, has_own_text: true }}
        onDone={vi.fn()}
      />
    );

    expect(screen.queryByText("Visitor's Entry")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Allow forcing the door' }));
    await waitFor(() =>
      expect(mockDispatch).toHaveBeenCalledWith(7, 'allow_door_forcing', { exit_id: 9 })
    );
    fireEvent.click(screen.getByRole('button', { name: 'Restore the room' }));
    expect(mockDispatch).not.toHaveBeenCalledWith(7, 'restore_room_template', {});
    fireEvent.click(await screen.findByRole('button', { name: 'Restore' }));
    await waitFor(() => expect(mockDispatch).toHaveBeenCalledWith(7, 'restore_room_template', {}));
  });

  it('shows nothing where there is nothing to show', () => {
    renderWithProviders(
      <ApartmentBlock characterId={7} entries={[]} residentRoom={null} onDone={vi.fn()} />
    );

    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});
