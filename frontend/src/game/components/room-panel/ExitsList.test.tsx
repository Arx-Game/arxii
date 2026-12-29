import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { ExitsList } from './ExitsList';

const exit = { dbref: '#314', name: 'North gate', thumbnail_url: null };

describe('ExitsList', () => {
  it('keeps the original left-click travel callback on the target-menu trigger', () => {
    const onExit = vi.fn();
    renderWithProviders(
      <ExitsList exits={[exit]} onExit={onExit} partition="account-6" actorId={42} />
    );

    fireEvent.click(screen.getByRole('button', { name: 'North gate' }));
    expect(onExit).toHaveBeenCalledWith(exit);
  });

  it('marks the exit the directions take next (#6062)', () => {
    const lane = { dbref: '#315', name: 'Lane', thumbnail_url: null };
    renderWithProviders(
      <ExitsList
        exits={[exit, lane]}
        onExit={vi.fn()}
        partition="account-6"
        actorId={42}
        nextExitId={315}
      />
    );
    expect(screen.getByRole('button', { name: 'Lane' })).toHaveAttribute(
      'title',
      'Next on your way'
    );
    expect(screen.getByRole('button', { name: 'North gate' })).not.toHaveAttribute('title');
  });

  it('keeps the existing empty-exits message', () => {
    renderWithProviders(
      <ExitsList exits={[]} onExit={vi.fn()} partition="account-6" actorId={42} />
    );
    expect(screen.getByText('No obvious exits.')).toBeInTheDocument();
  });
});
