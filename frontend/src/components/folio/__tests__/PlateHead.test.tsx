/**
 * PlateHead (#3412 folio primitive): the label strip of a plate, in the shared
 * `.section-label` style. `as` lets a caller pick real heading semantics without changing
 * the look.
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { PlateHead } from '../PlateHead';

describe('PlateHead', () => {
  it('renders as a plain element by default, in the shared label style', () => {
    render(<PlateHead>Your Characters</PlateHead>);

    const el = screen.getByText('Your Characters');
    expect(el.tagName).toBe('DIV');
    expect(el).toHaveClass('section-label');
  });

  it('renders as the given element when `as` is set, keeping the same style', () => {
    render(<PlateHead as="h2">Tidings</PlateHead>);

    expect(screen.getByRole('heading', { level: 2, name: 'Tidings' })).toHaveClass('section-label');
  });
});
