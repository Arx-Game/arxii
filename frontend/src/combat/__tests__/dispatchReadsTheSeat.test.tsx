import { useQuery } from '@tanstack/react-query';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import type { ActionRef } from '@/scenes/actionTypes';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { combatKeys, useDispatchPlayerAction } from '../queries';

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

const readShown = vi.fn((key: string) => Promise.resolve(key));

/** The GM's page in small: the fight it shows, the scene with its beat, and the story rail. */
function GMPage() {
  useQuery({ queryKey: combatKeys.encountersForScene(1), queryFn: () => readShown('fight') });
  useQuery({ queryKey: ['scene', '1'], queryFn: () => readShown('scene') });
  useQuery({ queryKey: ['scene-gm-rail', '1'], queryFn: () => readShown('rail') });
  return <Page registryKey="run_beat" />;
}

// Regression for the GM night: after Run the page still offered Start Encounter for up to 15
// seconds, and a press opened a second, empty fight beside the one the beat had started.
it('run_beat reads the fight, the scene and the story rail again', async () => {
  renderWithProviders(<GMPage />);
  await waitFor(() => expect(readShown).toHaveBeenCalledTimes(3));
  readShown.mockClear();
  fireEvent.click(screen.getByRole('button', { name: 'go' }));
  await waitFor(() =>
    expect(readShown.mock.calls.flat().sort()).toEqual(['fight', 'rail', 'scene'])
  );
});
