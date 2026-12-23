/**
 * #5686 - how a mission ended stays on screen until the player presses Continue.
 *
 * Only the network is replaced: the tray, its cards and the query hooks are the real ones, so
 * a pick refetches the journal and the ended mission leaves the active list as it does in play.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

import { store } from '@/store/store';

import type { GroupBeatResult, JournalEntry, ResolvedBeat } from '../types';

const ENDING = 'The lesson is over. Orrin would like to hear how it went.';
const STEP = 'Orrin shows her how to hold the cup.';

const ACTIVE: JournalEntry = {
  instance_id: 7,
  template_name: 'First Lessons',
  status: 'active',
  current_node_key: 'learn',
  is_contract_holder: true,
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
};
const AWAITING_REPORT: JournalEntry = {
  ...ACTIVE,
  status: 'resolved',
  current_node_key: null,
  epilogue: ENDING,
};

const OPTION = {
  option_id: 31,
  approach_id: null,
  label: 'Take the cup',
  kind: 'branch',
  check_type_name: null,
  base_risk: 0,
  reasons: [],
  rolls_check: false,
  feeds: [],
  check_card: null,
};
const ENDED: ResolvedBeat = {
  instance_id: 7,
  outcome_name: null,
  story_text: STEP,
  is_terminal: true,
  next_beat: null,
  epilogue: ENDING,
  invocation: null,
  check_line: null,
};
const VOTING: GroupBeatResult = {
  group_beat: {
    instance_id: 7,
    node_key: 'learn',
    flavor_text: '',
    conflict_mode: 'group_vote',
    phase: 'vote',
    options: [OPTION],
    ballots: [],
    expires_at: null,
    is_paused: false,
    track: null,
  },
  resolved: null,
};

const api = vi.hoisted(() => ({
  listJournal: vi.fn(),
  getBeat: vi.fn(),
  resolveBeat: vi.fn(),
  getGroupBeat: vi.fn(),
  castGroupVote: vi.fn(),
}));
vi.mock('../api', async (original) => ({
  ...(await original<typeof import('../api')>()),
  ...api,
}));

import { StoryTray } from '../components/StoryTray';

/** What the server holds: the journal's entry and the beat, until the mission ends. */
function serve(entry: JournalEntry) {
  const ended = entry.status !== 'active';
  api.listJournal.mockResolvedValue({ count: 1, next: null, previous: null, results: [entry] });
  api.getBeat.mockResolvedValue(
    ended
      ? null
      : {
          instance_id: 7,
          template_name: 'First Lessons',
          node_key: 'learn',
          flavor_text: '',
          options: [OPTION],
          is_paused: false,
          track: null,
        }
  );
  api.getGroupBeat.mockResolvedValue(ended ? { group_beat: null, resolved: ENDED } : VOTING);
}

function openTheTray() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <StoryTray roomKey="The Practice Hall" />
        </MemoryRouter>
      </QueryClientProvider>
    </Provider>
  );
  return queryClient;
}

/** The journal has been fetched again and the mission is no longer one to open. */
async function theMissionHasLeftTheList() {
  await waitFor(() =>
    expect(screen.queryByRole('button', { name: 'First Lessons' })).not.toBeInTheDocument()
  );
}

describe('StoryTray when a mission ends', () => {
  it('Regression for #5686: the closing text stays after the last step is taken', async () => {
    serve(ACTIVE);
    api.resolveBeat.mockImplementation(async () => {
      serve(AWAITING_REPORT);
      return ENDED;
    });
    const user = userEvent.setup();
    openTheTray();
    await user.click(await screen.findByRole('button', { name: 'First Lessons' }));

    await user.click(await screen.findByRole('button', { name: 'Take the cup' }));
    await theMissionHasLeftTheList();

    const result = screen.getByTestId('beat-result');
    expect(result).toHaveTextContent(STEP);
    expect(result).toHaveTextContent(ENDING);

    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(screen.getByTestId('story-tray-empty')).toBeInTheDocument();
  });

  it('Regression for #5686: a member reads the ending another member voted for', async () => {
    serve({ ...ACTIVE, participant_count: 2 });
    const user = userEvent.setup();
    const queryClient = openTheTray();
    await user.click(await screen.findByRole('button', { name: 'First Lessons' }));
    await screen.findByRole('button', { name: 'Take the cup' });

    serve({ ...AWAITING_REPORT, participant_count: 2 });
    await act(() => queryClient.invalidateQueries());
    await theMissionHasLeftTheList();

    expect(screen.getByTestId('group-beat-result')).toHaveTextContent(ENDING);
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(screen.getByTestId('story-tray-empty')).toBeInTheDocument();
  });

  it('Regression for #5686: an ending from outside the panel is read in the open card', async () => {
    serve(ACTIVE);
    const user = userEvent.setup();
    const queryClient = openTheTray();
    await user.click(await screen.findByRole('button', { name: 'First Lessons' }));
    await screen.findByRole('button', { name: 'Take the cup' });

    serve(AWAITING_REPORT);
    await act(() => queryClient.invalidateQueries());
    await theMissionHasLeftTheList();

    expect(screen.getByTestId('beat-concluded')).toHaveTextContent(ENDING);
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(screen.getByTestId('story-tray-empty')).toBeInTheDocument();
  });
});
