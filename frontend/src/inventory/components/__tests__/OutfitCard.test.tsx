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
          game_object_id: i + 1000,
          template: {
            id: i + 100,
            name: `Item ${i}`,
            weight: '1.00',
            size: 1,
            value: 0,
            is_container: false,
            is_stackable: false,
            is_consumable: false,
            is_craftable: true,
            image_url: '',
          },
          display_name: `Item ${i}`,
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

  it('renders without crashing when no callbacks are provided', () => {
    const slots = [makeSlot(1, makeItemInstance({ display_name: 'Tunic' }))];
    render(<OutfitCard outfit={makeOutfit({ character_sheet: 1, slots: slots })} />);
    expect(screen.getByText('Court Attire')).toBeInTheDocument();
  });
});
