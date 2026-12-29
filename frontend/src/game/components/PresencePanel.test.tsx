import { fireEvent, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { getPresence } from '@/presence/api';
import { PresencePanel } from './PresencePanel';

vi.mock('@/presence/api', () => ({ getPresence: vi.fn() }));

// PersonaMenu (#4030) wraps every Who row; its own data fetch is mocked the
// same way Task 8's PersonaMenu.test.tsx does — the hardcoded Look/View sheet
// items don't depend on this data, so a bare stub is enough here.
vi.mock('@/game/persona-menu/personaMenuApi', () => ({
  usePersonaMenuQuery: () => ({ data: undefined, isLoading: false }),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

// Mock the roster query — component resolves active character → characterId (#2163);
// #4321 matches the viewer's own Online rows by the worn face (active_persona_id).
vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: vi.fn(() => ({
    data: [
      {
        id: 1,
        name: 'TestChar',
        character_id: 42,
        profile_picture_url: null,
        primary_persona_id: 7,
        active_persona_id: 7,
      },
    ],
  })),
}));

// Mock the Redux selector — return the active character name used above, and
// the signed-in account the account menu (#4321) renders for.
vi.mock('@/store/hooks', () => ({
  useAppSelector: vi.fn((selector: (state: unknown) => unknown) =>
    selector({
      game: { active: 'TestChar' },
      auth: {
        account: {
          id: 1,
          username: 'tester',
          display_name: 'Tester',
          avatar_url: null,
          is_staff: false,
          can_create_characters: true,
        },
      },
    })
  ),
}));

vi.mock('@/evennia_replacements/queries', () => ({
  useLogout: () => ({ mutate: vi.fn() }),
}));

// Mock the combat dispatch hook, which asks for directions (#6062)
vi.mock('@/combat/queries', () => ({
  useDispatchPlayerAction: vi.fn(() => ({
    mutate: vi.fn(),
    isPending: false,
  })),
}));

import { useDispatchPlayerAction } from '@/combat/queries';
import { toast } from 'sonner';

describe('PresencePanel', () => {
  it('renders the online roster with a coarse idle marker', async () => {
    vi.mocked(getPresence).mockResolvedValue({
      who: [{ name: 'Bram', idle: 'idle', persona_id: 11 }],
      where: [],
    });
    renderWithProviders(<PresencePanel />);
    expect(await screen.findByText('Bram')).toBeInTheDocument();
    expect(screen.getByText('idle')).toBeInTheDocument();
  });

  // #4321: your own name in the Online list is the way out of the game to the
  // account menu, in this tab, with the socket kept. Everyone else's row keeps
  // the persona menu.
  it('opens the account menu from your own row and the persona menu from others', async () => {
    const user = userEvent.setup();
    vi.mocked(getPresence).mockResolvedValue({
      who: [
        { name: 'TestChar', idle: '', persona_id: 7 },
        { name: 'Bram', idle: 'idle', persona_id: 11 },
      ],
      where: [],
    });
    renderWithProviders(<PresencePanel />);

    await user.click(await screen.findByRole('button', { name: 'TestChar' }));
    expect(screen.getByRole('menuitem', { name: 'Profile' })).toHaveAttribute('href', '/profile');
    expect(screen.getByRole('menuitem', { name: 'Log Out Account' })).toBeInTheDocument();
    expect(screen.getByRole('menuitem', { name: 'Create Character' })).toHaveAttribute(
      'href',
      '/characters/create'
    );
    await user.keyboard('{Escape}');

    await user.click(screen.getByText('Bram'));
    expect(screen.queryByRole('menuitem', { name: 'Profile' })).not.toBeInTheDocument();
  });

  it('says when no one is in public', async () => {
    vi.mocked(getPresence).mockResolvedValue({ who: [], where: [] });
    renderWithProviders(<PresencePanel />);
    expect(await screen.findByText('No one is in public.')).toBeInTheDocument();
  });
});

const person = (persona_id: number, name: string, is_friend = false) => ({
  persona_id,
  name,
  first_name: name.split(' ')[0],
  is_friend,
});
const CITY = { id: 1, name: '|yHarbor City|n' };
const WEST = { id: 2, name: 'West Side' };
const TAVERN = { id: 4, name: 'The Gilded Hare' };
const WHERE = [
  {
    room_id: 501,
    room_name: '|rTaproom|n',
    areas: [CITY, { id: 3, name: 'East Side' }, TAVERN],
    people: [person(11, 'Bram Cooper'), person(12, 'Hobb Tanner', true)],
  },
  { room_id: 502, room_name: 'Gate', areas: [CITY, WEST], people: [person(13, 'Ysmay')] },
];

describe('PresencePanel: where (#6062)', () => {
  const mutate = vi.fn();
  beforeEach(() => {
    mutate.mockReset();
    vi.mocked(useDispatchPlayerAction).mockReturnValue({
      mutate,
      isPending: false,
    } as unknown as ReturnType<typeof useDispatchPlayerAction>);
    vi.mocked(getPresence).mockResolvedValue({ who: [], where: WHERE });
  });

  it('groups people by place, by first name, with friends marked', async () => {
    renderWithProviders(<PresencePanel roomId={502} />);
    const city = await screen.findByRole('button', { name: 'Harbor City, 3 here' });
    expect(city).toHaveAttribute('aria-expanded', 'true');
    // Areas with a single place in them share its line.
    expect(
      screen.getByRole('button', { name: 'East Side - The Gilded Hare, 2 here' })
    ).toBeVisible();
    const taproom = screen.getByTestId('where-room-501');
    expect(within(taproom).getByText('Bram')).toHaveAttribute('title', 'Bram Cooper');
    expect(within(taproom).getByText('Hobb')).toHaveAttribute('title', 'Hobb Tanner, friend');
    expect(within(screen.getByTestId('where-room-502')).getByText('You are here')).toBeVisible();
  });

  it('folds a place, and a search looks inside what is folded', async () => {
    const user = userEvent.setup();
    renderWithProviders(<PresencePanel />);
    await user.click(await screen.findByRole('button', { name: /East Side/ }));
    expect(screen.queryByText('Bram')).not.toBeInTheDocument();
    expect(screen.getByText('Ysmay')).toBeInTheDocument();

    await user.type(screen.getByRole('searchbox', { name: 'Find someone' }), 'coop');
    expect(screen.getByText('Bram')).toBeInTheDocument();
    expect(screen.queryByText('Ysmay')).not.toBeInTheDocument();
    await user.type(screen.getByRole('searchbox', { name: 'Find someone' }), 'zzz');
    expect(screen.getByText('No matches.')).toBeInTheDocument();
  });

  it('shows only the rooms friends are in', async () => {
    const user = userEvent.setup();
    renderWithProviders(<PresencePanel />);
    await user.click(await screen.findByRole('switch', { name: 'Friends' }));
    expect(screen.getByText('Hobb')).toBeInTheDocument();
    expect(screen.queryByText('Ysmay')).not.toBeInTheDocument();
  });

  it('asks for directions, and shows the answer or the refusal', async () => {
    const user = userEvent.setup();
    renderWithProviders(<PresencePanel />);
    await user.click(await screen.findByRole('button', { name: 'Directions to Taproom' }));
    const [sent, options] = mutate.mock.calls[0];
    expect(sent).toEqual({
      ref: { backend: 'registry', registry_key: 'directions' },
      kwargs: { target: 501 },
    });
    options.onSuccess({
      success: true,
      message: 'Directions to Taproom: |weast|n (3 rooms away).',
    });
    expect(toast.success).toHaveBeenCalledWith('Directions to Taproom: east (3 rooms away).');
    // The endpoint answers 200 for a refusal too (#3155).
    options.onSuccess({ success: false, message: "There's no clear public path there." });
    expect(toast.error).toHaveBeenCalledWith("There's no clear public path there.");
  });
});

describe('PresencePanel — Who row persona menu (#4030)', () => {
  it('right-click on a Who name opens the menu with Look and View sheet', async () => {
    vi.mocked(getPresence).mockResolvedValue({
      who: [{ name: 'Bram', idle: '', persona_id: 11 }],
      where: [],
    });

    renderWithProviders(<PresencePanel />);
    fireEvent.contextMenu(await screen.findByText('Bram'));

    const menu = await screen.findByRole('menu');
    const labels = within(menu)
      .getAllByRole('menuitem')
      .map((el) => el.textContent);
    expect(labels).toEqual(['Look', 'Glance', 'View sheet']);
  });

  it('left-click on a Who name also opens the menu (leftClick)', async () => {
    const user = userEvent.setup();
    vi.mocked(getPresence).mockResolvedValue({
      who: [{ name: 'Bram', idle: '', persona_id: 11 }],
      where: [],
    });

    renderWithProviders(<PresencePanel />);
    await user.click(await screen.findByRole('button', { name: 'Bram' }));

    expect(await screen.findByRole('menu')).toBeInTheDocument();
  });
});
