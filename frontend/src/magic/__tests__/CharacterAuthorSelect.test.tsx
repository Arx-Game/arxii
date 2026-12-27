import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi } from 'vitest';
import { CharacterAuthorSelect } from '../components/CharacterAuthorSelect';
import { makeRosterEntry } from '@/test/utils/accountFixtures';

/** A roster entry whose id is also its character id. */
function entry(id: number, name: string) {
  return makeRosterEntry({ id, name, character_id: id });
}

describe('CharacterAuthorSelect', () => {
  it('renders nothing when the account plays no characters', () => {
    const { container } = render(
      <CharacterAuthorSelect entries={[]} value={null} onChange={vi.fn()} />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('renders nothing for a single-character account (zero-click)', () => {
    const entries = [entry(7, 'Solo')];
    const { container } = render(
      <CharacterAuthorSelect entries={entries} value={7} onChange={vi.fn()} />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('renders a selector with one option per character when the account has >1', () => {
    const entries = [entry(1, 'Alice'), entry(2, 'Bob')];
    render(<CharacterAuthorSelect entries={entries} value={1} onChange={vi.fn()} />);
    // The trigger reflects the selected character's name.
    expect(screen.getByRole('combobox')).toHaveTextContent('Alice');
  });

  it('emits the chosen character_id when a different character is picked', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const entries = [entry(1, 'Alice'), entry(2, 'Bob')];
    render(<CharacterAuthorSelect entries={entries} value={1} onChange={onChange} />);

    await user.click(screen.getByRole('combobox'));
    await user.click(await screen.findByRole('option', { name: 'Bob' }));

    expect(onChange).toHaveBeenCalledWith(2);
  });
});
