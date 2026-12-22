import { Fragment, type ReactNode } from 'react';

import { SectionHeading } from '@/components/DetailsBoxText';
import { FormattedContent } from '@/components/FormattedContent';
import { soulfrayLine } from '@/magic/auraPicture';
import { AuraColorList } from '@/magic/components/AuraColorName';
import { AuraPicture } from '@/magic/components/AuraPicture';

import type { AuraReading, CharacterLook } from './lookData';

const SIGHT_SECTION = 'mt-2 first:mt-0';
const REAL = 'font-semibold text-amber-700 dark:text-amber-400';
const SIGHT_TEXT = 'Sight text:';
const MARKINGS_LABEL = 'Markings:';

/** Each item with a key made of its own words, numbered where two read the same. */
function keyed<T>(items: T[], words: (item: T) => unknown[]): { key: string; item: T }[] {
  const seen = new Map<string, number>();
  return items.map((item) => {
    const text = JSON.stringify(words(item));
    const nth = seen.get(text) ?? 0;
    seen.set(text, nth + 1);
    return { key: `${nth}:${text}`, item };
  });
}

function SightLine({ text }: { text: string }) {
  return (
    <em className="block">
      {SIGHT_TEXT} {text}
    </em>
  );
}

/** The aura: its picture, each resonance in it by name, and what is said of it in words. */
function AuraSection({ aura: { words, picture, feelings } }: { aura: AuraReading }) {
  const lines = [words, picture ? soulfrayLine(picture) : '', ...feelings].filter(Boolean);
  return (
    <section className={SIGHT_SECTION}>
      <SectionHeading className="mb-1">Aura</SectionHeading>
      {picture && (
        <>
          <div className="mb-2 flex justify-center rounded-lg bg-[#0e1116] p-1">
            <AuraPicture picture={picture} className="max-w-60" />
          </div>
          <AuraColorList picture={picture} className="mb-2" />
        </>
      )}
      {keyed(lines, (line) => [line]).map(({ key, item: line }) => (
        <p key={key}>{line}</p>
      ))}
    </section>
  );
}

/** What a magical sight added to this one look: aura, Mage Scars and perks. */
function SightSections({ look }: { look: CharacterLook }) {
  return (
    <>
      {look.aura && <AuraSection aura={look.aura} />}
      {look.scars.length > 0 && (
        <section className={SIGHT_SECTION}>
          <SectionHeading className="mb-1">Mage Scars</SectionHeading>
          <ul className="list-disc pl-5">
            {keyed(look.scars, (s) => [s.eye_line, s.sight_line]).map(({ key, item: scar }) => (
              <li key={key}>
                {scar.eye_line}
                {scar.sight_line && <SightLine text={scar.sight_line} />}
              </li>
            ))}
          </ul>
        </section>
      )}
      {look.perks.length > 0 && (
        <section className={SIGHT_SECTION}>
          <SectionHeading className="mb-1">Perks</SectionHeading>
          <ul className="list-disc pl-5">
            {keyed(look.perks, (p) => [p.name, p.line]).map(({ key, item: perk }) => (
              <li key={key}>
                {perk.name}
                {perk.line && <SightLine text={perk.line} />}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

function DetailsBox({ look }: { look: CharacterLook }) {
  return (
    <section
      className="mb-2 mt-2 rounded-md border px-3 py-2 first:mt-0"
      aria-label="Physical characteristics"
    >
      <SectionHeading className="mb-1">Physical characteristics</SectionHeading>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-3">
        {look.box.map((line) => (
          <div key={line.label} className="contents">
            <dt className="text-muted-foreground">{line.label}</dt>
            <dd>
              {line.value}
              {line.real && (
                <>
                  {line.value && ' '}
                  <span className={REAL}>({line.real})</span>
                </>
              )}
            </dd>
          </div>
        ))}
      </dl>
      {look.oddities.length > 0 && (
        <>
          <SectionHeading className="mb-1 mt-2">Oddities</SectionHeading>
          <ul className="list-disc pl-5">
            {keyed(look.oddities, (o) => [o.text, o.revealed]).map(({ key, item: oddity }) => (
              <li key={key}>
                <Seen {...oddity} />
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function Line({ content }: { content: string }) {
  return content ? (
    <p>
      <FormattedContent content={content} className="whitespace-pre-wrap" />
    </p>
  ) : null;
}

/** A detail this viewer saw through, or the text as everyone reads it. */
function Seen({ text, revealed }: { text: string; revealed: boolean }) {
  return revealed ? <span className={REAL}>({text})</span> : <>{text}</>;
}

/** The text between one marking and the next, as the telnet line joins them. */
function joiner(index: number, count: number): string {
  if (index === 0) return '';
  if (index < count - 1) return ', ';
  return count > 2 ? ', and ' : ' and ';
}

function Markings({ markings }: { markings: CharacterLook['markings'] }) {
  if (markings.length === 0) return null;
  return (
    <p className="[overflow-wrap:anywhere]">
      {MARKINGS_LABEL}{' '}
      {keyed(markings, (m) => [m.text, m.revealed]).map(({ key, item: marking }, index) => (
        <Fragment key={key}>
          {joiner(index, markings.length)}
          <Seen {...marking} />
        </Fragment>
      ))}
      .
    </p>
  );
}

/**
 * One character as a look or a glance shows them (#5403). A glance sends the box, Oddities
 * and health alone, so the other parts are empty. `wearing` is the caller's list of worn
 * items, drawn where a look names what the character wears.
 */
export function CharacterLookView({ look, wearing }: { look: CharacterLook; wearing?: ReactNode }) {
  return (
    <div>
      <SightSections look={look} />
      <DetailsBox look={look} />
      {look.description && (
        <section>
          {look.description_written && (
            <SectionHeading className="mb-1">Description, written by the player</SectionHeading>
          )}
          <Line content={look.description} />
        </section>
      )}
      <p className="mt-2">Health: {look.health}</p>
      <Line content={look.status} />
      <Line content={look.allegiance} />
      {wearing ?? <Line content={look.wearing} />}
      <Markings markings={look.markings} />
      {keyed(look.extras, (extra) => [extra]).map(({ key, item: extra }) => (
        <Line key={key} content={extra} />
      ))}
    </div>
  );
}
