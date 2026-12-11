/**
 * What a cast spent (#5018): "7 anima spent (3 to conjure shadow)". Read from the cast
 * response's technique result.
 */
import type { CastResultPayload, PlaceLineData } from '../actionTypes';
import type { PowerLedger } from '@/magic/types';
import { PlaceResultHeader } from '@/conditions/components/PlaceResultHeader';
import { placeHintTone } from '@/magic/placeHintTone';
import { cn } from '@/lib/utils';

/** The label the power ledger gives the term a kindled resonance adds to a cast (#5231). */
export const KINDLED_CAST_LINE = 'kindled cast power';

export function CastSpendLine({ result }: { result: CastResultPayload }) {
  const technique = result.technique_result;
  if (!technique) {
    return null;
  }
  const conjure = technique.substance_conjuring;
  return (
    <p className="text-xs text-muted-foreground" data-testid="cast-spend-line">
      {technique.anima_spent} anima spent
      {conjure && conjure.anima > 0 && ` (${conjure.anima} to conjure ${conjure.label})`}
    </p>
  );
}

/**
 * What an unsettled caster is told about her focus (#5123): the server's own sentences,
 * the ones telnet prints. Nothing for a settled caster.
 */
export function CastFocusLines({ result }: { result: CastResultPayload }) {
  const lines = result.technique_result?.focus_lines ?? [];
  if (lines.length === 0) {
    return null;
  }
  return (
    <div className="space-y-0.5 text-xs" data-testid="cast-focus-lines">
      {lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
    </div>
  );
}

/** The words that open the lines of one roll to resist a place (#3771). */
const RESIST_PREFIX = 'Resist: ';

/** The classes of each card style; added power and harm take a stage's green and red. */
const CARD_STYLES: Record<PlaceLineData['card_style'], string | undefined> = {
  plain: undefined,
  strong: 'font-semibold',
  muted: 'text-muted-foreground',
  gain: cn('font-semibold', placeHintTone('fortified')),
  harm: cn('font-semibold', placeHintTone('second')),
};

/** One roll's block on the cast card. */
interface PlaceRoll {
  /** Tells two blocks that read the same apart: the roll's order and its opening line. */
  key: string;
  result: string | null;
  lines: PlaceLineData[];
}

/**
 * The lines split into rolls, in the server's order: each roll starts at its resist line,
 * which becomes the block's `result`.
 */
function placeRolls(lines: PlaceLineData[]): PlaceRoll[] {
  const rolls: PlaceRoll[] = [];
  for (const line of lines) {
    const key = `${rolls.length}-${line.text}`;
    const current = rolls.at(-1);
    if (line.text.startsWith(RESIST_PREFIX)) {
      rolls.push({ key, result: line.text, lines: [] });
    } else if (current === undefined) {
      rolls.push({ key, result: null, lines: [line] });
    } else {
      current.lines.push(line);
    }
  }
  return rolls;
}

/**
 * What the caster is told about her resist of a place that tests this cast (#3771): the
 * server's own sentences, the ones telnet prints, in its order, each drawn in the card
 * style the server gives it. Each roll is a block headed by the technique's name and the
 * resist result. Nothing when nothing tested the cast.
 */
export function CastPlaceLines({
  result,
  techniqueName,
}: {
  result: CastResultPayload;
  techniqueName: string;
}) {
  const lines = result.technique_result?.place_lines ?? [];
  if (lines.length === 0) {
    return null;
  }
  return (
    <div className="space-y-1.5 text-xs" data-testid="cast-place-lines">
      {/* The lists never reorder, so a position tells two equal blocks or lines apart. */}
      {placeRolls(lines).map((roll) => (
        <div key={roll.key} className="space-y-0.5 rounded border border-muted p-2">
          {roll.result !== null && <PlaceResultHeader title={techniqueName} result={roll.result} />}
          {roll.lines.map(({ text, card_style }, index) => (
            <p key={`${index}-${text}`} className={CARD_STYLES[card_style]}>
              {text}
            </p>
          ))}
        </div>
      ))}
    </div>
  );
}

/**
 * What the caster's affinity check made the cast worth (#5308): the server's own sentence, the
 * one telnet prints. Nothing when every worth was 100 percent.
 */
export function CastWorthLine({ result }: { result: CastResultPayload }) {
  const line = result.technique_result?.worth_line ?? '';
  if (line === '') {
    return null;
  }
  return (
    <p className="text-xs" data-testid="cast-worth-line">
      {line}
    </p>
  );
}

/**
 * The sentence above the power ledger when a cast worked in a kindled resonance was made
 * stronger by it (#5231, Screen 4 of the demo). It reads the resonance's name from the option
 * the caster cast in, and shows only while the ledger carries the kindled cast power line, so
 * a kindled resonance that added nothing claims nothing.
 */
export function CastKindledLine({
  resonanceName,
  ledger,
}: {
  resonanceName: string | null;
  ledger: PowerLedger | null | undefined;
}) {
  const carriesLine = ledger?.entries.some(
    (entry) =>
      entry.stage === 'term' && entry.source_label === KINDLED_CAST_LINE && entry.amount > 0
  );
  if (!resonanceName || !carriesLine) {
    return null;
  }
  return (
    <p className="text-xs" data-testid="cast-kindled-line">
      Your kindled {resonanceName} strengthened the cast.
    </p>
  );
}
