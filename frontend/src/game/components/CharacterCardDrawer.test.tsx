/**
 * Character-card drawer (#2156, Task 7) — avatar click opens the clicked
 * bubble's persona in-place over the conversation, with Friend/Whisper quick
 * actions. Identity resolution is PUBLIC-roster-only (never outs a disguise):
 * the persona payload carries no roster/character id, so the card must search
 * by exact name and fall back to "not on the roster" for anything that
 * doesn't match exactly — mirrors the leak-table rule in the task brief.
 */
import { fireEvent, screen } from '@testing-library/react';
import { vi } from 'vitest';
import type { UseQueryResult } from '@tanstack/react-query';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { CharacterCardDrawer } from './CharacterCardDrawer';
import type { PoseUnitAvatarClickPersona } from '@/scenes/components/PoseUnit';
import type { PaginatedResponse } from '@/shared/types';
import type { RosterEntryData } from '@/roster/types';

vi.mock('@/roster/queries', () => ({
  useRosterEntryByNameQuery: vi.fn(),
  useRosterEntryQuery: vi.fn(),
  // The journal composer the drawer mounts asks who is acting (#5124).
  useMyRosterEntriesQuery: () => ({ data: [] }),
}));
vi.mock('@/friends/queries', () => ({
  useAddFriendMutation: vi.fn(),
}));
vi.mock('@/missives/components/MissiveComposeDialog', () => ({
  MissiveComposeDialog: ({ open, recipient }: { open: boolean; recipient: { name: string } }) =>
    open ? <p>Writing to {recipient.name}</p> : null,
}));

import { useRosterEntryByNameQuery, useRosterEntryQuery } from '@/roster/queries';
import { useAddFriendMutation } from '@/friends/queries';

const mockSearchQuery = vi.mocked(useRosterEntryByNameQuery);
const mockEntryQuery = vi.mocked(useRosterEntryQuery);
const mockAddFriend = vi.mocked(useAddFriendMutation);

const PERSONA: PoseUnitAvatarClickPersona = { id: 9, name: 'Alice', thumbnail_url: null };

function emptySearch(isLoading = false): PaginatedResponse<RosterEntryData> | undefined {
  return isLoading ? undefined : { count: 0, next: null, previous: null, results: [] };
}

function matchedEntry(tenures: RosterEntryData['tenures'] = []): RosterEntryData {
  return {
    id: 42,
    character: {
      id: 100,
      name: 'Alice',
      background: 'Once upon a time in the Vale.',
      age: 30,
    },
    profile_picture_url: null,
    tenures,
    can_apply: false,
    fullname: 'Alice',
    quote: '',
    description: '',
    creation_provenance: 'player',
    creation_provenance_display: 'Player-created',
    created_for_table_name: null,
  };
}

function liveTenure(): RosterEntryData['tenures'][number] {
  return {
    id: 7,
    player_number: 1,
    start_date: '2026-01-01',
    end_date: null,
    applied_date: '2026-01-01',
    approved_date: '2026-01-01',
    approved_by: null,
    tenure_notes: '',
    photo_folder: '',
  };
}

function endedTenure(): RosterEntryData['tenures'][number] {
  return { ...liveTenure(), id: 8, end_date: '2026-02-01' };
}

function mockNoSearchResult(isLoading = false) {
  mockSearchQuery.mockReturnValue({
    data: emptySearch(isLoading),
    isLoading,
    isError: false,
    error: null,
  } as unknown as ReturnType<typeof useRosterEntryByNameQuery>);
}

function mockSearchMatch(entry: RosterEntryData) {
  mockSearchQuery.mockReturnValue({
    data: { count: 1, next: null, previous: null, results: [entry] },
    isLoading: false,
    isError: false,
    error: null,
  } as unknown as ReturnType<typeof useRosterEntryByNameQuery>);
  mockEntryQuery.mockReturnValue({
    data: entry,
    isLoading: false,
    isError: false,
    error: null,
  } as unknown as UseQueryResult<RosterEntryData, Error>);
}

describe('CharacterCardDrawer', () => {
  beforeEach(() => {
    mockAddFriend.mockReturnValue({
      mutate: vi.fn(),
      isPending: false,
      isSuccess: false,
      isError: false,
      error: null,
    } as unknown as ReturnType<typeof useAddFriendMutation>);
    mockEntryQuery.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: false,
      error: null,
    } as unknown as UseQueryResult<RosterEntryData, Error>);
  });

  it('renders the persona name and avatar immediately, before the roster search resolves', () => {
    mockNoSearchResult(true);
    renderWithProviders(
      <CharacterCardDrawer
        persona={PERSONA}
        onClose={vi.fn()}
        viewerEntryId={7}
        onWhisper={vi.fn()}
      />
    );
    expect(screen.getByText('Alice')).toBeInTheDocument();
  });

  it('renders nothing (drawer closed) when persona is null', () => {
    mockNoSearchResult(false);
    renderWithProviders(
      <CharacterCardDrawer persona={null} onClose={vi.fn()} viewerEntryId={7} onWhisper={vi.fn()} />
    );
    expect(screen.queryByText('Alice')).not.toBeInTheDocument();
  });

  describe('with a public roster match', () => {
    beforeEach(() => {
      mockSearchMatch(matchedEntry());
    });

    it('renders BackgroundSection/StatsSection content, the Full profile link, and FriendButton', () => {
      renderWithProviders(
        <CharacterCardDrawer
          persona={PERSONA}
          onClose={vi.fn()}
          viewerEntryId={7}
          onWhisper={vi.fn()}
        />
      );
      expect(screen.getByText(/once upon a time in the vale/i)).toBeInTheDocument();
      const link = screen.getByRole('link', { name: /full profile/i });
      expect(link).toHaveAttribute('href', '/characters/42');
      expect(screen.getByRole('button', { name: /\+ friend alice/i })).toBeInTheDocument();
    });

    it('fires onWhisper with the persona name and closes the drawer', () => {
      const onWhisper = vi.fn();
      const onClose = vi.fn();
      renderWithProviders(
        <CharacterCardDrawer
          persona={PERSONA}
          onClose={onClose}
          viewerEntryId={7}
          onWhisper={onWhisper}
        />
      );
      fireEvent.click(screen.getByRole('button', { name: /whisper/i }));
      expect(onWhisper).toHaveBeenCalledWith('Alice');
      expect(onClose).toHaveBeenCalled();
    });

    it('omits the FriendButton when there is no active viewer character', () => {
      renderWithProviders(
        <CharacterCardDrawer
          persona={PERSONA}
          onClose={vi.fn()}
          viewerEntryId={null}
          onWhisper={vi.fn()}
        />
      );
      expect(screen.queryByRole('button', { name: /\+ friend/i })).not.toBeInTheDocument();
    });
  });

  // #2160 Task 4: quick actions.
  it('renders both quick actions when entry+live tenure resolve; hides "Message the player" with no live tenure', () => {
    mockSearchMatch(matchedEntry([liveTenure()]));
    const { unmount } = renderWithProviders(
      <CharacterCardDrawer
        persona={PERSONA}
        onClose={vi.fn()}
        viewerEntryId={7}
        onWhisper={vi.fn()}
      />
    );
    expect(screen.getByRole('button', { name: /write a journal/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /message the player/i })).toBeInTheDocument();
    unmount();

    mockSearchMatch(matchedEntry([endedTenure()]));
    renderWithProviders(
      <CharacterCardDrawer
        persona={PERSONA}
        onClose={vi.fn()}
        viewerEntryId={7}
        onWhisper={vi.fn()}
      />
    );
    expect(screen.getByRole('button', { name: /write a journal/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /message the player/i })).not.toBeInTheDocument();
  });

  describe('with no public roster match (disguise / temporary / unlisted persona)', () => {
    beforeEach(() => {
      mockNoSearchResult(false);
    });

    it('renders the not-on-roster copy and no sheet data, and friends the face by id', () => {
      const mutate = vi.fn();
      mockAddFriend.mockReturnValue({
        mutate,
        isPending: false,
        isSuccess: false,
        isError: false,
      } as unknown as ReturnType<typeof useAddFriendMutation>);
      renderWithProviders(
        <CharacterCardDrawer
          persona={PERSONA}
          onClose={vi.fn()}
          viewerEntryId={7}
          onWhisper={vi.fn()}
        />
      );
      expect(screen.getByText(/this face isn't on the public roster/i)).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: /\+ friend alice/i }));
      expect(mutate).toHaveBeenCalledWith({
        viewer: 7,
        friend: undefined,
        friendPersona: PERSONA.id,
        allCharacters: false,
      });
      expect(screen.queryByRole('link', { name: /full profile/i })).not.toBeInTheDocument();
    });
  });

  it('starts a journal about a face that is on the public roster (Regression for #5403)', () => {
    mockSearchMatch(matchedEntry([liveTenure()]));
    renderWithProviders(
      <CharacterCardDrawer
        persona={PERSONA}
        onClose={vi.fn()}
        viewerEntryId={1}
        onWhisper={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: 'Write a journal' }));

    expect(screen.getByLabelText('About a character')).toHaveValue('Alice');
  });

  it('fires onClose when the drawer close control is activated', () => {
    mockNoSearchResult(false);
    const onClose = vi.fn();
    renderWithProviders(
      <CharacterCardDrawer
        persona={PERSONA}
        onClose={onClose}
        viewerEntryId={7}
        onWhisper={vi.fn()}
      />
    );
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(onClose).toHaveBeenCalled();
  });

  // #3289: any face can be written to, roster match or not, by a viewer playing someone.
  it('offers "Send a missive" for an off-roster face and opens the letter addressed to it', () => {
    mockNoSearchResult(false);
    const { unmount } = renderWithProviders(
      <CharacterCardDrawer
        persona={PERSONA}
        onClose={vi.fn()}
        viewerEntryId={7}
        onWhisper={vi.fn()}
        viewerCharacterId={12}
      />
    );
    fireEvent.click(screen.getByRole('button', { name: 'Send a missive' }));
    expect(screen.getByText('Writing to Alice')).toBeInTheDocument();
    unmount();

    renderWithProviders(
      <CharacterCardDrawer
        persona={PERSONA}
        onClose={vi.fn()}
        viewerEntryId={7}
        onWhisper={vi.fn()}
      />
    );
    expect(screen.queryByRole('button', { name: 'Send a missive' })).not.toBeInTheDocument();
  });

  describe('the tie door (#3957)', () => {
    it("leads to the VIEWER's own declare page, carrying the clicked persona and name", () => {
      mockSearchMatch(matchedEntry());
      renderWithProviders(
        <CharacterCardDrawer
          persona={PERSONA}
          onClose={vi.fn()}
          viewerEntryId={7}
          onWhisper={vi.fn()}
        />
      );
      // The route's `:id` is the character whose SIDE the tie is — the viewer. Pointing
      // it at the target's entry (42) drew "Alice and / Alice" on arrival and hung the
      // declare page off the wrong sheet.
      expect(screen.getByRole('link', { name: 'Declare a tie' })).toHaveAttribute(
        'href',
        '/characters/7/ties/new?persona=9&name=Alice'
      );
    });

    it('offers no tie door to a viewer who is playing nobody', () => {
      mockSearchMatch(matchedEntry());
      renderWithProviders(
        <CharacterCardDrawer
          persona={PERSONA}
          onClose={vi.fn()}
          viewerEntryId={null}
          onWhisper={vi.fn()}
        />
      );
      expect(screen.queryByRole('link', { name: 'Declare a tie' })).not.toBeInTheDocument();
    });

    it('offers the tie door for a face that is not on the public roster (#5403)', () => {
      mockNoSearchResult(false);
      renderWithProviders(
        <CharacterCardDrawer
          persona={PERSONA}
          onClose={vi.fn()}
          viewerEntryId={7}
          onWhisper={vi.fn()}
        />
      );
      expect(screen.getByRole('link', { name: 'Declare a tie' })).toHaveAttribute(
        'href',
        '/characters/7/ties/new?persona=9&name=Alice'
      );
    });

    it('has no impression or rival action left', () => {
      mockSearchMatch(matchedEntry());
      renderWithProviders(
        <CharacterCardDrawer
          persona={PERSONA}
          onClose={vi.fn()}
          viewerEntryId={7}
          onWhisper={vi.fn()}
        />
      );
      expect(
        screen.queryByRole('button', { name: 'Record an impression' })
      ).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Rival/ })).not.toBeInTheDocument();
    });
  });
});
