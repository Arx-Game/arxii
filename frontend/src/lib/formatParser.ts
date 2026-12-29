/**
 * Single-pass parser for formatted content with MU* color codes,
 * markdown-style bold/italic/strikethrough, and auto-linked URLs.
 */

import { MU_COLOR_NAMES, xtermToHex } from './xterm256';

// Discriminated union for segment types
interface TextSegment {
  type: 'text';
  content: string;
}
interface BoldSegment {
  type: 'bold';
  content: string;
}
interface ItalicSegment {
  type: 'italic';
  content: string;
}
interface StrikethroughSegment {
  type: 'strikethrough';
  content: string;
}
interface ColorSegment {
  type: 'color';
  content: string;
  hex: string;
}
interface LinkSegment {
  type: 'link';
  content: string;
  url: string;
}

export type Segment =
  TextSegment | BoldSegment | ItalicSegment | StrikethroughSegment | ColorSegment | LinkSegment;

export type SegmentType = Segment['type'];

/**
 * Token types produced by the lexer pass.
 * Each token carries its position in the source string.
 */
interface Token {
  kind:
    | 'colorStart'
    | 'colorReset'
    | 'boldMarker'
    | 'italicMarker'
    | 'strikeMarker'
    | 'url'
    | 'markdownLink'
    | 'text';
  start: number;
  end: number;
  /** For colorStart: the resolved hex value. */
  hex?: string;
  /** For url / markdownLink: the matched URL string. */
  url?: string;
  /** For markdownLink: the display text between [ and ]. */
  displayText?: string;
}

// Pattern for color codes: |r, |[123], etc. and |n for reset
const COLOR_START_RE = /\|(\[(\d{1,3})\]|([a-zA-Z]))/g;
const COLOR_RESET_RE = /\|n/g;
// Evennia's own xterm256 forms: |RGB (each digit 0-5) and |=a greyscale are foregrounds. The
// background forms |[RGB, |[=a and |[r are not drawn, so they are removed before parsing; the
// lookahead leaves the |[123] indexed form above alone.
const EVENNIA_FG_RE = /\|([0-5])([0-5])([0-5])/g;
const EVENNIA_GREY_RE = /\|=([a-z])/g;
const EVENNIA_BG_RE = /\|\[(?:[0-5]{3}(?!\d*\])|=[a-z]|[a-zA-Z])/g;
// Evennia's escape: || is one literal bar. It is held as a private-use character while the text
// is read, so it cannot start a code, and put back as a bar in the segments.
const ESCAPED_BAR_RE = /\|\|/g;
const ESCAPED_BAR = '\uE000';
const BOLD_RE = /\*\*/g;
const STRIKE_RE = /~~/g;
const URL_RE = /https?:\/\/[^\s<>"{}|\\^`[\]]+/g;
const MARKDOWN_LINK_RE = /\[([^\]\n]{1,500})\]\((https?:\/\/[^\s)]{1,2048})\)/g;

/** Trailing punctuation that is unlikely to be part of a URL. */
const TRAILING_PUNCT = new Set(['.', ',', ')', '!', '?', ':', ';']);

function collectColorTokens(text: string, tokens: Token[]): void {
  COLOR_START_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = COLOR_START_RE.exec(text)) !== null) {
    const hex = resolveColorHex(m);
    if (hex !== undefined) {
      tokens.push({ kind: 'colorStart', start: m.index, end: m.index + m[0].length, hex });
    }
  }

  for (const [re, toHex] of [
    [EVENNIA_FG_RE, cubeHex],
    [EVENNIA_GREY_RE, greyHex],
  ] as const) {
    re.lastIndex = 0;
    while ((m = re.exec(text)) !== null) {
      tokens.push({
        kind: 'colorStart',
        start: m.index,
        end: m.index + m[0].length,
        hex: toHex(m),
      });
    }
  }

  COLOR_RESET_RE.lastIndex = 0;
  while ((m = COLOR_RESET_RE.exec(text)) !== null) {
    tokens.push({ kind: 'colorReset', start: m.index, end: m.index + m[0].length });
  }
}

/** The hex of an Evennia `|RGB` match: a cell of the 6x6x6 cube, xterm index 16 + 36r + 6g + b. */
function cubeHex(m: RegExpExecArray): string | undefined {
  return xtermToHex(16 + 36 * Number(m[1]) + 6 * Number(m[2]) + Number(m[3]));
}

/** The hex of an Evennia `|=a` match: a is black, z is white, b to y are xterm 232 to 255. */
function greyHex(m: RegExpExecArray): string | undefined {
  const letter = m[1];
  if (letter === 'a') return xtermToHex(16);
  if (letter === 'z') return xtermToHex(231);
  return xtermToHex(134 + letter.charCodeAt(0));
}

/** The hex a `|[123]` or `|r` match resolves to, or undefined if it names no color. */
function resolveColorHex(m: RegExpExecArray): string | undefined {
  if (m[2] !== undefined) {
    // Indexed: |[123]
    return xtermToHex(Number.parseInt(m[2], 10));
  }
  if (m[3] === undefined) return undefined;
  // Named: |r — 'n' is the reset code, not a color
  if (m[3] === 'n' || m[3] === 'N') return undefined;
  const idx = MU_COLOR_NAMES[m[3]];
  return idx === undefined ? undefined : xtermToHex(idx);
}

/** Two-character markdown markers (`**`, `~~`), which pair up in a later pass. */
function collectMarkerTokens(text: string, tokens: Token[]): void {
  const patterns: Array<[RegExp, Token['kind']]> = [
    [BOLD_RE, 'boldMarker'],
    [STRIKE_RE, 'strikeMarker'],
  ];
  for (const [re, kind] of patterns) {
    re.lastIndex = 0;
    let m: RegExpExecArray | null;
    while ((m = re.exec(text)) !== null) {
      tokens.push({ kind, start: m.index, end: m.index + 2 });
    }
  }
}

function collectLinkTokens(text: string, tokens: Token[]): void {
  // Bare URLs — trailing sentence punctuation is not part of the link.
  URL_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = URL_RE.exec(text)) !== null) {
    let url = m[0];
    let end = m.index + url.length;
    while (url.length > 0 && TRAILING_PUNCT.has(url[url.length - 1])) {
      url = url.slice(0, -1);
      end--;
    }
    if (url.length > 0) {
      tokens.push({ kind: 'url', start: m.index, end, url });
    }
  }

  // Markdown links [display](https://url)
  MARKDOWN_LINK_RE.lastIndex = 0;
  while ((m = MARKDOWN_LINK_RE.exec(text)) !== null) {
    tokens.push({
      kind: 'markdownLink',
      start: m.index,
      end: m.index + m[0].length,
      url: m[2],
      displayText: m[1],
    });
  }
}

function collectTokens(text: string): Token[] {
  const tokens: Token[] = [];
  collectColorTokens(text, tokens);
  collectMarkerTokens(text, tokens);
  collectLinkTokens(text, tokens);
  tokens.sort((a, b) => a.start - b.start || a.end - b.end);
  return tokens;
}

/**
 * Try to find a matching closing marker for a given opening marker.
 * Returns the index in the tokens array of the closing marker, or -1.
 *
 * For markdown markers (bold/strike), the content between markers must
 * not contain newlines — newlines break the span.
 */
function findClosingMarker(tokens: Token[], openIdx: number, kind: string, text: string): number {
  const open = tokens[openIdx];
  for (let i = openIdx + 1; i < tokens.length; i++) {
    if (tokens[i].kind === kind && tokens[i].start > open.end) {
      // For markdown markers, reject if the inner content contains a newline
      const inner = text.slice(open.end, tokens[i].start);
      if (inner.includes('\n')) {
        return -1;
      }
      return i;
    }
  }
  return -1;
}

function pushText(segments: Segment[], content: string): void {
  if (content.length > 0) {
    segments.push({ type: 'text', content });
  }
}

/**
 * A resolved span of formatted text: the markers occupy `fullStart..fullEnd`,
 * the content they wrap occupies `contentStart..contentEnd`.
 */
interface Range {
  type: SegmentType;
  contentStart: number;
  contentEnd: number;
  fullStart: number;
  fullEnd: number;
  hex?: string;
  url?: string;
}

/**
 * Pair up two-character markers of one kind (`**` or `~~`) into ranges.
 *
 * A pair with empty content is not a span and is left unconsumed, so its
 * markers stay in the text. Bold additionally swallows any italic markers
 * inside the pair — `**a *b* c**` is bold throughout, not bold-around-italic.
 */
function findSpanClose(
  tokens: Token[],
  text: string,
  openIdx: number,
  kind: 'boldMarker' | 'strikeMarker'
): number {
  const closeIdx = findClosingMarker(tokens, openIdx, kind, text);
  if (closeIdx === -1) return -1;
  // An empty pair is not a span — leave the markers in the text as literals.
  if (tokens[openIdx].end === tokens[closeIdx].start) return -1;
  return closeIdx;
}

/**
 * Swallow the italic markers inside a bold span.
 *
 * `**a *b* c**` is bold throughout, not bold-around-italic.
 */
function consumeItalicMarkersWithin(
  tokens: Token[],
  openIdx: number,
  closeIdx: number,
  consumed: Set<number>
): void {
  for (let j = openIdx + 1; j < closeIdx; j++) {
    if (tokens[j].kind === 'italicMarker') consumed.add(j);
  }
}

function matchPairedMarkers(
  tokens: Token[],
  text: string,
  kind: 'boldMarker' | 'strikeMarker',
  type: 'bold' | 'strikethrough',
  consumed: Set<number>,
  ranges: Range[]
): void {
  for (let i = 0; i < tokens.length; i++) {
    if (consumed.has(i) || tokens[i].kind !== kind) continue;
    const closeIdx = findSpanClose(tokens, text, i, kind);
    if (closeIdx === -1) continue;

    ranges.push({
      type,
      contentStart: tokens[i].end,
      contentEnd: tokens[closeIdx].start,
      fullStart: tokens[i].start,
      fullEnd: tokens[closeIdx].end,
    });
    consumed.add(i);
    consumed.add(closeIdx);
    if (type === 'bold') consumeItalicMarkersWithin(tokens, i, closeIdx, consumed);
  }
}

/**
 * The positions of single `*` characters that can open or close an italic span.
 *
 * Skips the two characters of any `**` (matched bold markers, and unmatched
 * ones too — a stray `**` is not two italics) and anything sitting inside a
 * range already claimed by bold or strikethrough.
 */
function boldMarkerPositions(ranges: Range[]): Set<number> {
  const positions = new Set<number>();
  for (const r of ranges) {
    if (r.type !== 'bold') continue;
    for (let p = r.fullStart; p < r.fullStart + 2; p++) positions.add(p);
    for (let p = r.fullEnd - 2; p < r.fullEnd; p++) positions.add(p);
  }
  return positions;
}

/** Whether a position sits strictly inside a range something else already claimed. */
function isInsideAnyRange(pos: number, ranges: Range[]): boolean {
  return ranges.some((r) => pos > r.fullStart && pos < r.fullEnd);
}

function findItalicPositions(text: string, ranges: Range[]): number[] {
  const markerPositions = boldMarkerPositions(ranges);
  const positions: number[] = [];

  let i = 0;
  while (i < text.length) {
    if (text[i] !== '*') {
      i += 1;
      continue;
    }
    // A `**` is one marker, not two italics — skip both characters, whether or
    // not the pair went on to resolve into a bold range.
    if (text[i + 1] === '*') {
      i += 2;
      continue;
    }
    // `text[i - 1]` is undefined at i === 0, which is correctly not '*'.
    if (text[i - 1] !== '*' && !markerPositions.has(i) && !isInsideAnyRange(i, ranges)) {
      positions.push(i);
    }
    i += 1;
  }
  return positions;
}

/** Pair the leftover single `*` markers into italic ranges, in order. */
function matchItalicRanges(text: string, ranges: Range[]): void {
  const positions = findItalicPositions(text, ranges);
  for (let i = 0; i + 1 < positions.length; i += 2) {
    const openPos = positions[i];
    const closePos = positions[i + 1];
    const innerText = text.slice(openPos + 1, closePos);
    // A newline breaks the span, same as the other markdown markers.
    if (innerText.length === 0 || innerText.includes('\n')) continue;
    ranges.push({
      type: 'italic',
      contentStart: openPos + 1,
      contentEnd: closePos,
      fullStart: openPos,
      fullEnd: closePos + 1,
    });
  }
}

/**
 * Turn each color start into a range running to the next reset.
 *
 * A color with no reset after it runs to the end of the text — an unterminated
 * `|r` colors the rest of the line rather than being dropped.
 */
function matchColorRanges(
  tokens: Token[],
  text: string,
  consumed: Set<number>,
  ranges: Range[]
): void {
  for (let i = 0; i < tokens.length; i++) {
    if (consumed.has(i) || tokens[i].kind !== 'colorStart' || !tokens[i].hex) continue;

    const resetIdx = tokens.findIndex((t, j) => j > i && t.kind === 'colorReset');
    const contentEnd = resetIdx === -1 ? text.length : tokens[resetIdx].start;
    if (text.slice(tokens[i].end, contentEnd).length > 0) {
      ranges.push({
        type: 'color',
        contentStart: tokens[i].end,
        contentEnd,
        fullStart: tokens[i].start,
        fullEnd: resetIdx === -1 ? text.length : tokens[resetIdx].end,
        hex: tokens[i].hex,
      });
    }
    consumed.add(i);
    if (resetIdx !== -1) consumed.add(resetIdx);
  }
}

/**
 * Add ranges for URLs and markdown links that no other range already covers.
 *
 * A link inside a bold or colored span is left alone: that span already owns
 * the text, and nesting the two would double-render it.
 */
function matchLinkRanges(tokens: Token[], consumed: Set<number>, ranges: Range[]): void {
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    if (consumed.has(i) || (t.kind !== 'url' && t.kind !== 'markdownLink')) continue;
    if (ranges.some((r) => t.start >= r.fullStart && t.end <= r.fullEnd)) continue;

    const displayLen = t.displayText?.length ?? 0;
    ranges.push({
      type: 'link',
      // A markdown link displays only the text between the brackets.
      contentStart: t.kind === 'markdownLink' ? t.start + 1 : t.start,
      contentEnd: t.kind === 'markdownLink' ? t.start + 1 + displayLen : t.end,
      fullStart: t.start,
      fullEnd: t.end,
      url: t.url,
    });
    consumed.add(i);
  }
}

/**
 * Walk the ranges in source order, emitting the plain text between them.
 *
 * Ranges are resolved independently and may overlap; a range that starts before
 * where the previous one ended is dropped rather than rendered twice.
 */
function buildSegments(text: string, ranges: Range[]): Segment[] {
  const segments: Segment[] = [];
  ranges.sort((a, b) => a.fullStart - b.fullStart);

  let pos = 0;
  for (const range of ranges) {
    if (range.fullStart < pos) continue;
    if (range.fullStart > pos) {
      pushText(segments, text.slice(pos, range.fullStart));
    }

    const content = text.slice(range.contentStart, range.contentEnd);
    if (range.type === 'link') {
      segments.push({ type: 'link', content, url: range.url! });
    } else if (range.type === 'color') {
      segments.push({ type: 'color', content, hex: range.hex! });
    } else {
      segments.push({ type: range.type, content });
    }
    pos = range.fullEnd;
  }

  if (pos < text.length) {
    pushText(segments, text.slice(pos));
  }
  return segments;
}

/**
 * Parse formatted content into an array of typed segments.
 *
 * Processes color codes, bold, italic, strikethrough, and URLs in a single
 * pass over the input text. The passes run in a fixed order because each one
 * narrows what is still available to the next: bold claims the italic markers
 * inside it, italics take what bold and strikethrough left, colors and links
 * skip anything already claimed.
 */
export function parseFormattedContent(raw: string): Segment[] {
  const text = removeSilentCodes(raw.replace(ESCAPED_BAR_RE, ESCAPED_BAR));
  if (!text) return [];

  const tokens = collectTokens(text);
  const consumed = new Set<number>();
  const ranges: Range[] = [];

  matchPairedMarkers(tokens, text, 'boldMarker', 'bold', consumed, ranges);
  matchPairedMarkers(tokens, text, 'strikeMarker', 'strikethrough', consumed, ranges);
  matchItalicRanges(text, ranges);
  matchColorRanges(tokens, text, consumed, ranges);
  matchLinkRanges(tokens, consumed, ranges);

  return buildSegments(text, ranges).map(restoreBars);
}

/**
 * Remove the codes that draw nothing, wherever they sit, before any span is read.
 *
 * Those are the background codes, and a reset with no colour open before it. Taking them out
 * first means a code inside bold, italic or a link label goes too, instead of showing as raw
 * text because the span owns that stretch.
 */
function removeSilentCodes(text: string): string {
  const withoutBackgrounds = text.replace(EVENNIA_BG_RE, '');
  const colorTokens: Token[] = [];
  collectColorTokens(withoutBackgrounds, colorTokens);
  colorTokens.sort((a, b) => a.start - b.start);
  let open = false;
  let result = '';
  let from = 0;
  for (const token of colorTokens) {
    if (token.kind === 'colorStart') {
      open = true;
    } else if (open) {
      open = false;
    } else {
      result += withoutBackgrounds.slice(from, token.start);
      from = token.end;
    }
  }
  return result + withoutBackgrounds.slice(from);
}

function restoreBars(segment: Segment): Segment {
  const content = segment.content.replaceAll(ESCAPED_BAR, '|');
  return segment.type === 'link'
    ? { ...segment, content, url: segment.url.replaceAll(ESCAPED_BAR, '||') }
    : { ...segment, content };
}

/**
 * A short, truncated, PLAIN-TEXT preview of pose prose (#3759 Wave 9, moved
 * here from `ThreadedNarrativeReader.tsx` for #3787 so `PoseUnit.tsx`'s
 * parent-reply chip can share it too rather than writing a second truncation
 * helper -- the brief's own instruction: "export/move it rather than writing a
 * second one"). Strips MU*-style color codes and markdown (`|w`,
 * `**bold**`, etc.) by joining `parseFormattedContent`'s segments' plain
 * `.content` fields BEFORE truncating, so a pose starting `|wMirelle
 * turned...` (or `**The broken seal**`) never leaks raw markup into a
 * header/label/chip.
 */
export function excerptOf(content: string, maxLength = 84): string {
  const plain = parseFormattedContent(content)
    .map((segment) => segment.content)
    .join('');
  const trimmed = plain.trim();
  if (trimmed.length <= maxLength) return trimmed;
  return `${trimmed.slice(0, maxLength).trimEnd()}…`;
}

/** The words alone, with every color code left out. */
export function plainText(content: string): string {
  return parseFormattedContent(content)
    .map((segment) => segment.content)
    .join('');
}
