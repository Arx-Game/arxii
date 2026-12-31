/**
 * OutfitCard component tests.
 */

import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { OutfitCard } from '../OutfitCard';
import type { ItemInstance, OutfitSlot } from '../../types';
import { makeItemInstance, makeOutfit } from '@/test/utils/itemFixtures';

function makeSlot(id: number, item: ItemInstance): OutfitSlot {
  return {
    id,
    outfit: 1,
    item_instance: item,
    body_region: 'torso',
    equipment_layer: 'base',
  };
}

describe('OutfitCard', () => {
  it('renders the outfit name', () => {
    render(<OutfitCard outfit={makeOutfit({ character_sheet: 1 })} />);
    expect(screen.getByText('Court Attire')).toBeInTheDocument();
  });

  it('renders item thumbnails (max 5 visible) with +N overflow chip', () => {
    const slots = [1, 2, 3, 4, 5, 6, 7, 8].map((i) =>
      makeSlot(
        i,
        makeItemInstance({
          id: i,
          display_name: `Item ${i}`,
          display_description: 'A simple piece.',
        })
      )
    );
    const { container } = render(
      <OutfitCard outfit={makeOutfit({ character_sheet: 1, slots: slots })} />
    );
    const thumbs = container.querySelectorAll('[data-outfit-thumb]');
    expect(thumbs.length).toBe(5);
    expect(screen.getByText('+3')).toBeInTheDocument();
  });

  it('shows an empty hint if the outfit has no slots', () => {
    render(<OutfitCard outfit={makeOutfit({ character_sheet: 1 })} />);
    expect(screen.getByText(/no items/i)).toBeInTheDocument();
  });

  it('fires onWear when the Wear button is clicked', () => {
    const onWear = vi.fn();
    render(<OutfitCard outfit={makeOutfit({ character_sheet: 1 })} onWear={onWear} />);
    fireEvent.click(screen.getByRole('button', { name: /^wear$/i }));
    expect(onWear).toHaveBeenCalledWith(1);
  });

  it('fires onEdit when the Edit button is clicked', () => {
    const onEdit = vi.fn();
    render(<OutfitCard outfit={makeOutfit({ character_sheet: 1 })} onEdit={onEdit} />);
    fireEvent.click(screen.getByRole('button', { name: /^edit$/i }));
    expect(onEdit).toHaveBeenCalledWith(1);
  });

  it('opens the kebab menu and fires onDelete', async () => {
    const onDelete = vi.fn();
    const user = userEvent.setup();
    render(<OutfitCard outfit={makeOutfit({ character_sheet: 1 })} onDelete={onDelete} />);
    await user.click(screen.getByRole('button', { name: /more options/i }));
    await user.click(await screen.findByRole('menuitem', { name: /delete/i }));
    expect(onDelete).toHaveBeenCalledWith(1);
  });

  it.each([
    ['Showcase', false, true],
    ['Stop showcasing', true, false],
  ])('chooses %s from the menu', async (name, is_showcased, on) => {
    const onShowcase = vi.fn();
    const user = userEvent.setup();
    render(<OutfitCard outfit={makeOutfit({ is_showcased })} onShowcase={onShowcase} />);
    await user.click(screen.getByRole('button', { name: /more options/i }));
    await user.click(await screen.findByRole('menuitem', { name }));
    expect(onShowcase).toHaveBeenCalledWith(1, on);
  });

  it('lists the strongest of each accent, the symbols and the threads', () => {
    const accent = (level: number, adverb: string) => ({
      target: 1,
      name: 'menace',
      adjective: 'menacing',
      level,
      adverb,
    });
    render(
      <OutfitCard
        outfit={makeOutfit({
          last_showcased: 'Ending 12 (12/12/1000)',
          symbols: ['Raven', 'Rose'],
          threads: [{ id: 3, name: "Night's Wing", level: 12 }],
          slots: [
            makeSlot(1, makeItemInstance({ id: 1, accents: [accent(1, 'slightly')] })),
            makeSlot(2, makeItemInstance({ id: 2, accents: [accent(2, 'quite')] })),
          ],
        })}
      />
    );
    expect(screen.getByText('quite menacing')).toBeInTheDocument();
    expect(screen.queryByText('slightly menacing')).not.toBeInTheDocument();
    expect(screen.getByText('Raven')).toBeInTheDocument();
    expect(screen.getByText('Rose')).toBeInTheDocument();
    expect(screen.getByText("Night's Wing 12")).toBeInTheDocument();
    expect(screen.getByText('Last showcased Ending 12 (12/12/1000)')).toBeInTheDocument();
  });

  it('renders without crashing when no callbacks are provided', () => {
    const slots = [
      makeSlot(
        1,
        makeItemInstance({ display_name: 'Tunic', display_description: 'A simple piece.' })
      ),
    ];
    render(<OutfitCard outfit={makeOutfit({ character_sheet: 1, slots: slots })} />);
    expect(screen.getByText('Court Attire')).toBeInTheDocument();
  });
});
