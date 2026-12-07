/**
 * The guidelines (#3898): the enemy's public line and the Introductions.
 *
 * The server decides who reads them, so this component renders whatever it is handed and
 * never re-implements the gate client-side. The band once opened with the goals and with
 * three answers (what the character would never do, protects, fears): #5381 removed the
 * answers and gave the goals, with the likes and struggles, sections of their own on the
 * sheet (`@/quirks/components/sheet`), so the band is titled for what is left in it.
 *
 * The prompts sit in a three-column grid, which keeps the band short even when every
 * one is answered.
 */

import type { CharacterSheetActorSheet } from '@/character_sheets/api';
import { Band } from './primitives';

interface GuidelinesBandProps {
  block: CharacterSheetActorSheet;
}

/** One answer. Absent when unanswered — an empty prompt tells a reader nothing. */
function Prompt({ question, answer }: { question: string; answer: string }) {
  if (!answer.trim()) return null;
  return (
    <div className="refsheet-prompt">
      <span className="refsheet-prompt-q">{question}</span>
      <span className="refsheet-prompt-a">{answer}</span>
    </div>
  );
}

export function GuidelinesBand({ block }: GuidelinesBandProps) {
  return (
    <Band title="Guidelines">
      <div className="refsheet-columns-3">
        <Prompt question="Against them" answer={block.enemy_public_line} />
      </div>
      {block.introductions.length > 0 && (
        <div className="mt-4 flex flex-col gap-3 border-t pt-3">
          {block.introductions.map((entry) => (
            <div key={entry.id} className="flex flex-col gap-1">
              <span className="refsheet-prompt-q">{entry.title}</span>
              <p className="refsheet-soft whitespace-pre-wrap text-base italic">{entry.body}</p>
            </div>
          ))}
        </div>
      )}
    </Band>
  );
}
