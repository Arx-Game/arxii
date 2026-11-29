/**
 * The cast card's place lines (#3771): each is drawn in the tone the server gives it.
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { CastResultPayload } from '../actionTypes';
import { CastPlaceLines } from './CastSpendLine';

const result = {
  technique_result: {
    place_lines: [
      { text: 'Resist: Failure', tone: '' },
      { text: 'Your cast is stronger: +6 power.', tone: 'good' },
      { text: 'You gain 4 corruption.', tone: 'bad' },
      { text: 'The place weakens this cast.', tone: '' },
    ],
  },
} as unknown as CastResultPayload;

describe('CastPlaceLines (#3771)', () => {
  // Regression for #3771. The card drew every line plain, added power and corruption alike.
  it.each([
    ['Your cast is stronger: +6 power.', ['font-semibold', 'text-emerald-600']],
    ['You gain 4 corruption.', ['font-semibold', 'text-red-600']],
  ])('draws "%s" bold in its tone', (text, classes) => {
    render(<CastPlaceLines result={result} techniqueName="Briar Snare" />);

    expect(screen.getByText(text)).toHaveClass(...classes);
  });

  it('draws a line with no tone plain', () => {
    render(<CastPlaceLines result={result} techniqueName="Briar Snare" />);

    expect(screen.getByText('The place weakens this cast.')).not.toHaveAttribute('class');
    expect(screen.getByText('Resist: Failure')).toBeInTheDocument();
  });
});
