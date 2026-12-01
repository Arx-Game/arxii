import { describe, expect, it } from 'vitest';
import { excerptOf, parseFormattedContent } from '../formatParser';

describe('parseFormattedContent', () => {
  it('returns empty array for empty string', () => {
    expect(parseFormattedContent('')).toEqual([]);
  });

  it('parses plain text', () => {
    expect(parseFormattedContent('hello')).toEqual([{ type: 'text', content: 'hello' }]);
  });

  it('parses bold text', () => {
    expect(parseFormattedContent('**hello**')).toEqual([{ type: 'bold', content: 'hello' }]);
  });

  it('parses italic text', () => {
    expect(parseFormattedContent('*hello*')).toEqual([{ type: 'italic', content: 'hello' }]);
  });

  it('parses strikethrough text', () => {
    expect(parseFormattedContent('~~hello~~')).toEqual([
      { type: 'strikethrough', content: 'hello' },
    ]);
  });

  it('parses named color with reset', () => {
    const result = parseFormattedContent('|rhello|n');
    expect(result).toHaveLength(1);
    expect(result[0].type).toBe('color');
    expect(result[0].content).toBe('hello');
    const seg = result[0];
    expect(seg.type).toBe('color');
    if (seg.type === 'color') expect(seg.hex).toBe('#800000');
  });

  it('parses indexed color with reset', () => {
    const result = parseFormattedContent('|[196]hello|n');
    expect(result).toHaveLength(1);
    expect(result[0].type).toBe('color');
    expect(result[0].content).toBe('hello');
    const seg = result[0];
    expect(seg.type).toBe('color');
    if (seg.type === 'color') expect(seg.hex).toBe('#ff0000');
  });

  it('parses color extending to end when no reset', () => {
    const result = parseFormattedContent('|rhello');
    expect(result).toHaveLength(1);
    expect(result[0].type).toBe('color');
    expect(result[0].content).toBe('hello');
    const seg = result[0];
    expect(seg.type).toBe('color');
    if (seg.type === 'color') expect(seg.hex).toBe('#800000');
  });

  it('parses URLs', () => {
    const result = parseFormattedContent('visit https://example.com today');
    expect(result).toHaveLength(3);
    expect(result[0]).toEqual({ type: 'text', content: 'visit ' });
    expect(result[1]).toEqual({
      type: 'link',
      content: 'https://example.com',
      url: 'https://example.com',
    });
    expect(result[2]).toEqual({ type: 'text', content: ' today' });
  });

  it('parses mixed bold and italic', () => {
    const result = parseFormattedContent('**bold** and *italic*');
    expect(result).toHaveLength(3);
    expect(result[0]).toEqual({ type: 'bold', content: 'bold' });
    expect(result[1]).toEqual({ type: 'text', content: ' and ' });
    expect(result[2]).toEqual({ type: 'italic', content: 'italic' });
  });

  it('treats unmatched * as plain text', () => {
    const result = parseFormattedContent('*hello');
    expect(result).toEqual([{ type: 'text', content: '*hello' }]);
  });

  it('treats unmatched ** as plain text', () => {
    const result = parseFormattedContent('**hello');
    expect(result).toEqual([{ type: 'text', content: '**hello' }]);
  });

  it('treats empty bold markers as plain text', () => {
    const result = parseFormattedContent('****');
    expect(result).toEqual([{ type: 'text', content: '****' }]);
  });

  it('handles * inside bold as part of bold content', () => {
    // **bold*text** — the * inside should be part of bold content
    const result = parseFormattedContent('**bold*text**');
    expect(result).toHaveLength(1);
    expect(result[0].type).toBe('bold');
    expect(result[0].content).toBe('bold*text');
  });

  it('handles text before and after formatting', () => {
    const result = parseFormattedContent('before **bold** after');
    expect(result).toEqual([
      { type: 'text', content: 'before ' },
      { type: 'bold', content: 'bold' },
      { type: 'text', content: ' after' },
    ]);
  });

  it('handles multiple color segments', () => {
    const result = parseFormattedContent('|rred|n and |ggreen|n');
    expect(result).toHaveLength(3);
    expect(result[0].type).toBe('color');
    expect(result[0].content).toBe('red');
    expect(result[1]).toEqual({ type: 'text', content: ' and ' });
    expect(result[2].type).toBe('color');
    expect(result[2].content).toBe('green');
  });

  // Newline boundary tests
  it('does not parse bold spanning newlines', () => {
    const result = parseFormattedContent('**bold\ntext**');
    // Should be plain text, not bold
    expect(result.every((s) => s.type === 'text')).toBe(true);
  });

  it('does not parse italic spanning newlines', () => {
    const result = parseFormattedContent('*italic\nacross lines*');
    expect(result.every((s) => s.type === 'text')).toBe(true);
  });

  it('allows color to span newlines', () => {
    const result = parseFormattedContent('|rcolor\nacross lines|n');
    expect(result).toHaveLength(1);
    expect(result[0].type).toBe('color');
    expect(result[0].content).toBe('color\nacross lines');
  });

  // URL trailing punctuation
  it('strips trailing punctuation from URLs', () => {
    const result = parseFormattedContent('see https://example.com.');
    expect(result).toHaveLength(3);
    expect(result[0]).toEqual({ type: 'text', content: 'see ' });
    expect(result[1]).toEqual({
      type: 'link',
      content: 'https://example.com',
      url: 'https://example.com',
    });
    expect(result[2]).toEqual({ type: 'text', content: '.' });
  });

  it('strips trailing comma from URLs', () => {
    const result = parseFormattedContent('https://example.com, and more');
    expect(result).toHaveLength(2);
    expect(result[0]).toEqual({
      type: 'link',
      content: 'https://example.com',
      url: 'https://example.com',
    });
    expect(result[1]).toEqual({ type: 'text', content: ', and more' });
  });

  it('parses markdown link [text](url) as link with display text as content', () => {
    const result = parseFormattedContent('[click here](https://example.com)');
    expect(result).toHaveLength(1);
    expect(result[0]).toEqual({
      type: 'link',
      content: 'click here',
      url: 'https://example.com',
    });
  });

  it('parses markdown link surrounded by text', () => {
    const result = parseFormattedContent('visit [my site](https://example.com) today');
    expect(result).toHaveLength(3);
    expect(result[0]).toEqual({ type: 'text', content: 'visit ' });
    expect(result[1]).toEqual({ type: 'link', content: 'my site', url: 'https://example.com' });
    expect(result[2]).toEqual({ type: 'text', content: ' today' });
  });

  it('rejects non-http markdown link — renders as plain text', () => {
    const result = parseFormattedContent('[evil](javascript:void(0))');
    expect(result).toHaveLength(1);
    expect(result[0].type).toBe('text');
  });

  it('bare URL and markdown link coexist', () => {
    const result = parseFormattedContent('https://bare.com and [label](https://md.com)');
    expect(result).toHaveLength(3);
    expect(result[0]).toEqual({
      type: 'link',
      content: 'https://bare.com',
      url: 'https://bare.com',
    });
    expect(result[1]).toEqual({ type: 'text', content: ' and ' });
    expect(result[2]).toEqual({ type: 'link', content: 'label', url: 'https://md.com' });
  });
});

describe('excerptOf', () => {
  // #3787 Task 7 -- moved here from `ThreadedNarrativeReader.tsx` so
  // `PoseUnit.tsx`'s parent-reply chip can share it instead of writing a
  // second truncation helper.
  it('returns short content unchanged', () => {
    expect(excerptOf('hello world')).toBe('hello world');
  });

  it('truncates content past the default length with an ellipsis', () => {
    const long = 'x'.repeat(100);
    expect(excerptOf(long)).toBe(`${'x'.repeat(84)}…`);
  });

  it('strips MU*-style color codes and markdown before truncating', () => {
    expect(excerptOf('|wMirelle turned|n and **left**')).toBe('Mirelle turned and left');
  });

  it('respects a custom maxLength', () => {
    expect(excerptOf('one two three four', 7)).toBe('one two…');
  });
});

// Regression for #5363: the Who panel drew an area's colour as raw text. Evennia's own
// xterm256 forms are |RGB (each digit 0-5), |=a greyscale, and |[RGB / |[=a backgrounds.
describe('Regression for #5363. parseFormattedContent with Evennia xterm256 codes', () => {
  const plain = (text: string) =>
    parseFormattedContent(text)
      .map((segment) => segment.content)
      .join('');

  it('renders a |RGB foreground as a colour', () => {
    const result = parseFormattedContent('|520Umbros|n');
    expect(result).toHaveLength(1);
    const seg = result[0];
    expect(seg.type).toBe('color');
    expect(seg.content).toBe('Umbros');
    // 16 + 36*5 + 6*2 + 0 = 208
    if (seg.type === 'color') expect(seg.hex).toBe('#ff8700');
  });

  it('renders a |=a greyscale foreground as a colour', () => {
    const [seg] = parseFormattedContent('|=mquiet|n');
    expect(seg.type).toBe('color');
    // m: 134 + 109 = 243
    if (seg.type === 'color') expect(seg.hex).toBe('#767676');
  });

  it('maps greyscale a and z to the cube ends, black and white', () => {
    const [black] = parseFormattedContent('|=ax|n');
    const [white] = parseFormattedContent('|=zx|n');
    expect(black.type).toBe('color');
    expect(white.type).toBe('color');
    if (black.type === 'color') expect(black.hex).toBe('#000000');
    if (white.type === 'color') expect(white.hex).toBe('#ffffff');
  });

  it('leaves no raw code from a background, which is not drawn', () => {
    expect(plain('|[520Umbros|n')).toBe('Umbros');
    expect(plain('|[=jUmbros|n')).toBe('Umbros');
  });

  it('keeps a foreground on a background', () => {
    const result = parseFormattedContent('|[520|555Umbros|n');
    expect(result.map((segment) => segment.content).join('')).toBe('Umbros');
    expect(result.some((segment) => segment.type === 'color')).toBe(true);
  });

  it('leaves no raw reset when nothing was coloured', () => {
    expect(plain('Cloister Estate|n - The Side Chapel|n')).toBe(
      'Cloister Estate - The Side Chapel'
    );
  });

  it('reads || as one literal bar that starts no code', () => {
    expect(plain('||555')).toBe('|555');
    expect(plain('||n')).toBe('|n');
    expect(plain('||rtext')).toBe('|rtext');
    expect(parseFormattedContent('||555')).toEqual([{ type: 'text', content: '|555' }]);
  });

  it('keeps || beside a real code', () => {
    const result = parseFormattedContent('|rred||n|n');
    expect(result).toEqual([{ type: 'color', content: 'red|n', hex: '#800000' }]);
  });

  it('removes a stray reset inside bold, italic and a link label', () => {
    expect(parseFormattedContent('**bold|n text**')).toEqual([
      { type: 'bold', content: 'bold text' },
    ]);
    expect(parseFormattedContent('*lean|n in*')).toEqual([{ type: 'italic', content: 'lean in' }]);
    const [link] = parseFormattedContent('[click|n](https://example.com)');
    expect(link).toMatchObject({ type: 'link', content: 'click' });
  });

  it('removes a background code inside bold', () => {
    expect(plain('**a|[520b**')).toBe('ab');
  });

  it('removes a second reset after the first closed a colour', () => {
    expect(plain('|rA|n B|n')).toBe('A B');
  });

  it('still reads the indexed |[196] form as a foreground colour', () => {
    const [seg] = parseFormattedContent('|[123]hello|n');
    expect(seg.type).toBe('color');
    expect(seg.content).toBe('hello');
  });
});
