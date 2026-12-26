/**
 * #2049 — GroupBeatCard component tests.
 *
 * Phase rendering (pick/vote/expired), ballot submission, and the resolved
 * view. Mirrors the StoryTray.test.tsx mocking pattern (vi.mock queries).
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

import { store } from '@/store/store';

import type { GroupBeatResult, GroupBeatView, ResolvedBeat, SupportMove } from '../types';

const PICK_BEAT: GroupBeatResult = {
  group_beat: {
    instance_id: 7,
    node_key: 'entry',
    flavor_text: 'PLACEHOLDER the crossroads.',
    conflict_mode: 'group_vote',
    phase: 'pick',
    options: [
      {
        option_id: 31,
        approach_id: null,
        label: 'PLACEHOLDER take the path',
        kind: 'branch',
        check_type_name: null,
        base_risk: 0,
        reasons: [],
        rolls_check: false,
        feeds: [],
        check_card: null,
      },
    ],
    members: [
      { participant_id: 1, character_name: 'Hero', answer: 'none' },
      { participant_id: 2, character_name: 'Companion', answer: 'picked' },
    ],
    asks_reader: true,
    support_moves: [],
    declared_supports: [],
    expires_at: null,
    is_paused: false,
    track: null,
  },
  resolved: null,
};

const VOTE_BEAT: GroupBeatResult = {
  group_beat: {
    ...PICK_BEAT.group_beat!,
    phase: 'vote',
    expires_at: new Date(Date.now() + 60_000).toISOString(),
    members: [
      { participant_id: 1, character_name: 'Hero', answer: 'picked' },
      { participant_id: 2, character_name: 'Companion', answer: 'voted' },
    ],
  },
  resolved: null,
};

const RESOLVED: ResolvedBeat = {
  instance_id: 7,
  outcome_name: null,
  story_text: 'PLACEHOLDER the party commits.',
  is_terminal: false,
  next_beat: null,
  epilogue: '',
  invocation: null,
  check_line: null,
};

const useGroupBeatMock = vi.fn();
const submitPickMock = vi.fn();
const castVoteMock = vi.fn();
const declareSupportMock = vi.fn();

vi.mock('../queries', async () => {
  const actual = await vi.importActual<typeof import('../queries')>('../queries');
  return {
    ...actual,
    useGroupBeat: (...args: unknown[]) => useGroupBeatMock(...args),
    useSubmitGroupPick: () => ({ mutate: submitPickMock, isPending: false, error: null }),
    useCastGroupVote: () => ({ mutate: castVoteMock, isPending: false, error: null }),
    useDeclareSupport: () => ({ mutate: declareSupportMock, isPending: false, error: null }),
  };
});

import { GroupBeatCard } from '../components/GroupBeatCard';

function withProviders(children: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  // Redux Provider: the unmocked player hooks (e.g. InvitePicker's
  // useInviteToMission) read the tab's browsing identity from the store (#3479).
  return (
    <Provider store={store}>
      <QueryClientProvider client={qc}>
        <MemoryRouter>{children}</MemoryRouter>
      </QueryClientProvider>
    </Provider>
  );
}

function memberRows(): (string | null)[] {
  const row = screen.getByTestId('group-beat-participants');
  return within(row)
    .getAllByRole('listitem')
    .map((item) => item.textContent);
}

describe('GroupBeatCard', () => {
  beforeEach(() => {
    declareSupportMock.mockClear();
    submitPickMock.mockClear();
    castVoteMock.mockClear();
  });

  it('renders the pick phase with options and participant status', () => {
    useGroupBeatMock.mockReturnValue({ data: PICK_BEAT, isLoading: false });
    render(withProviders(<GroupBeatCard instanceId={7} roomKey="Tavern" />));
    expect(screen.getByTestId('group-beat-phase')).toHaveTextContent('picking');
    expect(screen.getByText('PLACEHOLDER the crossroads.')).toBeInTheDocument();
    expect(screen.getByText('PLACEHOLDER take the path')).toBeInTheDocument();
    expect(memberRows()).toEqual(['Hero: no pick yet', 'Companion: picked']);
  });

  it('submits a pick when an option is clicked in pick phase', async () => {
    useGroupBeatMock.mockReturnValue({ data: PICK_BEAT, isLoading: false });
    const user = userEvent.setup();
    render(withProviders(<GroupBeatCard instanceId={7} roomKey="Tavern" />));
    await user.click(screen.getByRole('button', { name: /take the path/i }));
    expect(submitPickMock).toHaveBeenCalledWith(
      { instanceId: 7, option_id: 31, approach_id: null },
      expect.anything()
    );
    expect(castVoteMock).not.toHaveBeenCalled();
  });

  it('submits a vote when an option is clicked in vote phase', async () => {
    useGroupBeatMock.mockReturnValue({ data: VOTE_BEAT, isLoading: false });
    const user = userEvent.setup();
    render(withProviders(<GroupBeatCard instanceId={7} roomKey="Tavern" />));
    expect(screen.getByTestId('group-beat-phase')).toHaveTextContent('voting');
    await user.click(screen.getByRole('button', { name: /take the path/i }));
    expect(castVoteMock).toHaveBeenCalledWith({ instanceId: 7, option_id: 31 }, expect.anything());
    expect(submitPickMock).not.toHaveBeenCalled();
  });

  // Regression for #5780. A helper was offered the vote, and the server then refused it.
  it('offers no vote to a player whose help is their vote', () => {
    const group_beat = { ...VOTE_BEAT.group_beat!, asks_reader: false };
    useGroupBeatMock.mockReturnValue({ data: { group_beat, resolved: null }, isLoading: false });
    render(withProviders(<GroupBeatCard instanceId={7} roomKey="Tavern" />));
    expect(screen.getByTestId('group-beat-phase')).toHaveTextContent('voting');
    expect(screen.queryByRole('button', { name: /take the path/i })).not.toBeInTheDocument();
    expect(screen.queryByTestId('group-beat-not-here')).not.toBeInTheDocument();
  });

  // Regression for a group step tied to a room that waits for an act, which told a player
  // standing in that room that the mission goes on in another place.
  it('says that a step waiting for an act ends with the act', () => {
    const group_beat = { ...PICK_BEAT.group_beat!, options: [], waits_for_act: true };
    useGroupBeatMock.mockReturnValue({ data: { group_beat, resolved: null }, isLoading: false });
    render(withProviders(<GroupBeatCard instanceId={7} roomKey="Tavern" />));
    expect(screen.getByTestId('group-beat-not-here')).toHaveTextContent(
      'This step ends when your character does what it asks.'
    );
  });

  it('shows the resolved view when the beat is resolved', () => {
    useGroupBeatMock.mockReturnValue({
      data: { group_beat: null, resolved: RESOLVED },
      isLoading: false,
    });
    render(withProviders(<GroupBeatCard instanceId={7} roomKey="Tavern" />));
    expect(screen.getByTestId('group-beat-result')).toHaveTextContent(
      'PLACEHOLDER the party commits.'
    );
  });

  it('shows the concluded state when there is no beat and no resolution', () => {
    useGroupBeatMock.mockReturnValue({
      data: { group_beat: null, resolved: null },
      isLoading: false,
    });
    render(withProviders(<GroupBeatCard instanceId={7} roomKey="Tavern" />));
    expect(screen.getByTestId('group-beat-concluded')).toBeInTheDocument();
  });

  it('renders the invite picker for contract holders', () => {
    useGroupBeatMock.mockReturnValue({ data: PICK_BEAT, isLoading: false });
    render(withProviders(<GroupBeatCard instanceId={7} roomKey="Tavern" isContractHolder />));
    expect(screen.getByTestId('invite-picker')).toBeInTheDocument();
  });

  it('hides the invite picker for non-holders', () => {
    useGroupBeatMock.mockReturnValue({ data: PICK_BEAT, isLoading: false });
    render(withProviders(<GroupBeatCard instanceId={7} roomKey="Tavern" />));
    expect(screen.queryByTestId('invite-picker')).not.toBeInTheDocument();
  });
});

const ROPE: SupportMove = {
  source_kind: 'gem',
  source_id: 9,
  label: 'PLACEHOLDER hold the rope',
  casts: 'PLACEHOLDER Iron Grip',
  flavor: 'PLACEHOLDER a wet rope and a firm grip',
  check_card: {
    check_name: 'Athletics',
    difficulty_word: 'Hard',
    rank_gap: -1,
    can_kill: false,
    results: [
      { success_level: 1, name: 'Success', chance_percent: 60, can_kill: false, outcomes: [] },
      {
        success_level: -1,
        name: 'Failure',
        chance_percent: 40,
        can_kill: false,
        outcomes: [{ label: 'Soaked', hidden: false, can_kill: false, weight_percent: 100 }],
      },
    ],
    modifiers: [],
  },
};

function showCard(changes: Partial<GroupBeatView>) {
  const group_beat = { ...PICK_BEAT.group_beat!, ...changes };
  useGroupBeatMock.mockReturnValue({ data: { group_beat, resolved: null }, isLoading: false });
  render(withProviders(<GroupBeatCard instanceId={7} roomKey="Tavern" />));
}

describe('Regression for #5786: helping from the group card', () => {
  beforeEach(() => declareSupportMock.mockClear());

  it('lists each way to help below the options, with its roll, and sends the one chosen', async () => {
    showCard({ support_moves: [ROPE] });
    const help = screen.getByTestId('group-beat-support');
    expect(
      screen.getByTestId('group-beat-options').compareDocumentPosition(help) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(help).toHaveTextContent('Help instead');
    expect(help).toHaveTextContent('Hard');
    expect(help).toHaveTextContent('Soaked');
    expect(help).toHaveTextContent('Casts PLACEHOLDER Iron Grip');
    await userEvent.click(within(help).getByRole('button', { name: /hold the rope/ }));
    expect(declareSupportMock).toHaveBeenCalledWith(
      { instanceId: 7, source_kind: 'gem', source_id: 9 },
      expect.anything()
    );
  });

  it('shows a rumor as text that cannot be chosen', () => {
    showCard({ support_moves: [{ rumor_text: 'PLACEHOLDER an old ford is spoken of' }] });
    const help = screen.getByTestId('group-beat-support');
    expect(help).toHaveTextContent('PLACEHOLDER an old ford is spoken of');
    expect(within(help).queryByRole('button')).not.toBeInTheDocument();
  });

  it('asks a player who helped for nothing more, and says who helped and how it went', () => {
    showCard({
      asks_reader: false,
      members: [
        { participant_id: 1, character_name: 'Hero', answer: 'helped' },
        { participant_id: 2, character_name: 'Companion', answer: 'none' },
      ],
      declared_supports: [
        {
          participant_id: 1,
          character_name: 'Hero',
          label: 'PLACEHOLDER hold the rope',
          outcome_name: 'Success',
        },
      ],
    });
    expect(screen.queryByRole('button', { name: /take the path/ })).not.toBeInTheDocument();
    expect(screen.queryByTestId('group-beat-support')).not.toBeInTheDocument();
    expect(screen.getByTestId('group-beat-help-given')).toHaveTextContent(
      'Help from Hero: PLACEHOLDER hold the ropeSuccess'
    );
    expect(memberRows()).toEqual(['Hero: helped', 'Companion: no pick yet']);
  });

  it('says who still has to vote', () => {
    showCard(VOTE_BEAT.group_beat!);
    expect(memberRows()).toEqual(['Hero: no vote yet', 'Companion: voted']);
  });
});
