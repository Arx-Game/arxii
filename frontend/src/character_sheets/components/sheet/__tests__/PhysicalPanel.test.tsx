/**
 * PhysicalPanel (#5403): a line look reads as unknown reads the same on the sheet.
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { CharacterSheetPayload } from '@/character_sheets/api';
import { PhysicalPanel } from '../PhysicalPanel';
import { makeCharacterSheet } from '@/test/utils/characterSheetFixtures';

const sheet = makeCharacterSheet({
  identity: {} as CharacterSheetPayload['identity'],
  appearance: {
    height_inches: null,
    height_band: null,
    build: null,
    description: '',
    form_traits: [{ trait: 'Hair Color', value: 'Brown', pattern: '', colors: [], eye: false }],
    striking_features: [],
    unknown_lines: [
      { key: 'height', label: 'Height', value: '???' },
      { key: 'trait:7', label: 'Eyes', value: '???' },
    ],
  },
  natural_weapons: [],
});

describe('PhysicalPanel', () => {
  // Regression for #5403.
  it('reads the question marks on an unfilled height and eyes line', () => {
    render(<PhysicalPanel sheet={sheet} vitals={null} isPrivileged={false} worn={[]} />);
    const row = (label: string) => screen.getByText(label, { selector: 'dt' }).nextElementSibling;
    expect(row('Height')).toHaveTextContent('???');
    expect(row('Eyes')).toHaveTextContent('???');
    expect(row('Hair Color')).toHaveTextContent('Brown');
    // A plain pick sends no colors, so nothing is drawn beside the words.
    expect(screen.queryByTestId('coloring')).toBeNull();
  });

  it('draws a customized coloring after its words (#5611)', () => {
    const streaked = makeCharacterSheet({
      ...sheet,
      appearance: {
        ...sheet.appearance,
        form_traits: [
          {
            trait: 'Hair Color',
            value: 'Auburn, deep, with light blonde streaks',
            pattern: 'streaks',
            colors: ['#5c2618', '#e3cb8f'],
            eye: false,
          },
        ],
      },
    });
    render(<PhysicalPanel sheet={streaked} vitals={null} isPrivileged={false} worn={[]} />);
    const value = screen.getByText('Hair Color', { selector: 'dt' }).nextElementSibling;
    expect(value).toHaveTextContent('Auburn, deep, with light blonde streaks');
    const disc = screen.getByTestId('coloring').querySelector('.rounded-full') as HTMLElement;
    // Stripes of the two colors the server sent.
    expect(disc.style.background).toContain('repeating-linear-gradient');
    expect(disc.style.background).toContain('rgb(92, 38, 24)');
    expect(disc.style.background).toContain('rgb(227, 203, 143)');
  });
});
