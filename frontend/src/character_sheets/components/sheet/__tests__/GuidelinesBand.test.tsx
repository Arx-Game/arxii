/**
 * GuidelinesBand tests (#5381): a goal reads its title and its description.
 */

import { render, screen, within } from '@testing-library/react';
import type { CharacterSheetActorSheet, CharacterSheetGoal } from '@/character_sheets/api';
import { GuidelinesBand } from '../GuidelinesBand';

const block: CharacterSheetActorSheet = {
  enemy_public_line: '',
  enemy: null,
  introductions: [],
};

const goals: CharacterSheetGoal[] = [
  {
    id: 11,
    title: 'Win the summer tourney',
    description: 'Before the court leaves for the coast.',
    ordinal: 1,
    points: 10,
    status: 'active',
  },
  {
    id: 12,
    title: 'Pay the debt',
    description: '',
    ordinal: 3,
    points: 6,
    status: 'completed',
  },
  {
    id: 13,
    title: 'Outshine her mother',
    description: '',
    ordinal: 4,
    points: 5,
    status: 'active',
  },
];

describe('GuidelinesBand goals', () => {
  it('prints a goal as its title, then its description', () => {
    render(<GuidelinesBand block={block} goals={goals} />);
    const item = screen.getByText('Win the summer tourney').closest('li')!;
    expect(within(item).getByText('Before the court leaves for the coast.')).toBeInTheDocument();
    expect(screen.getByText('Outshine her mother')).toBeInTheDocument();
  });

  it("keeps a goal under the number the player's list gives it", () => {
    render(<GuidelinesBand block={block} goals={goals} />);
    // A removed goal leaves a gap, and the goal is still named by its own number.
    expect(screen.getByText('Pay the debt').closest('li')).toHaveAttribute('value', '3');
  });

  it('lists every goal in one numbered list', () => {
    render(<GuidelinesBand block={block} goals={goals} />);
    expect(screen.getAllByRole('list')).toHaveLength(1);
    expect(screen.getAllByRole('listitem').map((item) => item.getAttribute('value'))).toEqual([
      '1',
      '3',
      '4',
    ]);
  });

  it('marks the status of a goal that is no longer active, and no other', () => {
    render(<GuidelinesBand block={block} goals={goals} />);
    expect(screen.getByText('Pay the debt').closest('li')).toHaveTextContent('Completed');
    expect(screen.getByText('Win the summer tourney').closest('li')).not.toHaveTextContent(
      'Active'
    );
  });
});
