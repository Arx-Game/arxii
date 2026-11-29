/**
 * Help entries on a page (#5346): the linked word, its mouse-over, the panel, and the
 * staff editor with its guards. The expectations come from the owner's rulings in the
 * issue, not from what the components print.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mockAccount, mockStaffAccount } from '@/test/mocks/account';
import type { AccountData } from '@/evennia_replacements/types';
import { HelpEditSwitch, HelpPanelSlot } from '../HelpPanel';
import { HelpProvider } from '../HelpProvider';
import { HelpWord } from '../HelpWord';
import type { HelpEntryDetail, HelpIndexEntry } from '../types';

const account: { current: AccountData | null } = { current: mockAccount };
vi.mock('@/store/hooks', () => ({ useAccount: () => account.current }));

const copy: Record<string, string> = {
  heritage_heading: 'Heritage',
  heritage_intro: 'What your character is.',
};
vi.mock('@/character-creation/queries', () => ({
  characterCreationKeys: { explanations: () => ['character-creation', 'explanations'] },
  useCGExplanations: () => ({ data: copy }),
}));

const api = vi.hoisted(() => ({
  fetchHelpIndex: vi.fn(),
  fetchHelpEntry: vi.fn(),
  fetchHelpVersions: vi.fn(),
  fetchCGCopyVersions: vi.fn(),
  saveHelpEntry: vi.fn(),
  saveCGCopy: vi.fn(),
  restoreHelpVersion: vi.fn(),
  restoreCGCopyVersion: vi.fn(),
}));
vi.mock('../api', () => api);

const BEGINNINGS: HelpEntryDetail = {
  id: 1,
  name: 'Beginnings',
  category: 'General',
  aliases: ['beginning'],
  hover_text: 'The household you grew up in.',
  text: 'Where your character was raised.\n\nAnd by whom.',
};
const HERITAGE: HelpEntryDetail = {
  id: 2,
  name: 'Heritage',
  category: 'General',
  aliases: [],
  hover_text: '',
  text: 'What your character is.',
};
const ENTRIES: Record<number, HelpEntryDetail> = { 1: BEGINNINGS, 2: HERITAGE };

function index(...entries: HelpEntryDetail[]): HelpIndexEntry[] {
  return entries.map(({ id, name, category, aliases, hover_text }) => ({
    id,
    name,
    category,
    aliases,
    hover_text,
  }));
}

function page(children: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0, staleTime: 0 } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <HelpProvider>
        <HelpEditSwitch />
        <aside>
          <HelpPanelSlot />
        </aside>
        {children}
      </HelpProvider>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  account.current = mockAccount;
  window.sessionStorage.clear();
  Object.values(api).forEach((mock) => mock.mockReset());
  api.fetchHelpIndex.mockResolvedValue(index(BEGINNINGS, HERITAGE));
  api.fetchHelpEntry.mockImplementation(async (id: number) => ENTRIES[id]);
  api.fetchHelpVersions.mockResolvedValue([]);
  api.fetchCGCopyVersions.mockResolvedValue([]);
  api.saveHelpEntry.mockResolvedValue(BEGINNINGS);
  api.saveCGCopy.mockResolvedValue(undefined);
});

describe('a word with no help entry', () => {
  it('is unchanged: no button, no mouse-over, nothing to focus', async () => {
    const user = userEvent.setup();
    page(
      <h2>
        <HelpWord>Gender</HelpWord>
      </h2>
    );
    await waitFor(() => expect(api.fetchHelpIndex).toHaveBeenCalled());
    const heading = screen.getByRole('heading', { name: 'Gender' });
    expect(heading.innerHTML).toBe('Gender');
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    await user.tab();
    expect(document.body).toHaveFocus();
  });

  it('is unchanged when no provider is above it', () => {
    render(
      <h2>
        <HelpWord>Beginnings</HelpWord>
      </h2>
    );
    expect(screen.getByRole('heading').innerHTML).toBe('Beginnings');
  });
});

describe('a word with a help entry', () => {
  it('finds its entry by name or alias in any letter case', async () => {
    page(
      <>
        <HelpWord>BEGINNINGS</HelpWord>
        <HelpWord>Beginning</HelpWord>
        <HelpWord>Gender</HelpWord>
      </>
    );
    expect(await screen.findByRole('button', { name: 'BEGINNINGS' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Beginning' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Gender' })).not.toBeInTheDocument();
  });

  it('shows the mouse-over text on hover and on keyboard focus, never the main text', async () => {
    const user = userEvent.setup();
    page(<HelpWord hoverDelayMs={0}>Beginnings</HelpWord>);
    const word = await screen.findByRole('button', { name: 'Beginnings' });

    await user.hover(word);
    expect(await screen.findByText('The household you grew up in.')).toBeInTheDocument();
    expect(screen.queryByText('Where your character was raised.')).not.toBeInTheDocument();
    await user.unhover(word);
    await waitFor(() =>
      expect(screen.queryByText('The household you grew up in.')).not.toBeInTheDocument()
    );

    await user.tab();
    expect(word).toHaveFocus();
    expect(await screen.findByText('The household you grew up in.')).toBeInTheDocument();
  });

  it('opens in the panel on click, is replaced by another word, and closes on a second click', async () => {
    const user = userEvent.setup();
    page(
      <>
        <HelpWord>Beginnings</HelpWord>
        <HelpWord>Heritage</HelpWord>
      </>
    );
    const beginnings = await screen.findByRole('button', { name: 'Beginnings' });

    await user.click(beginnings);
    expect(await screen.findByText('Where your character was raised.')).toBeInTheDocument();
    expect(screen.getByText('And by whom.')).toBeInTheDocument();
    expect(beginnings).toHaveAttribute('aria-expanded', 'true');
    // The mouse-over does not come back over a word whose entry is open.
    await user.hover(beginnings);
    expect(screen.queryByText('The household you grew up in.')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Heritage' }));
    expect(await screen.findByText('What your character is.')).toBeInTheDocument();
    expect(screen.queryByText('Where your character was raised.')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Heritage' }));
    expect(screen.queryByText('What your character is.')).not.toBeInTheDocument();
  });

  it('closes from the Close control and with the Escape key', async () => {
    const user = userEvent.setup();
    page(<HelpWord>Beginnings</HelpWord>);
    const word = await screen.findByRole('button', { name: 'Beginnings' });

    await user.click(word);
    await screen.findByText('And by whom.');
    await user.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByText('And by whom.')).not.toBeInTheDocument();

    await user.click(word);
    await screen.findByText('And by whom.');
    await user.keyboard('{Escape}');
    expect(screen.queryByText('And by whom.')).not.toBeInTheDocument();
  });

  it('shows a script in the text as letters and adds no element for it', async () => {
    const hostile = '<script>window.hacked = true</script><img src="x" onerror="alert(1)">';
    ENTRIES[1] = { ...BEGINNINGS, text: hostile, hover_text: hostile };
    api.fetchHelpIndex.mockResolvedValue(index(ENTRIES[1]));
    const user = userEvent.setup();
    const { container } = page(<HelpWord>Beginnings</HelpWord>);

    await user.click(await screen.findByRole('button', { name: 'Beginnings' }));
    expect(await screen.findByText(hostile)).toBeInTheDocument();
    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    expect((window as unknown as { hacked?: boolean }).hacked).toBeUndefined();
    ENTRIES[1] = BEGINNINGS;
  });
});

describe('the Edit switch and marks', () => {
  it('are never drawn for a player, even with the switch state forced on', async () => {
    window.sessionStorage.setItem('arx.staffEditMode', '1');
    page(<HelpWord copyKey="heritage_heading">Heritage</HelpWord>);
    await screen.findByRole('button', { name: 'Heritage' });
    expect(screen.queryByRole('switch')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Edit/ })).not.toBeInTheDocument();
  });

  it('show staff the player view until the switch is turned on', async () => {
    account.current = mockStaffAccount;
    const user = userEvent.setup();
    page(
      <>
        <HelpWord copyKey="heritage_heading">Heritage</HelpWord>
        <HelpWord>Gender</HelpWord>
      </>
    );
    await screen.findByRole('button', { name: 'Heritage' });
    expect(screen.queryByRole('button', { name: /^Edit/ })).not.toBeInTheDocument();

    await user.click(screen.getByRole('switch', { name: 'Edit' }));
    expect(screen.getByRole('button', { name: 'Edit Heritage' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Edit Gender' })).toBeInTheDocument();
  });
});

describe('the staff editor', () => {
  beforeEach(() => {
    account.current = mockStaffAccount;
    window.sessionStorage.setItem('arx.staffEditMode', '1');
  });

  async function openEditor(word: ReactNode, name: string) {
    const user = userEvent.setup();
    page(word);
    await user.click(await screen.findByRole('button', { name: `Edit ${name}` }));
    const editor = await screen.findByRole('region', { name: `Editing ${name}` });
    await within(editor).findByLabelText('Help: text');
    return { user, editor: within(editor) };
  }

  it('holds the heading, its paragraph and its help entry, and nothing that is not words', async () => {
    const { editor } = await openEditor(
      <HelpWord copyKey="heritage_heading" paragraphKey="heritage_intro">
        Heritage
      </HelpWord>,
      'Heritage'
    );
    expect(editor.getByLabelText('Heading')).toHaveValue('Heritage');
    expect(editor.getByLabelText('Paragraph under it')).toHaveValue('What your character is.');
    expect(editor.getByLabelText('Help: text')).toHaveValue('What your character is.');
    expect(editor.queryByLabelText(/lock|category/i)).not.toBeInTheDocument();
    expect(editor.queryByRole('button', { name: /delete|remove/i })).not.toBeInTheDocument();
  });

  it('shows a label fixed in the code its help entry alone', async () => {
    const { editor } = await openEditor(<HelpWord>Gender</HelpWord>, 'Gender');
    expect(editor.queryByLabelText('Heading')).not.toBeInTheDocument();
    expect(editor.queryByLabelText('Paragraph under it')).not.toBeInTheDocument();
    expect(editor.getByLabelText('Help: mouse-over text')).toHaveValue('');
  });

  it('saves a first write without asking', async () => {
    const { user, editor } = await openEditor(<HelpWord>Gender</HelpWord>, 'Gender');
    await user.type(editor.getByLabelText('Help: text'), 'How your character is addressed.');
    await user.click(editor.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(api.saveHelpEntry).toHaveBeenCalledWith(null, {
        name: 'Gender',
        text: 'How your character is addressed.',
        hover_text: '',
        aliases: [],
      })
    );
    expect(await screen.findByRole('status')).toHaveTextContent('Saved.');
  });

  it('asks before a save that empties existing text, shows what was there, and Cancel saves nothing', async () => {
    const { user, editor } = await openEditor(
      <HelpWord copyKey="heritage_heading" paragraphKey="heritage_intro">
        Heritage
      </HelpWord>,
      'Heritage'
    );
    await user.clear(editor.getByLabelText('Paragraph under it'));
    await user.click(editor.getByRole('button', { name: 'Save' }));

    const ask = editor.getByRole('alertdialog');
    expect(within(ask).getByText('Paragraph under it')).toBeInTheDocument();
    expect(within(ask).getByText('What your character is.')).toBeInTheDocument();
    expect(api.saveCGCopy).not.toHaveBeenCalled();

    await user.click(within(ask).getByRole('button', { name: 'Cancel' }));
    expect(editor.queryByRole('alertdialog')).not.toBeInTheDocument();
    expect(api.saveCGCopy).not.toHaveBeenCalled();

    await user.click(editor.getByRole('button', { name: 'Save' }));
    await user.click(editor.getByRole('button', { name: 'Replace and save' }));
    await waitFor(() => expect(api.saveCGCopy).toHaveBeenCalledWith('heritage_intro', '', ''));
  });

  it('rewords a heading through the copy save and keeps the old words as an alias', async () => {
    const { user, editor } = await openEditor(
      <HelpWord copyKey="heritage_heading" paragraphKey="heritage_intro">
        Heritage
      </HelpWord>,
      'Heritage'
    );
    const heading = editor.getByLabelText('Heading');
    await user.clear(heading);
    await user.type(heading, 'Lineage');
    await user.click(editor.getByRole('button', { name: 'Save' }));
    await user.click(editor.getByRole('button', { name: 'Replace and save' }));

    await waitFor(() =>
      expect(api.saveCGCopy).toHaveBeenCalledWith('heritage_heading', 'Lineage', 'Heritage')
    );
    await waitFor(() =>
      expect(api.saveHelpEntry).toHaveBeenCalledWith(2, {
        name: 'Lineage',
        text: 'What your character is.',
        hover_text: '',
        aliases: ['Heritage'],
      })
    );
  });

  it('lists the earlier versions of a text with a control that restores one', async () => {
    api.fetchCGCopyVersions.mockImplementation(async (key: string) =>
      key === 'heritage_intro'
        ? [
            {
              id: 9,
              text: 'The first wording.',
              created_at: '2026-11-29T14:02:00Z',
              saved_by: 'warden',
            },
          ]
        : []
    );
    api.restoreCGCopyVersion.mockResolvedValue(undefined);
    const { user, editor } = await openEditor(
      <HelpWord copyKey="heritage_heading" paragraphKey="heritage_intro">
        Heritage
      </HelpWord>,
      'Heritage'
    );
    const versions = await editor.findByRole('list', { name: 'Earlier versions' });
    expect(within(versions).getByText('The first wording.')).toBeInTheDocument();
    await user.click(within(versions).getByRole('button', { name: 'Restore' }));
    await waitFor(() => expect(api.restoreCGCopyVersion).toHaveBeenCalledWith('heritage_intro', 9));
  });

  it('reports a refused save and says nothing was saved', async () => {
    api.saveHelpEntry.mockRejectedValue(new Error('You do not have permission.'));
    const { user, editor } = await openEditor(<HelpWord>Gender</HelpWord>, 'Gender');
    await user.type(editor.getByLabelText('Help: text'), 'Words.');
    await user.click(editor.getByRole('button', { name: 'Save' }));
    expect(await editor.findByRole('alert')).toHaveTextContent('You do not have permission.');
    expect(editor.queryByRole('status')).not.toBeInTheDocument();
  });
});
