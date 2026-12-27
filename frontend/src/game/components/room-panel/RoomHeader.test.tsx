import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import type { SceneSummary } from '@/hooks/types';
import { makeSceneSummary } from '@/test/utils/sceneFixtures';
import { RoomHeader } from './RoomHeader';

const SCENE = makeSceneSummary({ id: 7, name: 'The Hall' });

function renderHeader(props: { hasActiveEncounter?: boolean; hasActiveBattle?: boolean } = {}) {
  return render(
    <MemoryRouter>
      <RoomHeader
        name="The Hall"
        scene={SCENE}
        onStartScene={vi.fn()}
        onEndScene={vi.fn()}
        isStartPending={false}
        isEndPending={false}
        {...props}
      />
    </MemoryRouter>
  );
}

describe('RoomHeader combat/battle badges', () => {
  it('shows a plain, non-interactive In Combat badge (#3761 — banner/nav-icon own reachability now)', () => {
    renderHeader({ hasActiveEncounter: true });

    const badge = screen.getByTestId('room-header-combat-badge');
    expect(badge).toHaveTextContent('In Combat');
    expect(badge.closest('a')).toBeNull();
  });

  it('shows a Battle badge linking to the battle map when hasActiveBattle is true', () => {
    renderHeader({ hasActiveBattle: true });

    const badge = screen.getByTestId('room-header-battle-badge');
    expect(badge).toHaveTextContent('Battle');
    expect(badge.closest('a')).toHaveAttribute('href', '/scenes/7/battle');
  });

  it('shows both badges together when both are active', () => {
    renderHeader({ hasActiveEncounter: true, hasActiveBattle: true });

    expect(screen.getByTestId('room-header-combat-badge')).toBeInTheDocument();
    expect(screen.getByTestId('room-header-battle-badge')).toBeInTheDocument();
  });

  it('shows neither badge by default', () => {
    renderHeader();

    expect(screen.queryByTestId('room-header-combat-badge')).not.toBeInTheDocument();
    expect(screen.queryByTestId('room-header-battle-badge')).not.toBeInTheDocument();
  });
});

describe('who sees the End button (#5778)', () => {
  function renderScene(scene: Partial<SceneSummary> & { is_owner?: boolean }) {
    render(
      <MemoryRouter>
        <RoomHeader
          name="The Hall"
          scene={{ ...SCENE, ...scene }}
          onStartScene={vi.fn()}
          onEndScene={vi.fn()}
          isStartPending={false}
          isEndPending={false}
        />
      </MemoryRouter>
    );
    return screen.queryByRole('button', { name: 'End' });
  }

  it('shows it to a GM who does not own the scene', () => {
    expect(renderScene({ is_owner: false, viewer_can_gm: true })).toBeInTheDocument();
  });

  it('reads the server\u2019s flag and works nothing out from the owner', () => {
    expect(renderScene({ is_owner: true, viewer_can_gm: false })).toBeNull();
  });
});
