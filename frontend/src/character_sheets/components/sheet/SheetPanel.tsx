/**
 * The Sheet section (#3898) — the front of the character sheet.
 *
 * Three short columns, then the folding bands, then the prose. The columns are kept
 * short deliberately: an earlier draft ran the goals and guidelines down the middle
 * column and the other two ended in dead space beside it, so everything tall now lives
 * in a full-width band instead.
 *
 * Gating is render-or-vanish. The guidelines band is absent unless the payload carried an
 * enemy's public line or an Introduction, the abilities band is absent unless it carried
 * stats or skills, the bonuses band is absent unless it carried bonuses, and a viewer who
 * gets no guidelines is offered the rumor band in their place — the page keeps its shape
 * for a stranger, a friend and the character's own player alike.
 *
 * Likes, struggles and goals (#5381) are drawn from what the server sent this viewer and
 * the page decides nothing about who may read one. Another player gets `known_for` and
 * reads it as one "Known for" list on the public sheet. The owner and staff get every
 * entry, so theirs is on the private sheet: the character's own player works on them
 * there (`OwnEntries`, which reads and writes through the character's own endpoints), and
 * staff, and the waiting sheet where no character exists yet, read the same sections with
 * no control (`ReadOnlyEntries`).
 */

import { CONNECTION_KIND_LABELS, LIFE_STAGE_LABELS } from '@/character-creation/types';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { urls } from '@/utils/urls';
import type {
  CharacterSheetDistinction,
  CharacterSheetGift,
  CharacterSheetPayload,
} from '@/character_sheets/api';
import { KnownFor, ReadOnlyEntries } from '@/quirks/components/sheet/KnownFor';
import { OwnEntries } from '@/quirks/components/sheet/OwnEntries';
import { AbilitiesBand } from './AbilitiesBand';
import { FightingStyle } from './FightingStyle';
import { BeatsBand } from './BeatsBand';
import { BonusesBand } from './BonusesBand';
import { CastRow } from './CastRow';
import { GuidelinesBand } from './GuidelinesBand';
import { Entries, Entry, Glance, Heading, Ledger, Prose, Stack, Tag } from './primitives';
import type { GlanceRow } from './primitives';
import { StaffEditBand, StaffEditable } from './StaffEdit';
import { StaffRowsBand } from './StaffRowsBand';
import { useStaffEditing } from './staffEditContext';

interface SheetPanelProps {
  sheet: CharacterSheetPayload;
  isMyCharacter: boolean;
  /** One rumor about this character, for a viewer who cannot read the guidelines. */
  rumor: string | null;
  /**
   * The "Speaks" line, or null for no row. The page passes this only for the viewer's
   * ACTIVE character, because the languages endpoint is scoped to that character rather
   * than to whichever owned sheet is open.
   */
  languages: string | null;
}

export function SheetPanel({ sheet, isMyCharacter, rumor, languages }: SheetPanelProps) {
  const { identity, story, actor_sheet: actorSheet, distinctions, magic } = sheet;
  // Staff edit mode (#3988): the identity choices drawn at a glance are edited there.
  const editing = useStaffEditing();
  const choice = (
    field: 'species' | 'origin_realm' | 'family' | 'tarot_card' | 'gender',
    label: string,
    name: ReactNode
  ) =>
    editing ? <StaffEditable field={field} kind="choice" label={label} display={name} /> : name;

  // A line look reads as unknown reads the same here (#5403).
  const unknown = new Map(sheet.appearance.unknown_lines.map((line) => [line.key, line.value]));

  const glanceRows: GlanceRow[] = [
    { label: 'Age', value: identity.age ?? unknown.get('age') },
    { label: 'Born', value: identity.birthday },
    {
      label: 'Kind',
      value: choice('species', 'Kind', identity.species?.name ?? unknown.get('species')),
    },
    // Beginning is the CG archetype (Caretaker, Sleeper, Misbegotten), and a character
    // may hold more than one; `origin` is the realm they are FROM, which is its own row.
    { label: 'Beginning', value: identity.beginnings.map((row) => row.name).join(', ') },
    { label: 'From', value: choice('origin_realm', 'From', identity.origin?.name) },
    // The family page (#4209), keyed by the Family pk: never the org route, since a
    // Family pk is not an Organization pk and the org page is member-only (#4210).
    {
      label: 'House',
      value: choice(
        'family',
        'House',
        identity.family ? (
          <Link to={urls.family(identity.family.id)}>{identity.family.name}</Link>
        ) : undefined
      ),
    },
    { label: 'Tarot', value: choice('tarot_card', 'Tarot', identity.tarot_card?.name) },
    {
      label: 'Gender',
      value: choice('gender', 'Gender', identity.gender?.name ?? unknown.get('gender')),
    },
    { label: 'Path', value: identity.path?.name },
    { label: 'Keeps faith with', value: identity.worship?.name },
    { label: 'Lives', value: sheet.current_residence?.name },
    { label: 'Speaks', value: languages },
  ];

  const hasGuidelines =
    Boolean(actorSheet.enemy_public_line) || actorSheet.introductions.length > 0;
  const hasAbilities = Object.keys(sheet.stats).length > 0 || sheet.skills.length > 0;

  // The character's own player works on the likes, struggles and goals (#5381). The
  // waiting sheet is its player's too, but has no character to write to (its id is 0).
  const ownsEntries = isMyCharacter && sheet.id > 0;
  const readsEntries = !ownsEntries && (sheet.quirks.length > 0 || sheet.goals.length > 0);

  // The private sheet (#4124): the owner's and staff's own reading of the character,
  // set apart by a tone shift and one heading, never by captions. It is drawn only
  // when the payload carries it, so a stranger's page is the public sheet alone.
  const hasPrivate = sheet.beats.length > 0 || ownsEntries || readsEntries;

  return (
    <Stack wide>
      <StaffEditBand sheet={sheet} />
      <StaffRowsBand />
      {hasPrivate && <Heading>Public sheet</Heading>}
      <div className="refsheet-columns">
        <Stack>
          <Heading>At a glance</Heading>
          <Glance rows={glanceRows} />
        </Stack>

        <Stack wide>
          <TraitsBlock distinctions={distinctions} />
          <GiftBlock magic={magic} isMyCharacter={isMyCharacter} />
          <FightingStyle style={sheet.combat_style} />
        </Stack>

        <CastRow slots={story.origin_slots} />
      </div>

      <KnownFor entries={sheet.known_for} />

      {hasGuidelines ? (
        <GuidelinesBand block={actorSheet} />
      ) : (
        rumor && (
          <div className="refsheet-band" style={{ padding: '0.9rem 1.125rem' }}>
            <div className="flex flex-col gap-2">
              <span className="refsheet-eyebrow">Heard of them</span>
              <p className="refsheet-soft italic">{rumor}</p>
            </div>
          </div>
        )
      )}

      {hasAbilities && (
        <AbilitiesBand stats={sheet.stats} buffedStats={sheet.buffed_stats} skills={sheet.skills} />
      )}

      {sheet.bonuses.length > 0 && <BonusesBand groups={sheet.bonuses} />}

      <div className="refsheet-columns-even">
        {((sheet.appearance.description || '') !== '' || editing) && (
          <Stack>
            <Heading>As they appear</Heading>
            <Prose>
              <p>
                <StaffEditable
                  field="description"
                  kind="prose"
                  label="As they appear"
                  display={sheet.appearance.description}
                />
              </p>
            </Prose>
          </Stack>
        )}
        <OriginsBlock story={story} editing={editing} />
      </div>

      {hasPrivate && (
        <section className="refsheet-private" aria-label="Private sheet">
          <Heading>Private sheet</Heading>
          {ownsEntries ? (
            <OwnEntries characterId={sheet.id} />
          ) : (
            <ReadOnlyEntries quirks={sheet.quirks} goals={sheet.goals} />
          )}
          <BeatsBand beats={sheet.beats} />
        </section>
      )}
    </Stack>
  );
}

/** Distinctions as pills. A disadvantage is dashed and muted, not warned about. */
function TraitsBlock({ distinctions }: { distinctions: CharacterSheetDistinction[] }) {
  if (distinctions.length === 0) return null;
  return (
    <Stack>
      <Heading>Traits</Heading>
      <div className="refsheet-pills">
        {distinctions.map((distinction) => (
          <span
            key={distinction.id}
            className={cn('refsheet-pill', distinction.rank < 0 && 'refsheet-pill-minor')}
            title={distinction.notes || undefined}
          >
            {distinction.name}
          </span>
        ))}
      </div>
    </Stack>
  );
}

/**
 * One gift as one sentence: its name, what it resonates with, and the techniques worked
 * through it. The demo's line reads "Hush, resonant with Silence: Still Room, Thief of
 * Echoes", and every part of that but the tradition is already on the payload. The
 * tradition is not — `GiftEntry` carries no tradition field — so the sentence names what
 * it has rather than leaving a gap where a word should be.
 */
function giftSentence(gift: CharacterSheetGift): string {
  const resonances = gift.resonances.join(', ');
  const techniques = gift.techniques.map((technique) => technique.name).join(', ');
  const opening = resonances ? `${gift.name}, resonant with ${resonances}` : gift.name;
  return techniques ? `${opening}: ${techniques}.` : `${opening}.`;
}

/**
 * The gift in one sentence, pointing at Magic for the rest. The aura lives there
 * (Dan's ruling): it belongs where a reader goes to see how a character's magic fares,
 * not front and centre on a page about who they are.
 */
function GiftBlock({
  magic,
  isMyCharacter,
}: {
  magic: CharacterSheetPayload['magic'];
  isMyCharacter: boolean;
}) {
  if (!magic || magic.gifts.length === 0) return null;
  return (
    <Stack>
      <Heading>Gift</Heading>
      {magic.gifts.map((gift) => (
        <p key={gift.name}>{giftSentence(gift)}</p>
      ))}
      <Ledger>
        {isMyCharacter
          ? 'Their aura, threads and how each fares are on the Magic page.'
          : 'Their aura is on the Magic page.'}
      </Ledger>
    </Stack>
  );
}

/** Where they come from: the formative ties, then the background prose. */
function OriginsBlock({
  story,
  editing,
}: {
  story: CharacterSheetPayload['story'];
  editing: boolean;
}) {
  const groups = story.origin_slots.filter((slot) => slot.kind === 'group');
  if (groups.length === 0 && !story.background && !editing) return null;
  return (
    <Stack>
      <Heading>Where they come from</Heading>
      {(story.background || editing) && (
        <Prose>
          <p>
            <StaffEditable
              field="background"
              kind="prose"
              label="Where they come from"
              display={story.background}
            />
          </p>
        </Prose>
      )}
      {groups.length > 0 && (
        <Entries>
          {groups.map((slot) => (
            <Entry
              key={slot.slot_id}
              name={
                slot.organization_id ? (
                  <Link to={`/orgs/${slot.organization_id}`}>{slot.organization_name}</Link>
                ) : (
                  slot.organization_name || slot.slot_name
                )
              }
              tags={
                <>
                  {slot.connection_kind && (
                    <Tag>
                      {CONNECTION_KIND_LABELS[slot.connection_kind] ?? slot.connection_kind}
                    </Tag>
                  )}
                  {slot.life_stage && (
                    <Tag>{LIFE_STAGE_LABELS[slot.life_stage] ?? slot.life_stage}</Tag>
                  )}
                </>
              }
              gloss={slot.choice_description || slot.choice_name || undefined}
            />
          ))}
        </Entries>
      )}
    </Stack>
  );
}
