import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import { beforeEach, expect, it, vi } from 'vitest';
import { makeItemInstance } from '@/test/utils/itemFixtures';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import * as api from '../../api';
import { SetGemDialog } from '../SetGemDialog';

vi.mock('../../api');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const gown = makeItemInstance({ id: 1, display_name: 'Night Gown', gem_room: 2 });
const ruby = makeItemInstance({ id: 2, display_name: 'a Ruby', can_adorn: true });
const pearl = makeItemInstance({ id: 3, display_name: 'a Pearl', can_adorn: true });

beforeEach(() => vi.clearAllMocks());

it('tells the player a gem was refused, though none are left to pick', async () => {
  vi.mocked(api.listInventory).mockResolvedValueOnce([ruby, pearl]).mockResolvedValue([]);
  vi.mocked(api.postSetGem)
    .mockResolvedValueOnce(undefined as never)
    .mockRejectedValueOnce(new Error('You do not have that.'));
  const user = userEvent.setup();
  renderWithProviders(<SetGemDialog item={gown} characterId={9} />);

  await user.click(await screen.findByRole('button', { name: 'Add Adornment' }));
  await user.click(screen.getByLabelText('a Ruby'));
  await user.click(screen.getByLabelText('a Pearl'));
  await user.click(screen.getByRole('button', { name: 'Add' }));

  await waitFor(() => expect(toast.error).toHaveBeenCalledWith('You do not have that.'));
  await waitFor(() =>
    expect(screen.queryByRole('button', { name: 'Add Adornment' })).not.toBeInTheDocument()
  );
  expect(toast.success).not.toHaveBeenCalled();
});
