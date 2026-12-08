/**
 * SheetPanel (#3898) — the front of the character sheet. Only the rows a reading
 * needs are filled in; the rest of the payload is the serializer's empty shape.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';

import type { CharacterSheetPayload } from '@/character_sheets/api';
import { SheetPanel } from '../SheetPanel';

function payload(overrides: { family: { id: number; name: string } | null }) {
  return {
    id: 20,
    can_edit: false,
    identity: {
      name: 'Kathryn mar Katta',
      fullname: 'Kathryn mar Katta',
      concept: '',
      quote: '',
      age: 24,
      birthday: null,
      chronological_age: null,
      biological_age: null,
      withered_years: null,
      gender: null,
      pronouns: { subject: 'she', object: 'her', possessive: 'hers' },
      species: null,
      heritage: null,
      beginnings: [],
      family: overrides.family,
      tarot_card: null,
      origin: null,
      path: null,
      worship: null,
      worship_sincere: null,
      current_mood: null,
      vacancy: null,
    },
    appearance: {
      height_inches: null,
      height_band: '',
      build: null,
      description: '',
      form_traits: [],
      striking_features: [],
      unknown_lines: [],
    },
    stats: {},
    buffed_stats: {},
    bonuses: [],
    skills: [],
    path: null,
    distinctions: [],
    magic: null,
    story: { background: '', origin_story_state: 'NOT_STARTED', origin_slots: [] },
    actor_sheet: {
      enemy_public_line: '',
      enemy: null,
      introductions: [],
    },
    goals: [],
    quirks: [],
    known_for: [],
    beats: [],
    personas: [],
    theming: {},
    profile_picture: null,
    current_residence: null,
    looks: [],
    plate_ink: 'ember',
    worn: [],
    natural_weapons: [],
    combat_style: null,
    mentors: [],
    domains: [],
    keyring: [],
    standing: { memberships: [], reputations: [] },
    covenants: [],
    ties: [],
    ties_ap_this_week: null,
    secrets: [],
  } as unknown as CharacterSheetPayload;
}

function renderSheet(sheet: CharacterSheetPayload) {
  return render(
    <MemoryRouter>
      <SheetPanel sheet={sheet} isMyCharacter={false} rumor={null} languages={null} />
    </MemoryRouter>
  );
}

describe('SheetPanel', () => {
  it('links the House row to the family page by the Family pk, never the org route', () => {
    // A Family pk is not an Organization pk, and the org page is member-only
    // besides (#4210); the family page is keyed by the Family pk (#4209).
    renderSheet(payload({ family: { id: 7, name: 'Katta' } }));
    expect(screen.getByRole('link', { name: 'Katta' })).toHaveAttribute('href', '/families/7');
    expect(document.querySelector('a[href^="/orgs/"]')).toBeNull();
  });

  it('shows the fighting style card: tradition, attacks, defends, vows and its skill (#4921)', () => {
    const sheet = payload({ family: null });
    sheet.combat_style = {
      id: 3,
      name: 'The Daring Dance',
      description: 'Never where the blow lands.',
      defense_style: 'evasion',
      defense_style_display: 'Evasion',
      armor_share_tenths: 3,
      hit_stat_name: 'agility',
      weapon_kinds: [
        { value: 'melee_one_hand', label: 'One-Handed Melee' },
        { value: 'thrown', label: 'Thrown' },
      ],
      armor_kinds: [{ value: 'light_armor', label: 'Light Armor' }],
      skill_name: 'The Daring Dance Skill',
      skill_value: 30,
      tradition_name: 'Masque',
      vows: ['Quicksilver', 'Warden'],
    };
    renderSheet(sheet);
    expect(screen.getByText('Fighting style')).toBeInTheDocument();
    expect(screen.getByText('Evasion')).toBeInTheDocument();
    expect(screen.getByText('Never where the blow lands.')).toBeInTheDocument();
    const row = (label: string) => screen.getByText(label, { selector: 'dt' }).nextElementSibling;
    expect(row('Tradition')).toHaveTextContent('Masque');
    expect(row('Attacks')).toHaveTextContent('one-handed melee, thrown · hits with Agility');
    expect(row('Defends')).toHaveTextContent('evasion · light armor, 3 of 10 counts');
    // The sheet shows the style's vows (demo screen 6); creation never does.
    expect(row('Vows')).toHaveTextContent('Quicksilver, Warden');
    expect(row('The Daring Dance Skill')).toHaveTextContent('30');
  });

  it('drops the Tradition and Vows rows when the style has neither', () => {
    const sheet = payload({ family: null });
    sheet.combat_style = {
      id: 4,
      name: 'Stillwater Hand',
      description: '',
      defense_style: 'evasion',
      defense_style_display: 'Evasion',
      armor_share_tenths: 0,
      hit_stat_name: null,
      weapon_kinds: [{ value: 'unarmed', label: 'Unarmed' }],
      armor_kinds: [],
      skill_name: '',
      skill_value: 0,
      tradition_name: null,
      vows: [],
    };
    renderSheet(sheet);
    expect(screen.getByText('Stillwater Hand')).toBeInTheDocument();
    expect(screen.queryByText('Tradition', { selector: 'dt' })).not.toBeInTheDocument();
    expect(screen.queryByText('Vows', { selector: 'dt' })).not.toBeInTheDocument();
    expect(screen.getByText('Attacks', { selector: 'dt' }).nextElementSibling).toHaveTextContent(
      'unarmed'
    );
  });

  it('has no fighting style block without a style (or for a stranger)', () => {
    renderSheet(payload({ family: null }));
    expect(screen.queryByText('Fighting style')).not.toBeInTheDocument();
  });

  // Regression for #5403.
  it('reads the question marks the server sends for an unfilled line (#5403)', () => {
    const sheet = payload({ family: null });
    sheet.identity.age = null;
    sheet.appearance.unknown_lines = [
      { key: 'species', label: 'Species', value: '???' },
      { key: 'gender', label: 'Gender', value: '???' },
      { key: 'age', label: 'Age', value: '???' },
    ];
    renderSheet(sheet);
    const row = (label: string) => screen.getByText(label, { selector: 'dt' }).nextElementSibling;
    expect(row('Kind')).toHaveTextContent('???');
    expect(row('Gender')).toHaveTextContent('???');
    expect(row('Age')).toHaveTextContent('???');
  });

  it('has no House row for a character without a family', () => {
    renderSheet(payload({ family: null }));
    expect(screen.queryByText('House')).not.toBeInTheDocument();
  });

  it('shows a buffed stat beside its stored value and an unbuffed one alone (#4730)', () => {
    const sheet = payload({ family: null });
    sheet.stats = { strength: 2, agility: 3, wits: 5 };
    sheet.buffed_stats = { strength: 9, wits: 4 };
    renderSheet(sheet);
    const rows = screen.getByTestId('stats-grid').querySelectorAll('.refsheet-stat');
    expect(rows[0]).toHaveTextContent('Strength2 (9 with buffs)');
    expect(rows[1]).toHaveTextContent(/^Agility3$/);
    expect(rows[2]).toHaveTextContent('Wits5 (4 with debuffs)');
    expect(screen.getAllByTestId('stat-buffed')).toHaveLength(2);
  });

  it('draws the Bonuses band: groups, signed totals, sources, immunity (#5206)', () => {
    const sheet = payload({ family: null });
    sheet.bonuses = [
      {
        category: 'aspect',
        heading: 'Aspect',
        rows: [
          {
            target: 'martial',
            label: 'martial',
            definition: 'The fighting arts.',
            total: 15,
            immune: false,
            reads_as: 'number',
            sources: [
              { label: 'Example Soldier', value: 5 },
              { label: "Example Drillmaster's Child", value: 10 },
            ],
          },
        ],
      },
      {
        category: 'roll_modifier',
        heading: 'Roll modifier',
        rows: [
          {
            target: 'poise',
            label: 'poise',
            definition: '',
            total: -10,
            immune: false,
            reads_as: 'number',
            sources: [{ label: 'Example Stiff Manner', value: -10 }],
          },
          {
            target: 'fear',
            label: 'fear',
            definition: '',
            total: 0,
            immune: true,
            reads_as: 'number',
            sources: [],
          },
        ],
      },
    ];
    renderSheet(sheet);
    expect(screen.getByText('Bonuses')).toBeInTheDocument();
    expect(screen.getByText('Aspect')).toBeInTheDocument();
    expect(screen.getByText('Roll modifier')).toBeInTheDocument();
    expect(screen.getByText('+15')).toBeInTheDocument();
    expect(
      screen.getByText("Example Soldier +5, Example Drillmaster's Child +10")
    ).toBeInTheDocument();
    expect(screen.getByText('\u221210')).toBeInTheDocument();
    expect(screen.getByText('Example Stiff Manner \u221210')).toBeInTheDocument();
    expect(screen.getByText('Immune to negative')).toBeInTheDocument();
    expect(screen.getAllByTestId('bonus-row')).toHaveLength(3);
  });

  it("shows a band term's definition the way a card's term does (#5206)", () => {
    const sheet = payload({ family: null });
    sheet.bonuses = [
      {
        category: 'aspect',
        heading: 'Aspect',
        rows: [
          {
            target: 'martial',
            label: 'martial',
            definition: 'The fighting arts.',
            total: 15,
            immune: false,
            reads_as: 'number',
            sources: [{ label: 'Example Soldier', value: 15 }],
          },
          {
            target: 'poise',
            label: 'poise',
            definition: '',
            total: 5,
            immune: false,
            reads_as: 'number',
            sources: [{ label: 'Example Calm', value: 5 }],
          },
        ],
      },
    ];
    renderSheet(sheet);
    const term = screen.getByRole('button', { name: 'martial, definition' });
    // A term nobody defined is plain text: the underline promises an explanation.
    expect(screen.queryByRole('button', { name: 'poise, definition' })).not.toBeInTheDocument();

    // Focus shows the drawn box, through a portal, carrying the sheet's root class.
    fireEvent.focus(term);
    const box = screen.getByRole('dialog', { name: 'martial' });
    expect(box).toHaveTextContent('The fighting arts.');
    expect(box).toHaveClass('refsheet', 'popover');
    // Leaving the word closes an unpinned box.
    fireEvent.blur(term);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // A click pins it: it stays when the focus leaves, and Escape closes it.
    fireEvent.click(term);
    fireEvent.blur(term);
    expect(screen.getByRole('dialog', { name: 'martial' })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('has no Bonuses band when the payload carries none', () => {
    renderSheet(payload({ family: null }));
    expect(screen.queryByText('Bonuses')).not.toBeInTheDocument();
  });

  it('lists what the character is known for on the public sheet (#5381)', () => {
    const sheet = payload({ family: null });
    sheet.known_for = [
      {
        entry_kind: 'like',
        id: 11,
        name: 'Risking herself',
        description: 'An absolute daredevil who loves going all out.',
        public_reach: 'well_known',
      },
    ];
    renderSheet(sheet);
    const known = screen.getByRole('region', { name: 'Known for' });
    expect(known).toHaveTextContent('Risking herselfWell known');
    // Nothing of the owner's: no private sheet, no section to work on.
    expect(screen.queryByText('Private sheet')).not.toBeInTheDocument();
    expect(screen.queryByTestId('own-entries')).not.toBeInTheDocument();
  });

  it('gives a reader who is sent every entry the read-only sections on the private sheet (#5381)', () => {
    // Staff on another's sheet, and the waiting sheet: the payload carries `quirks` and
    // `goals`, and nothing here can be written.
    const sheet = payload({ family: null });
    sheet.quirks = [
      {
        id: 13,
        kind: 'struggle',
        name: 'Taking the bait',
        description: 'Challenge her and she will rise to it, whatever it costs.',
        status: 'active',
        visibility: 'public',
        is_shareable: false,
        public_reach: 'rumor',
        secret_level: 1,
      },
    ];
    sheet.goals = [
      {
        id: 3,
        title: 'Win the summer tourney',
        description: '',
        ordinal: 1,
        points: 10,
        status: 'active',
        visibility: 'private',
        is_shareable: false,
        public_reach: '',
        secret_level: null,
      },
    ];
    renderSheet(sheet);
    const privateSheet = screen.getByRole('region', { name: 'Private sheet' });
    const entries = within(privateSheet).getByTestId('read-only-entries');
    expect(within(entries).getByRole('region', { name: 'Struggles' })).toHaveTextContent(
      'Taking the baitRumor: Uncommon Knowledge'
    );
    expect(within(entries).getByRole('region', { name: 'Goals' })).toHaveTextContent(
      '1. Win the summer tourney10 ptsPrivate'
    );
    expect(within(entries).queryByRole('button')).not.toBeInTheDocument();
    // The goals are no longer repeated in a band on the public sheet.
    expect(screen.queryByText('Guidelines')).not.toBeInTheDocument();
  });

  it('shows the guidelines band for an Introduction alone (#5381)', () => {
    const sheet = payload({ family: null });
    sheet.actor_sheet.introductions = [
      {
        id: 4,
        kind: 'whispers',
        title: 'Whispers',
        body: 'They say she never lost a wager she meant to win.',
        created_at: '2026-12-01T00:00:00Z',
      },
    ];
    renderSheet(sheet);
    expect(screen.getByText('Guidelines')).toBeInTheDocument();
    expect(
      screen.getByText('They say she never lost a wager she meant to win.')
    ).toBeInTheDocument();
  });
});
