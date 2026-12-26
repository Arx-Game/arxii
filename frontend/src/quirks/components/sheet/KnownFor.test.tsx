/**
 * The likes, struggles and goals a reader cannot change (#5381): another player's "Known
 * for" list (demo screen 5), and the read-only sections staff and the waiting sheet get.
 */

import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type {
  CharacterSheetGoal,
  CharacterSheetKnownFor,
  CharacterSheetQuirk,
} from '@/character_sheets/api';
import { KnownFor, ReadOnlyEntries } from './KnownFor';
import { makeQuirk } from '@/test/utils/quirkFixtures';

const KNOWN: CharacterSheetKnownFor[] = [
  {
    entry_kind: 'like',
    id: 11,
    name: 'Risking herself',
    description: 'An absolute daredevil who loves going all out.',
    public_reach: 'well_known',
  },
  {
    entry_kind: 'like',
    id: 12,
    name: 'A crowd watching',
    description: 'She is at her best with an audience.',
    public_reach: 'well_known',
  },
  {
    entry_kind: 'struggle',
    id: 13,
    name: 'Taking the bait',
    description: 'Challenge her and she will rise to it, whatever it costs.',
    public_reach: 'rumor',
  },
];

describe('KnownFor', () => {
  it('prints the list the server sent, in its order, each with how it is known', () => {
    render(<KnownFor entries={KNOWN} />);

    const list = screen.getByRole('region', { name: 'Known for' });
    const rows = within(list).getAllByRole('listitem');
    expect(rows.map((row) => row.textContent)).toEqual([
      'Risking herselfWell knownAn absolute daredevil who loves going all out.',
      'A crowd watchingWell knownShe is at her best with an audience.',
      'Taking the baitRumorChallenge her and she will rise to it, whatever it costs.',
    ]);
  });

  it('holds no control', () => {
    render(<KnownFor entries={KNOWN} />);

    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('draws nothing when the server sent nothing', () => {
    const { container } = render(<KnownFor entries={[]} />);

    expect(container).toBeEmptyDOMElement();
  });
});

const PRIVATE = {
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
} as const;

const QUIRKS: CharacterSheetQuirk[] = [
  { id: 11, kind: 'like', name: 'Risking herself', description: '', status: 'active', ...PRIVATE },
  makeQuirk({
    id: 13,
    kind: 'struggle',
    name: 'Taking the bait',
    description: 'Challenge her and she will rise to it, whatever it costs.',
    visibility: 'public',
    public_reach: 'rumor',
    secret_level: 2,
  }),
  {
    id: 14,
    kind: 'struggle',
    name: 'Being told to wait',
    description: '',
    status: 'hidden',
    ...PRIVATE,
    is_shareable: true,
  },
];

const GOALS: CharacterSheetGoal[] = [
  {
    id: 4,
    title: 'Pay the debt',
    description: '',
    ordinal: 2,
    points: 6,
    status: 'completed',
    ...PRIVATE,
  },
  {
    id: 3,
    title: 'Win the summer tourney',
    description: 'Before the court leaves for the coast.',
    ordinal: 1,
    points: 10,
    status: 'active',
    visibility: 'public',
    is_shareable: false,
    public_reach: 'well_known',
    secret_level: null,
  },
];

describe('ReadOnlyEntries', () => {
  it('lists every entry in its section with who can see it, and no control', () => {
    render(<ReadOnlyEntries quirks={QUIRKS} goals={GOALS} />);

    const likes = screen.getByRole('region', { name: 'Likes' });
    expect(within(likes).getByRole('listitem')).toHaveTextContent('Risking herselfPrivate');

    const struggles = within(screen.getByRole('region', { name: 'Struggles' })).getAllByRole(
      'listitem'
    );
    expect(struggles[0]).toHaveTextContent('Taking the baitRumor: Whispers');
    expect(struggles[1]).toHaveTextContent('Being told to waitHiddenShareable');

    // Goals read in the player's own numbering, whatever order they arrived in.
    const goals = within(screen.getByRole('region', { name: 'Goals' })).getAllByRole('listitem');
    expect(goals[0]).toHaveTextContent('1. Win the summer tourney10 ptsWell known');
    expect(goals[1]).toHaveTextContent('2. Pay the debt6 ptsCompletedPrivate');

    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('leaves out a section that has no entry, and everything when there is none', () => {
    const { rerender, container } = render(<ReadOnlyEntries quirks={[QUIRKS[0]]} goals={[]} />);
    expect(screen.getByRole('region', { name: 'Likes' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Struggles' })).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Goals' })).not.toBeInTheDocument();

    rerender(<ReadOnlyEntries quirks={[]} goals={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});
