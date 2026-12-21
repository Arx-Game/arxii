/**
 * The drawn result of a feature's natural coloring (#5611): one disc that shows the
 * mix, or two for eyes with a color each.
 *
 * Character creation draws it under a customized feature's words and the sheet draws
 * it beside them. The server sends the colors and the pattern; this only lays them
 * out: stripes for streaks, a fade for tips and roots, a split for two-tone, a ring
 * round the pupil, flecks. An eye is drawn with a pupil.
 */
import type { CSSProperties } from 'react';

// The values go into a style, so they are checked here as well as on the server.
const HEX = /^#[0-9a-fA-F]{6}$/;
const PUPIL = 'radial-gradient(circle, #141212 0 17%, transparent 18%)';

interface DrawnDisc {
  background: string;
  /** "Left" or "Right" for eyes with a color each; blank otherwise. */
  tag: string;
}

function flecks(base: string, second: string): string {
  const spots = [
    ['30% 34%', '2.5px', '3px'],
    ['70% 40%', '2.5px', '3px'],
    ['40% 72%', '2px', '2.5px'],
    ['66% 68%', '2px', '2.5px'],
  ].map(
    ([at, size, edge]) =>
      `radial-gradient(circle at ${at}, ${second} 0 ${size}, transparent ${edge})`
  );
  return [PUPIL, ...spots, base].join(', ');
}

/** The discs for a coloring; none when the first color is missing or malformed. */
function drawColoring(pattern: string, colors: string[], eye: boolean): DrawnDisc[] {
  const base = colors[0];
  if (!base || !HEX.test(base)) return [];
  const plain = eye ? `${PUPIL}, ${base}` : base;
  const second = colors[1];
  if (!second || !HEX.test(second)) return [{ background: plain, tag: '' }];
  switch (pattern) {
    case 'streaks':
      return [
        {
          background: `repeating-linear-gradient(100deg, ${base} 0 7px, ${second} 7px 10px)`,
          tag: '',
        },
      ];
    case 'tips':
      return [{ background: `linear-gradient(180deg, ${base} 50%, ${second} 100%)`, tag: '' }];
    case 'roots':
      return [{ background: `linear-gradient(180deg, ${second} 0%, ${base} 50%)`, tag: '' }];
    case 'two_tone':
      return [{ background: `linear-gradient(180deg, ${base} 50%, ${second} 50%)`, tag: '' }];
    case 'ring':
      return [
        {
          background: `radial-gradient(circle, #141212 0 17%, ${second} 18% 36%, ${base} 37%)`,
          tag: '',
        },
      ];
    case 'flecks':
      return [{ background: flecks(base, second), tag: '' }];
    case 'each_eye':
      return [
        { background: `${PUPIL}, ${base}`, tag: 'Left' },
        { background: `${PUPIL}, ${second}`, tag: 'Right' },
      ];
    default:
      return [{ background: plain, tag: '' }];
  }
}

interface ColoringSwatchProps {
  pattern: string;
  colors: string[];
  eye?: boolean;
  /** The width and height of a disc, as a CSS length. */
  size?: string;
}

export function ColoringSwatch({
  pattern,
  colors,
  eye = false,
  size = '2.75rem',
}: ColoringSwatchProps) {
  const discs = drawColoring(pattern, colors, eye);
  if (discs.length === 0) return null;
  return (
    <span className="inline-flex gap-2 align-middle" aria-hidden="true" data-testid="coloring">
      {discs.map((disc) => (
        <span key={disc.tag} className="inline-grid justify-items-center gap-0.5">
          <span
            className="box-border block rounded-full border border-border"
            style={{ background: disc.background, width: size, height: size } as CSSProperties}
          />
          {disc.tag && (
            <span className="font-sans text-[0.625rem] leading-none opacity-80">{disc.tag}</span>
          )}
        </span>
      ))}
    </span>
  );
}
