/**
 * #5603: the sheet names the NPC who teaches the anima ritual, or keeps the create button when
 * the server says no NPC can teach this character.
 */
import { render, screen } from '@testing-library/react';
import { vi } from 'vitest';

const useAnimaRitualChoices = vi.fn();
vi.mock('@/rituals/queries', () => ({
  useAnimaRitualChoices: (...args: unknown[]) => useAnimaRitualChoices(...args),
}));
vi.mock('./AnimaRitualEditDialog', () => ({ AnimaRitualEditDialog: () => null }));

import { FirstAnimaRitual } from './FirstAnimaRitual';

describe('FirstAnimaRitual', () => {
  it('names the teacher and their room in place of the button', () => {
    useAnimaRitualChoices.mockReturnValue({
      isPending: false,
      data: { teacher: { name: 'Magister Orrin', room: 'The Practice Hall' } },
    });
    render(<FirstAnimaRitual characterSheetId={77} />);

    expect(screen.getByText('Magister Orrin teaches this in The Practice Hall.')).toBeVisible();
    expect(screen.queryByTestId('anima-ritual-create-button')).not.toBeInTheDocument();
  });

  it('keeps the button when nobody teaches it, and shows neither while it loads', () => {
    useAnimaRitualChoices.mockReturnValue({ isPending: false, data: { teacher: null } });
    const { rerender, container } = render(<FirstAnimaRitual characterSheetId={77} />);
    expect(screen.getByTestId('anima-ritual-create-button')).toBeEnabled();

    useAnimaRitualChoices.mockReturnValue({ isPending: true, data: undefined });
    rerender(<FirstAnimaRitual characterSheetId={77} />);
    expect(container).toBeEmptyDOMElement();
  });
});
