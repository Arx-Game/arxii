import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ActionResult } from './ActionResult';
import type { ActionResultData } from '../actionTypes';

describe('ActionResult', () => {
  const baseResult: ActionResultData = {
    interaction_id: 1,
    action_key: 'anima_ritual',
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
  };

  it('shows the action and technique name from the result', () => {
    render(
      <ActionResult
        content="raw"
        result={{ ...baseResult, action_key: 'Intimidate', technique_name: 'Menacing Glare' }}
      />
    );

    expect(screen.getByText('Intimidate')).toBeInTheDocument();
    expect(screen.getByText(/using Menacing Glare/)).toBeInTheDocument();
  });

  it('shows "Show details" button that expands the raw content', async () => {
    const user = userEvent.setup();

    render(<ActionResult content="[Perform] -- Success" result={baseResult} />);

    expect(screen.getByText('Show details')).toBeInTheDocument();
    await user.click(screen.getByText('Show details'));
    expect(screen.getByText('Hide details')).toBeInTheDocument();
    expect(
      screen.getByText('[Perform] -- Success', { selector: '.font-mono' })
    ).toBeInTheDocument();

    await user.click(screen.getByText('Hide details'));
    expect(screen.getByText('Show details')).toBeInTheDocument();
  });

  it('renders anima_recovery panel when present', () => {
    render(
      <ActionResult
        content="[anima_ritual] -- Success"
        result={{
          ...baseResult,
          anima_recovery: { recovered: 3, soulfray_reduced: 2, new_pool: 8 },
        }}
      />
    );

    expect(screen.getByTestId('anima-recovery-panel')).toBeInTheDocument();
    expect(screen.getByText(/recovered 3 anima/i)).toBeInTheDocument();
    expect(screen.getByText(/soulfray lowered by 2/i)).toBeInTheDocument();
    expect(screen.getByText(/anima pool is now 8/i)).toBeInTheDocument();
  });

  it('does not render anima_recovery panel when absent', () => {
    render(<ActionResult content="[anima_ritual] -- Success" result={baseResult} />);

    expect(screen.queryByTestId('anima-recovery-panel')).not.toBeInTheDocument();
  });

  it('renders anima_recovery panel without soulfray text when soulfray_reduced is 0', () => {
    render(
      <ActionResult
        content="[anima_ritual] -- Success"
        result={{
          ...baseResult,
          anima_recovery: { recovered: 5, soulfray_reduced: 0, new_pool: 10 },
        }}
      />
    );

    expect(screen.getByTestId('anima-recovery-panel')).toBeInTheDocument();
    expect(screen.getByText(/recovered 5 anima/i)).toBeInTheDocument();
    expect(screen.queryByText(/soulfray lowered/i)).not.toBeInTheDocument();
  });
  describe('containment panel (#5347)', () => {
    function resultWith(containmentLines: string[]): ActionResultData {
      return {
        interaction_id: 1,
        action_key: 'cast',
        action_resolution: { main_result: { check_outcome: 'Success' } },
        technique_result: {
          confirmed: true,
          anima_spent: 3,
          soulfray_stage: null,
          mishap_label: null,
          containment_lines: containmentLines,
          power_parts: [
            { label: 'Technique', value: 18 },
            { label: 'Pull', value: 4 },
            { label: 'Stoked Cruelty', value: 13 },
          ],
          power_total: 35,
        },
        technique_name: 'Ember Lash',
        check_result: null,
        selected_consequence: null,
        applied_effects: [],
      } as unknown as ActionResultData;
    }

    it('numbers what landed from the surplus under the power rows', () => {
      render(
        <ActionResult
          content=""
          result={resultWith([
            'You pushed the Abyss past the safe margin. You roll to contain it.',
            '2 Devotion in Iron ring turns to Cruelty.',
            'The Abyss adds to your corruption.',
          ])}
        />
      );
      const parts = screen.getAllByTestId('containment-power-part');
      expect(parts.map((part) => part.textContent)).toEqual([
        'Technique18',
        'Pull+4',
        'Stoked Cruelty+13',
      ]);
      expect(screen.getByTestId('containment-power-total')).toHaveTextContent('Power35');
      expect(screen.getByTestId('containment-pushed')).toHaveTextContent('You pushed the Abyss');
      const items = screen.getByTestId('containment-landed').querySelectorAll('li');
      expect(items).toHaveLength(2);
      expect(items[1]).toHaveTextContent('The Abyss adds to your corruption.');
    });

    it('says nothing landed when only the pushed line came back', () => {
      render(
        <ActionResult
          content=""
          result={resultWith([
            'You pushed the Abyss past the safe margin. You roll to contain it.',
          ])}
        />
      );
      expect(screen.getByTestId('containment-nothing-landed')).toBeInTheDocument();
    });

    it('shows no panel for a cast with no containment lines', () => {
      render(<ActionResult content="" result={resultWith([])} />);
      expect(screen.queryByTestId('containment-panel')).not.toBeInTheDocument();
    });
  });
});
