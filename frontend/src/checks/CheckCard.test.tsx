import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { CheckCard } from './CheckCard';
import type { CheckCardData } from './types';

function makeCard(overrides: Partial<CheckCardData> = {}): CheckCardData {
  return {
    check_name: '<Check>',
    difficulty_word: '<Word>',
    rank_gap: -1,
    can_kill: false,
    modifiers: [],
    results: [
      {
        success_level: 1,
        name: '<Good>',
        chance_percent: 60,
        can_kill: false,
        outcomes: [{ label: '<Fine>', hidden: false, can_kill: false, weight_percent: 100 }],
      },
      {
        success_level: -1,
        name: '<Bad>',
        chance_percent: 40,
        can_kill: false,
        outcomes: [{ label: '<Secret>', hidden: true, can_kill: false, weight_percent: 100 }],
      },
    ],
    ...overrides,
  };
}

describe('CheckCard', () => {
  it('shows the difficulty word with its signed gap', () => {
    render(<CheckCard card={makeCard()} />);

    const pill = screen.getByTestId('difficulty-word');
    expect(pill).toHaveTextContent('<Word>');
    expect(pill).toHaveTextContent('(−1)');
  });

  it('draws no pill for a contest', () => {
    render(<CheckCard card={makeCard({ difficulty_word: null, rank_gap: null })} />);

    expect(screen.queryByTestId('difficulty-word')).not.toBeInTheDocument();
  });

  it('shows a hidden outcome as a question mark and never its label', () => {
    render(<CheckCard card={makeCard()} />);

    expect(screen.getByText('?')).toBeInTheDocument();
    expect(screen.getByText('? Undiscovered')).toBeInTheDocument();
    expect(screen.queryByText('<Secret>')).not.toBeInTheDocument();
  });

  it('marks a result that can kill', () => {
    const card = makeCard();
    card.results[1].can_kill = true;
    render(<CheckCard card={card} />);

    expect(screen.getByText('Can kill')).toBeInTheDocument();
  });

  it('shows the chances only while the difficulty word has focus', async () => {
    const user = userEvent.setup();
    render(<CheckCard card={makeCard()} />);

    expect(screen.queryByText('60%')).not.toBeInTheDocument();
    await user.tab();
    expect(screen.getByTestId('difficulty-word')).toHaveFocus();
    expect(screen.getByText('60%')).toBeInTheDocument();
    expect(screen.getByText('40%')).toBeInTheDocument();
  });
});
