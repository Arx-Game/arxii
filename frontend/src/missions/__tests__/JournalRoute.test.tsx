/**
 * Regression for #5780: a player without a character reads what to do next at the mission
 * journal, and not that the journal failed to load.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

let characters: { id: number; name: string }[] = [];

vi.mock('@/store/hooks', async () => ({
  ...(await vi.importActual<typeof import('@/store/hooks')>('@/store/hooks')),
  useAccount: () => ({ id: 1, available_characters: characters }),
}));
vi.mock('@/evennia_replacements/queries', async () => ({
  ...(await vi.importActual<object>('@/evennia_replacements/queries')),
  useAuthStatus: () => ({ isLoading: false, account: { id: 1 } }),
}));
vi.mock('@/roster/useBrowsingIdentity', () => ({
  useBrowsingIdentity: () => ({ entryId: 7, name: 'PLACEHOLDER Mara', entry: null }),
}));
// The page itself has its own tests; here it stands for "the journal was opened".
vi.mock('../pages/JournalPage', () => ({ JournalPage: () => <h1>Journal</h1> }));
vi.mock('@/components/Layout', () => ({
  Layout: ({ children }: { children: ReactNode }) => <>{children}</>,
}));

import { Provider } from 'react-redux';
import { store } from '@/store/store';
import App from '@/App';

function openJournal() {
  render(
    <Provider store={store}>
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={['/missions/journal']}>
          <App />
        </MemoryRouter>
      </QueryClientProvider>
    </Provider>
  );
}

describe('/missions/journal', () => {
  it('sends a player without a character to the roster and to character creation', () => {
    characters = [];
    openJournal();
    expect(screen.queryByRole('heading', { name: 'Journal' })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Browse the roster' })).toHaveAttribute(
      'href',
      '/roster'
    );
    expect(screen.getByRole('link', { name: 'Create a character' })).toHaveAttribute(
      'href',
      '/characters/create'
    );
  });

  it('opens the journal for a player who picked a character', () => {
    characters = [{ id: 3, name: 'PLACEHOLDER Mara' }];
    openJournal();
    expect(screen.getByRole('heading', { name: 'Journal' })).toBeInTheDocument();
  });
});
