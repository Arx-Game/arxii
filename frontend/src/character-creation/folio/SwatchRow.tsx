/**
 * A colour choice (#5241): one swatch per option on a row, one pressed.
 *
 * A colour's name alone does not say which red it is (owner ruling 2026-11-21: "a
 * color prism for comparison of what color we are talking about"), so each option
 * is drawn in its own colour and names itself on hover and to a screen reader. The
 * row prints no names; the caller prints the chosen one beside the feature's name,
 * and `onPreview` hands it the name under the mouse or the keyboard's focus. A touch
 * previews nothing: a tap would print the name first, move the row under the finger, and
 * the click would land beside the swatch.
 *
 * An option with no colour value (not set yet, or no single colour: Prismatic,
 * Mismatched) is drawn striped, so it is still a swatch and still told apart.
 */
import { useRef, type CSSProperties } from 'react';

interface SwatchOption<T extends string | number> {
  value: T;
  label: string;
  /** `#rrggbb`, or blank for an option with no single colour. */
  hex: string;
  /** Outside the ordinary list (#3739): drawn with a dashed edge. Styling only. */
  beyond?: boolean;
  /**
   * A swatch that only shows what is chosen (#5611: the color picked off the wheel).
   * It cannot be picked. Pressed, it clears like any other chosen swatch.
   */
  fixed?: boolean;
}

interface SwatchRowProps<T extends string | number> {
  /** The id of the element that names the group. */
  labelledBy: string;
  options: SwatchOption<T>[];
  value: T | null;
  onChange: (value: T | null) => void;
  /** Pressing the chosen swatch again clears it. */
  clearable?: boolean;
  /** The name under the mouse or the keyboard's focus, null when there is none. */
  onPreview?: (label: string | null) => void;
}

// The value goes into a style, so it is checked here as well as on the server.
const HEX = /^#[0-9a-fA-F]{6}$/;

export function SwatchRow<T extends string | number>({
  labelledBy,
  options,
  value,
  onChange,
  clearable,
  onPreview,
}: SwatchRowProps<T>) {
  // True from a press to its click, so the focus a press gives is not taken for the keyboard's.
  const pressing = useRef(false);
  return (
    <div className="swatch-row" role="group" aria-labelledby={labelledBy}>
      {options.map((opt) => {
        const pressed = value === opt.value;
        const hasHue = HEX.test(opt.hex);
        const classes = ['swatch', hasHue ? '' : 'no-hue', opt.beyond ? 'beyond' : '']
          .filter(Boolean)
          .join(' ');
        return (
          <button
            key={String(opt.value)}
            type="button"
            className={classes}
            aria-pressed={pressed}
            aria-label={opt.label}
            title={opt.label}
            style={hasHue ? ({ '--swatch': opt.hex } as CSSProperties) : undefined}
            onPointerEnter={(e) => {
              if (e.pointerType === 'mouse') onPreview?.(opt.label);
            }}
            onPointerLeave={() => onPreview?.(null)}
            onPointerDown={() => {
              pressing.current = true;
            }}
            onFocus={() => {
              if (!pressing.current) onPreview?.(opt.label);
            }}
            onBlur={() => onPreview?.(null)}
            onClick={() => {
              pressing.current = false;
              if (pressed) {
                if (clearable) onChange(null);
                return;
              }
              if (!opt.fixed) onChange(opt.value);
            }}
          />
        );
      })}
    </div>
  );
}
