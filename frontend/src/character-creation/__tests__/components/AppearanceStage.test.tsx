/**
 * AppearanceStage Component Tests (folio, #3630; the controls as ruled in #5241)
 */

import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { AppearanceStage } from '../../components/AppearanceStage';
import {
  createMockDraft,
  mockBuildAthletic,
  mockBuildAverage,
  mockCGExplanations,
  mockHeightBandAverage,
  mockHeightBandTall,
  mockHeightBandTowering,
  mockBeginnings,
  mockSpeciesHuman,
} from '../fixtures';
import { renderWithCharacterCreationProviders } from '../testUtils';
import type { DraftStrikingFeature, OffersResponse } from '../../types';
import {
  createStrikingFeature,
  deleteStrikingFeature,
  listDraftMarkings,
  updateDraftMarking,
} from '../../api';
import { unreachableClasses } from './offers/classGuard';
import { makeVisibleOffer } from '@/test/utils/characterCreationFixtures';

const mutate = vi.fn();
let copy: Record<string, string> = mockCGExplanations;

const black = { id: 5, name: 'black', display_name: 'Black', sort_order: 1, color_hex: '#1c1a1a' };
const prismatic = {
  id: 7,
  name: 'prismatic',
  display_name: 'Prismatic',
  sort_order: 2,
  color_hex: '',
};
const blue = { id: 6, name: 'blue', display_name: 'Blue', sort_order: 9, color_hex: '#3a6ea8' };
const pointed = { id: 11, name: 'pointed', display_name: 'Pointed', sort_order: 1, color_hex: '' };
const feline = { id: 12, name: 'feline', display_name: 'Feline', sort_order: 2, color_hex: '' };

vi.mock('../../queries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../queries')>()),
  useCGExplanations: () => ({ data: copy }),
  useUpdateDraft: () => ({ mutate, mutateAsync: vi.fn() }),
  useBuilds: () => ({ data: [mockBuildAverage, mockBuildAthletic], isLoading: false }),
  useFormOptions: () => ({
    data: {
      traits: [
        {
          trait: { id: 1, name: 'hair_color', display_name: 'Hair color', trait_type: 'color' },
          is_required: true,
          // Blue is not a color this species lists, and no parent adds it.
          options: [black, prismatic],
        },
        {
          trait: { id: 2, name: 'ear_type', display_name: 'Ears', trait_type: 'feature' },
          is_required: false,
          options: [pointed, feline],
        },
      ],
      inherited: [],
    },
    isLoading: false,
  }),
  useDraftOffers: () => ({ data: offersResponse, isLoading: false }),
}));
vi.mock('../../api', () => ({
  listDraftMarkings: vi.fn(),
  createDraftMarking: vi.fn(),
  deleteDraftMarking: vi.fn(),
  updateDraftMarking: vi.fn(),
  createStrikingFeature: vi.fn(),
  updateStrikingFeature: vi.fn(),
  deleteStrikingFeature: vi.fn(),
}));
vi.mock('@/hooks/useDistinctions', () => ({
  useDraftDistinctions: () => ({ data: [] }),
  useSyncDistinctions: () => ({ mutate: vi.fn(), pendingEntries: null }),
  usePendingSync: () => null,
}));

const giantsBlood = makeVisibleOffer({
  offer_id: 201,
  distinction_id: 21,
  name: "Giant's Blood",
  distinction_name: "Giant's Blood",
  player_line: 'Unusual size and strength; the towering band opens.',
  opener_label: 'Frame',
  cost_per_rank: 20,
  opener_key: 'section:1',
});

const attractive = makeVisibleOffer({
  offer_id: 202,
  distinction_id: 22,
  name: 'Attractive',
  distinction_name: 'Attractive',
  player_line: 'Heads turn.',
  opener_label: 'Frame',
  max_rank: 3,
  opener_key: 'section:1',
});

/** A striking feature on a trait (#5283): hair is trait 1, ears trait 2. */
function onTrait(id: number, trait: 'hair_color' | 'ear_type', quality: string) {
  return {
    id,
    trait: trait === 'hair_color' ? 1 : 2,
    trait_name: trait,
    marking: null,
    quality,
  } satisfies DraftStrikingFeature;
}

let offersResponse: OffersResponse;

describe('AppearanceStage (folio)', () => {
  const draft = createMockDraft({
    selected_species: mockSpeciesHuman,
    height_band: mockHeightBandAverage,
    height_inches: 68,
  });
  const props = { draft, onRegisterBeforeLeave: vi.fn() } as const;

  beforeEach(() => {
    copy = mockCGExplanations;
    offersResponse = { offers: [giantsBlood, attractive], terms: [], glimpse_cards: [] };
    mutate.mockClear();
    vi.mocked(listDraftMarkings).mockReset().mockResolvedValue([]);
    vi.mocked(createStrikingFeature).mockReset();
    vi.mocked(deleteStrikingFeature).mockReset();
    vi.mocked(updateDraftMarking).mockReset();
  });

  it('asks age and the birthday as numbers and height band and build as dropdowns', () => {
    renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    expect(screen.getByLabelText('Age')).toHaveAttribute('type', 'number');
    expect(screen.getByLabelText('Birthday month')).toHaveAttribute('type', 'number');
    expect(screen.getByLabelText('Birthday day')).toHaveAttribute('type', 'number');
    expect(screen.getByRole('combobox', { name: 'Height' })).toHaveValue(
      String(mockHeightBandAverage.id)
    );
    expect(screen.getByRole('combobox', { name: 'Build' })).toBeInTheDocument();
    // No row of a button per option is left on the stage (#5241).
    expect(screen.queryByRole('button', { name: mockHeightBandTall.display_name })).toBeNull();
    expect(screen.queryByRole('button', { name: draft.ic_month_names[0] })).toBeNull();
  });

  it('saves a birthday once both numbers are typed, held to the month’s last day', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    await user.type(screen.getByLabelText('Birthday month'), '2');
    await user.tab();
    // A month alone is not a birthday.
    expect(mutate).not.toHaveBeenCalledWith(
      expect.objectContaining({ data: expect.objectContaining({ birthday_month: 2 }) })
    );
    await user.type(screen.getByLabelText('Birthday day'), '31');
    await user.tab();
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ data: { birthday_month: 2, birthday_day: 29 } })
    );
    expect(screen.getByLabelText('Birthday day')).toHaveValue(29);
  });

  // Regression for #6195. The arrow keys change the number without leaving the field, and the line
  // kept the day that was saved.
  it('follows a birthday number that changes while its field is still held', () => {
    const born = createMockDraft({ ...draft, birthday_month: 3, birthday_day: 14 });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={born} />);
    fireEvent.change(screen.getByLabelText('Birthday day'), { target: { value: '15' } });
    expect(screen.getAllByText(/^Day 15 of /)).toHaveLength(2);
  });

  it('reads a saved birthday back as the day of the game’s own month', () => {
    const born = createMockDraft({ ...draft, birthday_month: 3, birthday_day: 14 });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={born} />);
    const words = `Day 14 of ${born.ic_month_names[2]}`;
    // Beside the two numbers, and in the side panel's Birthday row.
    expect(screen.getAllByText(words)).toHaveLength(2);
    expect(screen.getByLabelText('Birthday month')).toHaveValue(3);
  });

  it('offers a color as swatches in its own color and writes the pick', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    const hair = screen.getByRole('group', { name: /Hair color/ });
    const swatch = within(hair).getByRole('button', { name: 'Black' });
    expect(swatch).toHaveAttribute('title', 'Black');
    expect(swatch.style.getPropertyValue('--swatch')).toBe('#1c1a1a');
    // No single color: still a swatch, drawn striped.
    expect(within(hair).getByRole('button', { name: 'Prismatic' })).toHaveClass('no-hue');
    await user.click(swatch);
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({
          draft_data: expect.objectContaining({
            form_traits: expect.objectContaining({ hair_color: 5 }),
          }),
        }),
      })
    );
  });

  it('prints the chosen color’s name under the feature’s name', () => {
    const chosen = createMockDraft({ ...draft, draft_data: { form_traits: { hair_color: 5 } } });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={chosen} />);
    const swatches = screen.getByRole('group', { name: /Hair color/ });
    const line = swatches.closest('.trait') as HTMLElement;
    expect(within(line).getByText('Black')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Black' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('lists every feature in the side panel, chosen or not, then the markings', () => {
    const chosen = createMockDraft({ ...draft, draft_data: { form_traits: { hair_color: 5 } } });
    const { container } = renderWithCharacterCreationProviders(
      <AppearanceStage {...props} draft={chosen} />
    );
    const rail = container.querySelector('.record-rail') as HTMLElement;
    const rows = Array.from(rail.querySelectorAll('.row')).map((row) => row.textContent);
    const build = rows.findIndex((text) => text?.startsWith('Build'));
    expect(rows.slice(build + 1, build + 4)).toEqual([
      'Hair colorBlack',
      'Earsnot yet chosen',
      'MarkingsNone',
    ]);
  });

  it('offers a feature that is not a color as one dropdown and writes the pick', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    const ears = screen.getByRole('combobox', { name: 'Ears' });
    await user.selectOptions(ears, 'Feline');
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({
          draft_data: expect.objectContaining({
            form_traits: expect.objectContaining({ ear_type: 12 }),
          }),
        }),
      })
    );
  });

  it('states the age range from the draft payload and the world fact behind it (#3663)', () => {
    const misbegotten = createMockDraft({
      ...draft,
      age_min: 18,
      age_max: 20,
      selected_beginnings: {
        ...mockBeginnings,
        heritage: { name: 'Misbegotten', first_appeared_ic_year: 980 },
      },
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={misbegotten} />);
    expect(screen.getByText(/must be between 18 and 20 years\./)).toBeInTheDocument();
    expect(screen.getByText(/The first Misbegotten were born in 980 AS\./)).toBeInTheDocument();
  });

  it('says nothing about a heritage that has no anchor', () => {
    renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    expect(screen.getByText(/must be between 18 and 65 years\./)).toBeInTheDocument();
    expect(screen.queryByText(/were born in/)).toBeNull();
  });

  it('clamps a typed age to the payload ceiling', async () => {
    const user = userEvent.setup();
    const misbegotten = createMockDraft({ ...draft, age: 19, age_min: 18, age_max: 20 });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={misbegotten} />);
    const age = screen.getByLabelText('Age');
    await user.clear(age);
    await user.type(age, '30');
    await user.tab();
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ data: expect.objectContaining({ age: 20 }) })
    );
  });

  it('starts the age at the minimum the careers set and saves it when none is set (#5202)', () => {
    const careered = createMockDraft({ ...draft, age: null, age_min: 24, age_max: 65 });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={careered} />);
    const age = screen.getByLabelText('Age');
    expect(age).toHaveValue(24);
    expect(age).toHaveAttribute('min', '24');
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ data: expect.objectContaining({ age: 24 }) })
    );
  });

  it('clamps a typed age up to the minimum the careers set (#5202)', async () => {
    const user = userEvent.setup();
    const careered = createMockDraft({ ...draft, age: 24, age_min: 24, age_max: 65 });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={careered} />);
    const age = screen.getByLabelText('Age');
    await user.clear(age);
    await user.type(age, '20');
    await user.tab();
    expect(age).toHaveValue(24);
    expect(mutate).not.toHaveBeenCalledWith(
      expect.objectContaining({ data: expect.objectContaining({ age: 20 }) })
    );
  });

  it("offers this chapter's distinctions between the height line and the features (#3675 Task 15)", () => {
    renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    const heading = screen.getByRole('heading', { name: /What people notice first/ });
    expect(heading).toBeInTheDocument();
    expect(within(heading).getByText('offered here')).toBeInTheDocument();
    // Grouped by section (#3709): the section heading carries the Distinctions chip.
    expect(screen.getByText('Frame')).toBeInTheDocument();
    expect(screen.getByText('Distinctions')).toBeInTheDocument();
    expect(screen.getByText("Giant's Blood")).toBeInTheDocument();
    expect(screen.getByText('Attractive')).toBeInTheDocument();
    const follows = (earlier: Element, later: Element) =>
      Boolean(earlier.compareDocumentPosition(later) & Node.DOCUMENT_POSITION_FOLLOWING);
    const features = screen.getByRole('heading', { name: /Physical features/ });
    expect(follows(screen.getByLabelText('Inches'), heading)).toBe(true);
    expect(follows(heading, features)).toBe(true);
  });

  it("reads the chosen band's own authored cg_hint under the height (#3675 fix round 1)", () => {
    const towering = createMockDraft({
      ...draft,
      height_band: mockHeightBandTowering,
      height_bands: [mockHeightBandAverage, mockHeightBandTall, mockHeightBandTowering],
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={towering} />);
    expect(screen.getByText(mockHeightBandTowering.cg_hint)).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Towering' })).toHaveAttribute(
      'title',
      mockHeightBandTowering.cg_hint
    );
  });

  it('lists the bands the draft is offered, and a taller one only once a card opens it (#5315)', () => {
    const { unmount } = renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    expect(screen.getByRole('option', { name: 'Tall' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: /Towering/ })).toBeNull();
    unmount();
    const opened = createMockDraft({
      ...draft,
      height_bands: [mockHeightBandAverage, mockHeightBandTall, mockHeightBandTowering],
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={opened} />);
    expect(screen.getByRole('option', { name: 'Towering' })).toBeInTheDocument();
  });

  it('says nothing of the price on a button that cannot add a row', () => {
    renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    const add = screen.getByRole('button', { name: 'Add a striking feature' });
    expect(add).toBeDisabled();
    expect(add).toHaveAttribute('title', 'Choose a physical feature or add a marking first');
    expect(screen.queryByRole('tooltip')).toBeNull();
  });

  it('shows the Striking features block as a heading and one button, with the price in its hover', () => {
    const chosen = createMockDraft({
      ...draft,
      draft_data: { form_traits: { hair_color: black.id } },
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={chosen} />);
    expect(screen.getByRole('heading', { name: 'Striking features' })).toBeInTheDocument();
    const add = screen.getByRole('button', { name: 'Add a striking feature' });
    expect(add).toBeEnabled();
    expect(add).toHaveAccessibleDescription(
      'Each additional striking feature after the first costs 1 CG point'
    );
    expect(screen.getByRole('tooltip')).toHaveTextContent(
      'Each additional striking feature after the first costs 1 CG point'
    );
    // No counter and no other word about the price or about feature points.
    expect(screen.queryByText(/feature points/i)).toBeNull();
    expect(screen.queryByText(/free/i)).toBeNull();
    expect(screen.queryByRole('combobox', { name: 'Quality' })).toBeNull();
  });

  it('shows no block when the game offers no quality', () => {
    const none = createMockDraft({ ...draft, striking_qualities: [] });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={none} />);
    expect(screen.queryByRole('heading', { name: 'Striking features' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add a striking feature' })).toBeNull();
  });

  it('keeps the palette narrow on a trait with no striking feature', () => {
    renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    expect(screen.queryByRole('button', { name: 'Blue' })).toBeNull();
    expect(screen.queryByLabelText('Enter Uncanny color description')).toBeNull();
  });

  it('keeps the palette narrow on a trait that holds a striking feature (#5605)', () => {
    const striking = createMockDraft({
      ...draft,
      draft_data: { form_traits: { hair_color: black.id } },
      striking_features: [onTrait(1, 'hair_color', 'allure')],
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={striking} />);
    expect(screen.queryByRole('button', { name: 'Blue' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Black' })).toBeInTheDocument();
  });

  it('adds a row on a feature that has a value, and offers no feature without one', async () => {
    const user = userEvent.setup();
    vi.mocked(createStrikingFeature).mockResolvedValue(onTrait(1, 'hair_color', 'allure'));
    const haired = createMockDraft({
      ...draft,
      draft_data: { form_traits: { hair_color: black.id } },
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={haired} />);
    await user.click(screen.getByRole('button', { name: 'Add a striking feature' }));
    // Ears have no option chosen, so hair is the only feature a row can sit on.
    expect(createStrikingFeature).toHaveBeenCalledWith({ trait: 1, quality: 'allure' });
  });

  it('offers no row while no feature has a value', () => {
    renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    expect(screen.getByRole('button', { name: 'Add a striking feature' })).toBeDisabled();
  });

  it('shows a second row on a feature with the first row’s description, greyed', async () => {
    const user = userEvent.setup();
    const twice = createMockDraft({
      ...draft,
      draft_data: {
        form_traits: { hair_color: black.id },
        form_trait_descriptors: { hair_color: 'black as a crow' },
      },
      striking_features: [onTrait(1, 'hair_color', 'allure'), onTrait(2, 'hair_color', 'menace')],
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={twice} />);
    const first = within(screen.getByRole('group', { name: 'Alluring hair color' }));
    const second = within(screen.getByRole('group', { name: 'Menacing hair color' }));
    const own = first.getByRole('textbox', { name: 'Describe hair color' });
    const copy = second.getByRole('textbox', {
      name: 'The description of hair color, written on the row above',
    });
    expect(own).toHaveValue('black as a crow');
    expect(own).toHaveAttribute('placeholder', '<description>');
    expect(copy).toBeDisabled();
    expect(copy).toHaveValue('black as a crow');
    // The copy follows the first row as it is typed.
    await user.clear(own);
    await user.type(own, 'ink');
    expect(copy).toHaveValue('ink');
    // The quality a feature already holds is not offered on it again.
    const qualities = within(second.getByRole('combobox', { name: 'Quality' }));
    expect(qualities.queryByRole('option', { name: 'Alluring' })).toBeNull();
    expect(qualities.getByRole('option', { name: 'Majestic' })).toBeInTheDocument();
  });

  it('saves a trait’s description when its field is left', async () => {
    const user = userEvent.setup();
    const striking = createMockDraft({
      ...draft,
      draft_data: { form_traits: { hair_color: black.id } },
      striking_features: [onTrait(1, 'hair_color', 'allure')],
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={striking} />);
    await user.type(screen.getByRole('textbox', { name: 'Describe hair color' }), 'like ink');
    await user.tab();
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({
        data: {
          draft_data: expect.objectContaining({
            form_trait_descriptors: { hair_color: 'like ink' },
          }),
        },
      })
    );
  });

  // #5773: the whole of draft_data went back with every pick, so one old answer from
  // another stage that no longer fits made the server refuse the pick.
  it('sends only what the player changed', async () => {
    const user = userEvent.setup();
    const held = createMockDraft({
      ...draft,
      draft_data: {
        first_name: 'Wren',
        background: 'An old answer',
        form_traits: { hair_color: black.id, ear_type: pointed.id },
        form_trait_descriptors: { ear_type: 'notched' },
      },
      striking_features: [onTrait(1, 'hair_color', 'allure')],
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={held} />);
    await user.selectOptions(screen.getByLabelText(/^Ears/), String(feline.id));
    expect(mutate).toHaveBeenLastCalledWith({
      draftId: held.id,
      data: { draft_data: { form_traits: { hair_color: black.id, ear_type: feline.id } } },
    });
    await user.type(screen.getByRole('textbox', { name: 'Describe hair color' }), 'like ink');
    await user.tab();
    expect(mutate).toHaveBeenLastCalledWith({
      draftId: held.id,
      data: {
        draft_data: { form_trait_descriptors: { ear_type: 'notched', hair_color: 'like ink' } },
      },
    });
  });

  it('leaves an age that no longer fits as it is until the player types another (#5773)', async () => {
    const user = userEvent.setup();
    const old = createMockDraft({ ...draft, age: 40, age_min: 18, age_max: 20 });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={old} />);
    mutate.mockClear();
    const age = screen.getByLabelText('Age');
    await user.click(age);
    await user.tab();
    expect(mutate).not.toHaveBeenCalled();
    expect(age).toHaveValue(40);
    await user.clear(age);
    await user.type(age, '19');
    await user.tab();
    expect(mutate).toHaveBeenCalledWith({ draftId: old.id, data: { age: 19 } });
  });

  it('writes a marking’s description through the marking', async () => {
    const user = userEvent.setup();
    vi.mocked(listDraftMarkings).mockResolvedValue([
      { id: 9, body_region: 'face', kind: 'scar', name: 'Seam', description: '' },
    ]);
    vi.mocked(updateDraftMarking).mockResolvedValue({
      id: 9,
      body_region: 'face',
      kind: 'scar',
      name: 'Seam',
      description: 'a white seam',
    });
    const scarred = createMockDraft({
      ...draft,
      striking_features: [{ id: 3, trait: null, trait_name: '', marking: 9, quality: 'menace' }],
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={scarred} />);
    const line = await screen.findByRole('textbox', { name: 'Describe seam' });
    await user.type(line, 'a white seam');
    await user.tab();
    await waitFor(() =>
      expect(updateDraftMarking).toHaveBeenCalledWith(9, { description: 'a white seam' })
    );
    await screen.findByRole('group', { name: 'Menacing seam' });
    // The row's list names a marking with what and where it is.
    expect(screen.getByRole('option', { name: 'Seam (scar, face)' })).toBeInTheDocument();
  });

  it('names each row in the side panel', () => {
    const striking = createMockDraft({
      ...draft,
      draft_data: { form_traits: { hair_color: black.id } },
      striking_features: [onTrait(1, 'hair_color', 'allure'), onTrait(2, 'hair_color', 'menace')],
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={striking} />);
    expect(screen.getByText('Alluring hair color, Menacing hair color')).toBeInTheDocument();
  });

  it('lets go of a color only a striking trait may hold when its last row is removed', async () => {
    const user = userEvent.setup();
    vi.mocked(deleteStrikingFeature).mockResolvedValue(undefined);
    const blueHaired = createMockDraft({
      ...draft,
      draft_data: { form_traits: { hair_color: blue.id, ear_type: pointed.id } },
      striking_features: [onTrait(1, 'hair_color', 'allure')],
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={blueHaired} />);
    await user.click(screen.getByRole('button', { name: 'Remove alluring hair color' }));
    expect(deleteStrikingFeature).toHaveBeenCalledWith(1);
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith(
        expect.objectContaining({
          data: { draft_data: expect.objectContaining({ form_traits: { ear_type: pointed.id } }) },
        })
      )
    );
  });

  it('keeps a color the species lists when the last row is removed', async () => {
    const user = userEvent.setup();
    vi.mocked(deleteStrikingFeature).mockResolvedValue(undefined);
    const blackHaired = createMockDraft({
      ...draft,
      draft_data: { form_traits: { hair_color: black.id } },
      striking_features: [onTrait(1, 'hair_color', 'allure')],
    });
    renderWithCharacterCreationProviders(<AppearanceStage {...props} draft={blackHaired} />);
    await user.click(screen.getByRole('button', { name: 'Remove alluring hair color' }));
    await waitFor(() => expect(deleteStrikingFeature).toHaveBeenCalledWith(1));
    expect(mutate).not.toHaveBeenCalledWith(
      expect.objectContaining({ data: expect.objectContaining({ draft_data: expect.anything() }) })
    );
  });

  it('asks a marking’s name, kind and region on one line, the last two as dropdowns', async () => {
    const user = userEvent.setup();
    const { container } = renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    // Closed until asked for: most characters have no marking.
    expect(container.querySelector('.marking-row')).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Add marking' }));
    const row = container.querySelector('.marking-row') as HTMLElement;
    expect(within(row).getByLabelText('Name')).toHaveAttribute('type', 'text');
    expect(within(row).getByRole('combobox', { name: 'Kind' })).toHaveValue('tattoo');
    expect(within(row).getByRole('combobox', { name: 'Region' })).toHaveValue('torso');
    expect(screen.queryByRole('button', { name: 'Left Arm' })).toBeNull();
    // The close mark takes the form away unsaved, and it opens again empty.
    await user.type(within(row).getByLabelText('Name'), 'Seam');
    await user.click(screen.getByRole('button', { name: 'Close the new marking' }));
    expect(container.querySelector('.marking-row')).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Add marking' }));
    expect(screen.getByLabelText('Name')).toHaveValue('');
  });

  it('puts the markings and the striking features, as smaller headings, before the physical description', () => {
    renderWithCharacterCreationProviders(<AppearanceStage {...props} />);
    const features = screen.getByRole('heading', { level: 2, name: 'Physical features' });
    const markings = screen.getByRole('heading', { level: 3, name: 'Markings' });
    const striking = screen.getByRole('heading', { level: 3, name: 'Striking features' });
    const description = screen.getByRole('heading', { level: 2, name: 'Physical description' });
    const follows = (later: Element, earlier: Element) =>
      Boolean(earlier.compareDocumentPosition(later) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(follows(markings, features)).toBe(true);
    expect(follows(striking, markings)).toBe(true);
    expect(follows(description, striking)).toBe(true);
  });

  it('emits no class hook that cg.css has no rule for (#3667 shape)', () => {
    const striking = createMockDraft({
      ...draft,
      draft_data: { form_traits: { hair_color: black.id } },
      striking_features: [onTrait(1, 'hair_color', 'allure'), onTrait(2, 'hair_color', 'menace')],
    });
    const { container } = renderWithCharacterCreationProviders(
      <div className="interview">
        <AppearanceStage {...props} draft={striking} />
      </div>
    );
    expect(container.querySelectorAll('.striking-row')).toHaveLength(2);
    // Pre-existing folio-chassis classes with no rule reaching the bare
    // element (only a descendant selector, e.g. `.interview .leaf-body p`) -
    // ChapterLeaf/Marginalia primitives this stage mounts unchanged, not
    // created by this task's offers markup, same escape hatch every other
    // class-guard test uses.
    const styledElsewhere = new Set(['leaf-body', 'note-group']);
    expect(unreachableClasses(container, styledElsewhere)).toEqual([]);
  });
});
