/**
 * The chips of a tagged roll (#5381 rulings 27 and 42). The page draws what the server sent
 * this viewer and nothing else: the three payloads below are the three kinds of reader the
 * approved demo shows (`world/quirks/readers.py` decides which a viewer gets).
 */

import { render, screen } from '@testing-library/react';
import type { CheckContextPayload } from '../types';
import { CheckContextChips } from './CheckContextChips';

const OWN_PLAYER: CheckContextPayload = {
  tagged_check_id: 91,
  tags: [
    { entry_kind: 'goal', id: 3, name: 'Win the summer tourney' },
    { entry_kind: 'struggle', id: 13, name: 'Taking the bait' },
  ],
  reverie_spent: true,
};

describe('CheckContextChips', () => {
  it('names each entry by its kind and shows that a reverie was spent', () => {
    render(<CheckContextChips context={OWN_PLAYER} />);

    expect(screen.getByTestId('check-context-tag-goal')).toHaveTextContent(
      'Goal: Win the summer tourney'
    );
    expect(screen.getByTestId('check-context-tag-struggle')).toHaveTextContent(
      'Struggle: Taking the bait'
    );
    expect(screen.getByTestId('check-context-reverie-spent')).toHaveTextContent('Reverie');
  });

  it('names a like as a like', () => {
    render(
      <CheckContextChips
        context={{
          tagged_check_id: null,
          tags: [{ entry_kind: 'like', id: 11, name: 'Risking herself' }],
          reverie_spent: false,
        }}
      />
    );

    expect(screen.getByTestId('check-context-tag-like')).toHaveTextContent('Like: Risking herself');
    expect(screen.queryByTestId('check-context-reverie-spent')).not.toBeInTheDocument();
  });

  it("shows the scene's GM the reverie alone, as the server sent it", () => {
    render(
      <CheckContextChips context={{ tagged_check_id: null, tags: [], reverie_spent: true }} />
    );

    expect(screen.getByTestId('check-context-reverie-spent')).toBeInTheDocument();
    expect(screen.queryByText(/Goal:|Like:|Struggle:/)).not.toBeInTheDocument();
  });

  it('draws nothing for a viewer the server sent nothing to', () => {
    const { container, rerender } = render(<CheckContextChips context={null} />);
    expect(container).toBeEmptyDOMElement();

    // A live frame carries no field at all.
    rerender(<CheckContextChips context={undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});
