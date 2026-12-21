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
import { HEX, WHEEL_SWATCH, colorSwatches, colorWrite, currentColoring } from '../../coloring';
import type {
  DraftColoring,
  FormTrait,
  FormTraitOption,
  ShadeSwatch,
  ShownColor,
} from '../../types';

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
  describeMax: number;
  onChange: (color: ColorWrite) => void;
}

/** One color's shades, the color wheel and, for an uncanny color, its description. */
function ColorControls({
  name,
  color,
  option,
  asked,
  describeHint,
  describeMax,
  onChange,
}: ColorControlsProps) {
  // The words while they are typed are ahead of the server's answer, and give way to it
  // once the field is left.
  const [typed, setTyped] = useState<string | null>(null);

  // Every control builds on the save that is out when there is one, never on the older
  // answer the page still shows: a change made in between would be sent back undone.
  const shades: ShadeSwatch[] = color?.shades ?? option?.shades ?? [];
  const pressedShade = asked?.shade ?? (color && !color.custom ? color.shade : '');
  const description = typed ?? asked?.description ?? color?.description ?? '';
  const shown = asked?.color_hex ?? (color?.color_hex || option?.color_hex || '');
  const onWheel = Boolean(asked ? asked.color_hex : color?.custom);

  const pickShade = (swatch: ShadeSwatch) => {
    if (color?.custom) {
      // A color off the wheel has no listed shades: a step lighter or darker is another
      // exact color, which the server names again.
      if (swatch.shade === '') return;
      onChange({ color_hex: swatch.color_hex, description });
      return;
    }
    const optionId = color?.option ?? option?.id;
    if (optionId === undefined) return;
    onChange({ option: optionId, shade: swatch.shade, description });
  };

  return (
    <>
      <div>
        <div className="color-lab">
          <HelpWord>Shade</HelpWord>
        </div>
        <div className="shade-row">
          {shades.map((swatch) => {
            return (
              <button
                key={swatch.shade}
                type="button"
                className="swatch small"
                aria-pressed={!onWheel && pressedShade === swatch.shade}
                aria-label={`${name}: ${swatch.label}`}
                title={swatch.label}
                style={
                  HEX.test(swatch.color_hex)
                    ? ({ '--swatch': swatch.color_hex } as CSSProperties)
                    : undefined
                }
                onClick={() => pickShade(swatch)}
              />
            );
          })}
          <label className={onWheel ? 'color-wheel on' : 'color-wheel'} title="Color">
            {/* The input shows the color asked for, then the stored one: a refused color
                does not stay on it. A color input cannot say it is pressed, so its name
                says when the color came off it. */}
            <input
              type="color"
              aria-label={`${name}: Color`}
              value={HEX.test(shown) ? shown : '#888888'}
              onChange={(e) => onChange({ color_hex: e.target.value, description })}
            />
          </label>
        </div>
      </div>
      {color?.uncanny && (
        <label className="color-describe">
          <span className="color-lab">
            <HelpWord>Enter Uncanny color description</HelpWord>
          </span>
          <input
            type="text"
            aria-label={`${name}: Enter Uncanny color description`}
            maxLength={describeMax}
            value={description}
            placeholder={describeHint}
            onChange={(e) => {
              setTyped(e.target.value);
              onChange({ ...(asked ?? colorWrite(color)), description: e.target.value });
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
  onSave: (write: DraftColoringWrite) => void;
}

export function ColorCustomize({
  trait,
  options,
  chosen,
  row,
  asked,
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
  const describeMax = trait.describe_max_length ?? 60;

  // A new second color starts as the pale shade of the first color's own listed color.
  const firstSecond = (): ColorWrite => {
    const basis = listed.find((o) => o.id === (row?.base_color.option ?? chosen?.id));
    return { option: (basis ?? listed[0]).id, shade: 'pale' };
  };

  const setPattern = (value: string) => {
    if (value === '') {
      onSave({ trait: trait.id, base: current.base, pattern: '' });
      return;
    }
    // A pattern is two single colors. A feature picked as the mixed option itself
    // ("Multihued") has none yet, so both start from the first listed color.
    const single = current.base.color_hex || listed.some((o) => o.id === current.base.option);
    const base = single ? current.base : { option: listed[0].id };
    onSave({ ...current, base, pattern: value, second: current.second ?? firstSecond() });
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
        describeMax={describeMax}
        onChange={(base) => onSave({ ...current, base })}
      />
      {patterns.length > 0 && (
        <label className="color-pattern">
          <span className="color-lab">
            <HelpWord>Pattern:</HelpWord>
          </span>
          <select
            aria-label={`${trait.display_name}: pattern`}
            value={current.pattern ?? ''}
            onChange={(e) => setPattern(e.target.value)}
          >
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
            describeMax={describeMax}
            onChange={(next) => onSave({ ...current, second: next })}
          />
        </div>
      )}
    </div>
  );
}
