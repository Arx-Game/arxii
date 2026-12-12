import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { OriginStage } from '../components/OriginStage';
import { useStartingAreas } from '../queries';
import {
  mockCGExplanations,
  mockDraftWithArea,
  mockEmptyDraft,
  mockStartingAreas,
} from './fixtures';
import {
  createTestQueryClient,
  renderWithCharacterCreationProviders,
  seedCharacterCreationQueries,
} from './testUtils';

const mutate = vi.fn();
vi.mock('../queries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../queries')>();
  return {
    ...actual,
    useUpdateDraft: () => ({ mutate, isPending: false }),
    useStartingAreas: vi.fn(actual.useStartingAreas),
  };
});

beforeAll(() => {
  // jsdom has no <dialog>.showModal
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute('open', '');
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute('open');
  };
});
afterEach(() => mutate.mockClear());

function renderOrigin(draft = mockEmptyDraft, startingAreas = mockStartingAreas) {
  const queryClient = createTestQueryClient();
  seedCharacterCreationQueries(queryClient, {
    startingAreas,
    explanations: mockCGExplanations,
  });
  return renderWithCharacterCreationProviders(
    <OriginStage draft={draft} onStageSelect={vi.fn()} />,
    { queryClient }
  );
}

describe('OriginStage', () => {
  it('asks the first name above the realms and saves it on blur, by itself (#4874)', async () => {
    const user = userEvent.setup();
    renderOrigin({ ...mockDraftWithArea, draft_data: { first_name: 'Marisol' } });
    const name = screen.getByLabelText('First name');
    expect(name).toHaveValue('Marisol');
    expect(name).toHaveAttribute('maxlength', '20');
    expect(name.closest('.field')).not.toBeNull();
    // The field sits before the realms, and the rail lists the name first.
    const realms = screen.getByRole('list', { name: 'Starting realms' });
    expect(name.compareDocumentPosition(realms) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // The same record as every other stage (#5199).
    expect(screen.getAllByRole('term').map((dt) => dt.textContent)).toEqual([
      'Name',
      'Origin',
      'Beginning',
      'Species',
      'Gender',
      'Family',
      'Path',
      'Tradition',
      'CG points',
    ]);
    // Leaving it unchanged saves nothing; a new name saves alone, trimmed.
    await user.click(name);
    await user.tab();
    expect(mutate).not.toHaveBeenCalled();
    await user.clear(name);
    await user.type(name, ' Teodora ');
    await user.tab();
    expect(mutate).toHaveBeenCalledWith({
      draftId: mockDraftWithArea.id,
      data: { draft_data: { first_name: 'Teodora' } },
    });
  });

  it('boxes the empty name field and speaks the name rule only when it is broken', async () => {
    const user = userEvent.setup();
    renderOrigin();
    const name = screen.getByLabelText('First name');
    // Empty: boxed, so it reads as a place to write, with no rule under it.
    expect(name).toHaveClass('awaiting');
    expect(screen.queryByText(/letters only/i)).toBeNull();
    // A name the rule refuses shows the rule and is not saved.
    await user.type(name, 'X1');
    await user.tab();
    expect(screen.getByText(/letters only/i)).toBeInTheDocument();
    expect(name).toHaveAttribute('aria-invalid', 'true');
    expect(mutate).not.toHaveBeenCalled();
    // A good name clears the rule and saves.
    await user.clear(name);
    await user.type(name, 'Élodie');
    await user.tab();
    expect(screen.queryByText(/letters only/i)).toBeNull();
    expect(mutate).toHaveBeenCalledWith({
      draftId: mockEmptyDraft.id,
      data: { draft_data: { first_name: 'Élodie' } },
    });
  });

  it('drops the box once a name is saved, and carries no note about changing realm', () => {
    renderOrigin({ ...mockDraftWithArea, draft_data: { first_name: 'Marisol' } });
    expect(screen.getByLabelText('First name')).not.toHaveClass('awaiting');
    // The confirm dialog is the one warning; the margin does not repeat it.
    expect(screen.queryByText(/you will be asked first/i)).toBeNull();
  });

  it('opens with the one question and no other copy before the entries', async () => {
    renderOrigin();
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent(
      mockCGExplanations.origin_heading
    );
    expect(screen.queryByText(mockCGExplanations.origin_intro)).toBeNull();
    const list = screen.getByRole('list', { name: /starting realms/i });
    expect(within(list).getAllByRole('listitem')).toHaveLength(mockStartingAreas.length);
  });

  it('chooses a realm on the door, never on hover, and clears dependents', async () => {
    renderOrigin();
    const first = mockStartingAreas[0];
    await userEvent.hover(await screen.findByText(first.name));
    expect(mutate).not.toHaveBeenCalled();
    await userEvent.click(
      screen.getAllByRole('button', { name: new RegExp(`select ${first.name}`, 'i') }).at(-1)!
    );
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({
          selected_area_id: first.id,
          selected_beginnings_id: null,
          selected_species_id: null,
          family_id: null,
        }),
      })
    );
  });

  it('keeps the next door closed with a reason until a realm is chosen', async () => {
    renderOrigin();
    const door = await screen.findByRole('button', { name: /^next:/i });
    expect(door).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByText(/choose a starting realm to continue/i)).toBeInTheDocument();
  });

  it('changes a chosen realm without asking when nothing depends on it yet (#4022)', async () => {
    renderOrigin({
      ...mockDraftWithArea,
      selected_beginnings: null,
      selected_species: null,
      family: null,
    });
    const other = mockStartingAreas.find((a) => a.id !== mockDraftWithArea.selected_area!.id)!;
    await userEvent.click(
      (await screen.findAllByRole('button', { name: new RegExp(`select ${other.name}`, 'i') })).at(
        -1
      )!
    );
    expect(
      screen.queryByRole('heading', { name: /change starting realm/i })
    ).not.toBeInTheDocument();
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ data: expect.objectContaining({ selected_area_id: other.id }) })
    );
  });

  it('asks before changing a chosen realm', async () => {
    renderOrigin(mockDraftWithArea);
    const other = mockStartingAreas.find((a) => a.id !== mockDraftWithArea.selected_area!.id)!;
    await userEvent.click(
      (await screen.findAllByRole('button', { name: new RegExp(`select ${other.name}`, 'i') })).at(
        -1
      )!
    );
    expect(mutate).not.toHaveBeenCalled();
    expect(screen.getByRole('heading', { name: /change starting realm/i })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /change realm/i }));
    expect(mutate).toHaveBeenCalled();
  });

  // Owner ruling 2026-11-18 (#5204): "A list of one arrives open with its description and
  // takes one click. Nothing is chosen for the player."
  it('opens the one realm and chooses nothing; several realms stay closed', async () => {
    const several = renderOrigin();
    const closed = await screen.findByRole('list', { name: /starting realms/i });
    expect(closed.querySelectorAll('details[open]')).toHaveLength(0);
    several.unmount();

    renderOrigin(mockEmptyDraft, mockStartingAreas.slice(0, 1));
    const list = await screen.findByRole('list', { name: /starting realms/i });
    expect(list.querySelectorAll('details[open]')).toHaveLength(1);
    expect(list.querySelectorAll('li.chosen')).toHaveLength(0);
    expect(mutate).not.toHaveBeenCalled();
  });

  it('offers a door on every realm it lists', async () => {
    renderOrigin();
    const list = await screen.findByRole('list', { name: /starting realms/i });
    for (const area of mockStartingAreas) {
      const item = within(list).getByText(area.name).closest('li')!;
      expect(item).not.toHaveClass('closed');
      // The Select mark in the name row and the door at the foot (#4022).
      expect(within(item).getAllByRole('button', { name: /select/i })).toHaveLength(2);
    }
  });

  it("tags each area with its realm's formal name, or its plain name when it has none (#4078)", async () => {
    renderOrigin();
    const list = await screen.findByRole('list', { name: /starting realms/i });
    const formal = within(list).getByText('Arx City').closest('li')!;
    expect(within(formal).getByText('The Necropolis')).toBeInTheDocument();
    const plain = within(list).getByText('Northern Reaches').closest('li')!;
    expect(within(plain).getByText('Default')).toBeInTheDocument();
  });

  it('shows the busy line while the record opens', () => {
    vi.mocked(useStartingAreas).mockReturnValueOnce({
      data: undefined,
      isLoading: true,
      error: null,
    } as unknown as ReturnType<typeof useStartingAreas>);
    renderOrigin();
    expect(screen.getByText('Loading starting realms…')).toHaveAttribute('aria-busy', 'true');
  });

  it('shows the read-failure line when the starting realms cannot be read', () => {
    vi.mocked(useStartingAreas).mockReturnValueOnce({
      data: undefined,
      isLoading: false,
      error: new Error('boom'),
    } as unknown as ReturnType<typeof useStartingAreas>);
    renderOrigin();
    expect(
      screen.getByText('The starting realms could not be read. Try again.')
    ).toBeInTheDocument();
  });
});
