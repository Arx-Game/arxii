/**
 * The header, the banners and the notices stand above the boundary of the pages, so an error
 * thrown there would replace the whole site. Only `fetch` is answered here: the app is the
 * real one.
 */
import { act, render, screen, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import App from '@/App';
import { AuthProvider } from '@/components/AuthProvider';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { RealmThemeProvider } from '@/components/realm-theme-provider';
import { ThemeProvider } from '@/components/theme-provider';
import { HelpProvider } from '@/help/HelpProvider';
import { keptAnswersAreForAnother, queryClient } from '@/queryClient';
import { setAccount } from '@/store/authSlice';
import { resetGame } from '@/store/gameSlice';
import { store } from '@/store/store';
import { mockAccount } from '@/test/mocks/account';

const READER = { ...mockAccount, email_verified: true };
/** Nothing, for the endpoints that answer with a list and for those that answer with a page. */
const NOTHING = Object.assign([], { count: 0, next: null, previous: null, results: [] });

/** The paths that do not get through, as during a restart of the server. */
let cutOff: string[];
let asked: string[];

async function server(input: RequestInfo | URL): Promise<Response> {
  const { pathname } = new URL(String(input), 'http://localhost');
  asked.push(pathname);
  if (cutOff.includes(pathname)) throw new TypeError('Failed to fetch');
  if (pathname === '/api/user/') return Response.json(READER);
  const response = Response.json(null);
  response.json = async () => NOTHING;
  return response;
}

/** The app as `main.tsx` mounts it, with the outermost boundary. */
function open(address: string) {
  render(
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>
        <ErrorBoundary>
          <AuthProvider>
            <MemoryRouter initialEntries={[address]}>
              <ThemeProvider attribute="class">
                <RealmThemeProvider>
                  <HelpProvider>
                    <App />
                  </HelpProvider>
                </RealmThemeProvider>
              </ThemeProvider>
            </MemoryRouter>
          </AuthProvider>
        </ErrorBoundary>
      </QueryClientProvider>
    </Provider>
  );
}

async function settled() {
  await waitFor(() => expect(queryClient.isFetching()).toBe(0));
  // The page hears of a failed read one turn after the read has ended.
  await act(() => new Promise((resolve) => setTimeout(resolve)));
}

describe('a read made outside the pages', () => {
  const defaults = queryClient.getDefaultOptions();

  beforeEach(() => {
    cutOff = [];
    asked = [];
    sessionStorage.clear();
    queryClient.clear();
    queryClient.setDefaultOptions({ queries: { ...defaults.queries, retry: false } });
    store.dispatch(resetGame());
    store.dispatch(setAccount(null));
    vi.stubGlobal('fetch', vi.fn(server));
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.useRealTimers();
    queryClient.setDefaultOptions(defaults);
    vi.unstubAllGlobals();
  });

  // Regression for #5864: a first read that failed in the header replaced the whole site.
  it.each([
    ['the list of characters', '/api/roster/entries/mine/'],
    ['the ritual invitations', '/api/magic/rituals/sessions/'],
  ])('leaves the site up when %s cannot be read', async (_what, path) => {
    cutOff = [path];
    open('/how-to-start');
    await waitFor(() => expect(asked).toContain(path));
    await settled();

    expect(screen.queryAllByRole('link', { name: 'Play' })).not.toHaveLength(0);
    expect(screen.queryByText('Something went wrong')).not.toBeInTheDocument();
  });

  // Regression for #5880: the read that failed in the header left its error to the next page
  // that shows the list, although the server was back.
  it('reads the characters again once the server is back, before another page opens', async () => {
    const mine = '/api/roster/entries/mine/';
    vi.useFakeTimers({ shouldAdvanceTime: true });
    cutOff = [mine];
    open('/how-to-start');
    await waitFor(() => expect(asked).toContain(mine));
    await settled();

    cutOff = [];
    await act(() => vi.advanceTimersByTimeAsync(5_000));
    await settled();
    await act(async () => screen.getAllByRole('link', { name: 'Codex' })[0].click());
    await settled();

    expect(screen.queryByText('Something went wrong')).not.toBeInTheDocument();
    expect(queryClient.getQueryState(['my-roster-entries'])?.status).toBe('success');
  });

  // Regression for #5880: after a switch of character, one failed read of the account
  // replaced the whole site, although the page had an account to show.
  it('leaves the site up when the account cannot be read again after a switch', async () => {
    open('/how-to-start');
    await screen.findAllByRole('link', { name: 'Play' });
    await settled();

    // A switch that reads no account again, as between two connected characters.
    await new Promise((resolve) => setTimeout(resolve, 5));
    act(() => keptAnswersAreForAnother());
    cutOff = ['/api/user/'];
    await act(() => queryClient.invalidateQueries({ queryKey: ['account'] }));
    await settled();

    expect(queryClient.getQueryState(['account'])?.status).toBe('error');
    expect(screen.queryAllByRole('link', { name: 'Play' })).not.toHaveLength(0);
    expect(screen.queryByText('Something went wrong')).not.toBeInTheDocument();
  });

  it('says that something went wrong when there is no account to show', async () => {
    cutOff = ['/api/user/'];
    open('/how-to-start');
    expect(await screen.findByText('Something went wrong')).toBeInTheDocument();
  });
});
