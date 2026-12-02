/**
 * DefinerFamilyChapter + `familyShape.ts` (#3983 Plan B Task 5, plate F-III)
 * — `definerFamilyShape` turns head-relative `DefinerKin` rows into the
 * `AlmanachFamily` shape `FamilyChapter`'s tree already knows how to
 * render; the rendered chapter shows the definer's own row as "your
 * character" and a deceased kin's row as "deceased".
 */
import { Children, isValidElement, type ReactElement, type ReactNode } from 'react';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import type { HouseTemplateOption } from '@/character-creation/api';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { DefinerFamilyChapter } from '../definer/DefinerFamilyChapter';
import {
  definerFamilyShape,
  DEFINER_KIN_RELATIONS,
  DEFINER_NODE_ID,
  HEAD_NODE_ID,
} from '../definer/familyShape';
import type { DefinerDraft, DefinerKin } from '../definer/definerDraft';

vi.mock('../queries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../queries')>();
  return { ...actual, useAllHouses: vi.fn(() => ({ data: { results: [] } })) };
});

// Swap Radix `Select` for a native `<select>` (mirrors `FamilyChapter.test.
// tsx`'s own established mock) so the relation picker's actual OPTIONS can
// be inspected with `queryByRole('option', ...)` — `getByRole('combobox')`
// alone can't tell "head of house" was dropped from the list.
vi.mock('@/components/ui/select', () => {
  function SelectTrigger({ children }: { children?: ReactNode }) {
    return <>{children}</>;
  }
  function Select({
    value,
    onValueChange,
    children,
  }: {
    value?: string;
    onValueChange?: (next: string) => void;
    children?: ReactNode;
  }) {
    let id: string | undefined;
    let options: ReactNode = null;
    Children.forEach(children, (child) => {
      if (!isValidElement(child)) return;
      if (child.type === SelectTrigger) {
        id = (child as ReactElement<{ id?: string }>).props.id;
      } else {
        options = child;
      }
    });
    return (
      <select id={id} value={value} onChange={(event) => onValueChange?.(event.target.value)}>
        {options}
      </select>
    );
  }
  return {
    Select,
    SelectTrigger,
    SelectValue: () => null,
    SelectContent: ({ children }: { children?: ReactNode }) => <>{children}</>,
    SelectItem: ({ value, children }: { value: string; children?: ReactNode }) => (
      <option value={value}>{children}</option>
    ),
  };
});

function kin(
  overrides: Partial<DefinerKin> & Pick<DefinerKin, 'key' | 'name' | 'relation'>
): DefinerKin {
  return {
    gender_id: null,
    age: null,
    is_deceased: false,
    born_into_id: null,
    born_into_name: '',
    is_household: false,
    ...overrides,
  };
}

function baseDraft(kinRows: DefinerKin[]): DefinerDraft {
  return {
    realm_id: 1,
    title_id: 12,
    template_id: 3,
    house_name: 'Candela',
    words: '',
    colors: '',
    sigil_description: '',
    backstory: '',
    facet_picks: {},
    principles: {},
    founder_relation: 'child',
    founder_is_heir: true,
    kin: kinRows,
    lands: {},
    estate_name: '',
    estate_description: '',
    observances: [],
  };
}

const headMotherSpouse = () => [
  kin({ key: 'head', name: 'Estuosa', relation: 'head' }),
  kin({ key: 'mother', name: 'Fiamma', relation: 'mother', is_deceased: true }),
  kin({ key: 'spouse', name: 'Dario', relation: 'spouse' }),
];

/** A fixture with no spouse, for tests that don't need the full
 * head+mother+spouse scenario (the "family you may define" count). */
const headMotherOnly = () => [
  kin({ key: 'head', name: 'Estuosa', relation: 'head' }),
  kin({ key: 'mother', name: 'Fiamma', relation: 'mother', is_deceased: true }),
];

test('the shape for head + mother + spouse + definer(child) yields the expected edges', () => {
  const draft = baseDraft(headMotherSpouse());
  const shape = definerFamilyShape(draft, 'Marisol');

  // Kin ids are assigned in draft order, head reserving -1 and the rest
  // counting down from -3 — mother (the second kin row) is -3, spouse
  // (the third) is -4.
  const motherId = -3;
  const spouseId = -4;

  expect(shape.family.parentage).toEqual([
    {
      child_id: HEAD_NODE_ID,
      parent_id: motherId,
      kind: 'biological',
      is_true: true,
      via_secret: false,
    },
    {
      child_id: DEFINER_NODE_ID,
      parent_id: HEAD_NODE_ID,
      kind: 'biological',
      is_true: true,
      via_secret: false,
    },
    {
      child_id: DEFINER_NODE_ID,
      parent_id: spouseId,
      kind: 'biological',
      is_true: true,
      via_secret: false,
    },
  ]);
  expect(shape.family.unions).toEqual([
    {
      id: spouseId,
      kind: 'marriage',
      member_ids: [HEAD_NODE_ID, spouseId],
      ended: false,
      confers_wedlock: true,
    },
  ]);
  expect(shape.keyByNodeId[motherId]).toBe('mother');
  expect(shape.keyByNodeId[HEAD_NODE_ID]).toBe('head');
});

// I2 — a ward is a named person (a filled retainer Vacancy); a position is
// an open retainer Vacancy titled by its own name, with no holder at all.
test('a ward household row carries a holder; a position row is an open slot with no person', () => {
  const draft = baseDraft([
    kin({ key: 'head', name: 'Estuosa', relation: 'head' }),
    kin({ key: 'ward', name: 'Petra', relation: 'ward', is_household: true }),
    kin({ key: 'position', name: 'Master-at-arms', relation: 'position', is_household: true }),
  ]);
  const shape = definerFamilyShape(draft, 'Marisol');

  expect(shape.household).toHaveLength(2);
  const ward = shape.household.find((row) => row.position === 'ward');
  expect(ward).toMatchObject({
    holder_name: 'Petra',
    is_open: false,
    count_remaining: 0,
  });
  expect(ward?.holder_id).not.toBeNull();

  const position = shape.household.find((row) => row.position === 'Master-at-arms');
  expect(position).toMatchObject({
    holder_id: null,
    holder_name: '',
    is_open: true,
    count_remaining: 1,
  });

  // Neither household row becomes a family tree node.
  expect(shape.family.nodes.some((node) => node.name === 'Petra')).toBe(false);
  expect(shape.family.nodes.some((node) => node.name === 'Master-at-arms')).toBe(false);
});

test('the rendered tree shows "your character" on the definer row and the mother\'s (RIP) mark', () => {
  const { container } = renderWithProviders(
    <DefinerFamilyChapter
      draft={baseDraft(headMotherSpouse())}
      set={vi.fn()}
      addKin={vi.fn()}
      updateKin={vi.fn()}
      removeKin={vi.fn()}
      template={{ id: 3 } as HouseTemplateOption}
      youName="Marisol"
      onNext={vi.fn()}
    />
  );

  expect(screen.getByText('your character')).toBeInTheDocument();
  expect(screen.getByText('(RIP)')).toBeInTheDocument();
  // The definer plate's own relation vocabulary, not `FamilyChapter`'s
  // structural depth-based words.
  expect(screen.getByText('head of house')).toBeInTheDocument();
  // I3 — the definer's own `.rel` carries her relation word too, not just
  // her place in the line.
  expect(screen.getByText('child · heir')).toBeInTheDocument();

  // I1 (fix round 1) — head + spouse (union) + definer(child, edges to
  // both) renders the definer exactly once, and the spouse nests beside
  // the head as a consort rather than becoming a spurious second root:
  // Fiamma (the head's own mother) is the tree's only root, Estuosa nests
  // as her child, and Dario is never a second top-level entry.
  expect(screen.getAllByText('Marisol')).toHaveLength(1);
  const topLevelNames = Array.from(container.querySelectorAll('.tree > li > .who .nm')).map(
    (el) => el.textContent
  );
  expect(topLevelNames).toEqual(['Fiamma']);
});

// I4 — the definer's own panel gets a "you are" seg (head/child/sibling/
// spouse "of the head") writing `founder_relation`; heir/younger stays.
test(`the definer's own panel offers a "you are" seg writing founder_relation`, async () => {
  const set = vi.fn();
  renderWithProviders(
    <DefinerFamilyChapter
      draft={baseDraft(headMotherOnly())}
      set={set}
      addKin={vi.fn()}
      updateKin={vi.fn()}
      removeKin={vi.fn()}
      template={{ id: 3 } as HouseTemplateOption}
      youName="Marisol"
      onNext={vi.fn()}
    />
  );

  await userEvent.click(screen.getByRole('button', { name: 'Marisol' }));
  const placeSeg = screen.getByRole('group', { name: 'Your place in the house' });
  // The draft's own founder_relation ('child', from `baseDraft`) is pressed.
  expect(within(placeSeg).getByRole('button', { name: 'child' })).toHaveAttribute(
    'aria-pressed',
    'true'
  );
  expect(within(placeSeg).queryByRole('button', { name: 'mother' })).toBeNull();
  expect(within(placeSeg).queryByRole('button', { name: 'father' })).toBeNull();

  await userEvent.click(within(placeSeg).getByRole('button', { name: 'sibling' }));
  expect(set).toHaveBeenCalledWith('founder_relation', 'sibling');
});

test('the definer relation dialog never offers grandparent', () => {
  expect(DEFINER_KIN_RELATIONS).not.toContain('grandparent');
  expect(DEFINER_KIN_RELATIONS).toEqual(
    expect.arrayContaining([
      'head',
      'mother',
      'father',
      'spouse',
      'sibling',
      'child',
      'ward',
      'position',
    ])
  );
});

test('the "family you may define" row falls back to the named kin count', () => {
  renderWithProviders(
    <DefinerFamilyChapter
      draft={baseDraft(headMotherOnly())}
      set={vi.fn()}
      addKin={vi.fn()}
      updateKin={vi.fn()}
      removeKin={vi.fn()}
      // `starting_kin_slots` deliberately absent (an incomplete template
      // stub) — the bare kin count is the honest fallback rather than a
      // fabricated "X of Y" fraction.
      template={{ id: 3 } as HouseTemplateOption}
      youName="Marisol"
      onNext={vi.fn()}
    />
  );

  const defineField = screen.getByText('family you may define').closest('.field');
  expect(defineField).toHaveTextContent('2');
  const onRecordField = screen.getByText('on record').closest('.field');
  expect(onRecordField).toHaveTextContent('3');
});

test('the "family you may define" row reads "N · M named" once the template carries starting_kin_slots', () => {
  renderWithProviders(
    <DefinerFamilyChapter
      draft={baseDraft(headMotherOnly())}
      set={vi.fn()}
      addKin={vi.fn()}
      updateKin={vi.fn()}
      removeKin={vi.fn()}
      template={{ id: 3, starting_kin_slots: 5 } as HouseTemplateOption}
      youName="Marisol"
      onNext={vi.fn()}
    />
  );

  const defineField = screen.getByText('family you may define').closest('.field');
  expect(defineField).toHaveTextContent('5 · 2 named');
});

// C1 (fix round 1) — "at most one head": the option drops out of the
// dialog's own relation `<select>` the moment a second one would orphan the
// definer's own placement, whether she occupies the head slot herself or a
// separate head kin row is already on record.
test('the relation dialog hides "head of house" once the definer occupies the head', async () => {
  renderWithProviders(
    <DefinerFamilyChapter
      draft={{ ...baseDraft([]), founder_relation: 'head' }}
      set={vi.fn()}
      addKin={vi.fn()}
      updateKin={vi.fn()}
      removeKin={vi.fn()}
      template={{ id: 3 } as HouseTemplateOption}
      youName="Marisol"
      onNext={vi.fn()}
    />
  );

  await userEvent.click(screen.getByRole('button', { name: 'Add family member' }));
  const relationSelect = screen.getByLabelText('relation');
  expect(
    within(relationSelect).queryByRole('option', { name: 'head of house' })
  ).not.toBeInTheDocument();
  expect(within(relationSelect).getByRole('option', { name: 'mother' })).toBeInTheDocument();
});

// I4 — a definer can leave a sibling/child slot "to be defined": the
// dialog accepts a blank name for those two relations only, unlike the
// staff dialog (`FamilyChapter.test.tsx`'s own contrast test).
test('a sibling can be added with a blank name — "to be defined" (I4)', async () => {
  const addKin = vi.fn();
  renderWithProviders(
    <DefinerFamilyChapter
      draft={baseDraft([])}
      set={vi.fn()}
      addKin={addKin}
      updateKin={vi.fn()}
      removeKin={vi.fn()}
      template={{ id: 3 } as HouseTemplateOption}
      youName="Marisol"
      onNext={vi.fn()}
    />
  );

  await userEvent.click(screen.getByRole('button', { name: 'Add family member' }));
  await userEvent.selectOptions(screen.getByLabelText('relation'), 'sibling');
  expect(screen.getByRole('button', { name: 'Add' })).not.toBeDisabled();
  await userEvent.click(screen.getByRole('button', { name: 'Add' }));
  expect(addKin).toHaveBeenCalledWith(expect.objectContaining({ relation: 'sibling', name: '' }));
});

test('the relation dialog hides "head of house" once a head kin row already exists', async () => {
  renderWithProviders(
    <DefinerFamilyChapter
      draft={baseDraft(headMotherOnly())}
      set={vi.fn()}
      addKin={vi.fn()}
      updateKin={vi.fn()}
      removeKin={vi.fn()}
      template={{ id: 3 } as HouseTemplateOption}
      youName="Marisol"
      onNext={vi.fn()}
    />
  );

  await userEvent.click(screen.getByRole('button', { name: 'Add family member' }));
  const relationSelect = screen.getByLabelText('relation');
  expect(
    within(relationSelect).queryByRole('option', { name: 'head of house' })
  ).not.toBeInTheDocument();
  expect(within(relationSelect).getByRole('option', { name: 'sibling' })).toBeInTheDocument();
});
