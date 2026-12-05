import { Fragment, type ReactNode } from 'react';

import { SectionHeading } from '@/components/DetailsBoxText';
import { FormattedContent } from '@/components/FormattedContent';

import type { CharacterLook } from './lookData';

const SIGHT_SECTION = 'mt-2 first:mt-0';
const REAL = 'font-semibold text-amber-700 dark:text-amber-400';
const SIGHT_TEXT = 'Sight text:';
const MARKINGS_LABEL = 'Markings:';

function SightLine({ text }: { text: string }) {
  return (
    <em className="block">
      {SIGHT_TEXT} {text}
    </em>
  );
}

/** What a magical sight added to this one look: aura, Mage Scars and perks. */
function SightSections({ look }: { look: CharacterLook }) {
  return (
    <>
      {look.aura && (
        <section className={SIGHT_SECTION}>
          <SectionHeading className="mb-1">Aura</SectionHeading>
          <p>{look.aura}</p>
        </section>
      )}
      {look.scars.length > 0 && (
        <section className={SIGHT_SECTION}>
          <SectionHeading className="mb-1">Mage Scars</SectionHeading>
          <ul className="list-disc pl-5">
            {look.scars.map((scar, index) => (
              <li key={index}>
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
            {look.perks.map((perk, index) => (
              <li key={index}>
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
            {look.oddities.map((oddity, index) => (
              <li key={index}>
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
      {markings.map((marking, index) => (
        <Fragment key={index}>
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
      {look.extras.map((extra, index) => (
        <Line key={index} content={extra} />
      ))}
    </div>
  );
}
