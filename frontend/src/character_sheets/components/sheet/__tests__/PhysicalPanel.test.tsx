/**
 * PhysicalPanel (#5403): a line look reads as unknown reads the same on the sheet.
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { CharacterSheetPayload } from '@/character_sheets/api';
import { PhysicalPanel } from '../PhysicalPanel';

const sheet = {
  identity: {},
  appearance: {
    height_inches: null,
    height_band: null,
    build: null,
    description: '',
    form_traits: [{ trait: 'Hair Color', value: 'Brown' }],
    striking_features: [],
    unknown_lines: [
      { key: 'height', label: 'Height', value: '???' },
      { key: 'trait:7', label: 'Eyes', value: '???' },
    ],
  },
  natural_weapons: [],
} as unknown as CharacterSheetPayload;

describe('PhysicalPanel', () => {
  // Regression for #5403.
  it('reads the question marks on an unfilled height and eyes line', () => {
    render(<PhysicalPanel sheet={sheet} vitals={null} isPrivileged={false} worn={[]} />);
    const row = (label: string) => screen.getByText(label, { selector: 'dt' }).nextElementSibling;
    expect(row('Height')).toHaveTextContent('???');
    expect(row('Eyes')).toHaveTextContent('???');
    expect(row('Hair Color')).toHaveTextContent('Brown');
  });
});
