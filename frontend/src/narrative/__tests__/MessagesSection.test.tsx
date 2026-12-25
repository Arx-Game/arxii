/**
 * MessagesSection Tests
 *
 * Tests filter behavior, empty state, and acknowledge mutation effect.
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import { useRef, useState, type ReactNode } from 'react';
import { MessagesSection } from '../components/MessagesSection';

vi.mock('../queries', () => ({
  useMessageList: vi.fn(),
  useAcknowledgeDelivery: vi.fn(),
}));

import * as queries from '../queries';

function createWrapper(address = '/') {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[address]}>{children}</MemoryRouter>
      </QueryClientProvider>
    );
  };
}

const mockDeliveryUnread = {
  id: 1,
  message: {
    id: 10,
    body: 'A story unfolds before your eyes.',
    category: 'story' as const,
    sent_by_person: false,
    related_story: 5,
    related_beat_completion: null,
    related_episode_resolution: null,
    sent_at: '2026-04-19T10:00:00Z',
  },
  can_open_story: true,
  delivered_at: '2026-04-19T10:01:00Z',
  acknowledged_at: null,
};

const mockDeliveryRead = {
  id: 2,
  message: {
    id: 11,
    body: 'The atmosphere shifts around you.',
    category: 'atmosphere' as const,
    sent_by_person: true,
    related_story: null,
    related_beat_completion: null,
    related_episode_resolution: null,
    sent_at: '2026-04-18T15:00:00Z',
  },
  can_open_story: false,
  delivered_at: '2026-04-18T15:01:00Z',
  acknowledged_at: '2026-04-18T15:30:00Z',
};

function setupMocks(results = [mockDeliveryUnread, mockDeliveryRead]) {
  const mockMutate = vi.fn();
  vi.mocked(queries.useMessageList).mockReturnValue({
    data: { pages: [{ count: results.length, next: null, previous: null, results }] },
    hasNextPage: false,
    fetchNextPage: vi.fn(),
    isFetchingNextPage: false,
    isLoading: false,
    isSuccess: true,
    error: null,
  } as unknown as ReturnType<typeof queries.useMessageList>);
  vi.mocked(queries.useAcknowledgeDelivery).mockReturnValue({
    mutate: mockMutate,
    isPending: false,
    isSuccess: false,
    isError: false,
    isIdle: true,
    data: undefined,
    error: null,
    mutateAsync: vi.fn(),
    reset: vi.fn(),
  } as unknown as ReturnType<typeof queries.useAcknowledgeDelivery>);
  return { mockMutate };
}

describe('MessagesSection', () => {
  const shownVisit = { current: null as string | null };

  beforeEach(() => {
    vi.clearAllMocks();
    shownVisit.current = null;
  });

  it('renders message rows when data is available', () => {
    setupMocks();
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByText('A story unfolds before your eyes.')).toBeInTheDocument();
    expect(screen.getByText('The atmosphere shifts around you.')).toBeInTheDocument();
  });

  // Regression for #5796: the number in the header opened the sheet far above the messages.
  it('moves to the messages once when the address names them', () => {
    const moved = vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(() => {});
    setupMocks();
    const { rerender } = render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper('/characters/1?section=growth#messages'),
    });
    rerender(<MessagesSection characterId={42} shownVisit={shownVisit} />);

    expect(moved).toHaveBeenCalledTimes(1);
    expect(moved.mock.contexts[0]).toBe(screen.getByRole('region', { name: 'Messages' }));
    moved.mockRestore();
  });

  // Regression for #5796: the sheet unmounts Messages while another section is shown.
  it('does not move again when the section is opened a second time in one visit', async () => {
    const moved = vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(() => {});
    setupMocks();
    function Sheet() {
      const shownVisit = useRef<string | null>(null);
      const [open, setOpen] = useState(true);
      return (
        <>
          <button onClick={() => setOpen(!open)}>Growth</button>
          {open && <MessagesSection characterId={42} shownVisit={shownVisit} />}
        </>
      );
    }
    render(<Sheet />, { wrapper: createWrapper('/characters/1?section=growth#messages') });

    await userEvent.click(screen.getByRole('button', { name: 'Growth' }));
    await userEvent.click(screen.getByRole('button', { name: 'Growth' }));

    expect(screen.getByRole('region', { name: 'Messages' })).toBeInTheDocument();
    expect(moved).toHaveBeenCalledTimes(1);
    moved.mockRestore();
  });

  it('stays where it is when the address does not name the messages', () => {
    const moved = vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(() => {});
    setupMocks();
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    expect(moved).not.toHaveBeenCalled();
    moved.mockRestore();
  });

  // Regression for #5833: the sender read "Account #12".
  it('signs a message from a person "GM" and one from the game "System"', () => {
    setupMocks();
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    // "System" is also the name of a filter tab, so look beside each category badge.
    const sender = (body: string) =>
      screen.getByText(body).closest('div')!.firstElementChild!.children[1];
    expect(sender('The atmosphere shifts around you.')).toHaveTextContent(/^GM$/);
    expect(sender('A story unfolds before your eyes.')).toHaveTextContent(/^System$/);
    expect(screen.queryByText(/Account #/)).not.toBeInTheDocument();
  });

  // Regression for #5833: "View story" was grey text that could not be clicked.
  it('links to the story for a reader who may open it', () => {
    setupMocks([mockDeliveryUnread]);
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByRole('link', { name: 'View story' })).toHaveAttribute('href', '/stories/5');
  });

  it('shows no "View story" to a reader who may not open the story', () => {
    setupMocks([{ ...mockDeliveryUnread, can_open_story: false }]);
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByText('View story')).not.toBeInTheDocument();
  });

  it('shows empty state when no messages', () => {
    setupMocks([]);
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByText(/no messages yet/i)).toBeInTheDocument();
  });

  it('shows loading skeletons when fetching', () => {
    vi.mocked(queries.useMessageList).mockReturnValue({
      data: undefined,
      isLoading: true,
      isSuccess: false,
      error: null,
    } as ReturnType<typeof queries.useMessageList>);
    vi.mocked(queries.useAcknowledgeDelivery).mockReturnValue({
      mutate: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof queries.useAcknowledgeDelivery>);

    const { container } = render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });
    // Skeletons use animate-pulse class
    expect(container.querySelectorAll('.animate-pulse').length).toBeGreaterThan(0);
  });

  it('calls useMessageList with category filter when tab is changed', async () => {
    const user = userEvent.setup();
    setupMocks([]);
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    await user.click(screen.getByRole('tab', { name: 'Story' }));

    // After clicking Story tab, useMessageList should have been called at least once
    // with category='story' among all calls (initial render + tab switch re-render).
    await waitFor(() => {
      const calls = vi.mocked(queries.useMessageList).mock.calls;
      const hasStoryCategoryCall = calls.some(
        ([characterId, params]) => characterId === 42 && params.category === 'story'
      );
      expect(hasStoryCategoryCall).toBe(true);
    });
  });

  it('calls useMessageList with acknowledged:false for Unread tab', async () => {
    const user = userEvent.setup();
    setupMocks([]);
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    await user.click(screen.getByRole('tab', { name: 'Unread' }));

    await waitFor(() => {
      const calls = vi.mocked(queries.useMessageList).mock.calls;
      const hasUnreadCall = calls.some(
        ([characterId, params]) => characterId === 42 && params.acknowledged === false
      );
      expect(hasUnreadCall).toBe(true);
    });
  });

  it('shows acknowledge button for unread messages', () => {
    setupMocks([mockDeliveryUnread]);
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByRole('button', { name: /acknowledge/i })).toBeInTheDocument();
  });

  it('does not show acknowledge button for already-read messages', () => {
    setupMocks([mockDeliveryRead]);
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByRole('button', { name: /acknowledge/i })).not.toBeInTheDocument();
  });

  it('renders Manage muted stories link', () => {
    setupMocks([]);
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    const link = screen.getByTestId('manage-mutes-link');
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute('href', '/narrative/mute-settings');
  });

  // #3412 hygiene fold-in: the filter tab list had drifted behind
  // NarrativeCategoryEnum (justice/weather/ability were missing).
  it('renders a filter tab for every NarrativeCategory plus All/Unread', () => {
    setupMocks([]);
    render(<MessagesSection characterId={42} shownVisit={shownVisit} />, {
      wrapper: createWrapper(),
    });

    const expectedLabels = [
      'All',
      'Unread',
      'Story',
      'Atmosphere',
      'Visions',
      'Happenstance',
      'System',
      'Covenant',
      'Renown',
      'Justice',
      'Weather',
      'Ability',
    ];
    for (const label of expectedLabels) {
      expect(screen.getByRole('tab', { name: label })).toBeInTheDocument();
    }
  });
});
