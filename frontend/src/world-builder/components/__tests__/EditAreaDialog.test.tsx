import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import {
  makeWorldBuilderArea,
  makeWorldBuilderAreaManager,
} from '@/test/utils/worldBuilderFixtures';
import { EditAreaDialog } from '../EditAreaDialog';

const CITIES = [
  { id: 1, name: 'Harbor City' },
  { id: 7, name: 'The Isle' },
];

function show(area = {}, cities = CITIES) {
  const runAction = vi.fn();
  renderWithProviders(
    <EditAreaDialog
      area={makeWorldBuilderArea({ id: 7, name: 'The Isle', ...area })}
      catalogs={{ ...makeWorldBuilderAreaManager({}).catalogs, cities }}
      open
      onOpenChange={vi.fn()}
      runAction={runAction}
    />
  );
  return runAction;
}

describe('the city whose map a place is drawn on (#6062)', () => {
  it('is picked among the other cities', async () => {
    const runAction = show();
    await userEvent.click(screen.getByLabelText('Drawn on map of'));
    await userEvent.click(await screen.findByRole('option', { name: 'Harbor City' }));
    await userEvent.click(screen.getByTestId('edit-area-submit'));
    expect(runAction).toHaveBeenCalledWith(
      'edit_area',
      expect.objectContaining({ area_id: 7, drawn_with_id: 1 })
    );
  });

  it('is cleared by picking the place itself', async () => {
    const runAction = show({ drawn_with: 1 });
    await userEvent.click(screen.getByLabelText('Drawn on map of'));
    await userEvent.click(await screen.findByRole('option', { name: 'The Isle' }));
    await userEvent.click(screen.getByTestId('edit-area-submit'));
    expect(runAction.mock.calls[0][1].drawn_with_id).toBe(0);
  });

  it('is not sent when nothing changed, and not offered to a part of a city', async () => {
    const runAction = show({ drawn_with: 1 }, [CITIES[0]]);
    expect(screen.queryByLabelText('Drawn on map of')).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId('edit-area-submit'));
    expect(runAction.mock.calls[0][1].drawn_with_id).toBeUndefined();
  });
});
