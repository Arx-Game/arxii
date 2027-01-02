import { describe, expect, it } from 'vitest';

import { readComposerLine, uniqueNames, withTargetAdded } from './composerLine';
import type { ComposerLineContext } from './composerLine';

// Room-list names in the shapes `get_display_name(looker)` really produces:
// a plain name, a multi-word key, a trainer NPC, an anonymous sdesc.
const here: ComposerLineContext = {
  people: ['Nyx', 'Bob', 'Crucible Mundi', 'Éowyn', 'Path of the Voice Trainer', 'a man in a mask'],
  commandNames: ['look', 'who', 'sheet', 'friend', 'desc', 'set', 'name', 'gm'],
  addressing: true,
};
const player: ComposerLineContext = { ...here, commandNames: ['look', 'who', 'sheet', 'friend'] };
const page: ComposerLineContext = { ...player, addressing: false };
const roomUnknown: ComposerLineContext = { ...player, people: null };

describe('readComposerLine (#4346)', () => {
  describe('the slash', () => {
    it('reads / as the command after it', () => {
      expect(readComposerLine('/look', here)).toEqual({ kind: 'command', line: 'look' });
    });

    it('reads // as prose with one literal slash', () => {
      expect(readComposerLine('//shrugs', here)).toMatchObject({
        kind: 'prose',
        socketText: '/shrugs',
        spoken: '/shrugs',
      });
    });
  });

  describe('the plus', () => {
    it('reads + and a word as a command, sent as typed', () => {
      expect(readComposerLine('+friend Nyx', here)).toEqual({
        kind: 'command',
        line: '+friend Nyx',
      });
    });

    it('reads +word as a command even when the character lacks it, since + never addresses anyone', () => {
      expect(readComposerLine('+grievance', player)).toEqual({
        kind: 'command',
        line: '+grievance',
      });
    });

    it('reads + and a digit, punctuation or a space as prose', () => {
      for (const line of ['+1 to that', '+_+ wow', '+. agreed', '+ also this']) {
        expect(readComposerLine(line, here)).toMatchObject({ kind: 'prose', spoken: line });
      }
    });

    it('reads ++ as prose with one literal plus', () => {
      expect(readComposerLine('++friend is a word', here)).toMatchObject({
        kind: 'prose',
        socketText: '+friend is a word',
        spoken: '+friend is a word',
      });
    });
  });

  describe('the at sign, where it addresses people', () => {
    it('addresses someone here, keeping the name in the text', () => {
      expect(readComposerLine('@Nyx waves', here)).toEqual({
        kind: 'prose',
        socketText: '@Nyx waves',
        spoken: '@Nyx waves',
        targets: ['Nyx'],
      });
    });

    it('addresses someone whose name has an accent, typed without it (#6285)', () => {
      expect(readComposerLine('@eowyn nods.', here)).toMatchObject({
        kind: 'prose',
        targets: ['eowyn'],
      });
      expect(readComposerLine('@Eowyn, @Nyx nod.', here)).toMatchObject({
        kind: 'prose',
        targets: ['Eowyn', 'Nyx'],
      });
    });

    it('addresses several people here, each once', () => {
      expect(readComposerLine('@Nyx, @bob,@nyx waves', here)).toMatchObject({
        kind: 'prose',
        targets: ['Nyx', 'bob'],
      });
    });

    it('lets a person win over a command of the same name', () => {
      const lookAlike: ComposerLineContext = { ...here, people: ['Look'] };
      expect(readComposerLine('@Look over here', lookAlike)).toMatchObject({
        kind: 'prose',
        targets: ['Look'],
      });
    });

    it('matches any word of a name the room list shows, and Unicode names', () => {
      expect(readComposerLine('@Crucible nods', here)).toMatchObject({ targets: ['Crucible'] });
      expect(readComposerLine('@Crucible-Mundi nods', here)).toMatchObject({
        targets: ['Crucible-Mundi'],
      });
      expect(readComposerLine('@éowyn smiles', here)).toMatchObject({ targets: ['éowyn'] });
    });

    it('never holds what the @ autocomplete inserts for a multi-word name', () => {
      expect(readComposerLine('@Path of the Voice Trainer hello', here)).toMatchObject({
        kind: 'prose',
        spoken: '@Path of the Voice Trainer hello',
      });
      expect(readComposerLine('@a man in a mask, a word', here)).toMatchObject({ kind: 'prose' });
    });

    // Regression for #5703. The space ended the name, so the server was asked for "Crucible".
    it('addresses someone by a full name with spaces in it, the longest that fits', () => {
      const names: ComposerLineContext = {
        ...here,
        people: ['Nyx', 'Ser Aldric', 'Ser Aldric Vane', '<Grey Mask>'],
      };
      const targets = (line: string) => {
        const read = readComposerLine(line, names);
        return read.kind === 'prose' ? read.targets : read;
      };
      expect(targets('@Ser Aldric nods.')).toEqual(['Ser Aldric']);
      expect(targets('@ser aldric vane nods.')).toEqual(['ser aldric vane']);
      expect(targets('@Ser Aldric Vanes')).toEqual(['Ser Aldric']);
      expect(targets('@Ser Aldric, @Nyx nod.')).toEqual(['Ser Aldric', 'Nyx']);
      expect(targets('@<Grey Mask> bows.')).toEqual(['<Grey Mask>']);
      // Picked from the suggestions or added from the "Add @Name" menu item, then typed on.
      expect(targets('@Ser Aldric')).toEqual([]);
      expect(targets('@Ser Aldric and @Nyx nod.')).toEqual(['Ser Aldric']);
      // As with one word, a name that runs into punctuation opens with no list.
      expect(targets("@Ser Aldric's sword gleams.")).toEqual([]);
    });

    // Regression for #5703. The server knows the wearer as "Stag Mask"; "Stag" reached nobody.
    it('addresses a mask by the words the room list shows, or by its name within them', () => {
      const names: ComposerLineContext = {
        ...here,
        people: ['Stag', 'Rose', 'the Rose Garden', 'a man wearing a Stag Mask', 'Owl (Ser Rook)'],
      };
      expect(readComposerLine('@a man wearing a Stag Mask bows.', names)).toMatchObject({
        targets: ['a man wearing a Stag Mask'],
      });
      expect(readComposerLine('@Stag Mask bows.', names)).toMatchObject({ targets: ['Stag Mask'] });
      expect(readComposerLine('@Stag bows.', names)).toMatchObject({ targets: ['Stag'] });
      expect(readComposerLine('@Ser Rook nods.', names)).toMatchObject({ targets: ['Ser Rook'] });
      expect(readComposerLine('@Owl (Ser Rook) nods.', names)).toMatchObject({
        targets: ['Owl (Ser Rook)'],
      });
      // Part of a name that is no mask is not a name.
      expect(readComposerLine('@Rose Garden walls loom.', names)).toMatchObject({
        targets: ['Rose'],
      });
    });

    // Regression for #5703. A name may hold a comma or two spaces; the list's own comma is not its.
    it('keeps a comma or a double space inside a name apart from the list', () => {
      const names: ComposerLineContext = {
        ...here,
        people: ['Nyx, the Black', 'Bob', 'Ser  Aldric'],
      };
      expect(readComposerLine('@Nyx, @Bob nod.', names)).toMatchObject({ targets: ['Nyx', 'Bob'] });
      expect(readComposerLine('@Nyx, the Black, @Bob nod.', names)).toMatchObject({
        targets: ['Nyx, the Black', 'Bob'],
      });
      expect(readComposerLine('@Ser  Aldric nods.', names)).toMatchObject({
        kind: 'prose',
        targets: ['Ser  Aldric'],
      });
    });

    // Regression for #5703. A name the room list does not show is read as before, in one word.
    it('holds the full name of someone the room list does not show like any unknown name', () => {
      const read = (name: string) => readComposerLine(`@${name} nods.`, here);
      expect(read('Ser Aldric')).toMatchObject({ kind: 'held', settled: true });
      expect(read('Ser Aldric')).toEqual(read('Ser Nobody'));
    });

    it('reads @command as the command, sent as typed', () => {
      expect(readComposerLine('@desc here = A cold room', here)).toEqual({
        kind: 'command',
        line: '@desc here = A cold room',
      });
      expect(readComposerLine('@sheet', here)).toEqual({ kind: 'command', line: '@sheet' });
      expect(readComposerLine('@desc/edit here', here)).toEqual({
        kind: 'command',
        line: '@desc/edit here',
      });
    });

    it('holds an @ word that is neither someone here nor a command the character has', () => {
      expect(readComposerLine('@desc here = A cold room', player)).toEqual({
        kind: 'held',
        reason: 'No one called desc is here. There is no desc command.',
        settled: true,
      });
    });

    it('holds a target list naming anyone who is not here', () => {
      expect(readComposerLine('@Nyx,@Gone,@Lost waves', here)).toEqual({
        kind: 'held',
        reason: 'No one called Gone or Lost is here.',
        settled: true,
      });
    });

    it('holds a list even when one of its names is a command', () => {
      expect(readComposerLine('@desc,@Nyx hi', here)).toMatchObject({
        kind: 'held',
        reason: 'No one called desc is here.',
      });
    });

    it('waits for a send before calling a lone unknown word at the end of the line settled', () => {
      expect(readComposerLine('@Ny', player)).toMatchObject({ kind: 'held', settled: false });
      expect(readComposerLine('@xyz/edit', player)).toMatchObject({ kind: 'held', settled: true });
    });

    it('reads a lone @person as prose with nobody addressed, as the server does', () => {
      expect(readComposerLine('@Nyx', here)).toMatchObject({ kind: 'prose', targets: [] });
    });

    it('reads @@ as prose with one literal at sign, kept doubled for the server parser', () => {
      expect(readComposerLine('@@everyone gets a drink', here)).toEqual({
        kind: 'prose',
        socketText: '@@everyone gets a drink',
        spoken: '@everyone gets a drink',
        targets: [],
      });
    });

    it('reads an @ followed by a space as prose', () => {
      expect(readComposerLine('@ the docks', here)).toMatchObject({ kind: 'prose' });
    });
  });

  // Regression for #5703. A say and table talk sent no target, whatever name they opened with.
  describe('the at sign in a say or table talk, which is never held', () => {
    const say: ComposerLineContext = { ...here, neverHeld: true };

    it('addresses the people here and leaves an unknown name as words', () => {
      expect(readComposerLine('@Crucible Mundi, hush', say)).toMatchObject({ targets: [] });
      expect(readComposerLine('@Crucible Mundi hush', say)).toMatchObject({
        kind: 'prose',
        targets: ['Crucible Mundi'],
      });
      expect(readComposerLine('@Nyx,@Gone hush', say)).toMatchObject({
        kind: 'prose',
        targets: ['Nyx'],
      });
      expect(readComposerLine('@Gone said you were late', say)).toMatchObject({
        kind: 'prose',
        targets: [],
      });
    });

    it('still reads @command as the command there', () => {
      expect(readComposerLine('@sheet', say)).toEqual({ kind: 'command', line: '@sheet' });
    });
  });

  describe('the at sign, where it addresses nobody', () => {
    it('never holds a page or whisper line for naming someone elsewhere', () => {
      expect(readComposerLine('@Alice said you were late', page)).toEqual({
        kind: 'prose',
        socketText: '@Alice said you were late',
        spoken: '@Alice said you were late',
        targets: [],
      });
    });

    it('still reads @command as the command there', () => {
      expect(readComposerLine('@sheet', page)).toEqual({ kind: 'command', line: '@sheet' });
    });
  });

  describe('before the room is known', () => {
    it('calls nobody absent: the line is prose, its names still addressed', () => {
      expect(readComposerLine('@Nyx waves', roomUnknown)).toEqual({
        kind: 'prose',
        socketText: '@Nyx waves',
        spoken: '@Nyx waves',
        targets: ['Nyx'],
      });
    });

    it('keeps a multi-name list as prose even when its first name is a command', () => {
      const line = '@who,@Nyx,@nyx waves';
      expect(readComposerLine(line, roomUnknown)).toEqual({
        kind: 'prose',
        socketText: line,
        spoken: line,
        targets: ['who', 'Nyx'],
      });
      expect(readComposerLine(line, page)).toMatchObject({ kind: 'prose', targets: [] });
    });

    it('still reads @command as the command', () => {
      expect(readComposerLine('@who', roomUnknown)).toEqual({ kind: 'command', line: '@who' });
    });
  });

  it('reads any other line as prose', () => {
    expect(readComposerLine('look', here)).toEqual({
      kind: 'prose',
      socketText: 'look',
      spoken: 'look',
      targets: [],
    });
  });
});

describe('uniqueNames', () => {
  it('keeps the first spelling of each name, compared without case', () => {
    expect(uniqueNames(['Nyx', 'Bob', 'nyx', 'NYX', 'bob', 'Ana'])).toEqual(['Nyx', 'Bob', 'Ana']);
  });
});

// Regression for #4793. A name of two words was taken for a line already begun, so the next
// name followed it with no comma and addressed nobody.
describe('withTargetAdded (#4793)', () => {
  it('goes on with a list of names, and else adds a word to the line', () => {
    const people = ['Bob', 'Ser Aldric', 'Nyx, the Black'];
    const added = (draft: string) => withTargetAdded(draft, 'Bob', people);
    expect(added('')).toBe('@Bob');
    expect(added('@Ser Aldric')).toBe('@Ser Aldric, @Bob');
    expect(added('@Nyx, the Black, @Ser Aldric ')).toBe('@Nyx, the Black, @Ser Aldric, @Bob');
    expect(added('@Ser Aldric waves at')).toBe('@Ser Aldric waves at @Bob');
    expect(added('She waves at')).toBe('She waves at @Bob');
  });
});
