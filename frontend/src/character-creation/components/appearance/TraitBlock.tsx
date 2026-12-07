/**
 * One physical feature on the Appearance stage (#5241): its picker.
 *
 * Each feature is one line (owner ruling 2026-12-07): its name in a fixed column on the
 * left, and its picker to the right. The features used to sit two across, where a
 * colour's swatches took the whole line and a dropdown took half, which left lines half
 * empty. On a narrow screen the name goes above its picker.
 *
 * The picker depends on what the feature is. A colour (`trait_type` "color") is a
 * strip of swatches, with the chosen colour's name under the feature's name; any
 * other feature is one dropdown. Until #5241 both were a row of buttons, one per
 * option (27 for hair colour), and a page of such rows read as one block (owner
 * ruling 2026-11-21).
 *
 * `options` is what the feature offers now: the species' own list plus anything a
 * parent line passes down, or every option the trait carries while the feature holds
 * a striking feature (#5283). `ownIds` says which of those the ordinary list holds, so
 * the rest are drawn apart (a dashed swatch, a "Striking" group in the dropdown). The
 * feature's description is written on its striking feature's row, not here.
 */

import { useState } from 'react';
import { HelpWord } from '@/help/HelpWord';
import { SwatchRow } from '../../folio';
import type { FormTrait, FormTraitOption } from '../../types';

interface TraitBlockProps {
  trait: FormTrait;
  /** Makes the block's element ids unique when one trait appears twice on the page. */
  idSuffix?: string;
  options: FormTraitOption[];
  /** The ids of the options the feature offers without a striking feature on it. */
  ownIds: Set<number>;
  required?: boolean;
  /** Where an inherited feature comes from, e.g. a parent's species. */
  source?: string;
  selectedId: number | null;
  onSelect: (optionId: number | null) => void;
}

export function TraitBlock({
  trait,
  idSuffix = '',
  options,
  ownIds,
  required = false,
  source,
  selectedId,
  onSelect,
}: TraitBlockProps) {
  const [preview, setPreview] = useState<string | null>(null);
  const key = `${trait.id}${idSuffix}`;
  const isColour = trait.trait_type === 'color';
  const chosen = options.find((o) => o.id === selectedId) ?? null;
  const ordinary = options.filter((o) => ownIds.has(o.id));
  const beyond = options.filter((o) => !ownIds.has(o.id));
  const name = `${trait.display_name}${required ? ' (required)' : ''}`;
  const gloss = source ? <span className="entry-gloss"> (from {source})</span> : null;

  return (
    <div className="trait">
      <div className="trait-name">
        {isColour ? (
          <span className="trait-h" id={`trait-${key}`}>
            <HelpWord>{name}</HelpWord>
            {gloss}
          </span>
        ) : (
          <label className="trait-h" htmlFor={`trait-${key}`}>
            <HelpWord>{name}</HelpWord>
            {gloss}
          </label>
        )}
        {/* A dropdown shows its own choice; a strip of swatches has no words, so the
            chosen colour (or the one under the pointer) is named here. */}
        {isColour && <span className="trait-chosen">{preview ?? chosen?.display_name ?? ''}</span>}
      </div>
      <div className="trait-control">
        {isColour ? (
          <SwatchRow
            labelledBy={`trait-${key}`}
            options={options.map((o) => ({
              value: o.id,
              label: o.display_name,
              hex: o.color_hex,
              beyond: !ownIds.has(o.id),
            }))}
            value={selectedId}
            onChange={onSelect}
            clearable={!required}
            onPreview={setPreview}
          />
        ) : (
          <select
            id={`trait-${key}`}
            value={selectedId ?? ''}
            onChange={(e) => onSelect(e.target.value === '' ? null : Number(e.target.value))}
          >
            {/* A required feature cannot go back to nothing; any other can. */}
            {required ? (
              selectedId === null && (
                <option value="" disabled>
                  Select
                </option>
              )
            ) : (
              <option value="" aria-label="Not chosen" />
            )}
            {ordinary.map((o) => (
              <option key={o.id} value={o.id}>
                {o.display_name}
              </option>
            ))}
            {beyond.length > 0 && (
              <optgroup label="Striking">
                {beyond.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.display_name}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
        )}
      </div>
    </div>
  );
}
