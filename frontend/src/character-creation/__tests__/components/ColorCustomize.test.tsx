/**
 * The Customize panel of a color feature (#5611), on its `TraitBlock`.
 *
 * The page does no color work: it sends the feature's whole coloring and shows the
 * words the server answers with. So these tests hold what is sent and that the answer
 * is what shows; the names themselves are the server's (the journeys in
 * `src/integration_tests/test_color_customization_journeys.py` hold those).
 */

import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { saveDraftColoring } from '../../api';
import { TraitBlock } from '../../components/appearance/TraitBlock';
import { DRAFT_UPDATE_MUTATION_KEY, characterCreationKeys } from '../../queries';
import type {
  CharacterDraft,
  DraftColoring,
  FormTrait,
  FormTraitOption,
  ShownColor,
} from '../../types';
import { createMockDraft } from '../fixtures';

vi.mock('../../api', () => ({ saveDraftColoring: vi.fn() }));

const shadesOf = (hex: string) =>
  ['pale', 'light', '', 'deep', 'dark'].map((shade, step) => ({
    shade,
    label: shade === '' ? 'Neutral (unshaded)' : shade[0].toUpperCase() + shade.slice(1),
    // Five told-apart colors are all the page needs; the real ones are the server's.
    color_hex: shade === '' ? hex : `#${String(step).repeat(6)}`,
  }));

const auburn: FormTraitOption = {
  id: 5,
  name: 'auburn',
  display_name: 'Auburn',
  sort_order: 1,
  color_hex: '#7a3220',
  shades: shadesOf('#7a3220'),
  uncanny: false,
};
const blonde: FormTraitOption = {
  id: 6,
  name: 'blonde',
  display_name: 'Blonde',
  sort_order: 2,
  color_hex: '#d9b96a',
  shades: shadesOf('#d9b96a'),
  uncanny: false,
};
const multihued: FormTraitOption = {
  id: 7,
  name: 'multihued',
  display_name: 'Multihued',
  sort_order: 3,
  color_hex: '',
  shades: [],
  uncanny: false,
};

const uncannyOption: FormTraitOption = {
  id: 8,
  name: 'unnatural',
  display_name: 'Uncanny',
  sort_order: 4,
  color_hex: '',
  shades: [],
  uncanny: true,
};

const hair: FormTrait = {
  id: 1,
  name: 'hair_color',
  display_name: 'Hair color',
  trait_type: 'color',
  eye: false,
  describe_hint: 'Hair color:',
  plain_pattern: 'Single Colored',
  patterns: [
    { value: 'streaks', label: 'Streaks', base_place: 'Hair', second_place: 'Streaks' },
    { value: 'two_tone', label: 'Two-tone', base_place: 'Top', second_place: 'Underneath' },
  ],
};

function shown(option: FormTraitOption, overrides: Partial<ShownColor> = {}): ShownColor {
  return {
    option: option.id,
    name: option.display_name,
    shade: '',
    color_hex: option.color_hex,
    description: '',
    uncanny: false,
    custom: false,
    words: option.display_name,
    shades: option.shades ?? [],
    ...overrides,
  };
}

function coloring(overrides: Partial<DraftColoring>): DraftColoring {
  return {
    id: 90,
    trait: hair.id,
    trait_name: hair.name,
    pattern: '',
    base_color: shown(auburn),
    second_color: null,
    words: 'Auburn',
    ...overrides,
  };
}

/** The feature as the stage draws it: the pick and the row come from the draft held. */
function Feature({ onSelect }: { onSelect: (id: number | null) => void }) {
  const { data: draft } = useQuery<CharacterDraft>({
    queryKey: characterCreationKeys.draft(),
    queryFn: () => Promise.reject(new Error('the test sets the draft')),
    enabled: false,
  });
  if (!draft) return null;
  return (
    <div className="interview">
      <TraitBlock
        trait={hair}
        options={[auburn, blonde, multihued, uncannyOption]}
        ownIds={new Set([auburn.id, blonde.id, multihued.id])}
        selectedId={draft.draft_data.form_traits?.[hair.name] ?? null}
        onSelect={onSelect}
        draftId={draft.id}
        coloring={draft.colorings.find((c) => c.trait === hair.id) ?? null}
      />
    </div>
  );
}

function renderFeature(colorings: DraftColoring[] = [], pick: number | null = auburn.id) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const base = createMockDraft({});
  client.setQueryData<CharacterDraft>(characterCreationKeys.draft(), {
    ...base,
    colorings,
    draft_data: { ...base.draft_data, form_traits: pick === null ? {} : { [hair.name]: pick } },
  });
  const onSelect = vi.fn();
  render(
    <QueryClientProvider client={client}>
      <Feature onSelect={onSelect} />
    </QueryClientProvider>
  );
  return { onSelect, client };
}

describe('the Customize panel of a color', () => {
  beforeEach(() => {
    vi.mocked(saveDraftColoring).mockReset();
  });

  it('is closed until asked for, and absent with no color chosen', async () => {
    const user = userEvent.setup();
    renderFeature([], null);
    expect(screen.queryByRole('button', { name: 'Hair color: customize' })).toBeNull();

    renderFeature();
    expect(screen.queryByText('Shade')).toBeNull();
    // The option that stands for an uncanny color is no swatch: it has no color.
    expect(screen.getAllByRole('button', { name: 'Multihued' })).not.toHaveLength(0);
    expect(screen.queryByRole('button', { name: 'Uncanny' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Hair color: customize' }));
    expect(screen.getByText('Shade')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Hair color: done' }));
    expect(screen.queryByText('Shade')).toBeNull();
  });

  it('sends a shade as the whole coloring and shows the words the server answers', async () => {
    const user = userEvent.setup();
    vi.mocked(saveDraftColoring).mockResolvedValue(
      coloring({
        base_color: shown(auburn, { shade: 'deep', color_hex: '#333333', words: 'Auburn, deep' }),
        words: 'Auburn, deep',
      })
    );
    renderFeature();
    await user.click(screen.getByRole('button', { name: 'Hair color: customize' }));
    await user.click(screen.getByRole('button', { name: 'Hair color: Deep' }));

    expect(saveDraftColoring).toHaveBeenCalledWith({
      trait: hair.id,
      base: { option: auburn.id, shade: 'deep', description: '' },
    });
    expect(await screen.findByText('Auburn, deep')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Hair color: Deep' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    // The mix is drawn once the feature is customized.
    expect(screen.getByTestId('coloring')).toBeInTheDocument();
  });

  it('adds a second color in the pale shade of the first and names its place', async () => {
    const user = userEvent.setup();
    vi.mocked(saveDraftColoring).mockResolvedValue(
      coloring({
        pattern: 'streaks',
        second_color: shown(auburn, { shade: 'pale', words: 'Auburn, pale' }),
        words: 'Auburn, with pale auburn streaks',
      })
    );
    renderFeature();
    await user.click(screen.getByRole('button', { name: 'Hair color: customize' }));
    await user.selectOptions(screen.getByRole('combobox'), 'streaks');

    expect(saveDraftColoring).toHaveBeenCalledWith({
      trait: hair.id,
      base: { option: auburn.id },
      pattern: 'streaks',
      second: { option: auburn.id, shade: 'pale' },
    });
    expect(await screen.findByText('Auburn, with pale auburn streaks')).toBeInTheDocument();
    // Each color's row is named for its place, and Multihued is no color to mix in.
    expect(screen.getByText('Hair')).toBeInTheDocument();
    const streaks = screen.getByRole('group', { name: /Streaks/ });
    expect(within(streaks).getByRole('button', { name: 'Blonde' })).toBeInTheDocument();
    expect(within(streaks).queryByRole('button', { name: 'Multihued' })).toBeNull();
  });

  it('keeps the pattern and the second color when another swatch is pressed', async () => {
    const user = userEvent.setup();
    const streaked = coloring({
      pattern: 'streaks',
      base_color: shown(auburn, { shade: 'deep', words: 'Auburn, deep' }),
      second_color: shown(blonde, { shade: 'light', words: 'Blonde, light' }),
      words: 'Auburn, deep, with light blonde streaks',
    });
    vi.mocked(saveDraftColoring).mockResolvedValue(
      coloring({
        pattern: 'streaks',
        base_color: shown(blonde),
        second_color: shown(blonde, { shade: 'light', words: 'Blonde, light' }),
        words: 'Blonde, with light blonde streaks',
      })
    );
    const { onSelect } = renderFeature([streaked]);
    const strip = screen.getByRole('group', { name: /Hair color/ });
    await user.click(within(strip).getByRole('button', { name: 'Blonde' }));

    // The new color starts at its own shade; the draft's plain save is not used.
    expect(saveDraftColoring).toHaveBeenCalledWith({
      trait: hair.id,
      base: { option: blonde.id },
      pattern: 'streaks',
      second: { option: blonde.id, shade: 'light', description: '' },
    });
    expect(onSelect).not.toHaveBeenCalled();
    expect(await screen.findByText('Blonde, with light blonde streaks')).toBeInTheDocument();
  });

  it('shows the refusal in the server’s words and keeps what was chosen', async () => {
    const user = userEvent.setup();
    vi.mocked(saveDraftColoring).mockRejectedValue(
      new Error('Invalid color for current heritage.')
    );
    renderFeature();
    await user.click(screen.getByRole('button', { name: 'Hair color: customize' }));
    fireEvent.change(screen.getByLabelText('Hair color: Color'), {
      target: { value: '#3f9c8c' },
    });

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Invalid color for current heritage.'
    );
    expect(saveDraftColoring).toHaveBeenCalledWith({
      trait: hair.id,
      base: { color_hex: '#3f9c8c', description: '' },
    });
    expect(screen.getByText('Auburn', { selector: '.trait-chosen' })).toBeInTheDocument();
  });

  it('tags an uncanny color, draws it as one more swatch and asks for a description', async () => {
    const user = userEvent.setup();
    const teal = coloring({
      base_color: {
        option: 9,
        name: 'Teal',
        shade: '',
        color_hex: '#3f9c8c',
        description: '',
        uncanny: true,
        custom: true,
        words: 'Teal',
        shades: shadesOf('#3f9c8c'),
      },
      words: 'Teal',
    });
    vi.mocked(saveDraftColoring).mockResolvedValue(
      coloring({
        base_color: { ...teal.base_color, description: 'sea-glass', words: 'Teal (sea-glass)' },
        words: 'Teal (sea-glass)',
      })
    );
    renderFeature([teal], 9);
    expect(screen.getByText('Uncanny')).toBeInTheDocument();
    const wheelSwatch = screen.getByRole('button', { name: 'Teal' });
    expect(wheelSwatch).toHaveClass('beyond');
    expect(wheelSwatch).toHaveAttribute('aria-pressed', 'true');

    await user.click(screen.getByRole('button', { name: 'Hair color: customize' }));
    const box = screen.getByLabelText('Hair color: Enter Uncanny color description');
    expect(box).toHaveAttribute('placeholder', 'Hair color:');
    fireEvent.change(box, { target: { value: 'sea-glass' } });

    expect(await screen.findByText('Teal (sea-glass)')).toBeInTheDocument();
    expect(saveDraftColoring).toHaveBeenCalledWith({
      trait: hair.id,
      base: { color_hex: '#3f9c8c', description: 'sea-glass' },
      pattern: '',
      second: null,
    });
  });

  it('sends only the newest change made while a save is out', async () => {
    const user = userEvent.setup();
    let answer: (row: DraftColoring) => void = () => {};
    vi.mocked(saveDraftColoring)
      .mockImplementationOnce(
        () =>
          new Promise<DraftColoring>((resolve) => {
            answer = resolve;
          })
      )
      .mockResolvedValue(
        coloring({
          base_color: shown(auburn, { custom: true, color_hex: '#333333', words: 'Auburn, dark' }),
          words: 'Auburn, dark',
        })
      );
    renderFeature();
    await user.click(screen.getByRole('button', { name: 'Hair color: customize' }));
    const wheel = screen.getByLabelText('Hair color: Color');
    fireEvent.change(wheel, { target: { value: '#111111' } });
    await waitFor(() => expect(saveDraftColoring).toHaveBeenCalledTimes(1));
    fireEvent.change(wheel, { target: { value: '#222222' } });
    fireEvent.change(wheel, { target: { value: '#333333' } });
    expect(saveDraftColoring).toHaveBeenCalledTimes(1);

    answer(coloring({ words: 'Auburn, first answer' }));
    expect(await screen.findByText('Auburn, dark')).toBeInTheDocument();
    // The color in between was never sent, and the first answer never shown.
    expect(saveDraftColoring).toHaveBeenCalledTimes(2);
    expect(saveDraftColoring).toHaveBeenLastCalledWith({
      trait: hair.id,
      base: { color_hex: '#333333', description: '' },
    });
    expect(screen.queryByText('Auburn, first answer')).toBeNull();
  });

  it('draws an accepted save whose answer was passed over when the next one is refused', async () => {
    // Deep is accepted while the wheel color waits; the wheel color is then refused.
    // The server holds Deep, so the page shows Deep beside the refusal.
    const user = userEvent.setup();
    let answer: (row: DraftColoring) => void = () => {};
    vi.mocked(saveDraftColoring)
      .mockImplementationOnce(
        () =>
          new Promise<DraftColoring>((resolve) => {
            answer = resolve;
          })
      )
      .mockRejectedValue(new Error('Invalid color for current heritage.'));
    renderFeature();
    await user.click(screen.getByRole('button', { name: 'Hair color: customize' }));
    await user.click(screen.getByRole('button', { name: 'Hair color: Deep' }));
    fireEvent.change(screen.getByLabelText('Hair color: Color'), {
      target: { value: '#3f9c8c' },
    });

    answer(
      coloring({
        base_color: shown(auburn, { shade: 'deep', color_hex: '#333333', words: 'Auburn, deep' }),
        words: 'Auburn, deep',
      })
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Invalid color for current heritage.'
    );
    expect(screen.getByText('Auburn, deep')).toBeInTheDocument();
    expect(saveDraftColoring).toHaveBeenCalledTimes(2);
  });

  it('clears the feature when the swatch of a wheel color is pressed', async () => {
    const user = userEvent.setup();
    const { onSelect } = renderFeature([
      coloring({
        base_color: shown(auburn, {
          custom: true,
          shade: 'light',
          color_hex: '#8a4433',
          words: 'Auburn, light',
        }),
        words: 'Auburn, light',
      }),
    ]);
    // The wheel color sits beside the listed Auburn under the same name; it is the pressed one.
    await user.click(screen.getByRole('button', { name: 'Auburn', pressed: true }));
    expect(onSelect).toHaveBeenCalledWith(null);
    expect(saveDraftColoring).not.toHaveBeenCalled();
  });

  it('waits for a save of the pick that is still out, so that answer cannot undo it', async () => {
    // Found in the live pass for #5611: a swatch pressed and Customize used before the
    // swatch's save answered. That answer, made before the coloring existed, replaced
    // the draft the page held, and the panel showed no pattern.
    const user = userEvent.setup();
    vi.mocked(saveDraftColoring).mockResolvedValue(
      coloring({
        base_color: shown(auburn, { shade: 'deep', color_hex: '#333333', words: 'Auburn, deep' }),
        words: 'Auburn, deep',
      })
    );
    const { client } = renderFeature();
    let answerPick: () => void = () => {};
    const pickSave = client.getMutationCache().build(client, {
      mutationKey: DRAFT_UPDATE_MUTATION_KEY,
      mutationFn: () =>
        new Promise<void>((resolve) => {
          answerPick = resolve;
        }),
    });
    void pickSave.execute(undefined);

    await user.click(screen.getByRole('button', { name: 'Hair color: customize' }));
    await user.click(screen.getByRole('button', { name: 'Hair color: Deep' }));
    expect(saveDraftColoring).not.toHaveBeenCalled();

    answerPick();
    expect(await screen.findByText('Auburn, deep')).toBeInTheDocument();
    expect(saveDraftColoring).toHaveBeenCalledTimes(1);
  });
});
