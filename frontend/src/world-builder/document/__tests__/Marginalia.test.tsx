import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import type { WorldBuilderComfort, WorldBuilderExitDetail } from '../../types';
import { Marginalia } from '../Marginalia';
import { makeWorldBuilderRoom } from '@/test/utils/worldBuilderFixtures';

const COMFORT: WorldBuilderComfort = { level: 2, points: 2, amenity: 0, axes: [] };

const EXIT: WorldBuilderExitDetail = {
  id: 10,
  name: 'north',
  to_room_id: 200,
  kind: 'door',
  is_open: true,
  search_level: null,
  aliases: ['n'],
  one_way: false,
  to_room_name: 'The Kitchen',
  can_open: true,
};

function renderMarginalia(overrides: Partial<Parameters<typeof Marginalia>[0]> = {}) {
  const onOpenExit = vi.fn();
  const onAddExit = vi.fn();
  const onOpenArt = vi.fn();
  const onOpenDoor = vi.fn();
  renderWithProviders(
    <Marginalia
      room={makeWorldBuilderRoom()}
      exits={[EXIT]}
      comfort={COMFORT}
      cluesCount={0}
      clueTriggersCount={0}
      onOpenExit={onOpenExit}
      onAddExit={onAddExit}
      onOpenArt={onOpenArt}
      onOpenDoor={onOpenDoor}
      resonances={[]}
      dominantAffinity={null}
      {...overrides}
    />
  );
  return { onOpenExit, onAddExit, onOpenArt, onOpenDoor };
}

describe('Marginalia', () => {
  it('renders every exit as a chip and opens the editor on click', async () => {
    const { onOpenExit } = renderMarginalia();
    const chip = screen.getByTestId('exit-chip-10');
    expect(chip).toHaveTextContent('north');
    await userEvent.click(chip);
    expect(onOpenExit).toHaveBeenCalledWith(EXIT);
  });

  it('marks a closed exit and a window exit distinctly', () => {
    renderMarginalia({
      exits: [
        {
          id: 11,
          name: 'window',
          to_room_id: null,
          kind: 'window',
          is_open: false,
          search_level: null,
          aliases: [],
          one_way: false,
          to_room_name: 'The Kitchen',
          can_open: true,
        },
      ],
    });
    expect(screen.getByTestId('exit-chip-11')).toHaveTextContent('window ⊞ ⊘');
  });

  it('tags a one-way exit on its chip (#3860)', () => {
    renderMarginalia({
      exits: [
        {
          id: 10,
          name: 'north',
          to_room_id: 2,
          kind: 'door',
          is_open: true,
          search_level: null,
          aliases: [],
          one_way: false,
          to_room_name: 'The Kitchen',
          can_open: true,
        },
        {
          id: 12,
          name: 'down',
          to_room_id: 3,
          kind: 'door',
          is_open: true,
          search_level: null,
          aliases: [],
          one_way: true,
          to_room_name: 'The Kitchen',
          can_open: true,
        },
      ],
    });
    expect(screen.getByTestId('exit-chip-12')).toHaveTextContent('one way');
    expect(screen.getByTestId('exit-chip-10')).not.toHaveTextContent('one way');
  });

  it('the ⊕ affordance fires onAddExit', async () => {
    const { onAddExit } = renderMarginalia();
    await userEvent.click(screen.getByTestId('add-exit-button'));
    expect(onAddExit).toHaveBeenCalled();
  });

  it('shows Ownership with honest "not tracked yet" for deed/tenants and the real listing', () => {
    renderMarginalia({ room: makeWorldBuilderRoom({ is_public: false }) });
    const panel = screen.getByTestId('marginalia-panel-ownership');
    expect(panel).toHaveTextContent('not tracked yet');
    expect(panel).toHaveTextContent('private');
  });

  it('shows People as a read-only functionary list', () => {
    renderMarginalia({
      room: makeWorldBuilderRoom({ functionaries: ['Doorward Essa (greeter)'] }),
    });
    expect(screen.getByTestId('marginalia-panel-people')).toHaveTextContent('Doorward Essa');
  });

  it('shows Ambience counts and comfort — no editor affordance (T7 builds it)', () => {
    renderMarginalia({ room: makeWorldBuilderRoom({ ambient_counts: { lines: 2, emits: 1 } }) });
    const panel = screen.getByTestId('marginalia-panel-ambience');
    expect(panel).toHaveTextContent('2');
    expect(panel).toHaveTextContent('1');
    expect(panel).toHaveTextContent('level 2');
  });

  it('shows Places & Things with the feature slot', () => {
    renderMarginalia({
      room: makeWorldBuilderRoom({
        places: [{ id: 1, name: 'the hearth', description: '' }],
        feature: { kind: 'LAB', level: 2 },
      }),
    });
    const panel = screen.getByTestId('marginalia-panel-places-things');
    expect(panel).toHaveTextContent('the hearth');
    expect(panel).toHaveTextContent('LAB · level 2');
  });

  it('shows Law & Danger stats when present, else "not tracked yet"', () => {
    renderMarginalia({
      room: makeWorldBuilderRoom({
        stats: [
          { key: 'crime', label: 'Crime', default: 0, effective: 3, authored: null, pinned: null },
        ],
      }),
    });
    expect(screen.getByTestId('marginalia-panel-law-danger')).toHaveTextContent('3');
  });

  it('shows Secrets & Story counts', () => {
    renderMarginalia({ cluesCount: 2, clueTriggersCount: 1 });
    const panel = screen.getByTestId('marginalia-panel-secrets-story');
    expect(panel).toHaveTextContent('2');
    expect(panel).toHaveTextContent('1');
  });

  it('shows "unresonant ground" when no resonance stat is in the payload', () => {
    renderMarginalia();
    expect(screen.getByTestId('marginalia-panel-resonance')).toHaveTextContent('unresonant ground');
  });

  it('the Art panel shows resolved art and its door fires onOpenArt (#3535)', async () => {
    const { onOpenArt } = renderMarginalia({
      room: makeWorldBuilderRoom({ art_url: 'https://img.example/ward.png' }),
    });
    expect(screen.getByTestId('marginalia-art')).toHaveAttribute(
      'src',
      'https://img.example/ward.png'
    );
    await userEvent.click(screen.getByTestId('open-art-button'));
    expect(onOpenArt).toHaveBeenCalled();
  });

  it('bare walls read honestly when nothing resolves (#3535)', () => {
    renderMarginalia({ room: makeWorldBuilderRoom() });
    expect(screen.getByText('bare walls')).toBeInTheDocument();
  });

  it('category headers are doors — clicking one opens its editor (#3534)', async () => {
    const { onOpenDoor } = renderMarginalia();
    await userEvent.click(screen.getByTestId('marginalia-door-ambience'));
    expect(onOpenDoor).toHaveBeenCalledWith('ambience');
    await userEvent.click(screen.getByTestId('marginalia-door-secrets-story'));
    expect(onOpenDoor).toHaveBeenCalledWith('secrets');
  });

  it('Ownership stays a label — no door onto nothing (#3534)', () => {
    renderMarginalia();
    expect(screen.queryByTestId('marginalia-door-ownership')).not.toBeInTheDocument();
  });

  it('the Resonance panel renders real cascade readings (#3534)', () => {
    renderMarginalia({
      resonances: [{ name: 'Hope', affinity: 'Radiant', magnitude: 4 }],
      dominantAffinity: 'Radiant',
    });
    const panel = screen.getByTestId('marginalia-panel-resonance');
    expect(panel).toHaveTextContent('Hope');
    expect(panel).toHaveTextContent('4');
    expect(panel).toHaveTextContent('Dominant');
    expect(panel).not.toHaveTextContent('unresonant ground');
  });
});
