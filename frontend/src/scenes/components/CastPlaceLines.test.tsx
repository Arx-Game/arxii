/**
 * The cast card's place lines (#3771): each is drawn in the card style the server gives it.
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { CastResultPayload } from '../actionTypes';
import { CastPlaceLines } from './CastSpendLine';

const result = {
  technique_result: {
    place_lines: [
      { text: 'Resist: Failure', card_style: 'plain' },
      { text: 'Abyssal magic has infected your working.', card_style: 'strong' },
      { text: 'Your cast is stronger: +6 power.', card_style: 'gain' },
      { text: 'You gain 4 corruption.', card_style: 'harm' },
      { text: 'Pulled Instincts is unchanged.', card_style: 'plain' },
      { text: 'Mental fatigue +3.', card_style: 'muted' },
    ],
  },
} as unknown as CastResultPayload;

describe('CastPlaceLines (#3771)', () => {
  // Regression for #3771. The card coloured lines the approved demo draws plain, bold or grey.
  it.each([
    ['Abyssal magic has infected your working.', 'font-semibold'],
    ['Your cast is stronger: +6 power.', 'font-semibold text-emerald-600 dark:text-emerald-400'],
    ['You gain 4 corruption.', 'font-semibold text-red-600 dark:text-red-400'],
    ['Mental fatigue +3.', 'text-muted-foreground'],
  ])('draws "%s" in its card style', (text, classes) => {
    render(<CastPlaceLines result={result} techniqueName="Briar Snare" />);

    expect(screen.getByText(text).className).toBe(classes);
  });

  it('draws a plain line with no style of its own', () => {
    render(<CastPlaceLines result={result} techniqueName="Briar Snare" />);

    expect(screen.getByText('Pulled Instincts is unchanged.')).not.toHaveAttribute('class');
    expect(screen.getByText('Resist: Failure')).toBeInTheDocument();
  });
});
