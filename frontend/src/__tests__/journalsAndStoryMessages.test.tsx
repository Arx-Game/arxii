/**
 * The page faults of #5796: journals, story messages, mail and boards.
 *
 * Each test renders the real component or hook and fakes only the network, so what is
 * asserted is what the player sees or what the page asks the server for.
 */
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Toaster } from 'sonner';
import { useLocation } from 'react-router-dom';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useBoardForOrgQuery } from '@/boards/queries';
import { clearAccountPlayStorage } from '@/game/playStorage';
import { AttentionBand } from '@/home/hall/AttentionBand';
import { JournalRow } from '@/journals/components/JournalRow';
import { JournalsPage } from '@/journals/pages/JournalsPage';
import { ComposeMailForm } from '@/mail/components/ComposeMailForm';
import { MessagesSection } from '@/narrative/components/MessagesSection';
import { UnreadNarrativeBadge } from '@/narrative/components/UnreadNarrativeBadge';
import type { MyRosterEntry } from '@/roster/types';
import { StoryAuthorPage } from '@/stories/pages/StoryAuthorPage';
import { setAccount } from '@/store/authSlice';
import { clearBrowsingIdentity, setBrowsingIdentity } from '@/store/gameSlice';
import { store } from '@/store/store';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { makeJournalEntry } from '@/test/utils/journalFixtures';
import type { JournalEntrySummary } from '@/journals/api';
import { makeAccount, makeRosterEntry } from '@/test/utils/accountFixtures';

type Handler = (url: URL, init?: RequestInit) => unknown;

/** Every request the page made, as path and query. */
let asked: string[] = [];

/** Fake the server: `answer` returns the JSON body, or a `Response` for a refusal. */
function serve(answer: Handler) {
  asked = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init?: RequestInit) => {
      const url = new URL(input, window.location.origin);
      asked.push(url.pathname + url.search);
      const body = await answer(url, init);
      if (body instanceof Response) return body;
      return new Response(JSON.stringify(body ?? emptyPage()), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    })
  );
}

const emptyPage = () => ({ count: 0, next: null, previous: null, results: [] });

const character = (id: number, name: string, characterId: number) =>
  makeRosterEntry({
    id,
    name,
    character_id: characterId,
    primary_persona_id: id,
    active_persona_id: id,
    unread_narrative_count: 3,
  });

const anna = character(1, 'Anna', 101);
const bea = character(2, 'Bea', 102);

function play(entry: MyRosterEntry) {
  act(() => {
    store.dispatch(setBrowsingIdentity(entry.id));
  });
}

beforeEach(() => {
  store.dispatch(setAccount(makeAccount()));
  store.dispatch(setBrowsingIdentity(anna.id));
});

afterEach(() => {
  vi.unstubAllGlobals();
  act(() => {
    store.dispatch(setAccount(null));
    store.dispatch(clearBrowsingIdentity());
  });
});

const journalEntry = (over: Partial<JournalEntrySummary>) => ({
  ...makeJournalEntry({
    id: 3,
    author: 101,
    author_name: 'Anna',
    title: 'The quay',
    body: 'The cog is in.',
    author_persona_id: 9,
    ...over,
  }),
  responses: [],
});

describe('journals', () => {
  // Regression for #5796.
  it('offers no Edit on the reader’s own Praise', () => {
    serve(() => undefined);
    const praise = journalEntry({ is_own: true, response_type: 'praise', parent: 2 });
    renderWithProviders(
      <JournalRow
        entry={praise as never}
        open
        onToggle={vi.fn()}
        viewer={{ sheetId: 101, personaId: 1, isStaff: false }}
      />
    );

    expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument();
  });

  // Regression for #5796.
  it('opens another writer’s journal on all of their entries', async () => {
    serve((url) => {
      if (url.pathname === '/api/roster/entries/mine/') return [anna];
      if (url.pathname !== '/api/journals/entries/') return undefined;
      const aboutAnna = url.searchParams.get('about') === '101';
      const row = aboutAnna
        ? journalEntry({ id: 4, author: 102, author_name: 'Bea', about: 101 })
        : journalEntry({ author: Number(url.searchParams.get('author') ?? 101) });
      return { count: 1, next: null, previous: null, results: [row] };
    });
    renderWithProviders(<JournalsPage />, { initialEntries: ['/journals?writer=101'] });
    await userEvent.click(await screen.findByRole('button', { name: /written about/i }));
    await userEvent.click(await screen.findByRole('link', { name: 'Bea' }));

    await waitFor(() => expect(asked).toContain('/api/journals/entries/?author=102&page=1'));
  });
});

describe('story messages', () => {
  const delivery = (id: number, body: string) => ({
    id,
    message: { id, body, category: 'story', sent_at: '2026-04-19T10:00:00Z' },
    delivered_at: '2026-04-19T10:01:00Z',
    acknowledged_at: null,
  });

  // Regression for #5796.
  it('names the row in the Hall for what it counts and links it to the Messages', async () => {
    serve(() => undefined);
    renderWithProviders(<AttentionBand characters={[bea]} />);

    expect(await screen.findByRole('link', { name: 'Story messages' })).toHaveAttribute(
      'href',
      '/characters/2?section=growth#messages'
    );
  });

  // Regression for #5796.
  it('counts the messages of the character that is played', async () => {
    serve((url) => {
      if (url.pathname === '/api/roster/entries/mine/') return [anna, bea];
      if (url.pathname !== '/api/narrative/my-messages/') return undefined;
      const count = url.searchParams.get('character_sheet') === '101' ? 2 : 5;
      return { ...emptyPage(), count };
    });
    renderWithProviders(<UnreadNarrativeBadge />);
    expect(await screen.findByText('2')).toBeInTheDocument();

    play(bea);

    expect(await screen.findByText('5')).toBeInTheDocument();
  });

  // Regression for #5796.
  it('adds the next page below, and holds when its last unread message is read', async () => {
    let read = false;
    serve((url, init) => {
      if (init?.method === 'POST') {
        read = true;
        return {};
      }
      if (url.pathname !== '/api/narrative/my-messages/') return undefined;
      const page = url.searchParams.get('page') ?? '1';
      if (page === '1') {
        const next = read ? null : 'more';
        return { count: read ? 1 : 2, next, previous: null, results: [delivery(1, 'First.')] };
      }
      // As the server answers a page that no longer exists.
      if (read) return new Response('{"detail":"Invalid page."}', { status: 404 });
      return { count: 2, next: null, previous: 'more', results: [delivery(2, 'Second.')] };
    });
    renderWithProviders(<MessagesSection characterId={102} shownVisit={{ current: null }} />);
    await userEvent.click(await screen.findByRole('button', { name: /load more/i }));
    expect(await screen.findByText('Second.')).toBeInTheDocument();
    expect(screen.getByText('First.')).toBeInTheDocument();

    await userEvent.click(screen.getAllByRole('button', { name: /acknowledge/i })[1]);

    await waitFor(() => expect(screen.queryByText('Second.')).not.toBeInTheDocument());
    expect(screen.getByText('First.')).toBeInTheDocument();
    expect(asked.every((path) => !path.includes('my-messages') || path.includes('102'))).toBe(true);
  });
});

describe('the story author page', () => {
  // Regression for an address with a story number that opened no story.
  it('opens the story of the address, and the address follows the choice', async () => {
    const row = (id: number, title: string) => ({
      id,
      title,
      status: 'active',
      owner: 'character',
    });
    serve((url) => {
      // This test asks only which story the page reads, so the story itself is refused.
      if (/^\/api\/stories\/\d+\/$/.test(url.pathname)) return new Response('{}', { status: 404 });
      if (url.pathname !== '/api/stories/') return undefined;
      return { ...emptyPage(), count: 2, results: [row(1, 'Who Am I?'), row(2, 'The Guild Wars')] };
    });
    function Address() {
      return <p data-testid="address">{useLocation().pathname}</p>;
    }
    renderWithProviders(
      <>
        <Address />
        <StoryAuthorPage />
      </>,
      { initialEntries: ['/stories/author/1'] }
    );

    await waitFor(() => expect(asked).toContain('/api/stories/1/'));

    await userEvent.click(await screen.findByText('The Guild Wars'));

    expect(screen.getByTestId('address')).toHaveTextContent('/stories/author/2');
    await waitFor(() => expect(asked).toContain('/api/stories/2/'));
  });
});

describe('mail and boards', () => {
  // Regression for #5796.
  it('shows the server’s reason when a letter is refused', async () => {
    serve((_url, init) =>
      init?.method === 'POST'
        ? new Response('{"subject":["Subject is missing."]}', { status: 400 })
        : undefined
    );
    renderWithProviders(
      <>
        <ComposeMailForm
          initialRecipientTenureId={5}
          initialRecipientDisplay="Bea"
          fixedSenderTenureId={6}
        />
        <Toaster />
      </>
    );

    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    expect(await screen.findByText('Subject is missing.')).toBeInTheDocument();
  });

  // Regression for #5796.
  it('reads an organization’s board again for the character that is played', async () => {
    serve((url) => (url.pathname === '/api/roster/entries/mine/' ? [anna, bea] : undefined));
    function Board() {
      useBoardForOrgQuery(7);
      return null;
    }
    const boardReads = () => asked.filter((path) => path.startsWith('/api/boards/boards/')).length;
    renderWithProviders(<Board />);
    await waitFor(() => expect(boardReads()).toBe(1));

    play(bea);

    await waitFor(() => expect(boardReads()).toBe(2));
  });
});

const value = (placeholder: RegExp) =>
  (screen.getByPlaceholderText(placeholder) as HTMLInputElement | HTMLTextAreaElement).value;

async function write(subject: string, message: string) {
  const subjectBox = screen.getByPlaceholderText('Subject');
  const messageBox = screen.getByPlaceholderText(/^Message/);
  await userEvent.clear(subjectBox);
  await userEvent.type(subjectBox, subject);
  await userEvent.clear(messageBox);
  await userEvent.type(messageBox, message);
}

const toBea = <ComposeMailForm initialRecipientTenureId={5} initialRecipientDisplay="Bea" />;

describe('an unsent letter', () => {
  beforeEach(() => sessionStorage.clear());

  /** As `serve`, for a form that also asks which characters may send. */
  const serveLetters = (answer: Handler = () => undefined) =>
    serve((url, init) => (url.pathname === '/api/roster/tenures/mine/' ? [] : answer(url, init)));

  const findPeople: Handler = (url) => {
    const typed = url.searchParams.get('search');
    if (typed == null) return undefined;
    const people = [
      { id: 5, display_name: 'Bea' },
      { id: 8, display_name: 'Cal' },
    ];
    return { ...emptyPage(), results: people.filter((p) => p.display_name.startsWith(typed)) };
  };

  const choose = async (name: string) => {
    const search = screen.getByPlaceholderText('Search character');
    await userEvent.clear(search);
    await userEvent.type(search, name);
    await userEvent.click(await screen.findByRole('button', { name }));
  };

  // Regression for a letter that was lost when its form closed.
  it('is there again when the form is opened again, until it is sent', async () => {
    serveLetters((_url, init) => (init?.method === 'POST' ? { id: 1 } : undefined));
    const form = (
      <ComposeMailForm
        initialRecipientTenureId={5}
        initialRecipientDisplay="Bea"
        fixedSenderTenureId={6}
      />
    );
    const first = renderWithProviders(form);
    await write('The quay', 'The cog is in.');
    first.unmount();

    const second = renderWithProviders(form);
    expect(value(/^Subject/)).toBe('The quay');
    expect(value(/^Message/)).toBe('The cog is in.');

    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(value(/^Message/)).toBe(''));
    second.unmount();

    renderWithProviders(form);
    expect(value(/^Subject/)).toBe('');
    expect(value(/^Message/)).toBe('');
  });

  /** Sends a letter to Bea, leaves the page and opens it again before the server answers. */
  const sendLeaveAndOpenAgain = async () => {
    let answer: (response: unknown) => void = () => undefined;
    serveLetters((url, init) =>
      init?.method === 'POST' ? new Promise((resolve) => (answer = resolve)) : findPeople(url, init)
    );
    const Page = () => {
      const [open, setOpen] = useState(true);
      return (
        <>
          {open && <ComposeMailForm fixedSenderTenureId={6} />}
          <button onClick={() => setOpen(!open)}>{open ? 'Leave' : 'Open'}</button>
          <Toaster />
        </>
      );
    };
    renderWithProviders(<Page />);
    await choose('Bea');
    await write('The quay', 'The cog is in.');
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await userEvent.click(screen.getByRole('button', { name: 'Leave' }));
    await userEvent.click(screen.getByRole('button', { name: 'Open' }));
    return (response: unknown) => answer(response);
  };
  const refusal = () => new Response('{"detail":"No."}', { status: 400 });

  // Regression for a letter that was lost when its form closed, for a sent letter that could be
  // sent a second time when the page was opened before the server had answered, and for a refused
  // letter that did not come back into a form opened meanwhile.
  it('is locked while it is on its way, and is there to change once it is refused', async () => {
    const answer = await sendLeaveAndOpenAgain();
    expect(value(/^Search character/)).toBe('Bea');
    expect(value(/^Message/)).toBe('The cog is in.');
    expect(screen.getByPlaceholderText(/^Message/)).toHaveAttribute('readonly');
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();

    answer(refusal());
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled());
    await userEvent.type(screen.getByPlaceholderText(/^Message/), ' Today.');
    expect(value(/^Subject/)).toBe('The quay');
    expect(value(/^Message/)).toBe('The cog is in. Today.');
  });

  it('is gone from a form opened meanwhile once the server has taken it', async () => {
    const answer = await sendLeaveAndOpenAgain();
    answer({ id: 1 });
    await waitFor(() => expect(value(/^Message/)).toBe(''));
    await userEvent.click(screen.getByRole('button', { name: 'Leave' }));
    await userEvent.click(screen.getByRole('button', { name: 'Open' }));
    expect(value(/^Search character/)).toBe('');
    expect(value(/^Message/)).toBe('');
  });

  // Regression for a letter that was written back into the browser after its writer signed out.
  it('stays out of the browser when it is refused after the player has signed out', async () => {
    const answer = await sendLeaveAndOpenAgain();
    await userEvent.click(screen.getByRole('button', { name: 'Leave' }));
    clearAccountPlayStorage();
    answer(refusal());
    await screen.findByText('No.');
    expect(JSON.stringify({ ...sessionStorage })).not.toContain('The cog is in.');
  });

  // Regression for #6110.
  it('empties the recipient box with the letter once it is sent', async () => {
    serveLetters((url, init) => (init?.method === 'POST' ? { id: 1 } : findPeople(url, init)));
    renderWithProviders(<ComposeMailForm fixedSenderTenureId={6} />);
    await choose('Bea');
    await write('The quay', 'The cog is in.');
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(value(/^Message/)).toBe(''));
    expect(value(/^Search character/)).toBe('');
  });

  // Regression for a letter waiting for Cal that was blanked, and then written over, when the
  // letter to Bea arrived after Cal had been chosen.
  it('leaves the letter to another alone when the sent one arrives', async () => {
    let answer: (response: unknown) => void = () => undefined;
    serveLetters((url, init) =>
      init?.method === 'POST' ? new Promise((resolve) => (answer = resolve)) : findPeople(url, init)
    );
    renderWithProviders(<ComposeMailForm fixedSenderTenureId={6} />);
    await choose('Cal');
    await write('The mill', 'For Cal alone.');
    await choose('Bea');
    await write('The quay', 'For Bea alone.');
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await choose('Cal');
    expect(value(/^Message/)).toBe('For Cal alone.');

    answer({ id: 1 });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled());
    expect(value(/^Message/)).toBe('For Cal alone.');
    await userEvent.type(screen.getByPlaceholderText(/^Message/), ' Today.');
    expect(value(/^Message/)).toBe('For Cal alone. Today.');

    await choose('Bea');
    expect(value(/^Message/)).toBe('');
  });

  it('is kept for each recipient and each writing character by itself', async () => {
    serveLetters();
    const first = renderWithProviders(toBea);
    await write('For Bea', 'From Anna.');
    first.unmount();

    const toCal = renderWithProviders(
      <ComposeMailForm initialRecipientTenureId={8} initialRecipientDisplay="Cal" />
    );
    expect(value(/^Message/)).toBe('');
    toCal.unmount();

    play(bea);
    const asBea = renderWithProviders(toBea);
    expect(value(/^Message/)).toBe('');
    asBea.unmount();

    play(anna);
    renderWithProviders(toBea);
    expect(value(/^Message/)).toBe('From Anna.');
  });

  // Regression for a reply that was lost when the player left the page.
  it('keeps a reply apart from a new letter', async () => {
    serveLetters();
    const mail = {
      id: 40,
      sender_tenure: 5,
      recipient_tenure: 6,
      subject: 'The quay',
      message: 'Is the cog in?',
    } as never;
    const first = renderWithProviders(<ComposeMailForm replyTo={mail} />);
    expect(value(/^Subject/)).toBe('Re: The quay');
    await userEvent.type(screen.getByPlaceholderText(/^Message/), 'It is.', {
      initialSelectionStart: 0,
      initialSelectionEnd: 0,
    });
    first.unmount();

    const blank = renderWithProviders(<ComposeMailForm />);
    expect(value(/^Message/)).toBe('');
    blank.unmount();

    renderWithProviders(<ComposeMailForm replyTo={mail} />);
    expect(value(/^Message/)).toBe('It is.\n\n> Is the cog in?');
  });

  // Regression for a letter that was lost when the player went to another page.
  it('comes back with its recipient on the page of letters', async () => {
    serveLetters((url) =>
      url.searchParams.has('search')
        ? { ...emptyPage(), results: [{ id: 5, display_name: 'Bea' }] }
        : undefined
    );
    const first = renderWithProviders(<ComposeMailForm />);
    await write('Early', 'Written before the recipient.');
    await userEvent.type(screen.getByPlaceholderText('Search character'), 'Be');
    await userEvent.click(await screen.findByRole('button', { name: 'Bea' }));
    expect(value(/^Message/)).toBe('Written before the recipient.');
    first.unmount();

    renderWithProviders(<ComposeMailForm />);
    expect(value(/^Search character/)).toBe('Bea');
    expect(value(/^Message/)).toBe('Written before the recipient.');
  });

  // Regression for a letter to Bea that stood addressed to Cal once he was chosen instead.
  it('stays with the recipient it was written to when another is chosen', async () => {
    serveLetters(findPeople);
    renderWithProviders(<ComposeMailForm />);
    await choose('Bea');
    await write('The quay', 'For Bea alone.');

    await choose('Cal');
    expect(value(/^Message/)).toBe('');

    await choose('Bea');
    expect(value(/^Message/)).toBe('For Bea alone.');
  });

  // Regression for a reply to Cal that stood under Bea's name, and for the letter to Bea that
  // was gone from the page once the reply was sent.
  // Regression for a reply to a letter that did not name who it went to.
  it('puts the unsent letter away while a reply is written, and brings it back', async () => {
    serveLetters((url, init) => {
      if (init?.method === 'POST') return { id: 1 };
      return url.searchParams.has('search')
        ? { ...emptyPage(), results: [{ id: 5, display_name: 'Bea' }] }
        : undefined;
    });
    const form = renderWithProviders(<ComposeMailForm />);
    await userEvent.type(screen.getByPlaceholderText('Search character'), 'Be');
    await userEvent.click(await screen.findByRole('button', { name: 'Bea' }));
    await write('The quay', 'For Bea.');
    form.unmount();

    const fromCal = {
      id: 41,
      sender_tenure: 8,
      recipient_tenure: 6,
      sender_display: 'Cal',
      subject: 'The mill',
      message: 'Is it for sale?',
    } as never;
    const PageOfLetters = () => {
      const [replyTo, setReplyTo] = useState(null);
      return (
        <>
          <ComposeMailForm replyTo={replyTo} onSent={() => setReplyTo(null)} />
          <button onClick={() => setReplyTo(fromCal)}>Reply to Cal</button>
        </>
      );
    };
    renderWithProviders(<PageOfLetters />);
    expect(value(/^Search character/)).toBe('Bea');
    await userEvent.click(screen.getByRole('button', { name: 'Reply to Cal' }));

    expect(value(/^Subject/)).toBe('Re: The mill');
    expect(screen.queryByPlaceholderText('Search character')).not.toBeInTheDocument();
    expect(screen.getByText('To: Cal')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(value(/^Message/)).toBe('For Bea.'));
    expect(value(/^Search character/)).toBe('Bea');
  });
});
