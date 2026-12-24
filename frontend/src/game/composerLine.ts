/**
 * How the composer reads the start of a line (#4346, ruled 2026-10-13).
 *
 * MU* players mark a command with `/`, `@` or `+`. `@` also addresses people
 * (`@Nyx,@Bob waves`), so a person present always wins; an `@` word that names
 * nobody here and no command the character has is held in the composer, never
 * posted and never eaten. First match wins:
 *
 * | Line starts with                    | Reading                               |
 * |-------------------------------------|---------------------------------------|
 * | `//`                                | prose with one literal `/`            |
 * | `/`                                 | the command after the slash           |
 * | `@@` or `++`                        | prose with one literal `@` or `+`     |
 * | `+` and a letter                    | a command, sent as typed              |
 * | `+` and anything else (`+1`, `+_+`) | prose                                 |
 * | `@` and the name of someone here    | prose addressed to them               |
 * | `@` and a command the character has | a command, sent as typed              |
 * | `@` and anything else               | held                                  |
 *
 * After `@`, the name is the longest name of someone here that the line spells
 * out in full (`@Ser Aldric nods.`), in any case; when none fits it is one word
 * (#5703). The server's telnet parser reads a line by the same rule.
 *
 * In a target list (`@Nyx,@Bob waves`) every name has to be someone here.
 * Nothing is held in a say or table talk, where an unknown name is only words,
 * where `@` addresses nobody (a page, a whisper), or while the room is not known
 * yet: there the line is prose, unless its `@` word is a command.
 */

/** A name character, as Python's Unicode `\w` plus the hyphen the server's token allows. */
const NAME_CHARS = '[\\p{L}\\p{N}_-]+';
/** One word of a name, read at a given place in the line. */
const WORD_THERE = new RegExp(NAME_CHARS, 'uy');
/** What joins two targets (`@Nyx, @Bob`), read at a given place in the line. */
const NEXT_TARGET = /\s*,\s*@/y;
const NAME_WORD = new RegExp(NAME_CHARS, 'gu');
const PLUS_COMMAND = /^\+\p{L}/u;
const DRAFT_KEPT = 'Your draft is kept.';

export interface ComposerLineContext {
  /**
   * The people here, by the names the room list shows (worn faces, never keys),
   * or `null` while the room is not known: then nobody can be called absent.
   */
  people: readonly string[] | null;
  /** Every name this character can type a command by (`Session.commandNames`). */
  commandNames: readonly string[];
  /** Whether `@` addresses people in this mode (pose, emit, say, table talk). */
  addressing: boolean;
  /** Set where an unknown `@` name is only words (say, table talk): the line is never held. */
  neverHeld?: boolean;
}

export type ComposerLine =
  /** Sent over the socket exactly as `line`. */
  | { kind: 'command'; line: string }
  | {
      kind: 'prose';
      /**
       * What follows a parsing verb on the socket (`pose <socketText>`). A `@@`
       * stays doubled: the server's target parser reads it as the escape.
       */
      socketText: string;
      /** What the room reads: every escape removed. For the paths that parse nothing. */
      spoken: string;
      /**
       * The leading `@` names when the line opens with a list of people here,
       * once each, as typed. The text keeps them, so a name the server matches to
       * nobody still reads in the line.
       */
      targets: string[];
    }
  | {
      kind: 'held';
      reason: string;
      hint: string;
      /**
       * Whether more follows the `@` word. A lone `@wor` at the end of the line may
       * still be mid-word, so the note waits for a send attempt there.
       */
      settled: boolean;
    };

function prose(socketText: string, spoken = socketText, targets: string[] = []): ComposerLine {
  return { kind: 'prose', socketText, spoken, targets };
}

/** How the room list writes a mask nobody has seen through: "a man wearing a Stag Mask". */
const MASK_SHOWN = /^an? \S+ wearing (an? (.+))$/;
/** How it writes one the viewer has seen through: "Stag Mask (Rook)". */
const MASK_KNOWN = /^(.+) \((.+)\)$/;

/**
 * The full names a person answers to: the name the room list shows, and for a mask the names
 * written inside it, which the server matches too (`compose_sdesc` and
 * `resolve_display_for_viewer` in `src/world/scenes/persona_display.py`).
 */
function fullNamesOf(people: readonly string[]): string[] {
  return people.flatMap((person) => {
    const name = person.trim();
    const inside = MASK_SHOWN.exec(name) ?? MASK_KNOWN.exec(name);
    return [name, ...(inside?.slice(1) ?? [])].filter(Boolean);
  });
}

/** Every way to write one of these names: whole, whole and hyphenated, or each word. */
function personWords(fullNames: readonly string[]): Set<string> {
  const words = new Set<string>();
  for (const fullName of fullNames) {
    const name = fullName.toLowerCase();
    words.add(name);
    words.add(name.replace(/\s+/g, '-'));
    for (const word of name.match(NAME_WORD) ?? []) words.add(word);
  }
  return words;
}

/** The match of a sticky pattern at `start`, or an empty string. */
function matchAt(pattern: RegExp, line: string, start: number): string {
  pattern.lastIndex = start;
  return pattern.exec(line)?.[0] ?? '';
}

/** The longest of `names` the line spells out in full from `start`, ending where a word does. */
function longestSpelled(line: string, start: number, names: readonly string[]): string {
  let longest = '';
  for (const name of names) {
    if (name.length <= longest.length) continue;
    const end = start + name.length;
    const spelled = line.slice(start, end);
    if (spelled.toLowerCase() === name.toLowerCase() && !matchAt(WORD_THERE, line, end)) {
      longest = spelled;
    }
  }
  return longest;
}

/**
 * The names of a leading `@Nyx, @Ser Aldric` list, as typed, or null when the line opens with
 * none: each the longest full name that fits, else one word. The list ends at a space.
 * Mirrors the server's `read_target_list` (`src/commands/parsing.py`).
 */
function targetNames(line: string, fullNames: readonly string[]): string[] | null {
  const read: string[] = [];
  let listed: string[] | null = null;
  let start = 1;
  for (;;) {
    const name = longestSpelled(line, start, fullNames) || matchAt(WORD_THERE, line, start);
    if (!name) return listed;
    read.push(name);
    const end = start + name.length;
    if (/\s/.test(line.charAt(end))) listed = [...read];
    const joined = matchAt(NEXT_TARGET, line, end);
    if (!joined) return listed;
    start = end + joined.length;
  }
}

/**
 * `draft` with `@name` at its end: the next name of a target list, or a word after the text.
 * `people` are those here, by the names the room list shows.
 */
export function withTargetAdded(draft: string, name: string, people: readonly string[]): string {
  const text = draft.trim();
  if (!text) return `@${name}`;
  const listed = targetNames(`${text} `, fullNamesOf(people)) ?? [];
  const tidy = (list: string) => list.replace(/\s*,\s*/g, ',');
  const onlyTargets = tidy(text) === tidy(listed.map((target) => `@${target}`).join(','));
  return onlyTargets ? `${text}, @${name}` : `${draft} @${name}`;
}

/** Each name once, compared without case, keeping the first spelling. */
export function uniqueNames(names: readonly string[]): string[] {
  const seen = new Set<string>();
  return names.filter((name) => {
    const key = name.toLowerCase();
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function joinWithOr(names: string[]): string {
  if (names.length === 1) return names[0];
  return `${names.slice(0, -1).join(', ')} or ${names[names.length - 1]}`;
}

function heldForWord(word: string, settled: boolean): ComposerLine {
  return {
    kind: 'held',
    reason: `Nobody called ${word} is here, and you have no ${word} command.`,
    hint: DRAFT_KEPT,
    settled,
  };
}

/** A list addresses people only: every name must be present. */
function readTargetList(trimmed: string, names: string[], people: Set<string>): ComposerLine {
  const missing = names.filter((name) => !people.has(name.toLowerCase()));
  if (missing.length === 0) return prose(trimmed, trimmed, uniqueNames(names));
  return {
    kind: 'held',
    reason: `Nobody called ${joinWithOr(missing)} is here.`,
    hint: DRAFT_KEPT,
    settled: true,
  };
}

/** With no known audience, @ can select a command but cannot name someone absent. */
function readUnscopedAtLine(
  trimmed: string,
  word: string,
  names: string[] | null,
  context: ComposerLineContext
): ComposerLine {
  if (context.commandNames.includes(word.toLowerCase()) && (names?.length ?? 1) === 1)
    return { kind: 'command', line: trimmed };
  return prose(trimmed, trimmed, context.addressing && names ? uniqueNames(names) : []);
}

function readAtLine(trimmed: string, context: ComposerLineContext): ComposerLine {
  const commands = new Set(context.commandNames);
  const isCommand = (name: string) => commands.has(name.toLowerCase());
  // Where `@` addresses nobody, or the room is not known, nobody can be absent.
  const here = context.addressing && context.people ? fullNamesOf(context.people) : null;
  const people = here ? personWords(here) : null;
  const isPerson = (name: string) => people?.has(name.toLowerCase()) ?? false;

  const names = targetNames(trimmed, here ?? []);
  const word = names?.[0] ?? matchAt(WORD_THERE, trimmed, 1);
  if (!word) return prose(trimmed);

  if (!people) {
    return readUnscopedAtLine(trimmed, word, names, context);
  }

  if (names && names.length > 1) {
    if (context.neverHeld) return prose(trimmed, trimmed, uniqueNames(names.filter(isPerson)));
    return readTargetList(trimmed, names, people);
  }
  if (isPerson(word)) return prose(trimmed, trimmed, names ? [word] : []);
  if (isCommand(word)) return { kind: 'command', line: trimmed };
  if (context.neverHeld) return prose(trimmed);
  return heldForWord(word, names !== null || trimmed.length > word.length + 1);
}

/** Reads a trimmed composer line. Commands mode (staff) sends as typed and never comes here. */
export function readComposerLine(trimmed: string, context: ComposerLineContext): ComposerLine {
  if (trimmed.startsWith('//')) return prose(trimmed.slice(1));
  if (trimmed.startsWith('/')) return { kind: 'command', line: trimmed.slice(1).trim() };
  if (trimmed.startsWith('@@')) return prose(trimmed, trimmed.slice(1));
  if (trimmed.startsWith('++')) return prose(trimmed.slice(1));
  if (trimmed.startsWith('+')) {
    return PLUS_COMMAND.test(trimmed) ? { kind: 'command', line: trimmed } : prose(trimmed);
  }
  if (trimmed.startsWith('@')) return readAtLine(trimmed, context);
  return prose(trimmed);
}
