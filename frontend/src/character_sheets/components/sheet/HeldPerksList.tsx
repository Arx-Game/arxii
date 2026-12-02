/**
 * HeldPerksList (#4458): the thread perks a character holds, grouped by thread, on their own
 * sheet. Read-only: buying, renaming and refunding happen on the thread's page.
 *
 * Wire contract: GET /api/magic/thread-perks/held/?character_sheet=<id> (owner only), one group
 * per live thread that holds at least one perk. Renders nothing when no thread holds one.
 */

import { Heading, Stack, Tag } from '@/character_sheets/components/sheet/primitives';
import { useHeldPerks } from '@/magic/queries';
import type { OwnedThreadPerk } from '@/magic/types';

function PerkRow({ perk }: { perk: OwnedThreadPerk }) {
  return (
    <div className="refsheet-entry" data-testid="held-perk">
      <div className="refsheet-entry-head">
        <span className="refsheet-entry-name">{perk.display_name}</span>
        {!perk.active && <Tag tone="down">Inactive</Tag>}
      </div>
      {(perk.display_name !== perk.staff_name ||
        perk.resonance ||
        perk.affinity ||
        perk.effects.length > 0) && (
        <div className="refsheet-tags">
          {perk.display_name !== perk.staff_name && (
            <span className="refsheet-note">{perk.staff_name}</span>
          )}
          {perk.resonance && <Tag accent>{perk.resonance.name}</Tag>}
          {perk.affinity && <Tag accent>{perk.affinity.name}</Tag>}
          {perk.effects.map((effect) => (
            <Tag key={effect}>{effect}</Tag>
          ))}
        </div>
      )}
      {perk.display_description !== perk.staff_description && (
        <p className="refsheet-entry-gloss">{perk.display_description}</p>
      )}
    </div>
  );
}

export function HeldPerksList({ sheetId }: { sheetId: number }) {
  const { data: groups } = useHeldPerks(sheetId);
  const held = (groups ?? []).filter((group) => group.owned.length > 0);
  if (held.length === 0) return null;
  return (
    <Stack>
      <Heading>Perks</Heading>
      {held.map((group) => (
        <div key={group.thread_id} data-testid={`held-perks-thread-${group.thread_id}`}>
          <h3 className="refsheet-subheading">{group.thread_name}</h3>
          <div className="refsheet-entries">
            {group.owned.map((perk) => (
              <PerkRow key={perk.holding_id} perk={perk} />
            ))}
          </div>
        </div>
      ))}
    </Stack>
  );
}
