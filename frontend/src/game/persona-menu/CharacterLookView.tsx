import type { ReactNode } from 'react';

import { FormattedContent } from '@/components/FormattedContent';

import type { CharacterLook } from './lookData';

const HEADING = 'mb-1 mt-2 text-xs font-semibold uppercase text-muted-foreground first:mt-0';
const REAL = 'font-semibold text-amber-700 dark:text-amber-400';
const SIGHT_TEXT = 'Sight text:';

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
        <section>
          <h3 className={HEADING}>Aura</h3>
          <p>{look.aura}</p>
        </section>
      )}
      {look.scars.length > 0 && (
        <section>
          <h3 className={HEADING}>Mage scars</h3>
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
        <section>
          <h3 className={HEADING}>Perks</h3>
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
      <h3 className={HEADING}>Physical characteristics</h3>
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
          <h3 className={HEADING}>Oddities</h3>
          <ul className="list-disc pl-5">
            {look.oddities.map((oddity, index) => (
              <li key={index}>
                {oddity.revealed ? <span className={REAL}>({oddity.text})</span> : oddity.text}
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
            <h3 className={HEADING}>Description, written by the player</h3>
          )}
          <Line content={look.description} />
        </section>
      )}
      <p className="mt-2">Health: {look.health}</p>
      <Line content={look.status} />
      <Line content={look.allegiance} />
      {wearing ?? <Line content={look.wearing} />}
      <Line content={look.markings} />
      {look.extras.map((extra, index) => (
        <Line key={index} content={extra} />
      ))}
    </div>
  );
}
