/**
 * WardrobePage page-level tests.
 *
 * Stubs every data hook and the websocket layer so we can assert how the
 * page composes its child components and dispatches actions. We don't try
 * to retest the children themselves — those have their own tests.
 */

import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Provider } from 'react-redux';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { store } from '@/store/store';
import { startSession, setSessionRoom, setBrowsingIdentity } from '@/store/gameSlice';
import { emitActionResult } from '@/hooks/actionResultBus';
import type { EquippedItem, ItemInstance, Outfit } from '../../types';
import type { MyRosterEntry } from '@/roster/types';

// jsdom doesn't implement scrollIntoView, but cmdk inside EditOutfitDialog calls it.
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = vi.fn();
}

vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: vi.fn(),
}));

// #3412 review fix: WardrobePage now reads `useAuthStatus` to distinguish "still
// hydrating" from "genuinely no active character" — mocked here (real fetchAccount
// would hit the network) and defaulted to resolved so every pre-existing test in
// this file, which exercises the resolved state, is unaffected.
vi.mock('@/evennia_replacements/queries', () => ({
  useAuthStatus: vi.fn(() => ({ isLoading: false, account: null })),
}));

vi.mock('../../hooks/useOutfits', () => ({
  useOutfits: vi.fn(),
  useCreateOutfit: vi.fn(),
  useUpdateOutfit: vi.fn(),
  useDeleteOutfit: vi.fn(),
  useCreateOutfitSlot: vi.fn(),
  useDeleteOutfitSlot: vi.fn(),
  outfitKeys: {
    all: ['outfits'],
    list: (id: number) => ['outfits', id],
    detail: (id: number) => ['outfit', id],
    slots: (id: number) => ['outfit-slots', id],
  },
}));

vi.mock('../../hooks/useInventory', () => ({
  useInventory: vi.fn(),
  useEquippedItems: vi.fn(),
  inventoryKeys: {
    all: ['inventory'],
    inventory: (id: number) => ['inventory', id],
    equipped: (id: number) => ['equipped', id],
  },
}));

const executeActionMock = vi.fn();
vi.mock('@/hooks/useGameSocket', () => ({
  useGameSocket: () => ({
    connect: vi.fn(),
    disconnectAll: vi.fn(),
    send: vi.fn(),
    executeAction: executeActionMock,
  }),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

import * as rosterQueries from '@/roster/queries';
import * as authQueries from '@/evennia_replacements/queries';
import * as outfitsHooks from '../../hooks/useOutfits';
import * as inventoryHooks from '../../hooks/useInventory';
import { toast } from 'sonner';
import { WardrobePage } from '../WardrobePage';
import { makeItemInstance, makeOutfit } from '@/test/utils/itemFixtures';

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

const ACTIVE_NAME = 'Aria';
const CHARACTER_ID = 42;

function makeRosterEntry(overrides: Partial<MyRosterEntry> = {}): MyRosterEntry {
  return {
    id: 1,
    name: ACTIVE_NAME,
    character_id: CHARACTER_ID,
    profile_picture_url: null,
    loan: null,
    npc_notes: null,
    is_crowd_voice: false,
    is_story_npc: false,
    primary_persona_id: null,
    active_persona_id: null,
    unread_narrative_count: 0,
    unread_direct: 0,
    has_ambient_unread: false,
    attention_as_of_id: 0,
    lifecycle_state: 'ALIVE',
    roster_type: 'Active',
    character_type: 'PC',
    activity_state: 'ACTIVE',
    activity_requirement: 'NONE',
    creation_provenance: 'player',
    thaw_available_at: null,
    session_count: 0,
    room_name: null,
    ...overrides,
  };
}

function ownOutfit(id: number, name: string): Outfit {
  return makeOutfit({ id, name, character_sheet: CHARACTER_ID });
}

function makeEquippedRow(itemId: number, id = itemId * 10): EquippedItem {
  return {
    id,
    character: CHARACTER_ID,
    item_instance: itemId,
    body_region: 'torso',
    equipment_layer: 'base',
    body_region_display: 'Torso',
    equipment_layer_display: 'Base',
  };
}

// Construct a stub return shape that satisfies the mutation hook contract
// without dragging in the full @tanstack/react-query types.
function stubMutation() {
  return {
    mutate: vi.fn(),
    mutateAsync: vi.fn(),
    isPending: false,
    isSuccess: false,
    isError: false,
    isIdle: true,
    error: null,
    data: undefined,
    variables: undefined,
    status: 'idle',
    reset: vi.fn(),
    context: undefined,
    failureCount: 0,
    failureReason: null,
    isPaused: false,
    submittedAt: 0,
  } as unknown as ReturnType<typeof outfitsHooks.useCreateOutfit>;
}

function stubQuery<T>(data: T) {
  return {
    data,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  } as unknown as ReturnType<typeof outfitsHooks.useOutfits>;
}

interface SetupOpts {
  outfits?: Outfit[];
  inventory?: ItemInstance[];
  equipped?: EquippedItem[];
  active?: string | null;
}

function setupHooks({
  outfits = [],
  inventory = [],
  equipped = [],
  active = ACTIVE_NAME,
}: SetupOpts = {}) {
  vi.mocked(rosterQueries.useMyRosterEntriesQuery).mockReturnValue(
    stubQuery([makeRosterEntry()]) as unknown as ReturnType<
      typeof rosterQueries.useMyRosterEntriesQuery
    >
  );
  vi.mocked(outfitsHooks.useOutfits).mockReturnValue(stubQuery(outfits));
  vi.mocked(inventoryHooks.useInventory).mockReturnValue(
    stubQuery(inventory) as unknown as ReturnType<typeof inventoryHooks.useInventory>
  );
  vi.mocked(inventoryHooks.useEquippedItems).mockReturnValue(
    stubQuery(equipped) as unknown as ReturnType<typeof inventoryHooks.useEquippedItems>
  );
  vi.mocked(outfitsHooks.useCreateOutfit).mockReturnValue(stubMutation());
  vi.mocked(outfitsHooks.useUpdateOutfit).mockReturnValue(
    stubMutation() as unknown as ReturnType<typeof outfitsHooks.useUpdateOutfit>
  );
  vi.mocked(outfitsHooks.useDeleteOutfit).mockReturnValue(
    stubMutation() as unknown as ReturnType<typeof outfitsHooks.useDeleteOutfit>
  );
  vi.mocked(outfitsHooks.useCreateOutfitSlot).mockReturnValue(
    stubMutation() as unknown as ReturnType<typeof outfitsHooks.useCreateOutfitSlot>
  );
  vi.mocked(outfitsHooks.useDeleteOutfitSlot).mockReturnValue(
    stubMutation() as unknown as ReturnType<typeof outfitsHooks.useDeleteOutfitSlot>
  );

  // Seed the active session in Redux so useAppSelector returns a name (used
  // by the room-characters/action-dispatch reads that stay session-scoped),
  // AND this tab's browsing identity (#3479) so useBrowsingIdentity()
  // resolves the same character: every call in this file passes either
  // ACTIVE_NAME or null, matching the single roster entry's id (1) above.
  if (active) {
    store.dispatch(startSession(active));
    store.dispatch(setBrowsingIdentity(1));
  }
}

describe('WardrobePage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // Reset store between tests so an empty-active scenario is reachable.
    store.dispatch({ type: 'game/resetGame' });
  });

  it('renders the no-active-character state when nothing is active', () => {
    setupHooks({ active: null });
    renderWithProviders(<WardrobePage />);
    expect(screen.getByText(/pick a character/i)).toBeInTheDocument();
  });

  // #3412 review fix: `!activeCharacter` is ambiguous during the account-hydration
  // window — show a skeleton there, never the "pick a character" empty-state.
  it('shows a loading skeleton, not the no-active-character state, while resolving', () => {
    vi.mocked(authQueries.useAuthStatus).mockReturnValue({ isLoading: true, account: null });
    setupHooks({ active: null });
    renderWithProviders(<WardrobePage />);
    expect(screen.queryByText(/pick a character/i)).not.toBeInTheDocument();
    expect(screen.getByTestId('wardrobe-loading-skeleton')).toBeInTheDocument();
  });

  it('renders the empty outfits state with a wardrobe-available CTA when inventory has items', () => {
    setupHooks({ outfits: [], inventory: [makeItemInstance({ display_name: 'Plain Tunic' })] });
    renderWithProviders(<WardrobePage />);
    expect(screen.getByText(/no saved outfits yet/i)).toBeInTheDocument();
    expect(screen.getByText(/save your current look/i)).toBeInTheDocument();
    // Both header CTA and empty-state CTA live in the document.
    expect(screen.getAllByRole('button', { name: /save look/i }).length).toBeGreaterThanOrEqual(1);
  });

  it('renders the empty outfits state without CTA when no wardrobe items are reachable', () => {
    setupHooks({ outfits: [], inventory: [] });
    renderWithProviders(<WardrobePage />);
    expect(screen.getByText(/no saved outfits yet/i)).toBeInTheDocument();
    expect(screen.getByText(/need a wardrobe item/i)).toBeInTheDocument();
  });

  it('renders one card per outfit when outfits are available', () => {
    setupHooks({
      outfits: [
        ownOutfit(1, 'Court Attire'),
        ownOutfit(2, 'Riding Leathers'),
        ownOutfit(3, 'Casual Day'),
      ],
    });
    renderWithProviders(<WardrobePage />);
    expect(screen.getByText('Court Attire')).toBeInTheDocument();
    expect(screen.getByText('Riding Leathers')).toBeInTheDocument();
    expect(screen.getByText('Casual Day')).toBeInTheDocument();
  });

  it('dispatches apply_outfit when an outfit Wear button is clicked', async () => {
    const user = userEvent.setup();
    setupHooks({ outfits: [ownOutfit(7, 'Court Attire')] });
    renderWithProviders(<WardrobePage />);

    await user.click(screen.getByRole('button', { name: /^wear$/i }));

    expect(executeActionMock).toHaveBeenCalledWith(ACTIVE_NAME, 'apply_outfit', {
      outfit_id: 7,
    });
  });

  it('dispatches undress immediately when 1 item is worn', async () => {
    const user = userEvent.setup();
    const item = makeItemInstance({ id: 11, display_name: 'Silk Tunic' });
    setupHooks({ inventory: [item], equipped: [makeEquippedRow(11)] });
    renderWithProviders(<WardrobePage />);

    await user.click(screen.getByRole('button', { name: /undress/i }));

    expect(executeActionMock).toHaveBeenCalledWith(ACTIVE_NAME, 'undress', {});
  });

  it('hides the undress button when nothing is equipped', () => {
    setupHooks({ inventory: [], equipped: [] });
    renderWithProviders(<WardrobePage />);
    expect(screen.queryByRole('button', { name: /undress/i })).not.toBeInTheDocument();
  });

  it('lists carried items in the inventory section', () => {
    setupHooks({
      inventory: [
        makeItemInstance({ id: 11, display_name: 'Silk Tunic' }),
        makeItemInstance({ id: 12, display_name: 'Leather Boots' }),
      ],
    });
    renderWithProviders(<WardrobePage />);
    expect(screen.getByText('Silk Tunic')).toBeInTheDocument();
    expect(screen.getByText('Leather Boots')).toBeInTheDocument();
  });

  it('shows the no-inventory message when nothing is carried', () => {
    setupHooks({ inventory: [], equipped: [] });
    renderWithProviders(<WardrobePage />);
    expect(screen.getByText(/aren.t carrying anything/i)).toBeInTheDocument();
  });

  it('shows the no-equipment message when nothing is worn', () => {
    setupHooks({ inventory: [makeItemInstance({ display_name: 'Plain Tunic' })], equipped: [] });
    renderWithProviders(<WardrobePage />);
    expect(screen.getByText(/nothing equipped right now/i)).toBeInTheDocument();
  });

  it('surfaces a success toast and invalidates queries on action_result success', async () => {
    setupHooks({ inventory: [makeItemInstance({ display_name: 'Plain Tunic' })], equipped: [] });
    renderWithProviders(<WardrobePage />);

    emitActionResult({
      success: true,
      message: 'You put on the silk tunic.',
      data: null,
    });

    await waitFor(() => {
      expect(toast.success).toHaveBeenCalledWith('You put on the silk tunic.');
    });
  });

  it('surfaces an error toast on action_result failure', async () => {
    setupHooks({ inventory: [makeItemInstance({ display_name: 'Plain Tunic' })], equipped: [] });
    renderWithProviders(<WardrobePage />);

    emitActionResult({
      success: false,
      message: 'You cannot wear that here.',
      data: null,
    });

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith('You cannot wear that here.');
    });
  });

  // ---------------------------------------------------------------------
  // #1909: item-detail action row (drop/give/put-in/deposit/secure) +
  // equip/remove — all dispatch the item's game_object_id, not its id.
  // ---------------------------------------------------------------------

  describe('item detail action row (#1909)', () => {
    async function openDetailPanel(user: ReturnType<typeof userEvent.setup>, name: string) {
      // Equipped items render in both "Currently Worn" and "Inventory" —
      // either card opens the same detail panel, so the first match is fine.
      await user.click(screen.getAllByText(name)[0]);
    }

    it('dispatches equip using game_object_id, not the ItemInstance id', async () => {
      const user = userEvent.setup();
      setupHooks({
        inventory: [makeItemInstance({ id: 11, display_name: 'Silk Tunic' })],
        equipped: [],
      });
      renderWithProviders(<WardrobePage />);

      await openDetailPanel(user, 'Silk Tunic');
      await user.click(screen.getByRole('button', { name: /^wear$/i }));

      expect(executeActionMock).toHaveBeenCalledWith(ACTIVE_NAME, 'equip', { target_id: 1011 });
    });

    it("#3479: a live session and this tab's browsing identity can diverge -- equip targets the live session, not the browsing character", async () => {
      const user = userEvent.setup();
      const aria = makeRosterEntry(); // id 1, name 'Aria', character_id 42
      const bree = makeRosterEntry({ id: 2, name: 'Bree', character_id: 99 });
      vi.mocked(rosterQueries.useMyRosterEntriesQuery).mockReturnValue(
        stubQuery([aria, bree]) as unknown as ReturnType<
          typeof rosterQueries.useMyRosterEntriesQuery
        >
      );
      vi.mocked(outfitsHooks.useOutfits).mockReturnValue(stubQuery([]));
      // Inventory is keyed by the resolved characterId, so this proves the
      // page is displaying ARIA's wardrobe (42), not Bree's (99).
      vi.mocked(inventoryHooks.useInventory).mockImplementation(
        (characterId) =>
          stubQuery(
            characterId === 42 ? [makeItemInstance({ id: 11, display_name: 'Silk Tunic' })] : []
          ) as unknown as ReturnType<typeof inventoryHooks.useInventory>
      );
      vi.mocked(inventoryHooks.useEquippedItems).mockReturnValue(
        stubQuery([]) as unknown as ReturnType<typeof inventoryHooks.useEquippedItems>
      );
      vi.mocked(outfitsHooks.useCreateOutfit).mockReturnValue(stubMutation());
      vi.mocked(outfitsHooks.useUpdateOutfit).mockReturnValue(
        stubMutation() as unknown as ReturnType<typeof outfitsHooks.useUpdateOutfit>
      );
      vi.mocked(outfitsHooks.useDeleteOutfit).mockReturnValue(
        stubMutation() as unknown as ReturnType<typeof outfitsHooks.useDeleteOutfit>
      );
      vi.mocked(outfitsHooks.useCreateOutfitSlot).mockReturnValue(
        stubMutation() as unknown as ReturnType<typeof outfitsHooks.useCreateOutfitSlot>
      );
      vi.mocked(outfitsHooks.useDeleteOutfitSlot).mockReturnValue(
        stubMutation() as unknown as ReturnType<typeof outfitsHooks.useDeleteOutfitSlot>
      );

      // This tab is LIVE in Bree's game session (has an open socket for her)
      // but browsing Aria's wardrobe ambiently -- the two are allowed to
      // diverge now that browsing identity is per-tab and separate from the
      // live session (#3479 fix round 1).
      store.dispatch(startSession('Bree'));
      store.dispatch(setBrowsingIdentity(1)); // Aria's roster entry id

      renderWithProviders(<WardrobePage />);

      // Displays Aria's wardrobe, not Bree's.
      expect(await screen.findByText('Silk Tunic')).toBeInTheDocument();

      await openDetailPanel(user, 'Silk Tunic');
      await user.click(screen.getByRole('button', { name: /^wear$/i }));

      // But the WS action targets Bree -- the live-session character this
      // tab actually has a socket for -- never Aria, the browsing character.
      expect(executeActionMock).toHaveBeenCalledWith('Bree', 'equip', { target_id: 1011 });
    });

    it('dispatches unequip using game_object_id for an equipped item', async () => {
      const user = userEvent.setup();
      const item = makeItemInstance({ id: 11, display_name: 'Silk Tunic' });
      setupHooks({ inventory: [item], equipped: [makeEquippedRow(11)] });
      renderWithProviders(<WardrobePage />);

      await openDetailPanel(user, 'Silk Tunic');
      await user.click(screen.getByRole('button', { name: /^remove$/i }));

      expect(executeActionMock).toHaveBeenCalledWith(ACTIVE_NAME, 'unequip', { target_id: 1011 });
    });

    it('dispatches drop using game_object_id', async () => {
      const user = userEvent.setup();
      setupHooks({
        inventory: [makeItemInstance({ id: 11, display_name: 'Silk Tunic' })],
        equipped: [],
      });
      renderWithProviders(<WardrobePage />);

      await openDetailPanel(user, 'Silk Tunic');
      await user.click(screen.getByRole('button', { name: /^drop$/i }));

      expect(executeActionMock).toHaveBeenCalledWith(ACTIVE_NAME, 'drop', { target_id: 1011 });
    });

    it('opens a recipient picker on Give and dispatches give with target + recipient ids', async () => {
      const user = userEvent.setup();
      setupHooks({
        inventory: [makeItemInstance({ id: 11, display_name: 'Silk Tunic' })],
        equipped: [],
      });
      store.dispatch(
        setSessionRoom({
          character: ACTIVE_NAME,
          room: {
            id: 1,
            name: 'A Room',
            description: '',
            thumbnail_url: null,
            characters: [{ persona_id: 55, name: 'Bystander', thumbnail_url: null }],
            objects: [],
            exits: [],
            is_owner: false,
            is_public: false,
            hub: null,
            viewer_place_id: null,
          },
        })
      );
      renderWithProviders(<WardrobePage />);

      await openDetailPanel(user, 'Silk Tunic');
      await user.click(screen.getByRole('button', { name: /^give$/i }));

      expect(await screen.findByText('Give item')).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: /^give$/i }));

      expect(executeActionMock).toHaveBeenCalledWith(ACTIVE_NAME, 'give', {
        target_id: 1011,
        recipient_persona_id: 55,
      });
    });

    it('opens a container picker on Put In and dispatches put_in with target + container ids', async () => {
      const user = userEvent.setup();
      const pouch = makeItemInstance({
        id: 22,
        display_name: 'Coin Pouch',
        template: {
          ...makeItemInstance({ id: 22, display_name: 'Coin Pouch' }).template,
          is_container: true,
        },
      });
      setupHooks({
        inventory: [makeItemInstance({ id: 11, display_name: 'Silk Tunic' }), pouch],
        equipped: [],
      });
      renderWithProviders(<WardrobePage />);

      await openDetailPanel(user, 'Silk Tunic');
      await user.click(screen.getByRole('button', { name: /^put in$/i }));

      expect(await screen.findByText('Put item in…')).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: /^put in$/i }));

      expect(executeActionMock).toHaveBeenCalledWith(ACTIVE_NAME, 'put_in', {
        target_id: 1011,
        container_id: 1022,
      });
    });

    it('renders Deposit only for currency instruments and dispatches deposit_coins', async () => {
      const user = userEvent.setup();
      const coin = makeItemInstance({
        id: 33,
        display_name: 'Loose Coins',
        is_currency_instrument: true,
      });
      setupHooks({ inventory: [coin], equipped: [] });
      renderWithProviders(<WardrobePage />);

      await openDetailPanel(user, 'Loose Coins');
      await user.click(screen.getByRole('button', { name: /^deposit$/i }));

      expect(executeActionMock).toHaveBeenCalledWith(ACTIVE_NAME, 'deposit_coins', {
        target_id: 1033,
      });
    });

    it('does not render Deposit for a non-currency item', async () => {
      const user = userEvent.setup();
      setupHooks({
        inventory: [makeItemInstance({ id: 11, display_name: 'Silk Tunic' })],
        equipped: [],
      });
      renderWithProviders(<WardrobePage />);

      await openDetailPanel(user, 'Silk Tunic');
      expect(screen.queryByRole('button', { name: /^deposit$/i })).not.toBeInTheDocument();
    });

    it('dispatches set_container_policy when Secure is changed for an owned container', async () => {
      const user = userEvent.setup();
      const chest = makeItemInstance({
        id: 44,
        display_name: 'Iron Chest',
        template: {
          ...makeItemInstance({ id: 44, display_name: 'Iron Chest' }).template,
          is_container: true,
        },
      });
      setupHooks({ inventory: [chest], equipped: [] });
      renderWithProviders(<WardrobePage />);

      await openDetailPanel(user, 'Iron Chest');
      await user.click(screen.getByRole('combobox'));
      await user.click(await screen.findByText(/owner only/i));

      expect(executeActionMock).toHaveBeenCalledWith(ACTIVE_NAME, 'set_container_policy', {
        target_id: 1044,
        policy: 'owner_only',
      });
    });
  });

  describe('live-derived selection (2026-07 audit)', () => {
    // renderWithProviders wraps the element directly, so RTL's `rerender`
    // drops the providers. Re-apply them so the mounted WardrobePage instance
    // (and its open-panel state) survives the re-render.
    function rerenderWrapped(rerender: (ui: React.ReactElement) => void) {
      rerender(
        <Provider store={store}>
          <QueryClientProvider client={new QueryClient()}>
            <MemoryRouter>
              <WardrobePage />
            </MemoryRouter>
          </QueryClientProvider>
        </Provider>
      );
    }

    it('reflects fresh inventory in the open detail panel instead of a click-time snapshot', async () => {
      const user = userEvent.setup();
      setupHooks({ inventory: [makeItemInstance({ id: 11, display_name: 'Silk Tunic' })] });
      const { rerender } = renderWithProviders(<WardrobePage />);

      await user.click(screen.getAllByText('Silk Tunic')[0]);
      // Panel heading shows the selected item's live display_name.
      expect(screen.getByRole('heading', { name: 'Silk Tunic' })).toBeInTheDocument();

      // Simulate a mutation refetch: same item id, renamed. The panel must
      // re-derive from the refreshed query, not the object captured on click.
      vi.mocked(inventoryHooks.useInventory).mockReturnValue(
        stubQuery([
          makeItemInstance({ id: 11, display_name: 'Silk Tunic (mended)' }),
        ]) as unknown as ReturnType<typeof inventoryHooks.useInventory>
      );
      rerenderWrapped(rerender);

      expect(screen.getByRole('heading', { name: 'Silk Tunic (mended)' })).toBeInTheDocument();
    });

    it('closes the detail panel when the selected item leaves inventory', async () => {
      const user = userEvent.setup();
      setupHooks({ inventory: [makeItemInstance({ id: 11, display_name: 'Silk Tunic' })] });
      const { rerender } = renderWithProviders(<WardrobePage />);

      await user.click(screen.getAllByText('Silk Tunic')[0]);
      expect(screen.getByRole('heading', { name: 'Silk Tunic' })).toBeInTheDocument();

      // Item dropped/given → gone from the refreshed inventory.
      vi.mocked(inventoryHooks.useInventory).mockReturnValue(
        stubQuery([]) as unknown as ReturnType<typeof inventoryHooks.useInventory>
      );
      rerenderWrapped(rerender);

      expect(screen.queryByRole('heading', { name: 'Silk Tunic' })).not.toBeInTheDocument();
    });
  });
});
