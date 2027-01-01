/**
 * The fighting style block beside the Gift (#4921): how the character was taught to fight
 * with magic. The payload holds it for the owner and staff only.
 *
 * After the approved demo's screen 6 style card: the style's name with its defense style
 * as a tag and its description, then Tradition, Attacks, Defends and Vows rows (a row with
 * nothing to say is dropped), then the style skill's value. The character's own player
 * chooses and changes the style here (#6214), from a list whose entries read the same way.
 */

import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react';
import type { CharacterSheetCombatStyle, CombatStyleOption } from '@/character_sheets/api';
import { useVowsQuery } from '@/covenants/queries';
import { useChooseFightingStyle, useCombatStylesQuery } from '@/character_sheets/queries';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogTitle, NO_DESCRIPTION } from '@/components/ui/dialog';
import {
  Entries,
  Entry,
  Glance,
  Heading,
  Prose,
  QuietDoor,
  Stack,
  Tag,
  type GlanceRow,
} from './primitives';
import { attacksLine, defendsLine } from './styleLines';

interface FightingStyleProps {
  style: CharacterSheetCombatStyle | null;
  /** The sheet to choose a style for, when the reader plays this character. */
  choosingFor?: number | null;
}

export function FightingStyle({ style, choosingFor = null }: FightingStyleProps) {
  if (!style && choosingFor === null) return null;
  return (
    <Stack>
      <Heading>Fighting style</Heading>
      {style && (
        <Entries>
          <StyleEntry
            style={style}
            before={[{ label: 'Tradition', value: style.tradition_name }]}
            after={[
              {
                label: style.skill_name,
                value: style.skill_name ? String(style.skill_value) : '',
              },
            ]}
          />
        </Entries>
      )}
      {choosingFor !== null && (
        <ChooseStyle sheetId={choosingFor} chosenId={style ? style.id : null} />
      )}
    </Stack>
  );
}

interface StyleEntryProps {
  style: CombatStyleOption;
  before?: GlanceRow[];
  after?: GlanceRow[];
  aside?: ReactNode;
}

function StyleEntry({ style, before = [], after = [], aside }: StyleEntryProps) {
  return (
    <Entry
      name={style.name}
      tags={<Tag>{style.defense_style_display}</Tag>}
      gloss={style.description || undefined}
      aside={aside}
    >
      <Glance
        rows={[
          ...before,
          { label: 'Attacks', value: attacksLine(style) },
          { label: 'Defends', value: defendsLine(style) },
          { label: 'Vows', value: style.vows.length > 0 ? <StyleVows vows={style.vows} /> : null },
          ...after,
        ]}
      />
    </Entry>
  );
}

/** The vows a style works with. A click on one opens what it does, in place. */
function StyleVows({ vows }: { vows: CombatStyleOption['vows'] }) {
  const [openId, setOpenId] = useState<number | null>(null);
  return (
    <>
      {vows.map((vow, index) => (
        <Fragment key={vow.id}>
          {index > 0 && ' '}
          {/* A comma wraps with the vow before it. */}
          <span className="whitespace-nowrap">
            <QuietDoor
              expanded={vow.id === openId}
              onClick={() => setOpenId(vow.id === openId ? null : vow.id)}
            >
              {vow.name}
            </QuietDoor>
            {index < vows.length - 1 && ','}
          </span>
        </Fragment>
      ))}
      {openId !== null && <VowDetails id={openId} />}
    </>
  );
}

function VowDetails({ id }: { id: number }) {
  const { data: vows, isError } = useVowsQuery();
  const vow = vows?.find((row) => row.id === id);
  const shown = useRef<HTMLDivElement>(null);
  // The list scrolls, and a long row of vows can leave the details below its edge.
  useEffect(() => {
    shown.current?.scrollIntoView({ block: 'nearest' });
  }, [vow]);
  if (isError) return <p role="alert">The vow did not load.</p>;
  if (!vow) return null;
  return (
    <div ref={shown} role="region" aria-label={vow.name}>
      {vow.description && <Prose>{vow.description}</Prose>}
      <Glance
        rows={[
          { label: 'Vow', value: vow.name },
          { label: 'Covenant', value: vow.covenant_type_display },
          {
            label: 'Strengthens',
            value: vow.technique_specialties.map((row) => row.function_display).join(', '),
          },
        ]}
      />
    </div>
  );
}

function ChooseStyle({ sheetId, chosenId }: { sheetId: number; chosenId: number | null }) {
  const [open, setOpen] = useState(false);
  const { data: styles, isError } = useCombatStylesQuery(open);
  const choose = useChooseFightingStyle(sheetId);
  return (
    <>
      <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)}>
        {chosenId === null ? 'Choose a fighting style' : 'Change fighting style'}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent {...NO_DESCRIPTION} className="max-h-[85vh] max-w-2xl overflow-y-auto">
          <div className="refsheet">
            <DialogTitle>Fighting styles</DialogTitle>
            {isError && <p>The fighting styles did not load.</p>}
            <Entries>
              {(styles ?? []).map((style) => (
                <StyleEntry
                  key={style.id}
                  style={style}
                  aside={
                    style.id === chosenId ? (
                      <Tag accent>Chosen</Tag>
                    ) : (
                      <Button
                        type="button"
                        size="sm"
                        aria-label={`Choose ${style.name}`}
                        disabled={choose.isPending}
                        onClick={() => choose.mutate(style.id, { onSuccess: () => setOpen(false) })}
                      >
                        Choose
                      </Button>
                    )
                  }
                />
              ))}
            </Entries>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
