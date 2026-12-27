/**
 * GiftStage Component Tests (#3630 folio)
 *
 * Covers the funnel-as-entries shell: step names/tags always render, later
 * steps stay gated (and their pickers unmounted) until the step before them
 * is done, and the stage holds no motif field (#5204). The individual pickers
 * (TraditionPicker, GiftSelector, TechniqueSelector, GlimpseSection) have their
 * own test files. The funnel has no Anima Check step (#5394).
 */

import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { GiftStage } from '../../components/GiftStage';
import type { DraftDistinctionEntry } from '@/types/distinctions';
import type {
  CGCombatStyleOption,
  CGTechniqueOption,
  CharacterDraft,
  GlimpseTagOption,
  OffersResponse,
  Resonance,
} from '../../types';
import {
  createMockDraft,
  mockBeginnings,
  mockCGExplanations,
  mockCGTechniqueOptionPool,
  mockPath,
  mockResonances,
  mockSelfTaughtTradition,
  mockTradition,
} from '../fixtures';
import { renderWithCharacterCreationProviders } from '../testUtils';

let traditions = [mockTradition];
let draftDistinctions: DraftDistinctionEntry[] = [];
let glimpseOffers: OffersResponse = { offers: [], terms: [], glimpse_cards: [] };
let glimpseTags: GlimpseTagOption[] = [];
let cgExplanations = mockCGExplanations;
// The Primal and outward cards the Resonance step offers: Flame is the only Primal one.
const strengthResonances: Resonance[] = [
  ...mockResonances,
  {
    id: 3,
    name: 'Mercy',
    affinity: 1,
    affinity_name: 'Celestial',
    description: 'Gentle with the fallen',
    codex_entry_id: null,
    color_hex: '#F2E9B8',
  },
];
let combatStyles: CGCombatStyleOption[] = [];
let techniqueOptions: CGTechniqueOption[] = [];
const updateDraftMutate = vi.fn();

vi.mock('../../queries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../queries')>()),
  useCGExplanations: () => ({ data: cgExplanations }),
  useResonances: () => ({ data: strengthResonances, isLoading: false }),
  useUpdateDraft: () => ({ mutate: updateDraftMutate, mutateAsync: vi.fn() }),
  useTraditions: () => ({ data: traditions, isLoading: false }),
  useSelectTradition: () => ({ mutate: vi.fn(), isPending: false }),
  useTraditionPerspectives: () => ({ data: [] }),
  useCGGifts: () => ({ data: [], isLoading: false }),
  useCGCombatStyles: () => ({ data: combatStyles }),
  useCGTechniqueOptions: () => ({ data: techniqueOptions, isLoading: false }),
  useGlimpseTags: () => ({ data: glimpseTags, isLoading: false }),
  useDraftOffers: () => ({
    data: glimpseOffers,
    isLoading: false,
    dataUpdatedAt: 1,
    isFetching: true,
  }),
  useCGPointBudget: () => ({ data: { starting_points: 100 } }),
}));
vi.mock('@/hooks/useDistinctions', () => ({
  useDraftDistinctions: () => ({ data: draftDistinctions }),
  useSyncDistinctions: () => ({ mutate: vi.fn() }),
  usePendingSync: () => null,
}));

beforeEach(() => {
  traditions = [mockTradition];
  draftDistinctions = [];
  glimpseOffers = { offers: [], terms: [], glimpse_cards: [] };
  glimpseTags = [];
  cgExplanations = mockCGExplanations;
  combatStyles = [];
  techniqueOptions = [];
  updateDraftMutate.mockReset();
});

describe('GiftStage (folio)', () => {
  it('shows the four steps as entries, later steps gated until the earlier is done', () => {
    const draft = createMockDraft({ selected_path: mockPath, selected_tradition: null });
    renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    const steps = screen.getByRole('list', { name: 'Gift steps' });
    expect(steps).toBeInTheDocument();
    expect(steps.children).toHaveLength(4);
    expect(screen.getByText('Step 1 of 4')).toBeInTheDocument();
    expect(screen.getByText('Choose a tradition first')).toBeInTheDocument();
    // A gated step's picker never mounts, so it never fires its queries.
    expect(screen.queryByRole('list', { name: 'Gifts' })).not.toBeInTheDocument();
  });

  // #5394: the magic check rolls the Path's stat and skill, and the anima ritual is
  // defined after creation, so the stage asks for no stat, skill or ritual name.
  it('asks for no Anima Check: no step, no side-panel row, no ritual name', () => {
    const draft = createMockDraft({
      selected_path: mockPath,
      selected_tradition: mockTradition,
      draft_data: {
        selected_gift_id: 1,
        selected_technique_ids: [1],
        gift_resonance_weights: [{ resonance_id: 2, weight: 10 }],
      },
    });
    const { container } = renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    // Every step is done, and the Resonance is the last of them.
    const steps = Array.from(screen.getByRole('list', { name: 'Gift steps' }).children);
    expect(steps).toHaveLength(4);
    expect(steps[3]).toHaveTextContent('Resonance');
    expect(steps[3]).toHaveTextContent('Step 4 of 4');
    expect(container).not.toHaveTextContent(/anima/i);
    expect(screen.queryByLabelText(/ritual name/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Statistic')).not.toBeInTheDocument();
  });

  // #5204: the motif and its facets are defined after creation, and the stage shows no
  // counter or note about how many techniques may be taken.
  it('asks for no motif or facets, and names the chosen technique in place of a count', () => {
    techniqueOptions = [mockCGTechniqueOptionPool];
    const draft = createMockDraft({
      selected_path: mockPath,
      selected_tradition: mockTradition,
      draft_data: {
        selected_gift_id: 1,
        selected_technique_ids: [mockCGTechniqueOptionPool.id],
      },
    });
    const { container } = renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(container).not.toHaveTextContent(/motif|facet|of 1 chosen|capped at/i);
    const row = Array.from(container.querySelectorAll('.record-rail .row')).find(
      (candidate) => candidate.querySelector('dt')?.textContent === 'Techniques'
    );
    expect(row?.querySelector('dd')).toHaveTextContent('Shadow Strike');
    const steps = Array.from(screen.getByRole('list', { name: 'Gift steps' }).children);
    expect(steps[2]).toHaveTextContent('Shadow Strike');
  });

  it("prints the tradition's state line on its entry", () => {
    const draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      selected_path: mockPath,
      selected_tradition: null,
    });
    renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(
      screen.getByText(
        'Living masters. They will teach you, and they will ask what you do with it.'
      )
    ).toBeInTheDocument();
  });

  it('names the Gifts and affinities a tradition teaches well on its entry (#4659)', () => {
    const draft = createMockDraft({
      selected_path: mockPath,
      selected_tradition: null,
      selected_beginnings: mockBeginnings,
    });
    renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    const line = screen.getByText(
      (_, el) => el?.tagName === 'P' && (el.textContent ?? '').startsWith('Teaches well')
    );
    expect(line).toHaveTextContent('Teaches well Gifts: Whispers of Shadow Affinity: Abyssal');
    expect(screen.getByText('Whispers of Shadow', { selector: '.tag' })).toBeInTheDocument();
  });

  it('names the affinity skills a tradition teaches on its entry (#5326)', () => {
    traditions = [
      { ...mockTradition, taught_skill_names: ['Reflection'] },
      { ...mockSelfTaughtTradition, taught_skill_names: ['Reflection', 'Heroism'] },
      {
        ...mockTradition,
        id: 3,
        name: 'The Ember Road',
        taught_skill_names: ['Reflection', 'Heroism', 'Villainy'],
      },
      { ...mockTradition, id: 4, name: 'The Quiet Way', taught_skill_names: [] },
    ];
    const draft = createMockDraft({
      selected_path: mockPath,
      selected_tradition: null,
      selected_beginnings: mockBeginnings,
    });
    renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.getByText('Teaches Reflection')).toBeInTheDocument();
    expect(screen.getByText('Teaches Reflection and Heroism')).toBeInTheDocument();
    expect(screen.getByText('Teaches Reflection, Heroism, and Villainy')).toBeInTheDocument();
    expect(screen.getAllByText(/^Teaches (Reflection|Heroism|Villainy)/)).toHaveLength(3);
  });

  describe('the resonance step (#5231)', () => {
    // The draft has training, so a step follows the Resonance and waits on it.
    const pickedDraft = (weights: { resonance_id: number; weight: number }[]) =>
      createMockDraft({
        selected_path: mockPath,
        selected_tradition: mockTradition,
        draft_data: {
          selected_gift_id: 1,
          selected_technique_ids: [1],
          gift_resonance_weights: weights,
        },
        magic_training: {
          ...createMockDraft().magic_training,
          total: 20,
          required_spend: 20,
          skills: [{ id: 3, name: 'Occult', value: 0, base: 0, max: 30 }],
        },
      });
    const resonanceStepRows = () =>
      Array.from(screen.getByRole('list', { name: 'Gift steps' }).children) as HTMLElement[];

    it('saves a second pick as the whole list, the feeling first', async () => {
      renderWithCharacterCreationProviders(
        <GiftStage
          draft={pickedDraft([{ resonance_id: 2, weight: 10 }])}
          onRegisterBeforeLeave={vi.fn()}
        />
      );
      await userEvent.click(screen.getByRole('button', { name: 'Helping them' }));
      // The side alone saves nothing: she picks the card herself.
      expect(JSON.stringify(updateDraftMutate.mock.calls)).not.toContain('gift_resonance_weights');
      await userEvent.click(screen.getByRole('button', { name: /Mercy/ }));
      expect(updateDraftMutate).toHaveBeenCalledWith({
        draftId: 1,
        data: {
          draft_data: {
            gift_resonance_weights: [
              { resonance_id: 2, weight: 7 },
              { resonance_id: 3, weight: 3 },
            ],
          },
        },
      });
    });

    it('says a side still wants its resonance, and holds her there (#5746)', async () => {
      const register = vi.fn();
      renderWithCharacterCreationProviders(
        <GiftStage
          draft={pickedDraft([{ resonance_id: 2, weight: 10 }])}
          onRegisterBeforeLeave={register}
        />
      );
      const leave = () => register.mock.lastCall![0]({ quiet: false });
      await userEvent.click(screen.getByRole('button', { name: 'Helping them' }));

      const line = screen.getByText('Pick a resonance for helping them.');
      expect(resonanceStepRows()[3]).not.toHaveClass('chosen');
      expect(resonanceStepRows()[4]).toHaveClass('closed');
      await expect(leave()).resolves.toBe(false);
      expect(line).toHaveFocus();

      await userEvent.click(screen.getByRole('button', { name: 'Neither' }));
      expect(screen.queryByText('Pick a resonance for helping them.')).not.toBeInTheDocument();
      expect(resonanceStepRows()[3]).toHaveClass('chosen');
      await expect(leave()).resolves.toBe(true);
    });

    it('reads as chosen, naming the feeling and then the second pick', () => {
      renderWithCharacterCreationProviders(
        <GiftStage
          draft={pickedDraft([
            { resonance_id: 2, weight: 7 },
            { resonance_id: 1, weight: 3 },
          ])}
          onRegisterBeforeLeave={vi.fn()}
        />
      );
      const steps = resonanceStepRows();
      expect(steps[3]).toHaveClass('chosen');
      expect(steps[3]).toHaveTextContent('Flame, Shadow');
      expect(steps[3]).toHaveTextContent('Resonance');
      expect(within(steps[3]).getAllByText('Resonance')).toHaveLength(1);
      expect(steps[4]).not.toHaveClass('closed');
    });

    it('stays open after a pick completes it, and arrives folded when already complete', async () => {
      const complete = [{ resonance_id: 2, weight: 10 }];
      const { rerender } = renderWithCharacterCreationProviders(
        <GiftStage draft={pickedDraft([])} onRegisterBeforeLeave={vi.fn()} />
      );
      expect(resonanceStepRows()[3].querySelector('details')).toHaveAttribute('open');
      await userEvent.click(screen.getByRole('button', { name: /Flame/ }));
      // The save lands and one feeling alone completes the step.
      rerender(<GiftStage draft={pickedDraft(complete)} onRegisterBeforeLeave={vi.fn()} />);
      const steps = resonanceStepRows();
      expect(steps[3]).toHaveClass('chosen');
      expect(steps[3].querySelector('details')).toHaveAttribute('open');
      expect(screen.getByRole('button', { name: 'Helping them' })).toBeInTheDocument();
    });

    it('shows a step that arrives already complete folded', () => {
      renderWithCharacterCreationProviders(
        <GiftStage
          draft={pickedDraft([{ resonance_id: 2, weight: 10 }])}
          onRegisterBeforeLeave={vi.fn()}
        />
      );
      const steps = resonanceStepRows();
      expect(steps[3]).toHaveClass('chosen');
      expect(steps[3].querySelector('details')).not.toHaveAttribute('open');
    });

    it('is not done for a draft saved under the old rule with three picks', () => {
      renderWithCharacterCreationProviders(
        <GiftStage
          draft={pickedDraft([
            { resonance_id: 2, weight: 5 },
            { resonance_id: 1, weight: 3 },
            { resonance_id: 3, weight: 2 },
          ])}
          onRegisterBeforeLeave={vi.fn()}
        />
      );
      const steps = resonanceStepRows();
      expect(steps[3]).not.toHaveClass('chosen');
      expect(steps[3].querySelector('details')).toHaveAttribute('open');
      expect(steps[4]).toHaveClass('closed');
      expect(steps[4]).toHaveTextContent('Choose a resonance first');
      // What she sees is what she must redo: nothing in the step reads as chosen.
      expect(steps[3].querySelectorAll('[aria-pressed="true"]')).toHaveLength(0);
    });

    it('is not done for a partial spread, and shows it as chosen nowhere', () => {
      renderWithCharacterCreationProviders(
        <GiftStage
          draft={pickedDraft([{ resonance_id: 2, weight: 4 }])}
          onRegisterBeforeLeave={vi.fn()}
        />
      );
      const steps = resonanceStepRows();
      expect(steps[3]).not.toHaveClass('chosen');
      expect(steps[3].querySelectorAll('[aria-pressed="true"]')).toHaveLength(0);
      expect(steps[4]).toHaveClass('closed');
    });
  });

  describe('the magical training step (#4659)', () => {
    const trainedDraft = (
      allocated: number,
      { giftId = 1, resonanceId = 2 }: { giftId?: number | null; resonanceId?: number | null } = {}
    ) =>
      createMockDraft({
        selected_path: mockPath,
        selected_tradition: mockTradition,
        draft_data: {
          selected_gift_id: giftId,
          gift_resonance_weights:
            resonanceId == null ? [] : [{ resonance_id: resonanceId, weight: 10 }],
        },
        magic_training: {
          ...createMockDraft().magic_training,
          base_sources: [{ name: 'Tradition Training', rank: 1, points: 20, show_rank: true }],
          total: 20,
          required_spend: 20,
          step: 10,
          allocated,
          skills: [{ id: 3, name: 'Occult', value: allocated, base: 0, max: 30 }],
        },
      });

    /** The funnel's own steps, in order (each a direct child of the Gift steps list). */
    const funnelSteps = () =>
      Array.from(screen.getByRole('list', { name: 'Gift steps' }).children) as HTMLElement[];

    it('is its own step after the Resonance, open while the pool is unspent', () => {
      renderWithCharacterCreationProviders(
        <GiftStage draft={trainedDraft(0)} onRegisterBeforeLeave={vi.fn()} />
      );
      const steps = funnelSteps();
      // The training is the last step: nothing follows it (#5394).
      expect(steps).toHaveLength(5);
      // Its affinity bonus reads the resonance, so it comes after that step.
      expect(steps[3]).toHaveTextContent('Resonance');
      expect(steps[3]).not.toHaveTextContent('Training from');
      const training = steps[4];
      expect(training).toHaveTextContent('Training from The Whispering Path');
      expect(training).toHaveTextContent('Step 5 of 5');
      expect(training.querySelector('details')).toHaveAttribute('open');
      // The Tradition step above it is closed once chosen; the block is not inside it.
      expect(steps[0].querySelector('details')).not.toHaveAttribute('open');
      expect(steps[0]).not.toHaveTextContent('Training from');
      expect(screen.getByText(/Remaining/)).toHaveTextContent('Remaining 20');
    });

    it('closes and reads as chosen once the pool is spent exactly', () => {
      renderWithCharacterCreationProviders(
        <GiftStage draft={trainedDraft(20)} onRegisterBeforeLeave={vi.fn()} />
      );
      const training = funnelSteps()[4];
      expect(training.querySelector('details')).not.toHaveAttribute('open');
      expect(training).toHaveClass('chosen');
    });

    it('is gated until a resonance is chosen', () => {
      renderWithCharacterCreationProviders(
        <GiftStage draft={trainedDraft(0, { resonanceId: null })} onRegisterBeforeLeave={vi.fn()} />
      );
      const training = funnelSteps()[4];
      expect(training).toHaveClass('closed');
      expect(training).toHaveTextContent('Choose a resonance first');
      expect(training.querySelector('details')).not.toHaveAttribute('open');
      expect(screen.queryByText(/Remaining/)).not.toBeInTheDocument();
    });

    it('is gated until a Gift is chosen', () => {
      renderWithCharacterCreationProviders(
        <GiftStage draft={trainedDraft(0, { giftId: null })} onRegisterBeforeLeave={vi.fn()} />
      );
      const training = funnelSteps()[4];
      expect(training).toHaveClass('closed');
      expect(training).toHaveTextContent('Choose a gift first');
      expect(training.querySelector('details')).not.toHaveAttribute('open');
    });
  });

  describe('the fighting style step (#4921)', () => {
    const dance: CGCombatStyleOption = {
      id: 7,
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
    };
    const mask: CGCombatStyleOption = {
      ...dance,
      id: 8,
      name: 'The Iron Mask',
      description: '',
      defense_style: 'gear_soak',
      defense_style_display: 'Mitigation',
      armor_share_tenths: 10,
      hit_stat_name: null,
      weapon_kinds: [{ value: 'melee_two_hand', label: 'Two-Handed Melee' }],
      armor_kinds: [
        { value: 'medium_armor', label: 'Medium Armor' },
        { value: 'heavy_armor', label: 'Heavy Armor' },
      ],
    };
    const styledDraft = (styleId: number | null, allocated = 0) =>
      createMockDraft({
        selected_path: mockPath,
        selected_tradition: mockTradition,
        selected_combat_style: styleId,
        draft_data: {
          selected_gift_id: 1,
          gift_resonance_weights: [{ resonance_id: 2, weight: 10 }],
        },
        magic_training: {
          ...createMockDraft().magic_training,
          total: 20,
          required_spend: 20,
          step: 10,
          allocated,
          skills: [{ id: 3, name: 'The Daring Dance', value: allocated, base: 0, max: 30 }],
        },
      });
    const funnelSteps = () =>
      Array.from(screen.getByRole('list', { name: 'Gift steps' }).children) as HTMLElement[];

    it("lists the Tradition's styles after the Resonance, with how each attacks and defends", () => {
      combatStyles = [dance, mask];
      renderWithCharacterCreationProviders(
        <GiftStage draft={styledDraft(null)} onRegisterBeforeLeave={vi.fn()} />
      );
      const steps = funnelSteps();
      expect(steps).toHaveLength(6);
      const step = steps[4];
      expect(step).toHaveTextContent('Fighting style');
      expect(step).toHaveTextContent('Step 5 of 6');
      expect(step.querySelector('details')).toHaveAttribute('open');
      const list = within(step).getByRole('list', { name: 'Fighting styles' });
      expect(list).toHaveTextContent('one-handed melee, thrown (hits with Agility)');
      expect(list).toHaveTextContent('evasion (light armor, 3 of 10 counts)');
      expect(list).toHaveTextContent('two-handed melee');
      expect(list).toHaveTextContent('mitigation (medium armor or heavy armor, all of it counts)');
      expect(list).not.toHaveTextContent(/vow/i);
      // The training waits on the style, whose skill its list holds.
      expect(steps[5]).toHaveTextContent('Choose a style first');
    });

    it('says a style with no weapon kind attacks with magic (#5961)', () => {
      combatStyles = [{ ...dance, hit_stat_name: null, weapon_kinds: [] }];
      renderWithCharacterCreationProviders(
        <GiftStage draft={styledDraft(null)} onRegisterBeforeLeave={vi.fn()} />
      );
      const list = screen.getByRole('list', { name: 'Fighting styles' });
      expect(list).toHaveTextContent(/attacks\s*magic/i);
    });

    it('saves the chosen style', async () => {
      combatStyles = [dance, mask];
      renderWithCharacterCreationProviders(
        <GiftStage draft={styledDraft(null)} onRegisterBeforeLeave={vi.fn()} />
      );
      // The name row's Select mark (the foot door carries the same label).
      await userEvent.click(screen.getAllByRole('button', { name: 'Select The Iron Mask' })[0]);
      expect(updateDraftMutate).toHaveBeenCalledWith({
        draftId: 1,
        data: { selected_combat_style_id: 8 },
      });
    });

    it('reads as chosen and opens the training once a style is picked', () => {
      combatStyles = [dance, mask];
      renderWithCharacterCreationProviders(
        <GiftStage draft={styledDraft(7)} onRegisterBeforeLeave={vi.fn()} />
      );
      const steps = funnelSteps();
      expect(steps[4]).toHaveClass('chosen');
      expect(steps[4].querySelector('details')).not.toHaveAttribute('open');
      expect(steps[5]).not.toHaveClass('closed');
      expect(steps[5]).toHaveTextContent('The Daring Dance');
    });

    it('is absent for a Tradition that teaches no style', () => {
      renderWithCharacterCreationProviders(
        <GiftStage draft={styledDraft(null)} onRegisterBeforeLeave={vi.fn()} />
      );
      expect(screen.queryByText('Fighting style')).not.toBeInTheDocument();
      expect(funnelSteps()).toHaveLength(5);
    });
  });

  it('has no training step when the draft has no training', () => {
    const draft = createMockDraft({ selected_path: mockPath, selected_tradition: mockTradition });
    renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.queryByText(/Training from/)).not.toBeInTheDocument();
    expect(screen.getByText('Step 1 of 4')).toBeInTheDocument();
  });

  it('mounts the schooling stances under a chosen living-masters tradition', () => {
    const draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      selected_path: mockPath,
      selected_tradition: mockTradition,
    });
    renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.getByText('Newly taken in')).toBeInTheDocument();
    expect(screen.getByText('Trained for years')).toBeInTheDocument();
    expect(screen.getByText('Raised within it')).toBeInTheDocument();
  });

  it('substitutes the {tradition} token in the schooling label, fallback and authored', () => {
    const draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      selected_path: mockPath,
      selected_tradition: mockTradition,
    });
    const { unmount } = renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.getByText('Schooling in The Whispering Path')).toBeInTheDocument();
    unmount();

    cgExplanations = {
      ...mockCGExplanations,
      gift_schooling_label: 'How you trained with {tradition}',
    };
    renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.getByText('How you trained with The Whispering Path')).toBeInTheDocument();
  });

  it('prints the refund and mounts no schooling for a self-taught tradition', () => {
    traditions = [mockSelfTaughtTradition];
    const draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      selected_path: mockPath,
      selected_tradition: mockSelfTaughtTradition,
    });
    renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.getByText('Self-taught · slower to learn')).toBeInTheDocument();
    expect(screen.getByText('Awards 75')).toBeInTheDocument();
    expect(screen.queryByText('Newly taken in')).not.toBeInTheDocument();
    expect(screen.queryByText(/Schooling in/)).not.toBeInTheDocument();
  });

  it('mounts the label and two stances for a teachers-gone tradition (the server decides)', () => {
    const orphaned = {
      ...mockTradition,
      id: 3,
      name: 'The Last Lamp',
      state: 'teachers_gone' as const,
      schooling: mockTradition.schooling.slice(0, 2),
    };
    traditions = [orphaned];
    const draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      selected_path: mockPath,
      selected_tradition: orphaned,
    });
    renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.getByText('Schooling in The Last Lamp')).toBeInTheDocument();
    expect(screen.getByText('Newly taken in')).toBeInTheDocument();
    expect(screen.getByText('Trained for years')).toBeInTheDocument();
    expect(screen.queryByText('Raised within it')).not.toBeInTheDocument();
  });

  it('rail shows the tradition name plainly with no schooling picked', () => {
    const draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      selected_path: mockPath,
      selected_tradition: mockTradition,
    });
    const { container } = renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    const rail = within(container.querySelector('.record-rail')!);
    expect(rail.getByText('The Whispering Path')).toBeInTheDocument();
  });

  it('rail appends the schooling pick to the tradition name', () => {
    draftDistinctions = [
      {
        distinction_id: 77,
        distinction_name: 'Tradition Training',
        distinction_slug: 'tradition-training',
        category_slug: 'magic',
        rank: 1,
        max_rank: 1,
        cost: 1,
        notes: '',
        offer_ids: [201],
        sources: ['Trained for years'],
        arrivals: ['choice'],
      },
    ];
    const draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      selected_path: mockPath,
      selected_tradition: mockTradition,
    });
    const { container } = renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    const rail = within(container.querySelector('.record-rail')!);
    expect(rail.getByText('The Whispering Path')).toBeInTheDocument();
    expect(rail.getByText('Trained for years')).toBeInTheDocument();
  });

  it('rail has no "Techniques to pick" row beside "Techniques" (#5199)', () => {
    const draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      selected_path: mockPath,
      selected_tradition: mockTradition,
      starting_technique_picks: 3,
    });
    const { container } = renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    const rail = within(container.querySelector('.record-rail')!);
    expect(rail.queryByText('Techniques to pick')).not.toBeInTheDocument();
    expect(rail.getByText('Techniques')).toBeInTheDocument();
  });

  it('rail shows the CG points every stage shows: spent of spent plus remaining', () => {
    const draft = createMockDraft({
      selected_path: mockPath,
      cg_points_spent: 42,
      cg_points_remaining: 58,
    });
    const { container } = renderWithCharacterCreationProviders(
      <GiftStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    const rail = within(container.querySelector('.record-rail')!);
    expect(rail.getByText('CG points')).toBeInTheDocument();
    expect(rail.getByText('42 of 100 spent')).toBeInTheDocument();
  });

  describe('the Glimpse rows of the side panel (#5292)', () => {
    const answer = (
      id: number,
      axis: GlimpseTagOption['axis'],
      name: string,
      cardName?: string
    ): GlimpseTagOption => ({
      id,
      axis,
      name,
      slug: name.toLowerCase(),
      description: '',
      example: '',
      sort_order: id,
      stands_alone: false,
      offers: cardName
        ? [
            {
              offer_id: id * 10,
              distinction_id: id * 10,
              name: cardName,
              player_line: '',
              cost_per_rank: 20,
              max_rank: 1,
              effect_line: '+Anima',
            },
          ]
        : [],
    });
    const given = (axis: string, name: string) => ({ distinction_id: 1, name, axis });
    const noCards = (): OffersResponse => ({ offers: [], terms: [], glimpse_cards: [] });

    const stage = (draftData: CharacterDraft['draft_data']) => (
      <GiftStage
        draft={createMockDraft({ selected_path: mockPath, draft_data: draftData })}
        onRegisterBeforeLeave={vi.fn()}
      />
    );

    const railRows = (draftData: CharacterDraft['draft_data']) =>
      rowsIn(renderWithCharacterCreationProviders(stage(draftData)).container);

    function rowsIn(container: HTMLElement) {
      const rows: Record<string, string> = {};
      for (const row of container.querySelectorAll('.record-rail .row')) {
        rows[row.querySelector('dt')!.textContent!] = row.querySelector('dd')!.textContent!;
      }
      return rows;
    }

    beforeEach(() => {
      glimpseTags = [
        answer(1, 'TRIGGER', 'Crisis', 'Crisisborn'),
        answer(2, 'REFLECTION', 'Radiant', 'Glimmering'),
        answer(3, 'TONE', 'Grief'),
        answer(4, 'WITNESS', 'Public'),
      ];
    });

    it('reads the card each answered part gave, with no price, and names the parts that gave none', () => {
      glimpseOffers = { ...noCards(), glimpse_cards: [given('TRIGGER', 'Crisisborn')] };
      const rows = railRows({ glimpse_tag_ids: [1, 3, 4] });

      expect(rows['Trigger']).toBe('Crisisborn');
      expect(rows['The Reflection']).toBe('not yet chosen');
      expect(rows['Tone']).toBe('no card');
      expect(rows['Consequence']).toBe('not yet chosen');
      // A part that gives no card has no row.
      expect(rows).not.toHaveProperty('Witness & Secrecy');
    });

    it('after a blackout the two parts it took read "not asked" and the marking card is held', () => {
      glimpseOffers = {
        ...noCards(),
        glimpse_cards: [given('TRIGGER', 'Crisisborn'), given('', 'Glimpse Mystery')],
      };
      const rows = railRows({ glimpse_tag_ids: [1, 2], glimpse_memory: 'blacked_out' });

      expect(rows['Trigger']).toBe('Crisisborn');
      expect(rows['The Reflection']).toBe('not asked');
      expect(rows['Tone']).toBe('not asked');
      expect(rows['Glimpse Mystery']).toBe('held');
    });

    it('with no memory no part is asked and the marking card is held', () => {
      glimpseOffers = {
        ...noCards(),
        glimpse_cards: [given('', 'Glimpse Mystery')],
      };
      const rows = railRows({ glimpse_tag_ids: [1], glimpse_memory: 'no_memory' });

      expect(rows['Trigger']).toBe('not asked');
      expect(rows['Glimpse Mystery']).toBe('held');
    });

    it('with the Glimpse left for later no part is asked and nothing is held', () => {
      const rows = railRows({ glimpse_tag_ids: [1], glimpse_memory: 'later' });

      expect(rows['Consequence']).toBe('not asked');
      expect(rows).not.toHaveProperty('Glimpse Mystery');
    });

    // Regression for a card that the draft does not get, named for the length of every save.
    it('the card printed on an answer stands in only until the list was read for it', () => {
      const { container, rerender } = renderWithCharacterCreationProviders(
        stage({ glimpse_tag_ids: [2] })
      );
      expect(rowsIn(container)['The Reflection']).toBe('no card');

      rerender(stage({ glimpse_tag_ids: [2, 1] }));
      expect(rowsIn(container)['Trigger']).toBe('Crisisborn');
      expect(rowsIn(container)['The Reflection']).toBe('no card');
    });
  });
});
