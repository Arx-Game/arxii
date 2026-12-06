/**
 * GuidelinesBand tests (#5381): the band holds the enemy's public line and the
 * Introductions. The goals have a section of their own on the sheet and are not here.
 */

import { render, screen } from '@testing-library/react';
import type { CharacterSheetActorSheet } from '@/character_sheets/api';
import { GuidelinesBand } from '../GuidelinesBand';

const block: CharacterSheetActorSheet = {
  enemy_public_line: 'The Rouault want her ruined.',
  enemy: null,
  introductions: [
    {
      id: 4,
      kind: 'whispers',
      title: 'Whispers',
      body: 'They say she never lost a wager she meant to win.',
      created_at: '2026-12-01T00:00:00Z',
    },
  ],
};

describe('GuidelinesBand', () => {
  it("prints the enemy's public line and each Introduction", () => {
    render(<GuidelinesBand block={block} />);
    expect(screen.getByText('Guidelines')).toBeInTheDocument();
    expect(screen.getByText('The Rouault want her ruined.')).toBeInTheDocument();
    expect(screen.getByText('Whispers')).toBeInTheDocument();
    expect(
      screen.getByText('They say she never lost a wager she meant to win.')
    ).toBeInTheDocument();
  });

  it('holds no list of goals', () => {
    render(<GuidelinesBand block={block} />);
    expect(screen.queryByRole('list')).not.toBeInTheDocument();
  });
});
