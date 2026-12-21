/**
 * One physical feature on the Appearance stage (#5241): its picker.
 *
 * Each feature is one line (owner ruling 2026-12-07): its name in a fixed column on the
 * left, and its picker to the right. The features used to sit two across, where a
 * color's swatches took the whole line and a dropdown took half, which left lines half
 * empty. On a narrow screen the name goes above its picker.
 *
 * The picker depends on what the feature is. A color (`trait_type` "color") is a
 * strip of swatches, with the chosen color's name under the feature's name; any
 * other feature is one dropdown. Until #5241 both were a row of buttons, one per
 * option (27 for hair color), and a page of such rows read as one block (owner
 * ruling 2026-11-21).
 *
 * `options` is what the feature offers now: the species' own list plus anything a
 * parent line passes down, or every option the trait carries while the feature holds
 * a striking feature (#5283). `ownIds` says which of those the ordinary list holds, so
 * the rest are drawn apart (a dashed swatch, a "Striking" group in the dropdown). The
 * feature's description is written on its striking feature's row, not here.
 *
 * A chosen color has a "Customize" link at the end of its swatches (#5611). It opens the
 * panel for an exact shade, a second color and where it sits (`ColorCustomize`). The
 * words under the feature's name are then the whole coloring as the server names it
 * ("Auburn, deep, with light blonde streaks"), with the mix drawn under them, and a
 * color the species does not normally have carries a dashed "Uncanny" tag. Pressing a
 * swatch on a customized feature keeps the pattern and the second color and drops the
 * old color's shade; pressing the chosen swatch again clears the feature.
 */

import { useState } from 'react';
import type { ReactNode } from 'react';
import { ColoringSwatch } from '@/components/ColoringSwatch';
import { HelpWord } from '@/help/HelpWord';
import { SwatchRow } from '../../folio';
import type { DraftColoring, FormTrait, FormTraitOption } from '../../types';
import { colorSwatches, customizedPress, pressedSwatch, shownColoring } from '../../coloring';
import { useColoringSave } from '../../useColoringSave';
import { ColorCustomize } from './ColorCustomize';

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
  /** The draft the feature belongs to: a customized color is saved to it. */
  draftId: number;
  /** The draft's customized coloring for this feature, when it has one (#5611). */
  coloring?: DraftColoring | null;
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
  draftId,
  coloring = null,
}: TraitBlockProps) {
  const id = `trait-${trait.id}${idSuffix}`;
  const heading = (
    <>
      <HelpWord>{`${trait.display_name}${required ? ' (required)' : ''}`}</HelpWord>
      {source && <span className="entry-gloss"> (from {source})</span>}
    </>
  );
  if (trait.trait_type !== 'color') {
    return (
      <ListTrait
        id={id}
        heading={heading}
        options={options}
        ownIds={ownIds}
        required={required}
        selectedId={selectedId}
        onSelect={onSelect}
      />
    );
  }
  return (
    <ColorTrait
      id={id}
      heading={heading}
      trait={trait}
      options={options}
      ownIds={ownIds}
      required={required}
      selectedId={selectedId}
      onSelect={onSelect}
      draftId={draftId}
      coloring={coloring}
    />
  );
}

/** What a dropdown feature is given. */
interface ListTraitProps {
  /** The id of the dropdown, which the feature's name is the label of. */
  id: string;
  /** The feature's name as the page prints it, with where it comes from. */
  heading: ReactNode;
  options: FormTraitOption[];
  ownIds: Set<number>;
  required: boolean;
  selectedId: number | null;
  onSelect: (optionId: number | null) => void;
}

/** What a color feature is given: the same, with the draft's coloring for it. */
interface ColorTraitProps extends ListTraitProps {
  trait: FormTrait;
  draftId: number;
  coloring: DraftColoring | null;
}

/** The name column of a color feature: its name, the coloring in words, and the mix drawn. */
function ColorName({
  id,
  heading,
  trait,
  row,
  chosen,
  preview,
}: {
  id: string;
  heading: ReactNode;
  trait: FormTrait;
  row: DraftColoring | null;
  chosen: FormTraitOption | null;
  /** The name of the swatch under the pointer or the focus. */
  preview: string | null;
}) {
  const { words, pressedLabel, uncanny, customized } = shownColoring(row, chosen);
  return (
    <div className="trait-name">
      <span className="trait-h" id={id}>
        {heading}
      </span>
      {/* A strip of swatches has no words, so the chosen color (or the one under the
          pointer) is named here. */}
      <span className="trait-chosen">{preview && preview !== pressedLabel ? preview : words}</span>
      {uncanny && (
        <span className="uncanny-tag">
          <HelpWord>Uncanny</HelpWord>
        </span>
      )}
      {customized && row && (
        <span className="trait-drawn">
          <ColoringSwatch
            pattern={row.pattern}
            colors={[row.base_color.color_hex, row.second_color?.color_hex ?? '']}
            eye={trait.eye}
          />
        </span>
      )}
    </div>
  );
}

/** A color: a strip of swatches, with the Customize panel under it when open. */
function ColorTrait({
  id,
  heading,
  trait,
  options,
  ownIds,
  required,
  selectedId,
  onSelect,
  draftId,
  coloring,
}: ColorTraitProps) {
  const [preview, setPreview] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const { save, asked, refused } = useColoringSave(draftId);
  const chosen = options.find((o) => o.id === selectedId) ?? null;
  // The row counts only while it is about the pick the page shows: a swatch just
  // pressed is ahead of the row until the draft's save answers.
  const row = coloring?.base_color.option === selectedId ? coloring : null;
  const pattern = (trait.patterns ?? []).find((p) => p.value === (asked ?? row)?.pattern);
  const panelOpen = open && selectedId !== null;

  const pressSwatch = (optionId: number | null) => {
    const write = customizedPress(trait, row, selectedId, asked, optionId);
    if (write) {
      save(write);
      return;
    }
    if (optionId === null) setOpen(false);
    onSelect(optionId);
  };

  return (
    <div className={panelOpen ? 'trait open' : 'trait'}>
      <ColorName
        id={id}
        heading={heading}
        trait={trait}
        row={row}
        chosen={chosen}
        preview={preview}
      />
      <div className="trait-control">
        {panelOpen && pattern && <div className="color-lab">{pattern.base_place}</div>}
        <div className="trait-strip">
          <SwatchRow
            labelledBy={id}
            // The uncanny option stands for no color, so it is no swatch: such a color
            // is chosen on the wheel. A color off the wheel is one more swatch, dashed
            // when it is uncanny.
            options={colorSwatches(
              options.filter((o) => !o.uncanny),
              row?.base_color ?? null,
              ownIds
            )}
            value={pressedSwatch(row, selectedId, asked)}
            onChange={pressSwatch}
            clearable={!required}
            onPreview={setPreview}
          />
          {selectedId !== null && (
            <button
              type="button"
              className="customize-link"
              aria-label={`${trait.display_name}: ${panelOpen ? 'done' : 'customize'}`}
              aria-expanded={panelOpen}
              onClick={() => setOpen(!open)}
            >
              {panelOpen ? 'Done' : 'Customize'}
            </button>
          )}
        </div>
        {panelOpen && (
          <ColorCustomize
            trait={trait}
            options={options}
            chosen={chosen}
            row={row}
            asked={asked}
            onSave={save}
          />
        )}
        {/* Under the strip and not in the panel: a swatch pressed with the panel
            closed can be refused too. */}
        {refused && (
          <p className="color-refused" role="alert">
            {refused}
          </p>
        )}
      </div>
    </div>
  );
}

/** Any other feature: one dropdown, which shows its own choice. */
function ListTrait({
  id,
  heading,
  options,
  ownIds,
  required,
  selectedId,
  onSelect,
}: ListTraitProps) {
  const ordinary = options.filter((o) => ownIds.has(o.id));
  const beyond = options.filter((o) => !ownIds.has(o.id));
  return (
    <div className="trait">
      <div className="trait-name">
        <label className="trait-h" htmlFor={id}>
          {heading}
        </label>
      </div>
      <div className="trait-control">
        <select
          id={id}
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
      </div>
    </div>
  );
}
