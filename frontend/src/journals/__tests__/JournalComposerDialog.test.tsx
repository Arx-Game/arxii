/**
 * JournalComposerDialog tests (#2160, rebuilt for #3941).
 *
 * Covers the create flow: the composer posts the exact payload the backend
 * expects (title/body/is_public/tags/about_persona) — including tags pre-seeded via
 * `initialTags`, which the card action relies on — via a mocked
 * `useCreateJournalEntry` mutation. No real network/api module involved.
 *
 * Since #3941 the dialog renders the same `JournalEntryFields` as the page's
 * desk, so which journal you are writing in is a pair of pills rather than a
 * switch, and white (public) is what you get unless you say otherwise.
 */
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi, beforeEach } from 'vitest';

// The "Reflecting on" row reads the active character and what they can reflect on; its own
// tests cover it, so these tests stand it aside (#5124).
vi.mock('@/gm-adjudication/useActiveCharacterId', () => ({ useActiveCharacterId: () => null }));
vi.mock('@/magic/components/ReflectingOnRow', () => ({ ReflectingOnRow: () => null }));
// The "Reaching for" row is covered by its own tests; this stand-in only moves its draft: one
// button chooses a resonance, the other points at an act (#5327).
vi.mock('@/magic/components/ReachRow', () => ({
  ReachRow: ({
    value,
    onChange,
  }: {
    value: { on: boolean; resonanceId: number | null; actId: number | null };
    onChange: (next: { on: boolean; resonanceId: number | null; actId: number | null }) => void;
  }) => (
    <div>
      <button type="button" onClick={() => onChange({ on: true, resonanceId: 4, actId: null })}>
        choose resonance
      </button>
      <button type="button" onClick={() => onChange({ ...value, actId: 9 })}>
        point at act
      </button>
    </div>
  ),
}));
vi.mock('@/magic/queries', () => ({
  useRefreshRecordedActs: () => () => {},
}));

vi.mock('../queries', () => ({
  useCreateJournalEntry: vi.fn(),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

// The type-ahead answers late in life and instantly here, so the results are a
// handle the test can move: empty first, populated once the "response" arrives.
const personaSearch = vi.hoisted(() => ({
  results: [] as { id: number; name: string; character_sheet: number | null }[],
}));
vi.mock('@/roster/usePersonaSearch', () => ({
  usePersonaSearch: () => ({ results: personaSearch.results, isFetching: false }),
}));

import { JournalComposerDialog } from '../components/JournalComposerDialog';
import * as queries from '../queries';
import { toast } from 'sonner';

function makeCreateMock(errorState?: { error: Error }) {
  const mutateMock = vi.fn();
  vi.mocked(queries.useCreateJournalEntry).mockReturnValue({
    mutate: mutateMock,
    isPending: false,
    isError: !!errorState,
    error: errorState?.error ?? null,
  } as unknown as ReturnType<typeof queries.useCreateJournalEntry>);
  return mutateMock;
}

describe('JournalComposerDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    personaSearch.results = [];
  });

  it('does not render when closed', () => {
    makeCreateMock();
    render(<JournalComposerDialog open={false} onClose={vi.fn()} />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('offers the two journals and no help text', () => {
    makeCreateMock();
    render(<JournalComposerDialog open onClose={vi.fn()} />);

    expect(screen.getByRole('button', { name: 'White journal · Public' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    expect(screen.getByRole('button', { name: 'Black journal · Private' })).toHaveAttribute(
      'aria-pressed',
      'false'
    );
    expect(screen.queryByText(/visible only to you/i)).toBeNull();
    expect(screen.queryByText(/Read by anyone/)).toBeNull();
  });

  it('pre-seeds the tag chip list from initialTags', () => {
    makeCreateMock();
    render(
      <JournalComposerDialog open onClose={vi.fn()} initialTags={['grief', 'court intrigue']} />
    );

    const tagList = screen.getByTestId('journal-tag-list');
    expect(tagList).toHaveTextContent('grief');
    expect(tagList).toHaveTextContent('court intrigue');
  });

  it('posts the correct payload on submit, including pre-seeded tags — never comma-split', async () => {
    const user = userEvent.setup();
    const mutateMock = makeCreateMock();

    render(<JournalComposerDialog open onClose={vi.fn()} initialTags={['grief', 'a, b']} />);

    await user.type(screen.getByLabelText('Title'), 'A Quiet Evening');
    await user.type(screen.getByLabelText('Entry'), 'The rain fell softly on the manor roof.');

    // Add one more tag via the chip input (typed then Enter — not comma-split).
    await user.type(screen.getByLabelText('Tags'), 'rain{Enter}');

    await user.click(screen.getByRole('button', { name: /post entry/i }));

    expect(mutateMock).toHaveBeenCalledWith(
      {
        title: 'A Quiet Evening',
        body: 'The rain fell softly on the manor roof.',
        is_public: true,
        tags: ['grief', 'a, b', 'rain'],
        about_persona: null,
      },
      expect.objectContaining({ onSuccess: expect.any(Function), onError: expect.any(Function) })
    );
  });

  it('holds Post entry until a chosen resonance points at an act, then sends both', async () => {
    const user = userEvent.setup();
    const mutateMock = makeCreateMock();

    render(<JournalComposerDialog open onClose={vi.fn()} />);

    await user.type(screen.getByLabelText('Title'), 'The stranger at the tollgate');
    await user.type(screen.getByLabelText('Entry'), 'I should have stopped sooner.');
    await user.click(screen.getByRole('button', { name: 'choose resonance' }));
    expect(screen.getByRole('button', { name: /post entry/i })).toBeDisabled();

    await user.click(screen.getByRole('button', { name: 'point at act' }));
    await user.click(screen.getByRole('button', { name: /post entry/i }));

    expect(mutateMock).toHaveBeenCalledWith(
      expect.objectContaining({ reach_resonance_id: 4, reach_act_id: 9 }),
      expect.any(Object)
    );
  });

  it('shows a refused mark as an error and still treats the entry as posted', async () => {
    const user = userEvent.setup();
    const mutateMock = makeCreateMock();
    const onClose = vi.fn();
    mutateMock.mockImplementation((_vars, callbacks) => {
      callbacks?.onSuccess?.({
        mark_line: 'Hale is too worn to pay for this. Mark it again once he has recovered.',
        mark_recorded: false,
      });
    });

    render(<JournalComposerDialog open onClose={onClose} />);

    await user.type(screen.getByLabelText('Title'), 'Title');
    await user.type(screen.getByLabelText('Entry'), 'Body');
    await user.click(screen.getByRole('button', { name: /post entry/i }));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith(
        'Hale is too worn to pay for this. Mark it again once he has recovered.'
      );
    });
    expect(toast.success).toHaveBeenCalledWith('Journal entry recorded.');
    expect(toast.success).not.toHaveBeenCalledWith(expect.stringContaining('too worn'));
    expect(onClose).toHaveBeenCalled();
  });

  it('tells the writer what the mark paid', async () => {
    const user = userEvent.setup();
    const mutateMock = makeCreateMock();
    mutateMock.mockImplementation((_vars, callbacks) => {
      callbacks?.onSuccess?.({
        mark_line: 'You inspire. Your Mercy grows by 8.',
        mark_recorded: true,
      });
    });

    render(<JournalComposerDialog open onClose={vi.fn()} />);

    await user.type(screen.getByLabelText('Title'), 'Title');
    await user.type(screen.getByLabelText('Entry'), 'Body');
    await user.click(screen.getByRole('button', { name: /post entry/i }));

    await waitFor(() => {
      expect(toast.success).toHaveBeenCalledWith('You inspire. Your Mercy grows by 8.');
    });
  });

  it('choosing the black journal flips is_public in the submitted payload', async () => {
    const user = userEvent.setup();
    const mutateMock = makeCreateMock();

    render(<JournalComposerDialog open onClose={vi.fn()} />);

    await user.type(screen.getByLabelText('Title'), 'Private Thoughts');
    await user.type(screen.getByLabelText('Entry'), 'Body text here.');
    await user.click(screen.getByRole('button', { name: 'Black journal · Private' }));

    // Only a black entry is asked what becomes of it afterwards.
    expect(screen.getByLabelText('After your death')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /post entry/i }));

    expect(mutateMock).toHaveBeenCalledWith(
      expect.objectContaining({ is_public: false }),
      expect.any(Object)
    );
  });

  it('shows a success toast and closes on successful submit', async () => {
    const user = userEvent.setup();
    const mutateMock = makeCreateMock();
    const onClose = vi.fn();
    mutateMock.mockImplementation((_vars, callbacks) => {
      callbacks?.onSuccess?.({});
    });

    render(<JournalComposerDialog open onClose={onClose} />);

    await user.type(screen.getByLabelText('Title'), 'Title');
    await user.type(screen.getByLabelText('Entry'), 'Body');
    await user.click(screen.getByRole('button', { name: /post entry/i }));

    await waitFor(() => {
      expect(toast.success).toHaveBeenCalledWith('Journal entry recorded.');
    });
    expect(onClose).toHaveBeenCalled();
  });

  it('renders a gate refusal reason inline (not just a toast) — #3412 T4', () => {
    makeCreateMock({
      error: new Error('You are captured; smuggle a message out to reach the world.'),
    });
    render(<JournalComposerDialog open onClose={vi.fn()} />);

    expect(screen.getByTestId('journal-composer-error')).toHaveTextContent(
      'You are captured; smuggle a message out to reach the world.'
    );
  });

  it('renders no inline error block when the mutation has not errored', () => {
    makeCreateMock();
    render(<JournalComposerDialog open onClose={vi.fn()} />);

    expect(screen.queryByTestId('journal-composer-error')).not.toBeInTheDocument();
  });

  it('holds Post entry until a typed About name resolves to somebody', async () => {
    const user = userEvent.setup();
    const mutateMock = makeCreateMock();

    render(<JournalComposerDialog open onClose={vi.fn()} />);

    await user.type(screen.getByLabelText('Title'), 'On the tolls');
    await user.type(screen.getByLabelText('Entry'), 'Body text.');
    expect(screen.getByRole('button', { name: /post entry/i })).not.toBeDisabled();

    // Typed while the search has answered with nothing: a name that is nobody.
    await user.type(screen.getByLabelText('About a character'), 'Corvin Ashe');
    expect(screen.getByRole('button', { name: /post entry/i })).toBeDisabled();

    // The search answers. The next render re-resolves the same term — the bug was
    // that nothing did, and the entry posted with no subject at all.
    personaSearch.results = [{ id: 9, name: 'Corvin Ashe', character_sheet: 20 }];
    await user.type(screen.getByLabelText('Entry'), '!');

    expect(screen.getByRole('button', { name: /post entry/i })).not.toBeDisabled();

    await user.click(screen.getByRole('button', { name: /post entry/i }));
    expect(mutateMock).toHaveBeenCalledWith(
      expect.objectContaining({ about_persona: 9 }),
      expect.any(Object)
    );
  });

  it('disables submit until both title and body are filled', async () => {
    const user = userEvent.setup();
    makeCreateMock();
    render(<JournalComposerDialog open onClose={vi.fn()} />);

    expect(screen.getByRole('button', { name: /post entry/i })).toBeDisabled();

    await user.type(screen.getByLabelText('Title'), 'Title only');
    expect(screen.getByRole('button', { name: /post entry/i })).toBeDisabled();

    await user.type(screen.getByLabelText('Entry'), 'Now with body text.');
    expect(screen.getByRole('button', { name: /post entry/i })).not.toBeDisabled();
  });
});
