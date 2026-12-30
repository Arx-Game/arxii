/**
 * The app's own routes, from a page asked for while signed out to the page the reader lands
 * on (#5788). Only `fetch` is answered here: the routes, guards and pages are the real ones.
 */
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { Provider } from 'react-redux';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from '@/App';
import { AuthProvider } from '@/components/AuthProvider';
import { RealmThemeProvider } from '@/components/realm-theme-provider';
import { ThemeProvider } from '@/components/theme-provider';
import { HelpProvider } from '@/help/HelpProvider';
import { queryClient } from '@/queryClient';
import { setAccount } from '@/store/authSlice';
import { store } from '@/store/store';
import { mockAccount } from '@/test/mocks/account';

const READER = { ...mockAccount, email_verified: true, is_staff: true };
/** Nothing, for the endpoints that answer with a list and for those that answer with a page. */
const NOTHING = Object.assign([], { count: 0, next: null, previous: null, results: [] });

let signedIn = false;
let mfaPending = false;
/** The step the session waits for after a provider sent the player back. */
let waitingFor: string | null = null;
const sentLogins: unknown[] = [];

function answer(url: string, init?: RequestInit): Response {
  const { pathname } = new URL(url, 'http://localhost');
  if (pathname === '/api/user/') {
    return signedIn ? Response.json(READER) : new Response('', { status: 200 });
  }
  if (pathname.endsWith('/auth/login') && init?.method === 'POST') {
    sentLogins.push(JSON.parse(String(init.body)));
    if (mfaPending) {
      const flows = [{ id: 'mfa_authenticate', is_pending: true }];
      return Response.json({ status: 401, data: { flows } }, { status: 401 });
    }
    signedIn = true;
    return Response.json({ status: 200 });
  }
  if (pathname.endsWith('/auth/session')) {
    const flows = waitingFor ? [{ id: waitingFor, is_pending: true }] : [{ id: 'login' }];
    return Response.json({ status: 401, data: { flows } }, { status: 401 });
  }
  if (pathname.endsWith('/auth/2fa/authenticate')) {
    signedIn = true;
    return Response.json({ status: 200 });
  }
  if (pathname === '/api/social-providers/') return Response.json({ providers: [] });
  if (pathname.startsWith('/api/roster/entries/999')) {
    return Response.json({ detail: 'Server error.' }, { status: 500 });
  }
  const response = Response.json(null);
  response.json = async () => NOTHING;
  return response;
}

function Where() {
  const { pathname, search, hash } = useLocation();
  return <output data-testid="where">{`${pathname}${search}${hash}`}</output>;
}

function open(address: string) {
  render(
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <MemoryRouter initialEntries={[address]}>
            <ThemeProvider attribute="class">
              <RealmThemeProvider>
                <HelpProvider>
                  <App />
                  <Where />
                </HelpProvider>
              </RealmThemeProvider>
            </ThemeProvider>
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>
    </Provider>
  );
}

async function signIn() {
  await userEvent.type(await screen.findByPlaceholderText('Username or Email'), 'tester');
  await userEvent.type(screen.getByPlaceholderText('Password'), 'secret');
  await userEvent.click(screen.getByRole('button', { name: 'Log In' }));
}

describe('signing in opens the page that was asked for', () => {
  const loaded = vi.fn();

  beforeEach(() => {
    signedIn = false;
    mfaPending = false;
    waitingFor = null;
    sentLogins.length = 0;
    queryClient.clear();
    store.dispatch(setAccount(null));
    loaded.mockReset();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => answer(url, init))
    );
    const { origin, host, protocol, href, pathname, search, hash } = window.location;
    const page = { origin, host, protocol, href, pathname, search, hash };
    vi.stubGlobal('location', { ...page, replace: loaded, assign: loaded, reload: vi.fn() });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  // Regression for #5788.
  it.each(['/admin/', '/arxmush-archive/lore/', '/admin/auth/?x=1&y=2'])(
    'loads %s from the server',
    async (asked) => {
      open(`/login?next=${encodeURIComponent(asked)}`);
      await signIn();
      await waitFor(() => expect(loaded).toHaveBeenCalledWith(asked));
      expect(loaded).toHaveBeenCalledTimes(1);
      expect(screen.queryByText(/page not found/i)).not.toBeInTheDocument();
    }
  );

  // Regression for #5788.
  it('loads it after the second step of a sign-in too', async () => {
    mfaPending = true;
    open('/login?next=/admin/');
    await signIn();
    await userEvent.type(await screen.findByLabelText(/authenticator code/i), '123456');
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
    await waitFor(() => expect(loaded).toHaveBeenCalledWith('/admin/'));
  });

  // Regression for #5788.
  it('asks for the code after a provider sent the player back, and then opens the page', async () => {
    waitingFor = 'mfa_authenticate';
    open('/auth/callback?next=/admin/');
    await userEvent.type(await screen.findByLabelText(/authenticator code/i), '123456');
    expect(screen.queryByText('Login Failed')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
    await waitFor(() => expect(loaded).toHaveBeenCalledWith('/admin/'));
  });

  // Regression for #5788.
  it('opens the page that sends the mail again when the address is not verified', async () => {
    waitingFor = 'verify_email';
    open('/auth/callback');
    expect(await screen.findByText('Check Your Email')).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('/register/verify-email');
  });

  it('says that a sign-in through a provider failed when nothing waits', async () => {
    open('/auth/callback');
    expect(await screen.findByText('Login Failed')).toBeInTheDocument();
  });

  // Regression for #5788.
  it.each(['/bug-report?about=map#top', '/staff/feedback'])(
    'opens %s, a page of the web client that asks for an account',
    async (asked) => {
      open(asked);
      await signIn();
      await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(asked));
      expect(screen.queryByPlaceholderText('Password')).not.toBeInTheDocument();
      expect(loaded).not.toHaveBeenCalled();
    }
  );

  it.each(['https://evil.example/', '//evil.example/', '/\\evil.example/', '/\t/evil.example/'])(
    'goes home and not to %j',
    async (asked) => {
      open(`/login?next=${encodeURIComponent(asked)}`);
      await signIn();
      await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/'));
      expect(loaded).not.toHaveBeenCalled();
    }
  );

  // Regression for #5788.
  it('drops the error of one page on the way to the next', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    signedIn = true;
    open('/characters/999');
    expect(await screen.findByText('Something went wrong', {}, { timeout: 9000 })).toBeVisible();
    await userEvent.click(screen.getByRole('link', { name: 'Scenes' }));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/scenes'));
    expect(screen.queryByText('Something went wrong')).not.toBeInTheDocument();
  }, 15000);
});
