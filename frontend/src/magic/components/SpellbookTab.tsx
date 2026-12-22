/**
 * SpellbookTab (#1446) — the character sheet's Magic section.
 *
 * DESIGN RULING: "The sheet describes; the scene does." This is a spellbook/status view
 * ONLY — gifts, techniques, motif, and aura rendered as read-only prose/data. NO cast
 * buttons, invocation UI, or any way to *do* magic from here — casting stays scene-contextual.
 *
 * Ungated: every viewer sees this tab, because the server already gates `payload.magic` to
 * null for foreign viewers without visibility AND for magic-less characters (`_build_magic`,
 * src/world/character_sheets/serializers.py) — this component only renders whatever
 * `useCharacterSheetQuery` returns; it does NOT re-implement visibility client-side.
 *
 * Aura is rendered qualitatively per the magic app's key rule ("player-facing data is
 * narrative, not numerical") — the glimpse_story plus a dominant-affinity label, never the
 * raw affinity percentages.
 *
 * Drawn in the Reference Sheet's vocabulary (#3898): gifts and techniques are entries on
 * hairlines, resonances are a glance list, and the aura is prose under its own
 * subheading. The four workbench links this used to end with are gone: they belonged to
 * a standalone tab with nowhere else to go, and on the sheet they read as a second
 * navigation bar under the section row.
 */

import { useState } from 'react';
import { Link } from 'react-router-dom';

import { useCharacterSheetQuery, useStaffRowMutation } from '@/character_sheets/queries';
import {
  Entries,
  Entry,
  Glance,
  Ledger,
  Prose,
  Stack,
  Subheading,
  Tag,
} from '@/character_sheets/components/sheet/primitives';
import type {
  CharacterSheetAura,
  CharacterSheetMagicCheck,
  CharacterSheetPayload,
  CharacterSheetResonanceBalance,
  CharacterSheetTechnique,
} from '@/character_sheets/api';
import { capitalize } from '@/character-creation/utils';
import type { AuraColor } from '@/magic/auraPicture';
import { priceCostParts } from '@/magic/priceCost';
import type { TechniqueForm } from '@/magic/types';
import { MotifFacetPanel } from './MotifFacetPanel';
import { ManifestPickerPanel } from './ManifestPickerPanel';
import { MotifStylePanel } from './MotifStylePanel';
import { TechniqueEffectSummaryDisplay } from './TechniqueEffectSummary';
import { TechniqueProgressPanel } from './TechniqueProgressPanel';
import { StaffEditable } from '@/character_sheets/components/sheet/StaffEdit';
import { useStaffEditing } from '@/character_sheets/components/sheet/staffEditContext';
import { GlimpseEditorDialog } from './glimpse/GlimpseEditorDialog';
import { AnimaRitualEditDialog } from './AnimaRitualEditDialog';
import { Button } from '@/components/ui/button';
import { AuraReflections } from './AuraReflections';
import { useCharacterAuras } from '@/magic/auraQueries';
import { ColorDot } from './AuraColorName';
import { KindledChip } from './KindledChip';
import { SheetAura } from './SheetAura';

interface Props {
  /** CharacterSheet pk (shared with the character ObjectDB pk). */
  characterId: number;
  /** True when the viewer owns this character — gates the owner-only panels. */
  isMyCharacter: boolean;
  /**
   * Which half of the Magic section this instance is drawing (#3898). The spec and the
   * demo split the page: what a caster DOES (gifts, motif, the owner's workbenches) runs
   * down the main column, and what their magic IS (the aura, the resonances they hold)
   * sits in a narrow rail beside it. Both halves read the same payload through the same
   * cache key, so drawing them as two instances costs nothing.
   *
   * `all` keeps the whole spellbook in one column, which is what a caller outside the
   * sheet would want.
   */
  slot?: 'all' | 'main' | 'rail';
  /**
   * A sheet payload the caller already holds (#5206: the waiting sheet, which has no
   * character to fetch by). When given, it is drawn and the sheet query is not made.
   */
  payload?: Pick<CharacterSheetPayload, 'magic' | 'distinctions' | 'path'>;
}

/**
 * Which forms of one technique this caster can work (#2901).
 *
 * A variant does not replace the technique, so this is a list: the base form,
 * each unlocked resonance-specialized form, and one step ahead as a goal. The
 * sheet describes, so it carries the whole catalogue; the in-scene cast list
 * carries only a compact affordance.
 *
 * Silent when the caster has only the base form and nothing ahead of them —
 * a one-item list would say nothing the technique's own name did not.
 */
function TechniqueForms({ technique }: { technique: CharacterSheetTechnique }) {
  const unlocked = technique.forms.filter((form) => !form.is_locked);
  const locked = technique.forms.filter((form) => form.is_locked);
  const { perks } = technique;
  const priceCost = technique.price
    ? priceCostParts(technique.price.consumes, technique.price.inflicts)
    : [];

  if (
    unlocked.length <= 1 &&
    locked.length === 0 &&
    perks.length === 0 &&
    !technique.price &&
    !technique.next_perk
  )
    return null;

  const label = (form: TechniqueForm) =>
    form.variant_id === null ? 'base form' : `${form.name} (${form.resonance_name})`;

  return (
    <div className="mt-2 space-y-2 border-t pt-2" data-testid="technique-forms">
      {(unlocked.length > 1 || locked.length > 0) && (
        <div className="space-y-1">
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Forms you can work
          </p>
          {unlocked.map((form) => (
            <div key={form.variant_id ?? 'base'} data-testid="technique-form">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm">{label(form)}</span>
                {form.is_default && <Tag>default</Tag>}
                {form.is_early && <Tag>early</Tag>}
                <span className="text-xs text-muted-foreground">
                  intensity {form.intensity}, control {form.control}
                </span>
              </div>
              {form.variant_id !== null && (
                <TechniqueEffectSummaryDisplay
                  summary={form.effect_summary}
                  variant="compact"
                  className="mt-0.5"
                />
              )}
            </div>
          ))}
        </div>
      )}

      {(locked.length > 0 || technique.next_perk) && (
        <div className="space-y-1">
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Not yet yours
          </p>
          {locked.map((form) => (
            <p
              key={form.variant_id ?? 'base'}
              className="text-sm text-muted-foreground"
              data-testid="technique-form-locked"
            >
              {label(form)}, at thread level {form.unlock_thread_level}
            </p>
          ))}
          {technique.next_perk && (
            <p className="text-sm text-muted-foreground" data-testid="technique-next-perk">
              {technique.next_perk.name}, at thread level {technique.next_perk.min_level}
            </p>
          )}
        </div>
      )}

      {perks.map((perk) => (
        <div key={perk.name} className="text-sm" data-testid="technique-perk">
          <p>
            <span className="font-medium">Perk:</span> {perk.name} (
            {perk.intensity_delta >= 0 ? '+' : ''}
            {perk.intensity_delta} intensity)
          </p>
          {perk.description && <p className="text-xs text-muted-foreground">{perk.description}</p>}
          {perk.custom_name && (
            <p className="text-xs" data-testid="technique-perk-custom-name">
              <span className="font-medium">Custom name:</span> {perk.custom_name}
            </p>
          )}
          {perk.custom_description && (
            <p className="text-xs" data-testid="technique-perk-custom-description">
              <span className="font-medium">Custom description:</span> {perk.custom_description}
            </p>
          )}
        </div>
      ))}

      {technique.price && (
        <p className="text-sm" data-testid="technique-price">
          <span className="font-medium">Price:</span> {technique.price.name}
          {priceCost.length > 0 && (
            <span
              className="block text-xs text-muted-foreground"
              data-testid="technique-price-cost"
            >
              {priceCost.join(' · ')}
            </span>
          )}
        </p>
      )}
    </div>
  );
}

/**
 * What the character's magic check rolls, as "Stamina + Manifestation" (#5394): her
 * Path's stats, then its skill. Blank when the Path names neither, and the row is then
 * left out.
 */
function magicCheckLine(check: CharacterSheetMagicCheck | null | undefined): string {
  if (!check) return '';
  const terms = check.stats.map((stat) => capitalize(stat.name));
  if (check.skill) terms.push(check.skill.name);
  return terms.join(' + ');
}

/**
 * What anyone who can read the Glimpse is told when there is none to read (#5292).
 * PLACEHOLDER: Apostate rewrite.
 */
const GLIMPSE_MEMORY_LINE: Record<CharacterSheetAura['glimpse_memory'], string> = {
  remembered: '',
  blacked_out: 'Blacked out during the Glimpse.',
  no_memory: 'No memory of the Glimpse.',
};

const GLIMPSE_MEMORY_OPTIONS: { value: CharacterSheetAura['glimpse_memory']; label: string }[] = [
  { value: 'remembered', label: 'Remembered' },
  { value: 'blacked_out', label: 'Blacked out' },
  { value: 'no_memory', label: 'No memory' },
];

/** Where the owner stands with their Glimpse, in a line. */
function glimpseStateLine(aura: CharacterSheetAura): string {
  // With no memory there is nothing for the owner to write: the memory line says it.
  if (aura.glimpse_memory === 'no_memory') return '';
  const state = aura.glimpse_state;
  if (state === 'COMPLETE') return 'Your Glimpse is written.';
  if (state === 'TAGS_ONLY') return 'Your Glimpse has its shape, and no story yet.';
  return 'You have not looked into your own aura yet.';
}

/** One resonance the character holds: its colour in the aura, its strength while it is
 *  kindled, and its balance. One that covers none of the aura has no colour to show. */
function ResonanceBalance({
  resonance,
  color,
}: {
  resonance: CharacterSheetResonanceBalance;
  color: AuraColor | undefined;
}) {
  return (
    <div style={{ display: 'contents' }} data-testid="resonance-balance">
      <dt className="sheet-aura-named">
        {color && <ColorDot hex={color.color_hex} />}
        {resonance.name}
      </dt>
      <dd>
        {`${resonance.balance} of ${resonance.lifetime_earned} ever earned`}
        {color?.strength_name && (
          <span className="ml-2">
            <KindledChip strength={color.strength_name} />
          </span>
        )}
      </dd>
    </div>
  );
}

export function SpellbookTab({ characterId, isMyCharacter, slot = 'all', payload: given }: Props) {
  // Id 0 disables the query, so a caller that hands over its payload asks for nothing.
  const query = useCharacterSheetQuery(given ? 0 : characterId);
  const payload = given ?? query.data;
  const isLoading = !given && query.isLoading;
  const [glimpseDialogOpen, setGlimpseDialogOpen] = useState(false);
  const [ritualCreateOpen, setRitualCreateOpen] = useState(false);
  // Who the character is and whether they are unsettled are the owner's to see; the
  // sheet payload carries the shares only.
  const { data: ownAuras } = useCharacterAuras(characterId, isMyCharacter);
  // A query that is switched off still hands back what it fetched before.
  const ownAura = (isMyCharacter && ownAuras?.find((row) => row.character === characterId)) || null;
  const staffEditing = useStaffEditing();
  const staffRow = useStaffRowMutation(characterId);

  if (isLoading) {
    return <Ledger>Reading their spellbook…</Ledger>;
  }

  const magic = payload?.magic ?? null;
  const picture = ownAura?.picture ?? magic?.aura?.picture ?? null;
  const drawsMain = slot !== 'rail';
  const drawsRail = slot !== 'main';
  const checkLine = magicCheckLine(magic?.magic_check);

  return (
    <Stack wide>
      {magic === null && drawsMain && (
        <p className="refsheet-ledger" data-testid="spellbook-empty-state">
          Nothing is known of their magic.
        </p>
      )}

      {/* What her magic check rolls (#5394): her Path's stat and skill. A technique that
          names its own skill rolls that skill in the Path skill's place. */}
      {drawsMain && checkLine && (
        <div data-testid="spellbook-magic-check">
          <Glance rows={[{ label: 'Magic check', value: checkLine }]} />
        </div>
      )}

      {drawsMain && magic && magic.gifts.length > 0 && (
        <div className="refsheet-stack" data-testid="spellbook-gifts">
          {magic.gifts.map((gift) => (
            <Stack key={gift.name} data-testid="spellbook-gift">
              <Subheading>{gift.name}</Subheading>
              {gift.resonances.length > 0 && (
                <div className="refsheet-tags">
                  {gift.resonances.map((resonance) => (
                    <Tag key={resonance}>{resonance}</Tag>
                  ))}
                </div>
              )}
              {gift.description && (
                <Prose>
                  <p>{gift.description}</p>
                </Prose>
              )}
              <Entries>
                {gift.techniques.map((technique) => (
                  <div key={technique.catalog_name} data-testid="spellbook-technique">
                    <Entry
                      name={technique.name}
                      aside={
                        <span className="refsheet-note">
                          {technique.name !== technique.catalog_name
                            ? `${technique.catalog_name} · Level ${technique.level}`
                            : `Level ${technique.level}`}
                        </span>
                      }
                      tags={<Tag>{technique.style}</Tag>}
                      gloss={technique.description || undefined}
                    >
                      <TechniqueEffectSummaryDisplay
                        summary={technique.effect_summary}
                        variant="full"
                      />
                      <TechniqueForms technique={technique} />
                    </Entry>
                  </div>
                ))}
              </Entries>
            </Stack>
          ))}
        </div>
      )}

      {drawsMain && magic && magic.ultimates.length > 0 && (
        <div className="refsheet-stack" data-testid="spellbook-ultimates">
          <Subheading>Ultimates</Subheading>
          <Entries>
            {magic.ultimates.map((ultimate) => (
              <Entry
                key={ultimate.name}
                name={ultimate.name}
                tags={<Tag>{ultimate.label}</Tag>}
                gloss={ultimate.description || undefined}
              />
            ))}
          </Entries>
        </div>
      )}

      {drawsRail && magic && magic.resonances.length > 0 && (
        <div className="refsheet-stack" data-testid="spellbook-resonances">
          <Subheading>Resonances</Subheading>
          <dl className="refsheet-glance">
            {magic.resonances.map((resonance) => (
              <ResonanceBalance
                key={resonance.name}
                resonance={resonance}
                color={picture?.colors.find((color) => color.name === resonance.name)}
              />
            ))}
          </dl>
        </div>
      )}

      {/* The anima ritual: what the caster does to draw on themselves, as a sentence and
          the three things it is worked with. Built server-side since #3001 and never
          rendered until now. */}
      {drawsMain && magic?.anima_ritual && (
        <div className="refsheet-stack" data-testid="spellbook-anima-ritual">
          <Subheading>Anima ritual</Subheading>
          {magic.anima_ritual.description && (
            <Prose>
              <p>{magic.anima_ritual.description}</p>
            </Prose>
          )}
          <div className="refsheet-tags">
            {magic.anima_ritual.stat && <Tag>{magic.anima_ritual.stat}</Tag>}
            {magic.anima_ritual.skill && <Tag>{magic.anima_ritual.skill}</Tag>}
            {magic.anima_ritual.primal_resonance && (
              <Tag accent>{magic.anima_ritual.primal_resonance}</Tag>
            )}
            {magic.anima_ritual.outward_resonance && (
              <Tag accent>{magic.anima_ritual.outward_resonance}</Tag>
            )}
          </div>
        </div>
      )}

      {/* No anima ritual yet: the player creates it here, free and once (#5210), until the
          Academy step (#5603) takes this over. */}
      {drawsMain && isMyCharacter && magic && !magic.anima_ritual && (
        <div className="refsheet-stack" data-testid="spellbook-anima-ritual-create">
          <Subheading>Anima ritual</Subheading>
          <div>
            <Button
              type="button"
              variant="outline"
              onClick={() => setRitualCreateOpen(true)}
              data-testid="anima-ritual-create-button"
            >
              Create anima ritual
            </Button>
          </div>
          {ritualCreateOpen && (
            <AnimaRitualEditDialog
              ritual={null}
              characterSheetId={characterId}
              open={ritualCreateOpen}
              onOpenChange={setRitualCreateOpen}
            />
          )}
        </div>
      )}

      {drawsMain && magic?.motif && (
        <div className="refsheet-stack" data-testid="spellbook-motif">
          <Subheading>Motif</Subheading>
          {magic.motif.description && (
            <Prose>
              <p>{magic.motif.description}</p>
            </Prose>
          )}
          <Entries>
            {magic.motif.resonances.map((resonance) => (
              <Entry
                key={resonance.name}
                name={resonance.name}
                tags={
                  <>
                    {resonance.facets.map((facet) => (
                      <Tag key={facet}>{facet}</Tag>
                    ))}
                    {resonance.styles.map((style) => (
                      <span key={style} data-testid="motif-resonance-style">
                        <Tag accent>{style}</Tag>
                      </span>
                    ))}
                  </>
                }
              />
            ))}
          </Entries>
        </div>
      )}

      {drawsMain && isMyCharacter && magic && <MotifStylePanel characterSheetId={characterId} />}

      {drawsMain && isMyCharacter && magic && (
        <ManifestPickerPanel characterSheetId={characterId} />
      )}

      {drawsMain && isMyCharacter && magic && <MotifFacetPanel characterSheetId={characterId} />}

      {drawsMain && isMyCharacter && magic && (
        <TechniqueProgressPanel characterSheetId={characterId} />
      )}

      {/* The one standing way to a scar's spot and sight text once none is pending (#5403). */}
      {drawsMain && isMyCharacter && magic && (
        <p>
          <Link to="/magic/alterations" className="underline underline-offset-2">
            Mage Scars
          </Link>
        </p>
      )}

      {drawsRail && magic?.aura && (
        <div className="refsheet-stack" data-testid="spellbook-aura">
          <Subheading>Aura</Subheading>
          {/* The picture is proportional and never labelled with its figures, and the
              sentence beside it says the split in words: the magic app's narrative, not
              numerical, rule keeps the numbers off the page. */}
          {magic.aura.shares.some((share) => share.percent > 0) ? (
            <SheetAura aura={magic.aura} ownAura={ownAura} />
          ) : (
            magic.aura.dominant_affinity && (
              <Ledger>{`It reads as ${magic.aura.dominant_affinity.toLowerCase()}.`}</Ledger>
            )
          )}
          {isMyCharacter && <AuraReflections characterSheetId={characterId} />}
          {GLIMPSE_MEMORY_LINE[magic.aura.glimpse_memory] && (
            <Ledger>{GLIMPSE_MEMORY_LINE[magic.aura.glimpse_memory]}</Ledger>
          )}
          {isMyCharacter && glimpseStateLine(magic.aura) && (
            <Ledger>{glimpseStateLine(magic.aura)}</Ledger>
          )}
          {magic.aura.glimpse_tags.length > 0 && (
            <div className="refsheet-tags" data-testid="spellbook-glimpse-tags">
              {magic.aura.glimpse_tags.map((tag) => (
                <Tag key={tag.id}>{tag.name}</Tag>
              ))}
            </div>
          )}
          {/* Staff edit mode (#4224) edits the Glimpse in place, with its history. */}
          {(magic.aura.glimpse_story || staffEditing) && (
            <Prose>
              <p>
                <StaffEditable
                  field="glimpse"
                  kind="prose"
                  label="Glimpse"
                  display={magic.aura.glimpse_story}
                />
              </p>
            </Prose>
          )}
          {isMyCharacter && magic.aura.can_finish_glimpse && (
            <Stack>
              {magic.aura.glimpse_state === 'TAGS_ONLY' && (
                <Ledger>You have chosen the shape of it; write the story when ready.</Ledger>
              )}
              <div className="refsheet-doors">
                <button
                  type="button"
                  className="refsheet-quiet-door"
                  onClick={() => setGlimpseDialogOpen(true)}
                  data-testid="finish-glimpse-button"
                >
                  Finish your Glimpse
                </button>
              </div>
            </Stack>
          )}
          {/* Staff edit mode (#5292): the memory a story returns, and the same editor
              with every part open. */}
          {staffEditing && (
            <div className="refsheet-doors" data-testid="staff-glimpse">
              <label className="flex items-center gap-2 text-sm">
                <span>Memory of the Glimpse</span>
                <select
                  value={magic.aura.glimpse_memory}
                  disabled={staffRow.isPending}
                  onChange={(event) =>
                    staffRow.mutate({
                      path: 'staff-glimpse-memory',
                      method: 'PUT',
                      body: {
                        memory: event.target.value as CharacterSheetAura['glimpse_memory'],
                      },
                    })
                  }
                >
                  {GLIMPSE_MEMORY_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                className="refsheet-quiet-door"
                onClick={() => setGlimpseDialogOpen(true)}
                data-testid="staff-glimpse-button"
              >
                Edit the Glimpse's answers
              </button>
            </div>
          )}
        </div>
      )}

      {drawsRail && (isMyCharacter || staffEditing) && magic?.aura && (
        <GlimpseEditorDialog
          open={glimpseDialogOpen}
          onOpenChange={setGlimpseDialogOpen}
          characterId={characterId}
          aura={magic.aura}
          distinctions={payload?.distinctions ?? []}
          pathId={payload?.path?.id}
          staff={staffEditing}
        />
      )}
    </Stack>
  );
}
