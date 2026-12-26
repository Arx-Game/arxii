/**
 * Regression for a reply to a letter that did not name who it went to.
 *
 * The real mail page, app store and `apiFetch`; only `fetch` is faked.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { MailPage } from '@/mail/pages/MailPage';
import { store } from '@/store/store';

const LETTER = {
  id: 4,
  recipient_tenure: 11,
  recipient_display: 'Aster',
  subject: 'The east gate',
  message: 'Come at dusk.',
  in_reply_to: null,
  sent_date: '2026-12-25T00:00:00Z',
  read_date: '2026-12-25T01:00:00Z',
  sender_tenure: 22,
  sender_display: 'Bram',
};

function page(results: unknown[]): Response {
  return new Response(
    JSON.stringify({ count: results.length, next: null, previous: null, results }),
    { status: 200, headers: { 'Content-Type': 'application/json' } }
  );
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) =>
      page(new URL(String(input)).pathname === '/api/roster/mail/' ? [LETTER] : [])
    )
  );
});

afterEach(() => vi.unstubAllGlobals());

describe('a reply to a letter', () => {
  it('names the character it goes to', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <Provider store={store}>
        <QueryClientProvider client={client}>
          <MailPage />
        </QueryClientProvider>
      </Provider>
    );

    await userEvent.click(await screen.findByRole('button', { name: 'The east gate' }));
    await userEvent.click(screen.getByRole('button', { name: 'Reply' }));

    expect(await screen.findByText('To: Bram')).toBeInTheDocument();
  });
});
