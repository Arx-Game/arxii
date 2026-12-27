import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { CheckCard } from './CheckCard';
import type { CheckCardData } from './types';
import { makeCheckCard } from '@/test/utils/checkFixtures';

function labelledCard(overrides: Partial<CheckCardData> = {}): CheckCardData {
  return makeCheckCard({
    check_name: '<Check>',
    difficulty_word: '<Word>',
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
  });
}

describe('CheckCard', () => {
  it('shows the difficulty word with its signed gap', () => {
    render(<CheckCard card={labelledCard()} />);

    const pill = screen.getByTestId('difficulty-word');
    expect(pill).toHaveTextContent('<Word>');
    expect(pill).toHaveTextContent('(−1)');
  });

  it('draws no pill for a contest', () => {
    render(<CheckCard card={labelledCard({ difficulty_word: null, rank_gap: null })} />);

    expect(screen.queryByTestId('difficulty-word')).not.toBeInTheDocument();
  });

  it('shows a hidden outcome as a question mark and never its label', () => {
    render(<CheckCard card={labelledCard()} />);

    expect(screen.getByText('?')).toBeInTheDocument();
    expect(screen.getByText('? Undiscovered')).toBeInTheDocument();
    expect(screen.queryByText('<Secret>')).not.toBeInTheDocument();
  });

  it('marks a result that can kill', () => {
    const card = labelledCard();
    card.results[1].can_kill = true;
    render(<CheckCard card={card} />);

    expect(screen.getByText('Can kill')).toBeInTheDocument();
  });

  it('shows the chances only while the difficulty word has focus', async () => {
    const user = userEvent.setup();
    render(<CheckCard card={labelledCard()} />);

    expect(screen.queryByText('60%')).not.toBeInTheDocument();
    await user.tab();
    expect(screen.getByTestId('difficulty-word')).toHaveFocus();
    expect(screen.getByText('60%')).toBeInTheDocument();
    expect(screen.getByText('40%')).toBeInTheDocument();
  });

  it('keeps each result dot in one box with its label so a narrow row cannot split them', async () => {
    const user = userEvent.setup();
    const card = labelledCard();
    card.results[1].can_kill = true;
    render(<CheckCard card={card} />);
    await user.tab();

    const dots = screen.getAllByTestId('result-dot');
    expect(dots).toHaveLength(2);
    dots.forEach((dot, index) => {
      const row = dot.parentElement?.parentElement;
      const box = dot.parentElement;
      // The row wraps its direct children onto new lines; the dot is not one of them.
      expect(box).not.toBe(row);
      expect(box).toHaveTextContent(card.results[index].name);
      // The box shrinks to the row's width, so the label wraps inside it.
      expect(box).toHaveClass('max-w-full');
      expect(box?.lastElementChild).toHaveClass('min-w-0');
    });
    expect(dots[1].parentElement).toHaveTextContent('40%');
    expect(dots[1].parentElement).toHaveTextContent('Can kill');
  });
});
