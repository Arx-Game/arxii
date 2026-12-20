/**
 * The Customize panel of one color feature (#5611): the exact shade, a second color and
 * where it sits, and the player's own words for a color the species does not normally
 * have.
 *
 * The panel does no color work. Each control builds the feature's whole coloring and
 * hands it to `onSave`; the server names the colors and the panel draws what comes
 * back. `asked` is a save that is out and not answered yet, so a control shows what was
 * just asked for and never snaps back to the older answer while it waits.
 */

import { useState } from 'react';
import type { CSSProperties } from 'react';
import { HelpWord } from '@/help/HelpWord';
import { SwatchRow } from '../../folio';
import type { ColorWrite, DraftColoringWrite } from '../../api';
import { WHEEL_SWATCH, colorSwatches, colorWrite, currentColoring } from '../../coloring';
import type {
  DraftColoring,
  FormTrait,
  FormTraitOption,
  ShadeSwatch,
  ShownColor,
} from '../../types';

const SHADE_NAMES: Record<string, string> = {
  pale: 'Pale',
  light: 'Light',
  '': 'As chosen',
  deep: 'Deep',
  dark: 'Dark',
};

// A color goes into a style and into the color input, so it is checked here too.
const HEX = /^#[0-9a-fA-F]{6}$/;

interface ColorControlsProps {
  /** Names the controls for a screen reader: "Hair color", "Streaks". */
  name: string;
  /** The color as the server last named it; null for a pick never customized. */
  color: ShownColor | null;
  /** The picked option, for the shades of a pick never customized. */
  option: FormTraitOption | null;
  /** What a save that is out asked for this color. */
  asked?: ColorWrite | null;
  describeHint: string;
  onChange: (color: ColorWrite) => void;
}

/** One color's shades, the color wheel and, for an uncanny color, its description. */
function ColorControls({ name, color, option, asked, describeHint, onChange }: ColorControlsProps) {
  // The wheel's own color while its picker is open, and the words while they are typed:
  // both are ahead of the server's answer, and both give way to it once the field is left.
  const [wheel, setWheel] = useState<string | null>(null);
  const [typed, setTyped] = useState<string | null>(null);

  const shades: ShadeSwatch[] = color?.shades ?? option?.shades ?? [];
  const pressedShade = asked?.shade ?? (color && !color.custom ? color.shade : '');
  const description = typed ?? asked?.description ?? color?.description ?? '';
  const shown = color?.color_hex || option?.color_hex || '';
  const onWheel = Boolean(asked ? asked.color_hex : color?.custom);

  const pickShade = (swatch: ShadeSwatch) => {
    if (color?.custom) {
      // A color off the wheel has no listed shades: a step lighter or darker is another
      // exact color, which the server names again.
      if (swatch.shade === '') return;
      onChange({ color_hex: swatch.color_hex, description: color.description });
      return;
    }
    const optionId = color?.option ?? option?.id;
    if (optionId === undefined) return;
    onChange({ option: optionId, shade: swatch.shade, description: color?.description ?? '' });
  };

  return (
    <>
      <div>
        <div className="color-lab">
          <HelpWord>Shade</HelpWord>
        </div>
        <div className="shade-row">
          {shades.map((swatch) => {
            const label = SHADE_NAMES[swatch.shade] ?? swatch.shade;
            return (
              <button
                key={swatch.shade}
                type="button"
                className="swatch small"
                aria-pressed={!onWheel && pressedShade === swatch.shade}
                aria-label={`${name}: ${label}`}
                title={label}
                style={
                  HEX.test(swatch.color_hex)
                    ? ({ '--swatch': swatch.color_hex } as CSSProperties)
                    : undefined
                }
                onClick={() => pickShade(swatch)}
              />
            );
          })}
          <label className={onWheel ? 'color-wheel on' : 'color-wheel'} title="Any color">
            <input
              type="color"
              aria-label={`${name}: any color`}
              value={wheel ?? (HEX.test(shown) ? shown : '#888888')}
              onChange={(e) => {
                setWheel(e.target.value);
                onChange({ color_hex: e.target.value, description: color?.description ?? '' });
              }}
              onBlur={() => setWheel(null)}
            />
          </label>
        </div>
      </div>
      {color?.uncanny && (
        <label className="color-describe">
          <span className="color-lab">
            <HelpWord>Describe it</HelpWord>
          </span>
          <input
            type="text"
            aria-label={`${name}: describe it`}
            maxLength={60}
            value={description}
            placeholder={describeHint}
            onChange={(e) => {
              setTyped(e.target.value);
              onChange({ ...colorWrite(color), description: e.target.value });
            }}
            onBlur={() => setTyped(null)}
          />
        </label>
      )}
    </>
  );
}

interface ColorCustomizeProps {
  trait: FormTrait;
  /** The options the feature offers, for the second color's swatches. */
  options: FormTraitOption[];
  /** The picked option. */
  chosen: FormTraitOption | null;
  /** The draft's row for this feature, when it is about the pick the page shows. */
  row: DraftColoring | null;
  asked: DraftColoringWrite | null;
  refused: string | null;
  onSave: (write: DraftColoringWrite) => void;
}

export function ColorCustomize({
  trait,
  options,
  chosen,
  row,
  asked,
  refused,
  onSave,
}: ColorCustomizeProps) {
  const current = currentColoring(trait, row, chosen?.id ?? null, asked);
  if (!current) return null;

  // A second color is one of the listed colors or a color off the wheel; an option
  // with no single color (Multihued) is not a color to mix in.
  const listed = options.filter((o) => HEX.test(o.color_hex));
  const patterns = listed.length > 0 ? (trait.patterns ?? []) : [];
  const pattern = patterns.find((p) => p.value === current.pattern) ?? null;
  const hint = trait.describe_hint ?? '';

  // A new second color starts as the pale shade of the first color's own listed color.
  const firstSecond = (): ColorWrite => {
    const basis = listed.find((o) => o.id === (row?.base_color.option ?? chosen?.id));
    return { option: (basis && !basis.uncanny ? basis : listed[0]).id, shade: 'pale' };
  };

  const setPattern = (value: string) => {
    if (value === '') {
      onSave({ trait: trait.id, base: current.base, pattern: '' });
      return;
    }
    onSave({ ...current, pattern: value, second: current.second ?? firstSecond() });
  };

  const second = row?.second_color ?? null;
  const secondLabel = `coloring-second-${trait.id}`;

  return (
    <div className="color-panel">
      <ColorControls
        name={pattern?.base_place ?? trait.display_name}
        color={row?.base_color ?? null}
        option={chosen}
        asked={asked?.base}
        describeHint={hint}
        onChange={(base) => onSave({ ...current, base })}
      />
      {patterns.length > 0 && (
        <label className="color-pattern">
          <span className="color-lab">
            <HelpWord>Pattern</HelpWord>
          </span>
          <select value={current.pattern ?? ''} onChange={(e) => setPattern(e.target.value)}>
            <option value="">{trait.plain_pattern}</option>
            {patterns.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
      )}
      {pattern && current.second && (
        <div className="color-second">
          <div className="color-lab" id={secondLabel}>
            {pattern.second_place}
            {second && <span className="color-words">{second.words}</span>}
          </div>
          <SwatchRow
            labelledBy={secondLabel}
            options={colorSwatches(listed, second)}
            value={current.second.option ?? (second?.custom ? WHEEL_SWATCH : null)}
            onChange={(optionId) => {
              if (optionId !== null) onSave({ ...current, second: { option: optionId } });
            }}
          />
          <ColorControls
            name={pattern.second_place}
            color={second}
            option={null}
            asked={asked?.second}
            describeHint={hint}
            onChange={(next) => onSave({ ...current, second: next })}
          />
        </div>
      )}
      {refused && (
        <p className="ledger-line" role="alert">
          {refused}
        </p>
      )}
    </div>
  );
}
