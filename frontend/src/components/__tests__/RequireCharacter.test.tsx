/**
 * Tests for RequireCharacter route guard.
 *
 * Verifies that users without a character see a friendly message,
 * and users with a character see the page content.
 */

import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import { gameSlice, setBrowsingIdentity } from '@/store/gameSlice';
import { RequireCharacter } from '../RequireCharacter';

const select = vi.hoisted(() => vi.fn());
vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: () => ({ data: [{ id: 5, name: 'Ysmay' }] }),
  useSelectCharacterMutation: () => ({ mutate: select }),
}));

function createStore(account: unknown) {
  return configureStore({
    reducer: {
      auth: (_state, action) => {
        if (action.type === 'INIT') return { account };
        return { account };
      },
      game: gameSlice.reducer,
    },
    preloadedState: { auth: { account } },
  });
}

function renderWithStore(ui: React.ReactElement, account: unknown, chosen: number | null = null) {
  const store = createStore(account);
  if (chosen !== null) store.dispatch(setBrowsingIdentity(chosen));
  return render(
    <Provider store={store}>
      <MemoryRouter>{ui}</MemoryRouter>
    </Provider>
  );
}

describe('RequireCharacter', () => {
  it('renders children when user has characters', () => {
    const account = {
      id: 1,
      username: 'testuser',
      available_characters: [{ id: 1, name: 'TestChar' }],
    };
    renderWithStore(
      <RequireCharacter>
        <div>Page content</div>
      </RequireCharacter>,
      account,
      5
    );
    expect(screen.getByText('Page content')).toBeInTheDocument();
  });

  // Regression for #6109: a player with characters and none picked got a broken page.
  it('offers the characters when none is picked, then opens the page', async () => {
    renderWithStore(
      <RequireCharacter>
        <div>Page content</div>
      </RequireCharacter>,
      { id: 1, username: 'testuser', available_characters: [{ id: 5, name: 'Ysmay' }] }
    );
    expect(screen.queryByText('Page content')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Ysmay' }));

    expect(select).toHaveBeenCalledWith(5);
    expect(screen.getByText('Page content')).toBeInTheDocument();
  });

  it('shows friendly message when user has no characters', () => {
    const account = {
      id: 1,
      username: 'testuser',
      available_characters: [],
    };
    renderWithStore(
      <RequireCharacter>
        <div>Page content</div>
      </RequireCharacter>,
      account
    );
    expect(screen.queryByText('Page content')).not.toBeInTheDocument();
    expect(screen.getByText('You need a character first')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /browse the roster/i })).toBeInTheDocument();
    // #3412 hygiene fold-in: offer both remedies, matching WelcomePanel's
    // zero-character card (browse vs. create).
    expect(screen.getByRole('link', { name: /create a character/i })).toBeInTheDocument();
  });

  it('shows message when account is null', () => {
    renderWithStore(
      <RequireCharacter>
        <div>Page content</div>
      </RequireCharacter>,
      null
    );
    expect(screen.queryByText('Page content')).not.toBeInTheDocument();
    expect(screen.getByText('You need a character first')).toBeInTheDocument();
  });

  it('shows message when available_characters is undefined', () => {
    const account = { id: 1, username: 'testuser' };
    renderWithStore(
      <RequireCharacter>
        <div>Page content</div>
      </RequireCharacter>,
      account
    );
    expect(screen.getByText('You need a character first')).toBeInTheDocument();
  });
});
