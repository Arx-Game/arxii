/**
 * The character sheet (#3898) — the Reference Sheet.
 *
 * The page is the reference sheet an artist makes for a character they love: a plate
 * with the art, the name and the character's own words, then eight sections rather than
 * sixteen tabs, with the three only the player reads set apart on the line.
 *
 * What this page owns is the composition and the gating. Every section's content comes
 * from panels that already existed and keep their own queries; the sheet payload it
 * fetches once feeds the plate, the front and Physical.
 */

import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom';
import { useAccount } from '@/store/hooks';
import { useRosterEntryQuery, useMyRosterEntriesQuery, useWearLook } from '../queries';
import { useBrowsingIdentity } from '../useBrowsingIdentity';
import { actingPersonaId } from '../persona';
import { ApplicationSlot } from '@/components/character';
import { MessagesSection } from '@/narrative/components/MessagesSection';
import { FriendButton } from '@/friends/components/FriendButton';
import { OriginStoryEditorDialog } from '@/character_sheets/components/OriginStoryEditorDialog';
import { MaturationPanel } from '@/character_sheets/components/MaturationPanel';
import { StandoffProfilePanel } from '@/character_sheets/components/StandoffProfilePanel';
import { StatPointPanel } from '@/character_sheets/components/StatPointPanel';
import { WorshipSection, type PublicWorshipRef } from '@/worship/components/WorshipSection';
import { useCharacterSheetQuery } from '@/character_sheets/queries';
import { useCharacterVitalsQuery } from '@/vitals/vitalsQueries';
import { usePersonaTitles } from '@/achievements/queries';
import { useMyLanguages } from '@/species/queries';
import '@/character_sheets/sheet.css';
import { Plate } from '@/character_sheets/components/sheet/Plate';
import { glanceLines } from '@/character_sheets/components/sheet/glanceLines';
import { SectionRow, type SheetSection } from '@/character_sheets/components/sheet/SectionRow';
import { SheetPanel } from '@/character_sheets/components/sheet/SheetPanel';
import { HomesCard } from '@/character_sheets/components/sheet/HomesCard';
import { PhysicalPanel, type WornItem } from '@/character_sheets/components/sheet/PhysicalPanel';
import {
  DistinctionsPanel,
  GrowthPanel,
  EstatePanel,
  KnowledgePanel,
  MagicPanel,
  TiesPanel,
} from '@/character_sheets/components/sheet/panels';
import { Stack } from '@/character_sheets/components/sheet/primitives';
import { GalleryPanel } from '@/character_sheets/components/sheet/gallery/GalleryPanel';
import { AddLookFlow } from '@/character_sheets/components/sheet/gallery/AddLookFlow';
import { StaffEditProvider, StaffEditToggle } from '@/character_sheets/components/sheet/StaffEdit';

export function CharacterSheetPage() {
  const { id } = useParams();
  const entryId = Number(id);
  const { data: entry, isLoading } = useRosterEntryQuery(entryId);
  const { data: myEntries } = useMyRosterEntriesQuery();
  const account = useAccount();
  // "Choose picks" after an imbue opens the Ties section, where the vow picks are (#4929),
  // and the story message counts open Growth, where the Messages are (#5796).
  const [searchParams] = useSearchParams();
  const named = searchParams.get('section');
  const requested = named === 'ties' || named === 'growth' ? named : null;
  const [section, setSection] = useState<SheetSection>(requested ?? 'sheet');
  // A link followed while this page is already open names its section again.
  const { key: visit } = useLocation();
  useEffect(() => {
    if (requested) setSection(requested);
  }, [requested, visit]);
  const [addingLook, setAddingLook] = useState(false);

  const isMyCharacter = myEntries?.some((e) => e.id === entryId) ?? false;
  const sheetId = entry?.character.id ?? 0;
  const { data: sheet } = useCharacterSheetQuery(sheetId);

  // Vitals are owner/staff-gated server-side: the query resolves null for anyone else,
  // which is exactly what Physical's plain-sight arm renders from.
  const { data: vitals = null } = useCharacterVitalsQuery(sheetId);

  // See the previous revision of this file for why each of these is resolved the way it
  // is — the reasons are unchanged by the redesign.
  const { entryId: viewerEntryId, entry: viewerEntry } = useBrowsingIdentity();
  const messagesVisit = useRef<string | null>(null);
  const viewerPersonaId = actingPersonaId(viewerEntry);
  const viewedMyEntry = myEntries?.find((e) => e.id === entryId);
  const viewedPersonaId = viewedMyEntry?.primary_persona_id ?? null;
  const titlesPersonaId = viewedPersonaId ?? sheet?.personas[0]?.id ?? null;
  const isActiveCharacter = viewerEntryId === entryId;

  // Titles compose into the name on the plate, so the page reads them here rather than
  // leaving them to a panel of their own.
  const { data: titles } = usePersonaTitles(titlesPersonaId);

  // The "Languages" line. `useMyLanguages` is scoped server-side to the viewer's ACTIVE
  // character, not to whichever owned character this page is showing, so it is only
  // honest on the active one — an owned alt would otherwise be labelled with the
  // active character's languages. Off entirely for anyone else.
  const { data: myLanguages } = useMyLanguages();

  const wearLook = useWearLook(entryId, sheetId);

  if (isLoading) return <p className="p-4">Loading...</p>;
  if (!entry) return <p className="p-4">Character not found.</p>;

  // A viewer who is not the owner must never be left on one of the three own-only
  // sections — switching characters keeps the section, so this falls back rather than
  // rendering a panel whose queries would all refuse.
  const shown: SheetSection =
    !isMyCharacter && (section === 'knowledge' || section === 'estate' || section === 'growth')
      ? 'sheet'
      : section;

  const displayName = sheet?.identity.fullname || entry.fullname || entry.character.name;
  const titleNames = (titles ?? []).map((row) => row.title).filter(Boolean);

  // What they are wearing rides the sheet payload rather than the equipped-items
  // endpoint, which answers only for a character its caller plays. Only the owner and
  // staff are sent it; others see clothing by looking in the room (#5403).
  const worn: WornItem[] = (sheet?.worn ?? []).map((row) => ({
    id: row.id,
    name: row.name,
    description: row.description,
    isHidden: row.is_hidden,
  }));

  return (
    // The ink is a token set on the ROOT, not a style on the plate: `--plate-ground` and
    // `--plate-accent` are declared by `.refsheet[data-ink=...]` and read by every part
    // of the plate. Without this attribute the plate renders with no ground at all, so
    // the default stands in until the payload arrives.
    <StaffEditProvider sheet={sheet}>
      <div className="refsheet" data-ink={sheet?.plate_ink ?? 'ember'}>
        <Plate
          name={displayName}
          titles={titleNames}
          concept={sheet?.identity.concept ?? entry.character.concept ?? ''}
          quote={sheet?.identity.quote ?? entry.quote ?? ''}
          glanceLines={glanceLines(sheet)}
          looks={sheet?.looks ?? []}
          canWear={isMyCharacter}
          onWear={(look) => wearLook.mutate(look.tenure_media_id)}
          isSaving={wearLook.isPending}
          onAddLook={isMyCharacter ? () => setAddingLook(true) : undefined}
          actions={
            <>
              <StaffEditToggle sheet={sheet} />
              <Link
                to={`/journals?writer=${sheetId}`}
                className="rounded border px-3 py-1 text-sm hover:bg-accent"
              >
                Journal
              </Link>
              {/* Friend is the account's OOC list and stays. Rival is gone with #3957:
                declaring someone an enemy is an IC label on a tie now, not an OOC
                double opt-in, and it is named on their tie page. */}
              {!isMyCharacter && (
                <FriendButton
                  viewerEntryId={viewerEntryId}
                  targetEntryId={entryId}
                  targetName={entry.character.name}
                />
              )}
            </>
          }
        />

        {isMyCharacter && (
          <AddLookFlow
            open={addingLook}
            entryId={entryId}
            sheetId={sheetId}
            ink={sheet?.plate_ink ?? 'ember'}
            onClose={() => setAddingLook(false)}
          />
        )}
        <SectionRow current={shown} onSelect={setSection} isMyCharacter={isMyCharacter} />

        <div className="refsheet-leaf">
          {shown === 'sheet' && (
            <Stack wide>
              {sheet && (
                <SheetPanel
                  sheet={sheet}
                  isMyCharacter={isMyCharacter}
                  rumor={null}
                  languages={
                    // Trained languages only (#4090): a condition can raise
                    // comprehension of a tongue the character never speaks, so
                    // "Languages" stays scoped to fluency > 0, same as the picker.
                    (() => {
                      const spoken = (myLanguages ?? []).filter((row) => row.fluency > 0);
                      return isActiveCharacter && spoken.length
                        ? spoken.map((row) => row.name).join(', ')
                        : null;
                    })()
                  }
                />
              )}
              <HomesCard sheetId={sheetId} name={entry.character.name} />
              <WorshipSection
                sheetId={sheetId}
                characterName={entry.character.name}
                isMyCharacter={isMyCharacter}
                isStaff={Boolean(account?.is_staff)}
                publicWorship={(sheet?.identity.worship as PublicWorshipRef | null) ?? null}
              />
              <ApplicationSlot entry={entry} account={account} />
            </Stack>
          )}

          {shown === 'physical' && sheet && (
            <PhysicalPanel
              sheet={sheet}
              vitals={vitals}
              isPrivileged={isMyCharacter || Boolean(account?.is_staff)}
              onOpenEstate={isMyCharacter ? () => setSection('estate') : undefined}
              worn={worn}
            />
          )}

          {shown === 'ties' && (
            <TiesPanel
              sheetId={sheetId}
              entryId={entryId}
              isMyCharacter={isMyCharacter}
              viewerPersonaId={viewerPersonaId}
              titlesPersonaId={titlesPersonaId}
              mentors={sheet?.mentors ?? []}
              standing={sheet?.standing ?? { memberships: [], reputations: [] }}
              covenants={sheet?.covenants ?? []}
              ties={sheet?.ties ?? []}
              tiesApThisWeek={sheet?.ties_ap_this_week ?? null}
            />
          )}

          {shown === 'distinctions' && <DistinctionsPanel sheetId={sheetId} />}

          {shown === 'magic' && <MagicPanel sheetId={sheetId} isMyCharacter={isMyCharacter} />}
          {shown === 'gallery' && sheet && (
            <GalleryPanel
              entryId={entryId}
              sheetId={sheetId}
              characterName={entry.character.name}
              canManage={isMyCharacter || Boolean(account?.is_staff)}
              isOwner={isMyCharacter}
              viewerIsFriend={sheet.viewer_is_friend}
              ink={sheet.plate_ink}
            />
          )}

          {shown === 'knowledge' && isMyCharacter && (
            <KnowledgePanel
              sheetId={sheetId}
              viewerEntryId={viewerEntryId}
              isStaff={Boolean(account?.is_staff)}
              ownSecrets={sheet?.secrets ?? []}
            />
          )}

          {shown === 'estate' && isMyCharacter && (
            <EstatePanel
              sheetId={sheetId}
              viewedPersonaId={viewedPersonaId}
              isActiveCharacter={isActiveCharacter}
              domains={sheet?.domains ?? []}
              keyring={sheet?.keyring ?? []}
            />
          )}

          {shown === 'growth' && isMyCharacter && (
            <Stack wide>
              <GrowthPanel
                sheetId={sheetId}
                isMyCharacter={isMyCharacter}
                isActiveCharacter={isActiveCharacter}
                originStoryEditor={
                  sheet?.story.origin_slots?.length ? (
                    <OriginStoryEditorDialog characterId={sheetId} sheet={sheet} />
                  ) : undefined
                }
                pointsToPlace={
                  <>
                    <StatPointPanel sheetId={sheetId} />
                    <MaturationPanel sheetId={sheetId} />
                  </>
                }
              />
              <StandoffProfilePanel sheetId={sheetId} />
              {/* Messages belongs here rather than on the front, per the spec's ledger:
                it is the player's own correspondence about the character, which is a
                Growth concern, not something a reader of the sheet came for. */}
              <div id="messages">
                <MessagesSection characterId={sheetId} shownVisit={messagesVisit} />
              </div>
            </Stack>
          )}
        </div>
      </div>
    </StaffEditProvider>
  );
}
