import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DifficultyWord } from './DifficultyWord';

const COLOUR_OF_WORD: [string, number | null, string][] = [
  ['Trivial', 5, 'teal'],
  ['Easy', 3, 'teal'],
  ['Normal', 1, 'sky'],
  ['Hard', -1, 'yellow'],
  ['Daunting', -2, 'orange'],
  ['Harrowing', -5, 'red'],
  ['Impossible', -9, 'red'],
];

describe('DifficultyWord colour', () => {
  // Regression for #5373. The colour follows the word, so a word keeps its colour whatever
  // gap a roller reads it at.
  it.each(COLOUR_OF_WORD)('colours %s by the word, not the gap', (word, gap, colour) => {
    render(<DifficultyWord word={word} gap={gap} />);

    expect(screen.getByTestId('difficulty-word').className).toContain(`border-${colour}-`);
  });

  // Regression for #5373.
  it('keeps Daunting orange at a gap that reads as Hard', () => {
    render(<DifficultyWord word="Daunting" gap={-2} />);

    expect(screen.getByTestId('difficulty-word').className).toContain('border-orange-');
  });

  it('falls back to the gap for a word it does not know', () => {
    const { rerender } = render(<DifficultyWord word="<Staff word>" gap={4} />);
    expect(screen.getByTestId('difficulty-word').className).toContain('border-teal-');

    rerender(<DifficultyWord word="<Staff word>" gap={-6} />);
    expect(screen.getByTestId('difficulty-word').className).toContain('border-red-');
  });
});
