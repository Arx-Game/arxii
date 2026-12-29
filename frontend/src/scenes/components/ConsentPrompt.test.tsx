import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { ActionRequest } from '../actionTypes';

// Mock Radix Select to avoid jsdom portal/pointer-event issues in tests.
vi.mock('@/components/ui/select', () => ({
  Select: ({
    value,
    onValueChange,
    children,
  }: {
    value?: string;
    onValueChange?: (v: string) => void;
    children?: React.ReactNode;
  }) => (
    <select
      value={value}
      onChange={(e) => onValueChange?.(e.target.value)}
      data-testid="mock-resist-select"
    >
      {children}
    </select>
  ),
  SelectTrigger: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  SelectValue: () => null,
  SelectContent: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  SelectItem: ({ value, children }: { value: string; children?: React.ReactNode }) => (
    <option value={value}>{children}</option>
  ),
  SelectLabel: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  SelectSeparator: () => null,
}));

vi.mock('../actionQueries', async (importOriginal) => {
  // Keep the real toastDispositionMessage (it only depends on 'sonner', mocked
  // below) so these tests exercise the shared helper's actual wiring/logic.
  const actual = await importOriginal<typeof import('../actionQueries')>();
  return {
    ...actual,
    fetchPendingRequests: vi.fn(),
    fetchPendingTargets: vi.fn(),
    respondToRequest: vi.fn(),
  };
});

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

import { fetchPendingRequests, fetchPendingTargets, respondToRequest } from '../actionQueries';
import type { PendingActionTarget } from '../actionTypes';
import { ApiError } from '@/lib/errors';
import { ConsentPrompt } from './ConsentPrompt';
import { toast } from 'sonner';

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

const MOCK_REQUEST: ActionRequest = {
  id: 7,
  initiator_persona: 1,
  initiator_name: 'Darth Maul',
  action_key: 'Intimidate',
  action_name: 'Intimidate',
  technique: null,
  technique_name: null,
  created_at: '2026-03-22T12:00:00Z',
  resist_only: false,
  resist_check_name: null,
};

const MOCK_REQUEST_WITH_TECHNIQUE: ActionRequest = {
  id: 8,
  initiator_persona: 2,
  initiator_name: 'Gandalf',
  action_key: 'Enchant',
  action_name: 'Enchant',
  technique: 9,
  technique_name: 'Mind Whisper',
  created_at: '2026-03-22T12:05:00Z',
  resist_only: false,
  resist_check_name: null,
};

describe('ConsentPrompt', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(fetchPendingTargets).mockResolvedValue({ results: [] });
  });

  it('shows nothing when no pending requests', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [] });

    const { container } = render(<ConsentPrompt sceneId="42" />, {
      wrapper: createWrapper(),
    });

    await waitFor(() => {
      expect(fetchPendingRequests).toHaveBeenCalledWith('42');
    });

    // Component returns null when empty
    expect(container.innerHTML).toBe('');
  });

  it('shows prompt when a pending request exists', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('Darth Maul')).toBeInTheDocument();
    });
    expect(screen.getByText('Intimidate')).toBeInTheDocument();
  });

  it('lets the answer buttons wrap inside a narrow feed column', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    const actions = await screen.findByTestId('consent-actions');
    expect(actions).toHaveClass('flex-wrap');
    expect(actions.parentElement).toHaveClass('flex-wrap');
  });

  it('displays initiator name and action name', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('Darth Maul')).toBeInTheDocument();
    });
    expect(screen.getByText('Intimidate')).toBeInTheDocument();
    expect(screen.getByText(/on your character/)).toBeInTheDocument();
  });

  it('displays technique name when present', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [MOCK_REQUEST_WITH_TECHNIQUE],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('Gandalf')).toBeInTheDocument();
    });
    expect(screen.getByText(/Mind Whisper/)).toBeInTheDocument();
  });

  it('names the action by its registry name, never its key (#5363)', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [{ ...MOCK_REQUEST, action_key: 'treat_condition', action_name: 'Treat Condition' }],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    expect(await screen.findByText('Treat Condition')).toBeInTheDocument();
    expect(screen.queryByText(/treat_condition/)).not.toBeInTheDocument();
  });

  it("shows the server's sentence with the initiator's aim where the answer is given (#5381)", async () => {
    const line = 'Sharlotte is trying to seduce Ser Aldric into leaving with her.';
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [
        {
          ...MOCK_REQUEST,
          initiator_name: 'Sharlotte',
          action_key: 'seduce',
          action_name: 'Seduce',
          aim: 'into leaving with her',
          attempt_line: line,
        },
      ],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    expect(await screen.findByTestId('consent-attempt-line')).toHaveTextContent(line);
  });

  it('shows no such sentence for a request with no aim (#5381)', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [{ ...MOCK_REQUEST, aim: '', attempt_line: 'Gandalf is trying to intimidate you.' }],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    expect(await screen.findByText(/on your character/)).toBeInTheDocument();
    expect(screen.queryByTestId('consent-attempt-line')).not.toBeInTheDocument();
  });

  it('asks to take part in their ritual and says what it will do to your fatigue (#5181)', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [
        {
          ...MOCK_REQUEST,
          initiator_name: 'Mara',
          action_key: 'anima_ritual',
          ritual_partner_effect: 'It will add to your fatigue.',
        },
      ],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    expect(
      await screen.findByText(
        /asks you to take part in their ritual\. It will add to your fatigue\./
      )
    ).toBeInTheDocument();
    expect(screen.getByText('Mara')).toBeInTheDocument();
    expect(screen.queryByText(/wants to use/)).not.toBeInTheDocument();
  });

  it('reads the ritual line alone when it does nothing to the partner (#5181)', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [{ ...MOCK_REQUEST, action_key: 'anima_ritual', ritual_partner_effect: '' }],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    const line = await screen.findByText(/asks you to take part in their ritual\./);
    expect(line.textContent).toMatch(/ritual\.$/);
  });

  // Regression for #6081: a patient was asked how hard they resist being treated.
  it('offers no difficulty and no resistance to a treatment', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [
        { ...MOCK_REQUEST, action_key: 'treat_condition', action_name: 'Tend Lingering Ache' },
      ],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    expect(await screen.findByText(/Tend Lingering Ache/)).toBeInTheDocument();
    const answers = within(screen.getByTestId('consent-actions'));
    expect(answers.getAllByRole('button').map((button) => button.textContent)).toEqual([
      'Deny',
      'Deny & block',
      'Accept',
    ]);
    expect(answers.queryByTestId('mock-resist-select')).not.toBeInTheDocument();
  });

  it('Regression for #6058: offers no difficulty and no resistance to a ritual', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [{ ...MOCK_REQUEST, action_key: 'anima_ritual', ritual_partner_effect: '' }],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    const answers = within(await screen.findByTestId('consent-actions'));
    expect(answers.getAllByRole('button').map((button) => button.textContent)).toEqual([
      'Deny',
      'Deny & block',
      'Accept',
    ]);
    expect(answers.queryByRole('combobox')).not.toBeInTheDocument();
  });

  it('clicking Deny calls respondToRequest with accept: false', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('Deny')).toBeInTheDocument();
    });

    await user.click(screen.getByText('Deny'));

    await waitFor(() => {
      expect(respondToRequest).toHaveBeenCalledWith('42', 7, {
        accept: false,
      });
    });
  });

  it('clicking "Deny & block" calls respondToRequest with blacklist_actor: true (#1698)', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    const denyBlock = await screen.findByRole('button', { name: /deny & block/i });
    await user.click(denyBlock);

    await waitFor(() => {
      expect(respondToRequest).toHaveBeenCalledWith('42', 7, {
        accept: false,
        blacklist_actor: true,
      });
    });
  });

  it('clicking Accept (neutral) calls respondToRequest with difficulty: normal', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getAllByText('Accept').length).toBeGreaterThan(0);
    });

    // The first Accept button in the primary card is the neutral one.
    await user.click(screen.getAllByText('Accept')[0]);

    await waitFor(() => {
      expect(respondToRequest).toHaveBeenCalledWith('42', 7, {
        accept: true,
        difficulty: 'normal',
      });
    });
  });

  it('clicking "It works" band calls respondToRequest with difficulty: easy', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('It works')).toBeInTheDocument();
    });

    await user.click(screen.getByText('It works'));

    await waitFor(() => {
      expect(respondToRequest).toHaveBeenCalledWith('42', 7, {
        accept: true,
        difficulty: 'easy',
      });
    });
  });

  it('clicking "Hard but possible" band calls respondToRequest with difficulty: hard', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('Hard but possible')).toBeInTheDocument();
    });

    await user.click(screen.getByText('Hard but possible'));

    await waitFor(() => {
      expect(respondToRequest).toHaveBeenCalledWith('42', 7, {
        accept: true,
        difficulty: 'hard',
      });
    });
  });

  it('clicking "No way" band calls respondToRequest with difficulty: daunting', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('No way')).toBeInTheDocument();
    });

    await user.click(screen.getByText('No way'));

    await waitFor(() => {
      expect(respondToRequest).toHaveBeenCalledWith('42', 7, {
        accept: true,
        difficulty: 'daunting',
      });
    });
  });

  it('shows a risk warning when combat_risk_level is set', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [{ ...MOCK_REQUEST, combat_risk_level: 'lethal' }],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText(/LETHAL/)).toBeInTheDocument();
    });
    expect(screen.getByText(/Accepting puts your character in it/)).toBeInTheDocument();
  });

  it('shows stakes summaries when combat_stakes is set (#1770)', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [
        {
          ...MOCK_REQUEST,
          combat_risk_level: 'high',
          combat_stakes: [
            {
              declared_risk: 'high',
              effective_risk: 'moderate',
              is_ready: true,
              stakes: [
                {
                  id: 1,
                  player_summary: 'The healer NPC may die.',
                  severity: 4,
                  severity_label: 'Dire',
                },
              ],
            },
          ],
        },
      ],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText(/Stakes \(effective risk/)).toBeInTheDocument();
    });
    expect(screen.getByText(/MODERATE/)).toBeInTheDocument();
    expect(screen.getByText(/The healer NPC may die\./)).toBeInTheDocument();
    expect(screen.getByText(/Dire:/)).toBeInTheDocument();
  });

  it('does NOT show stakes when combat_stakes is absent', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [{ ...MOCK_REQUEST, combat_risk_level: 'lethal' }],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('Darth Maul')).toBeInTheDocument();
    });
    expect(screen.queryByText(/Stakes \(effective risk/)).not.toBeInTheDocument();
  });

  it('does NOT show a risk warning when combat_risk_level is null', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [{ ...MOCK_REQUEST, combat_risk_level: null }],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('Darth Maul')).toBeInTheDocument();
    });
    expect(screen.queryByText(/wades your character/i)).not.toBeInTheDocument();
  });

  it('renders multiple pending requests', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({
      results: [MOCK_REQUEST, MOCK_REQUEST_WITH_TECHNIQUE],
    });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('Darth Maul')).toBeInTheDocument();
    });
    expect(screen.getByText('Gandalf')).toBeInTheDocument();
  });
  const MOCK_TARGET: PendingActionTarget = {
    action_target_id: 50,
    action_request_id: 12,
    target_persona_id: 99,
    status: 'pending',
    initiator_persona: 3,
    initiator_name: 'Morgan',
    scene: 42,
    action_key: 'Hex',
    action_name: 'Hex',
    action_template: 1,
    technique: null,
    technique_name: null,
    pose_text: 'Morgan raises a hand.',
    resist_only: false,
    resist_check_name: null,
    created_at: '2026-03-22T12:10:00Z',
  };

  it('renders a pending additional-target prompt', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [] });
    vi.mocked(fetchPendingTargets).mockResolvedValue({ results: [MOCK_TARGET] });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => expect(screen.getByText('Morgan')).toBeInTheDocument());
    expect(screen.getByText('Hex')).toBeInTheDocument();
  });

  it('accepting a target (neutral Accept) calls respondToRequest with target_persona_id and difficulty: normal', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [] });
    vi.mocked(fetchPendingTargets).mockResolvedValue({ results: [MOCK_TARGET] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });
    await waitFor(() => expect(screen.getByText('Accept')).toBeInTheDocument());
    await user.click(screen.getByText('Accept'));

    await waitFor(() =>
      expect(respondToRequest).toHaveBeenCalledWith('42', 12, {
        accept: true,
        difficulty: 'normal',
        target_persona_id: 99,
      })
    );
  });

  it('denying a target calls respondToRequest with accept:false + target_persona_id', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [] });
    vi.mocked(fetchPendingTargets).mockResolvedValue({ results: [MOCK_TARGET] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });
    await waitFor(() => expect(screen.getByText('Deny')).toBeInTheDocument());
    await user.click(screen.getByText('Deny'));

    await waitFor(() =>
      expect(respondToRequest).toHaveBeenCalledWith('42', 12, {
        accept: false,
        target_persona_id: 99,
      })
    );
  });

  it('shows the combat-risk warning on an additional target pulled into a fight', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [] });
    vi.mocked(fetchPendingTargets).mockResolvedValue({
      results: [
        {
          action_target_id: 1,
          action_request_id: 10,
          target_persona_id: 5,
          status: 'pending',
          initiator_persona: 2,
          initiator_name: 'Caster',
          scene: 1,
          action_key: '',
          action_name: '',
          action_template: null,
          technique: 7,
          technique_name: 'Firestorm',
          pose_text: '',
          resist_only: false,
          resist_check_name: null,
          combat_risk_level: 'lethal',
          created_at: '2026-06-20T00:00:00Z',
        },
      ],
    });

    render(<ConsentPrompt sceneId="1" />, { wrapper: createWrapper() });

    expect(await screen.findByText(/LETHAL risk/i)).toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // Resist effort (Task 9 / C4) — active-resistance "dig in" control
  // ---------------------------------------------------------------------------

  it('selecting resist effort then clicking Accept includes resist_effort in payload', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => expect(screen.getAllByText('Accept').length).toBeGreaterThan(0));

    // Select 'high' resistance on the primary card's select.
    const selects = screen.getAllByTestId('mock-resist-select');
    fireEvent.change(selects[0], { target: { value: 'high' } });

    await userEvent.click(screen.getAllByText('Accept')[0]);

    await waitFor(() =>
      expect(respondToRequest).toHaveBeenCalledWith('42', 7, {
        accept: true,
        difficulty: 'normal',
        resist_effort: 'high',
      })
    );
  });

  it('without selecting resist effort, Accept omits resist_effort from payload', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => expect(screen.getAllByText('Accept').length).toBeGreaterThan(0));

    // Do NOT change the select — leave it at empty/no resistance.
    await userEvent.click(screen.getAllByText('Accept')[0]);

    await waitFor(() =>
      expect(respondToRequest).toHaveBeenCalledWith('42', 7, {
        accept: true,
        difficulty: 'normal',
      })
    );
  });

  it('selecting resist effort then clicking a plausibility band includes resist_effort', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => expect(screen.getByText('It works')).toBeInTheDocument());

    const selects = screen.getAllByTestId('mock-resist-select');
    fireEvent.change(selects[0], { target: { value: 'extreme' } });

    await userEvent.click(screen.getByText('It works'));

    await waitFor(() =>
      expect(respondToRequest).toHaveBeenCalledWith('42', 7, {
        accept: true,
        difficulty: 'easy',
        resist_effort: 'extreme',
      })
    );
  });

  it('deny never sends resist_effort even when resist is selected', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => expect(screen.getByText('Deny')).toBeInTheDocument());

    const selects = screen.getAllByTestId('mock-resist-select');
    fireEvent.change(selects[0], { target: { value: 'medium' } });

    await userEvent.click(screen.getByText('Deny'));

    await waitFor(() =>
      expect(respondToRequest).toHaveBeenCalledWith('42', 7, {
        accept: false,
      })
    );
  });

  it('resist effort on additional-target card is included when accepting via band', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [] });
    vi.mocked(fetchPendingTargets).mockResolvedValue({ results: [MOCK_TARGET] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => expect(screen.getByText('Morgan')).toBeInTheDocument());

    const selects = screen.getAllByTestId('mock-resist-select');
    fireEvent.change(selects[0], { target: { value: 'low' } });

    await userEvent.click(screen.getByText('Accept'));

    await waitFor(() =>
      expect(respondToRequest).toHaveBeenCalledWith('42', 12, {
        accept: true,
        difficulty: 'normal',
        resist_effort: 'low',
        target_persona_id: 99,
      })
    );
  });

  it('resist effort on additional-target card omitted when none selected', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [] });
    vi.mocked(fetchPendingTargets).mockResolvedValue({ results: [MOCK_TARGET] });
    vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => expect(screen.getByText('Accept')).toBeInTheDocument());

    // No resist effort selected — default empty.
    await userEvent.click(screen.getByText('Accept'));

    await waitFor(() =>
      expect(respondToRequest).toHaveBeenCalledWith('42', 12, {
        accept: true,
        difficulty: 'normal',
        target_persona_id: 99,
      })
    );
  });

  // ---------------------------------------------------------------------------
  // NPC disposition toast (#2158)
  // ---------------------------------------------------------------------------

  it('toasts the disposition message when the response includes one (#2158)', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({
      status: 'resolved',
      result: {
        interaction_id: 1,
        action_key: 'persuade',
        action_resolution: {
          current_phase: 'resolved',
          main_result: { step_label: 'Roll', check_outcome: 'Success', consequence_id: null },
          gate_results: [],
        },
        technique_result: null,
        technique_name: null,
        check_result: null,
        selected_consequence: null,
        applied_effects: [],
        disposition_message: "Mara's regard for you warms noticeably.",
      },
    });
    const user = userEvent.setup();

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getAllByText('Accept').length).toBeGreaterThan(0);
    });

    await user.click(screen.getAllByText('Accept')[0]);

    await waitFor(() => {
      expect(toast.success).toHaveBeenCalledWith("Mara's regard for you warms noticeably.");
    });
  });

  it('does not toast when disposition_message is absent', async () => {
    vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [MOCK_REQUEST] });
    vi.mocked(respondToRequest).mockResolvedValue({
      status: 'resolved',
      result: {
        interaction_id: 1,
        action_key: 'intimidate',
        action_resolution: {
          current_phase: 'resolved',
          main_result: { step_label: 'Roll', check_outcome: 'Success', consequence_id: null },
          gate_results: [],
        },
        technique_result: null,
        technique_name: null,
        check_result: null,
        selected_consequence: null,
        applied_effects: [],
      },
    });
    const user = userEvent.setup();

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getAllByText('Accept').length).toBeGreaterThan(0);
    });

    await user.click(screen.getAllByText('Accept')[0]);

    await waitFor(() => {
      expect(respondToRequest).toHaveBeenCalled();
    });
    expect(toast.success).not.toHaveBeenCalled();
  });

  it('Regression for #5363: drops a lapsed offer and shows the refusal when answering it fails', async () => {
    vi.mocked(fetchPendingRequests)
      .mockResolvedValueOnce({ results: [MOCK_REQUEST] })
      .mockResolvedValue({ results: [] });
    vi.mocked(respondToRequest).mockRejectedValue(
      new ApiError('That offer has ended.', {
        status: 404,
        detail: 'That offer has ended.',
      })
    );
    const user = userEvent.setup();

    render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getAllByText('Accept').length).toBeGreaterThan(0);
    });
    await user.click(screen.getAllByText('Accept')[0]);

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith('That offer has ended.');
    });
    await waitFor(() => {
      expect(screen.queryByText('Darth Maul')).not.toBeInTheDocument();
    });
  });

  describe('resist-only card (#4418)', () => {
    const RESIST_REQUEST: ActionRequest = {
      ...MOCK_REQUEST,
      id: 11,
      initiator_name: 'Vael',
      action_key: 'Deceive',
      action_name: 'Deceive',
      resist_only: true,
      resist_check_name: 'Read people',
    };

    it('offers no refusal when resist_only', async () => {
      vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [RESIST_REQUEST] });
      render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

      await waitFor(() =>
        expect(screen.getByText('Vael acts against you. Resist?')).toBeInTheDocument()
      );
      expect(screen.getByText('You roll Read people.')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Roll' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Believe Vael' })).toBeInTheDocument();
      expect(screen.queryByText('Deny')).not.toBeInTheDocument();
      expect(screen.queryByText(/Deny & block/)).not.toBeInTheDocument();
      expect(screen.queryByText('It works')).not.toBeInTheDocument();
      expect(screen.queryByText('No way')).not.toBeInTheDocument();
    });

    it('Roll sends the chosen effort', async () => {
      vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [RESIST_REQUEST] });
      vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
      render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

      await waitFor(() => expect(screen.getByRole('button', { name: 'Roll' })).toBeInTheDocument());
      fireEvent.change(screen.getByTestId('mock-resist-select'), { target: { value: 'high' } });
      await userEvent.click(screen.getByRole('button', { name: 'Roll' }));

      await waitFor(() =>
        expect(respondToRequest).toHaveBeenCalledWith('42', 11, {
          accept: true,
          resist_effort: 'high',
        })
      );
    });

    it('Believe accepts at low effort', async () => {
      vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [RESIST_REQUEST] });
      vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
      render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

      await waitFor(() =>
        expect(screen.getByRole('button', { name: 'Believe Vael' })).toBeInTheDocument()
      );
      await userEvent.click(screen.getByRole('button', { name: 'Believe Vael' }));

      await waitFor(() =>
        expect(respondToRequest).toHaveBeenCalledWith('42', 11, {
          accept: true,
          resist_effort: 'low',
        })
      );
    });

    it('extra-target resist card has no refusal and Roll sends the chosen effort', async () => {
      vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [] });
      vi.mocked(fetchPendingTargets).mockResolvedValue({
        results: [
          {
            action_target_id: 51,
            action_request_id: 13,
            target_persona_id: 99,
            status: 'pending',
            initiator_persona: 3,
            initiator_name: 'Vael',
            scene: 42,
            action_key: 'Deceive',
            action_name: 'Deceive',
            action_template: 1,
            technique: null,
            technique_name: null,
            pose_text: 'Vael smiles.',
            resist_only: true,
            resist_check_name: 'Read people',
            created_at: '2026-03-22T12:10:00Z',
          },
        ],
      });
      vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
      render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

      await waitFor(() => expect(screen.getByRole('button', { name: 'Roll' })).toBeInTheDocument());
      expect(screen.queryByText('Deny')).not.toBeInTheDocument();
      expect(screen.queryByText(/Deny & block/)).not.toBeInTheDocument();
      fireEvent.change(screen.getByTestId('mock-resist-select'), { target: { value: 'high' } });
      await userEvent.click(screen.getByRole('button', { name: 'Roll' }));

      await waitFor(() =>
        expect(respondToRequest).toHaveBeenCalledWith('42', 13, {
          accept: true,
          resist_effort: 'high',
          target_persona_id: 99,
        })
      );
    });

    it('extra-target Believe accepts at low effort for that target', async () => {
      vi.mocked(fetchPendingRequests).mockResolvedValue({ results: [] });
      vi.mocked(fetchPendingTargets).mockResolvedValue({
        results: [{ ...MOCK_TARGET, initiator_name: 'Vael', resist_only: true }],
      });
      vi.mocked(respondToRequest).mockResolvedValue({ status: 'resolved' });
      render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });

      await waitFor(() =>
        expect(screen.getByRole('button', { name: 'Believe Vael' })).toBeInTheDocument()
      );
      await userEvent.click(screen.getByRole('button', { name: 'Believe Vael' }));

      await waitFor(() =>
        expect(respondToRequest).toHaveBeenCalledWith('42', 12, {
          accept: true,
          resist_effort: 'low',
          target_persona_id: 99,
        })
      );
    });

    it('keeps Allow/Refuse for a request that is not resist_only', async () => {
      vi.mocked(fetchPendingRequests).mockResolvedValue({
        results: [MOCK_REQUEST],
      });
      render(<ConsentPrompt sceneId="42" />, { wrapper: createWrapper() });
      await waitFor(() => expect(screen.getByText('Deny')).toBeInTheDocument());
    });
  });
});
