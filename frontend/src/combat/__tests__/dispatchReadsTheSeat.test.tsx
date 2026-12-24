import { useQuery } from '@tanstack/react-query';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import type { ActionRef } from '@/scenes/actionTypes';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { useDispatchPlayerAction } from '../queries';

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  postDispatchAction: vi.fn(() =>
    Promise.resolve({ backend: 'registry', deferred: false, message: null, success: true })
  ),
}));

const readPlaces = vi.fn(() => Promise.resolve([]));

/** The scene page in small: it reads the seat from the list of places, and dispatches. */
function Page({ registryKey }: { registryKey: string }) {
  useQuery({ queryKey: ['scene-places', '55'], queryFn: readPlaces });
  const { mutate } = useDispatchPlayerAction(7);
  const ref = { backend: 'registry', registry_key: registryKey } as ActionRef;
  return <button onClick={() => mutate({ ref, kwargs: {} })}>go</button>;
}

// Regression for #5778: a seat taken from a table's right-click menu left Tabletalk as it was.
it.each(['join_place', 'leave_place'])('%s reads the list of places again', async (registryKey) => {
  readPlaces.mockClear();
  renderWithProviders(<Page registryKey={registryKey} />);
  await waitFor(() => expect(readPlaces).toHaveBeenCalledTimes(1));
  fireEvent.click(screen.getByRole('button', { name: 'go' }));
  await waitFor(() => expect(readPlaces).toHaveBeenCalledTimes(2));
});
