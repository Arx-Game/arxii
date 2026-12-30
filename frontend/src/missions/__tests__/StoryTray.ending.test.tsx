/**
 * Regression for #5746: a mission's ending stays in the tray until it is dismissed.
 *
 * Real query hooks over a mocked api, so the journal refetch after the last step drops the
 * mission from the active list the way it does in play.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

import { store } from '@/store/store';

import type { BeatView, JournalEntry, ResolvedBeat } from '../types';

vi.mock('../api', async () => ({
  ...(await vi.importActual<typeof import('../api')>('../api')),
  listJournal: vi.fn(),
  getBeat: vi.fn(),
  resolveBeat: vi.fn(),
  getGroupBeat: vi.fn(),
  submitGroupPick: vi.fn(),
}));

import * as api from '../api';
import { StoryTray } from '../components/StoryTray';

const ENTRY: JournalEntry = {
  instance_id: 7,
  template_name: 'The Merchant Debt',
  status: 'active',
  current_node_key: 'entry',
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
  report_to: [],
};

const OPTION: BeatView['options'][number] = {
  option_id: 31,
  approach_id: null,
  label: 'PLACEHOLDER pay it',
  kind: 'branch',
  check_type_name: null,
  base_risk: 0,
  reasons: [],
  rolls_check: false,
  feeds: [],
  check_card: null,
};

const ENDING: ResolvedBeat = {
  instance_id: 7,
  outcome_name: null,
  story_text: 'PLACEHOLDER the coin changes hands.',
  is_terminal: true,
  next_beat: null,
  epilogue: 'PLACEHOLDER the debt is closed.',
  invocation: null,
  check_line: null,
};

function page(results: JournalEntry[]) {
  return { count: results.length, next: null, previous: null, results };
}

/** The journal holds the mission until `end` is called, then reports it over. */
function journalThatEnds(entry: JournalEntry) {
  let over = false;
  vi.mocked(api.listJournal).mockImplementation(async () =>
    page([over ? { ...entry, status: 'resolved' } : entry])
  );
  return () => {
    over = true;
  };
}

function renderTray() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <Provider store={store}>
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <StoryTray roomKey="Warehouse" />
        </MemoryRouter>
      </QueryClientProvider>
    </Provider>
  );
}

async function expectEndingUntilContinue() {
  const user = userEvent.setup();
  expect(await screen.findByTestId('story-ended-7')).toHaveTextContent('The Merchant Debt');
  expect(screen.getByTestId('beat-result')).toHaveTextContent('PLACEHOLDER the debt is closed.');
  expect(screen.queryByRole('button', { name: /Merchant Debt/ })).not.toBeInTheDocument();
  expect(screen.queryByTestId('story-unpaid-7')).not.toBeInTheDocument();

  await user.click(screen.getByRole('button', { name: 'Continue' }));

  expect(screen.queryByTestId('beat-result')).not.toBeInTheDocument();
  expect(screen.getByTestId('story-unpaid-7')).toBeInTheDocument();
}

describe('StoryTray ending', () => {
  it('keeps the closing text after the last step drops the mission', async () => {
    const end = journalThatEnds(ENTRY);
    vi.mocked(api.getBeat).mockResolvedValue({
      instance_id: 7,
      template_name: ENTRY.template_name,
      node_key: 'entry',
      flavor_text: '',
      options: [OPTION],
      is_paused: false,
      track: null,
    });
    vi.mocked(api.resolveBeat).mockImplementation(async () => {
      end();
      return ENDING;
    });
    const user = userEvent.setup();
    renderTray();
    await user.click(await screen.findByRole('button', { name: /Merchant Debt/ }));
    await user.click(await screen.findByRole('button', { name: /pay it/ }));

    await expectEndingUntilContinue();
  });

  it('keeps the closing text after a party pick ends the mission', async () => {
    const end = journalThatEnds({ ...ENTRY, participant_count: 2, is_contract_holder: false });
    vi.mocked(api.getBeat).mockResolvedValue(null);
    vi.mocked(api.getGroupBeat).mockResolvedValue({
      group_beat: {
        instance_id: 7,
        node_key: 'entry',
        flavor_text: '',
        conflict_mode: 'joint',
        phase: 'pick',
        options: [OPTION],
        members: [],
        asks_reader: true,
        support_moves: [],
        declared_supports: [],
        expires_at: null,
        is_paused: false,
        track: null,
      },
      resolved: null,
    });
    vi.mocked(api.submitGroupPick).mockImplementation(async () => {
      end();
      return { group_beat: null, resolved: ENDING };
    });
    const user = userEvent.setup();
    renderTray();
    await user.click(await screen.findByRole('button', { name: /Merchant Debt/ }));
    await user.click(await screen.findByRole('button', { name: /pay it/ }));

    await expectEndingUntilContinue();
  });
});
