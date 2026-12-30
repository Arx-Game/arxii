/**
 * Regression for #5780: a page that still shows one player's card cannot choose for a group.
 *
 * Real query hooks over a mocked api: the journal's participant count decides which card the
 * tray opens, and the refused choice is what makes the tray read the journal again.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

import { store } from '@/store/store';

import type { BeatView, GroupBeatView, JournalEntry } from '../types';

vi.mock('../api', async () => ({
  ...(await vi.importActual<typeof import('../api')>('../api')),
  listJournal: vi.fn(),
  getBeat: vi.fn(),
  resolveBeat: vi.fn(),
  getGroupBeat: vi.fn(),
}));

import * as api from '../api';
import { StoryTray } from '../components/StoryTray';

const ALONE: JournalEntry = {
  instance_id: 7,
  template_name: 'PLACEHOLDER The Weir',
  status: 'active',
  current_node_key: 'weir',
  is_contract_holder: false,
  deeds: [],
  summary: '',
  epilogue: '',
  current_node_flavor: '',
  compass_rooms: [],
  compass_anywhere: true,
  pending_invites: [],
  participant_count: 1,
  tale: null,
  can_tell_tale: false,
  last_unseen_count: 0,
  report_to: [],
};

const WADE: BeatView['options'][number] = {
  option_id: 31,
  approach_id: null,
  label: 'PLACEHOLDER wade across',
  kind: 'branch',
  check_type_name: null,
  base_risk: 0,
  reasons: [],
  rolls_check: false,
  feeds: [],
  check_card: null,
};

const GROUP: GroupBeatView = {
  instance_id: 7,
  node_key: 'weir',
  flavor_text: '',
  conflict_mode: 'group_vote',
  phase: 'pick',
  options: [WADE],
  members: [],
  asks_reader: true,
  support_moves: [],
  declared_supports: [],
  expires_at: null,
  is_paused: false,
  track: null,
};

describe('StoryTray when a friend joined after the page was read', () => {
  it("shows the group's card when the choice is refused", async () => {
    let joined = false;
    vi.mocked(api.listJournal).mockImplementation(async () => ({
      count: 1,
      next: null,
      previous: null,
      results: [{ ...ALONE, participant_count: joined ? 2 : 1 }],
    }));
    vi.mocked(api.getBeat).mockResolvedValue({
      instance_id: 7,
      template_name: ALONE.template_name,
      node_key: 'weir',
      flavor_text: '',
      options: [WADE],
      is_paused: false,
      track: null,
    });
    vi.mocked(api.getGroupBeat).mockResolvedValue({ group_beat: GROUP, resolved: null });
    vi.mocked(api.resolveBeat).mockRejectedValue(
      new api.ApiValidationError(['PLACEHOLDER this is a group decision'])
    );
    const user = userEvent.setup();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    render(
      <Provider store={store}>
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <StoryTray roomKey="Weir" />
          </MemoryRouter>
        </QueryClientProvider>
      </Provider>
    );
    await user.click(await screen.findByRole('button', { name: /The Weir/ }));
    const choice = await screen.findByRole('button', { name: /wade across/ });
    expect(screen.getByTestId('beat-card')).toBeInTheDocument();

    joined = true;
    await user.click(choice);

    expect(await screen.findByTestId('group-beat-card')).toBeInTheDocument();
    expect(screen.getByTestId('group-beat-phase')).toHaveTextContent('picking');
    expect(screen.queryByTestId('beat-card')).not.toBeInTheDocument();
  });
});
