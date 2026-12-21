/**
 * The Physical section (#3898) — the body, what is on it, and how it fares.
 *
 * Two rulings shape this page. The colour swatches for hair, eyes and skin belong
 * HERE rather than on the plate: they are reference, not identity, and the full palette
 * belongs on the surfaces that choose one (character creation, disguise, shapeshift,
 * modification). And condition is words, not bars: health, wounds, fatigue and age read
 * as sentences for the owner and staff, while everyone else gets the one line looking
 * at someone would tell them. The full-width vitals bars the old sheet opened with are
 * gone — this is not an action game, and a player checks their health, they do not
 * watch it.
 *
 * Worn items show here because they are visible; everything else the character owns or
 * carries is under Estate.
 */

import { ColoringSwatch } from '@/components/ColoringSwatch';
import type { CharacterVitalsData } from '@/vitals/vitalsQueries';
import type { CharacterSheetPayload } from '@/character_sheets/api';
import { NaturalWeapons } from './NaturalWeapons';
import { Entries, Entry, Glance, Heading, Ledger, Prose, Stack } from './primitives';
import type { GlanceRow } from './primitives';

/**
 * Words for a fatigue zone. The API's zone enum is the authority on which band a pool
 * is in; this only translates it, so a retuned threshold needs no change here.
 */
const ZONE_WORDS: Record<string, string> = {
  fresh: 'fresh',
  tired: 'tired',
  weary: 'weary',
  exhausted: 'exhausted',
  spent: 'spent',
};

interface PhysicalPanelProps {
  sheet: CharacterSheetPayload;
  /** Null for any viewer the vitals endpoint refuses — that is most of them. */
  vitals: CharacterVitalsData | null;
  isPrivileged: boolean;
  /** The outfit and equipped items the character is wearing, if the viewer may see them. */
  worn: WornItem[];
  /**
   * Opens Estate, where the wardrobe is. Passed only for the character's own player —
   * the demo puts a "Change outfit" line under Wearing, and it is the one place on this
   * page that leads anywhere the reader can act.
   */
  onOpenEstate?: () => void;
}

export interface WornItem {
  id: number;
  name: string;
  description: string;
  /** Hidden items render for the owner only, with a line saying so. */
  isHidden: boolean;
}

export function PhysicalPanel({
  sheet,
  vitals,
  isPrivileged,
  worn,
  onOpenEstate,
}: PhysicalPanelProps) {
  const { appearance, identity } = sheet;

  // The features that are alluring, menacing or majestic (#5283), one line each with
  // its quality words. A feature's description is not repeated here: it follows the
  // feature's value under Physique.
  const strikingRows: GlanceRow[] = appearance.striking_features.map((row) => ({
    label: row.feature,
    value: row.qualities.join(', '),
  }));

  // Height: the band is what anyone can tell by looking; the exact inches are the
  // owner's and staff's, and arrive null for everyone else (#1325). A line look reads
  // as unknown reads the same here (#5403).
  const unknownHeight = appearance.unknown_lines.find((line) => line.key === 'height');
  const heightValue =
    buildHeight(appearance.height_band, appearance.height_inches) ?? unknownHeight?.value;
  const unknownTraits = appearance.unknown_lines.filter((line) => line.key.startsWith('trait:'));

  const physiqueRows: GlanceRow[] = [
    { label: 'Height', value: heightValue },
    { label: 'Build', value: appearance.build?.name },
    ...unknownTraits.map((line) => ({ label: line.label, value: line.value })),
    // Hair, eyes, skin and any other form trait, as the words themselves. A feature
    // whose natural coloring was customized in character creation (#5611) has its mix
    // drawn after the words, from the exact colors the server sends. A plain pick
    // sends none and stays words alone.
    ...appearance.form_traits.map((trait) => ({
      label: trait.trait,
      value:
        trait.colors.length > 0 ? (
          <span className="inline-flex flex-wrap items-center gap-2">
            {trait.value}
            <ColoringSwatch
              pattern={trait.pattern}
              colors={trait.colors}
              eye={trait.eye}
              size="1.5rem"
            />
          </span>
        ) : (
          trait.value
        ),
    })),
  ];

  return (
    <Stack wide>
      <div className="refsheet-columns-even">
        <Stack wide>
          <Stack>
            <Heading>Physique</Heading>
            <Glance rows={physiqueRows} />
          </Stack>

          {strikingRows.length > 0 && (
            <Stack>
              <Heading>Striking features</Heading>
              <Glance rows={strikingRows} />
            </Stack>
          )}

          {worn.length > 0 && (
            <Stack>
              <Heading>Wearing</Heading>
              <Entries>
                {worn.map((item) => (
                  <Entry key={item.id} name={item.name} gloss={item.description || undefined} />
                ))}
              </Entries>
              {onOpenEstate && (
                <button type="button" className="refsheet-quiet-door" onClick={onOpenEstate}>
                  Change outfit
                </button>
              )}
            </Stack>
          )}

          <NaturalWeapons weapons={sheet.natural_weapons} />
        </Stack>

        {isPrivileged && vitals ? (
          <Stack>
            <Heading>Condition</Heading>
            <Glance rows={conditionRows(vitals, identity)} />
          </Stack>
        ) : (
          <Stack>
            <Heading>Condition</Heading>
            <Ledger>{plainSight(vitals)}</Ledger>
          </Stack>
        )}
      </div>

      {appearance.description && (
        <Stack>
          <Heading>As they appear</Heading>
          <Prose>
            <p>{appearance.description}</p>
          </Prose>
        </Stack>
      )}
    </Stack>
  );
}

/**
 * The height line: the band on its own for most viewers, the band plus the exact
 * measure for the owner and staff. No band at all gives null.
 */
function buildHeight(band: string | null, inches: number | null): string | null {
  if (!band) return null;
  if (inches === null) return band;
  return `${band} (${formatHeight(inches)})`;
}

/** Inches as feet and inches, the way a person would say it. */
function formatHeight(inches: number): string {
  const feet = Math.floor(inches / 12);
  const rest = inches % 12;
  return rest === 0 ? `${feet}'` : `${feet}'${rest}"`;
}

/** Health, wounds, fatigue, mood and the age axes, as sentences. */
function conditionRows(
  vitals: CharacterVitalsData,
  identity: CharacterSheetPayload['identity']
): GlanceRow[] {
  const { fatigue } = vitals;
  const pools = [
    `Body ${ZONE_WORDS[fatigue.physical.zone] ?? fatigue.physical.zone}`,
    `mind ${ZONE_WORDS[fatigue.mental.zone] ?? fatigue.mental.zone}`,
    `spirit ${ZONE_WORDS[fatigue.social.zone] ?? fatigue.social.zone}`,
  ].join(', ');

  const ageParts: string[] = [];
  if (identity.age !== null) ageParts.push(`${identity.age} apparent`);
  if (identity.chronological_age !== null) ageParts.push(`${identity.chronological_age} lived`);
  if (identity.biological_age !== null) ageParts.push(`${identity.biological_age} in the body`);
  if (identity.withered_years) ageParts.push(`${identity.withered_years} withered`);

  return [
    {
      label: 'Health',
      value: `${healthWord(vitals)}. ${vitals.health} of ${vitals.max_health}.`,
    },
    { label: 'Wounds', value: vitals.wound_description || 'None that show.' },
    { label: 'Fatigue', value: `${pools}.` },
    { label: 'Mood', value: identity.mood.join(', ') || null },
    { label: 'Age', value: ageParts.length > 0 ? `${ageParts.join(', ')}.` : null },
  ];
}

/** One word for how hale someone is, rather than a bar. */
function healthWord(vitals: CharacterVitalsData): string {
  if (vitals.status !== 'alive') return capitalizeFirst(vitals.status);
  if (vitals.health_percentage >= 0.99) return 'Hale';
  if (vitals.health_percentage >= 0.75) return 'Marked';
  if (vitals.health_percentage >= 0.5) return 'Hurt';
  if (vitals.health_percentage >= 0.25) return 'Badly hurt';
  return 'Failing';
}

/**
 * What a viewer who is not the owner can tell by looking. Deliberately coarse: it
 * names no numbers and no wound description, because the sheet is not a scene and
 * reading someone's condition is something you do in one.
 */
function plainSight(vitals: CharacterVitalsData | null): string {
  if (!vitals) return 'What you can tell by looking is what the scene shows you.';
  if (vitals.status === 'dead') return 'They are dead.';
  if (vitals.status === 'dying' || vitals.status === 'incapacitated') {
    return 'They are in a bad way.';
  }
  if (vitals.health_percentage >= 0.99) {
    return 'They stand straight and move without favouring anything.';
  }
  return 'They are carrying an injury.';
}

function capitalizeFirst(word: string): string {
  return word.length === 0 ? word : word[0].toUpperCase() + word.slice(1);
}
