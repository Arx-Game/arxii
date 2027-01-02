import type { CharacterSheetFormTrait, CharacterSheetPayload } from '@/character_sheets/api';

/**
 * The plate's two short lines under the quote: who they are, then what they look like.
 *
 * Both are built from whatever the payload actually carried, so a sparse character
 * gets a shorter line rather than a line full of "TBD" — the failure the old Stats
 * block made unmissable. The in-game sheet and the waiting sheet (#5206) both read it.
 */
export function glanceLines(
  sheet: Pick<CharacterSheetPayload, 'identity' | 'appearance'> | undefined | null
): string[] {
  if (!sheet) return [];
  const { identity } = sheet;

  // The realm is deliberately NOT here. It has its own "From" row under At a glance,
  // and a Beginning already carries a place in its name ("A Caretaker of Arx"), so
  // naming the realm again reads as a stutter.
  const who = [
    identity.species?.name,
    identity.beginnings.map((row) => row.name).join(', ') || null,
    identity.family?.name,
    identity.age !== null ? `${identity.age}` : null,
  ]
    .filter(Boolean)
    .join('. ');

  return [who ? `${who}.` : '', looksSentence(sheet)].filter(Boolean);
}

/** The nouns a masked figure is given too (`_GENDER_NOUN` in persona_display.py). */
const GENDER_NOUNS: Record<string, string> = { male: 'man', female: 'woman' };

/**
 * "A very tall, lean woman with platinum blonde hair, light blue eyes, and fair skin."
 * (#6286). Empty when the sheet says nothing of how they look.
 */
function looksSentence({
  identity,
  appearance,
}: Pick<CharacterSheetPayload, 'identity' | 'appearance'>): string {
  const height = appearance.height_band?.toLowerCase();
  const build = appearance.build?.name.toLowerCase();
  const features = featurePhrases(appearance.form_traits);
  if (!height && !build && features.length === 0) return '';

  // "An average, average man" says nothing, so an average measure follows the noun.
  const words = [height, build].filter((word) => word && word !== 'average').join(', ');
  const average = [height === 'average' && 'height', build === 'average' && 'build']
    .filter(Boolean)
    .join(' and ');
  const noun = GENDER_NOUNS[identity.gender?.name.toLowerCase() ?? ''] ?? 'person';

  const sentence = [
    withArticle([words, noun].filter(Boolean).join(' ')),
    average && `of average ${average}`,
    features.length > 0 && `with ${new Intl.ListFormat('en-US').format(features)}`,
  ]
    .filter(Boolean)
    .join(' ');
  return `${sentence.charAt(0).toUpperCase()}${sentence.slice(1)}.`;
}

/** Each feature with its noun: "fair skin", "a lizard tail", "fangs". */
function featurePhrases(traits: CharacterSheetFormTrait[]): string[] {
  const shown = traits.filter((trait) => trait.plain && !['No', 'None'].includes(trait.plain));
  const isHairStyle = (trait: CharacterSheetFormTrait) => trait.trait === 'Hair Style';
  const style = shown.find(isHairStyle)?.plain.toLowerCase().replace(' ', '-');
  const hasHairColor = shown.some((trait) => trait.trait === 'Hair Color');

  return shown
    .filter((trait) => !(hasHairColor && isHairStyle(trait)))
    .map((trait) => {
      const phrase = featurePhrase(trait);
      // Style and color are one head of hair: "swept-up auburn hair".
      return style && trait.trait === 'Hair Color' ? `${style} ${phrase}` : phrase;
    });
}

/** What "Eye Color" or "Ear Type" names once its last word is gone, as a body has it. */
const PLURALS: Record<string, string> = {
  ear: 'ears',
  eye: 'eyes',
  horn: 'horns',
  scale: 'scales',
  wing: 'wings',
};

const SECOND_COLORS: Record<string, string> = {
  streaks: 'streaked',
  tips: 'tipped',
  ring: 'ringed',
  flecks: 'flecked',
};

/** "light blonde streaks" as "streaked with light blonde"; "dark roots" as "with dark roots". */
function secondColor(second: string): string {
  const parts = /^(?:an? )?(.+) (streaks|tips|ring|flecks)$/.exec(second);
  return parts ? `${SECOND_COLORS[parts[2]]} with ${parts[1]}` : `with ${second}`;
}

function featurePhrase({ trait, plain }: CharacterSheetFormTrait): string {
  const noun = trait.toLowerCase().replace(/ (color|tone|style|type)$/, '');
  // A feature that is only there or not there is read by its name (#6081).
  if (plain === 'Yes') return withArticle(noun);

  const value = plain.toLowerCase();
  const eyes = /^(.+) \(left\), (.+) \(right\)$/.exec(value);
  if (eyes) return `one ${eyes[1]} eye and one ${eyes[2]} eye`;
  // A marking's value is a noun already: "a cheek pattern".
  if (noun === 'facial markings') return withArticle(value);

  // "auburn, deep, with light blonde streaks": the noun goes before the second color.
  const [color, second] = value.split(', with ');
  const words = color
    .replace(/^(.+), (pale|light|deep|dark)$/, '$2 $1')
    // "feather (black)" is an authored pick: "black feather wings".
    .replace(/^(.+) \((.+)\)$/, '$2 $1');
  const phrase = withArticle(`${words} ${PLURALS[noun] ?? noun}`);
  return second ? `${phrase} ${secondColor(second)}` : phrase;
}

/** "a lizard tail", but "fair skin" and "pointed ears". */
function withArticle(phrase: string): string {
  if (/(s|hair|skin)$/.test(phrase)) return phrase;
  return `${/^[aeiou]/.test(phrase) ? 'an' : 'a'} ${phrase}`;
}
