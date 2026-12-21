/**
 * Stage 10: Final Touches (#3621, #5381).
 *
 * The personality cards open the page in one grid (`ChapterOffers
 * chapter="personality"`, the Lineage stage's card grid), grouped under advantages,
 * neutral cards and disadvantages by the sign of a card's price: an advantage costs its
 * points and reads green, a disadvantage gives them back and reads red. With cards to
 * show, the page takes the whole room as the Lineage stage does and the grid goes from one
 * card across to six with it; every other part keeps its reading width (#5630). The grid leads
 * into the likes, the struggles and the goals, which the player writes in their own
 * words (`finaltouches/PersonalEntries`); a card never writes one for them. Each entry
 * is Private or Public, a private one may be marked shareable, and a public one is a
 * rumor at one of the four secret levels or well known. The three questions the page
 * once opened with were removed by #5381.
 *
 * The goals are one numbered list (the owner's ruling of 2026-12-06 removed short term
 * and long term), each a title, a long description and its points, with the points used
 * out of the total beside the heading (both numbers and the limit for one goal are the
 * server's, `draft.goal_points`).
 * Then the card-unlocked chapter (#4846): the lines a held card unlocks (`ChapterOffers
 * chapter="final_touches"`) and the prompt a held card asks, today Jailbird's crime (a
 * kind from the justice list and a sentence, saved as `draft_data.crime`), and the asks
 * the grant sidecars raise (#4852, slice 6 of #4813: `draft.final_touches_cards`; a
 * prestige card's story in `draft_data.prestige_stories`, an organization pick in
 * `draft_data.organizations`, Capable Mentor's line); the whole section is absent when
 * nothing is unlocked. Then the enemy, a person priced by their power or a group by
 * its reach at one of four degrees, awarding CG points, shown only to a draft holding a
 * card that starts the character with one (#5255, owner ruling 2026-11-21: the `enemy`
 * prompt) and headed by that card's name; the Background; the Officially dead door
 * (#4396), which names the established face the world meets while the character's own
 * is believed dead, with that face's guise texts; and The Introductions, three white
 * journals in the character's own voice, each with a Skip door. Nothing here blocks
 * finalize. Everything but a card pick is held locally and saved in one PATCH when the
 * player leaves the stage. Copy comes from CG explanation rows; the in-code twins
 * below are the fallbacks and must stay identical to the seeds
 * (`world/seeds/character_creation.py`).
 */

import { HelpWord } from '@/help/HelpWord';
import { ENTRY_LABELS } from '@/quirks/labels';
import type { QuirkKind } from '@/quirks/types';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ChapterLeaf,
  ChoiceRow,
  Entry,
  EntryDoors,
  EntryList,
  Field,
  InstrumentFrame,
  Marginalia,
  Note,
  RecordRail,
  type RecordRow,
  stageEyebrow,
} from '../folio';
import { ChapterOffers } from './offers/ChapterOffers';
import { EntryVisibilityControls, QuirkSection } from './finaltouches/PersonalEntries';
import {
  PRIVATE_ENTRY,
  quirkIsWritten,
  visibilityFromDraft,
  type KeyedQuirk,
} from './finaltouches/entryVisibility';
import { useCGExplanations, useDraftOffers, useUpdateDraft } from '../queries';
import type {
  BeforeLeave,
  CharacterDraft,
  DraftCrime,
  DraftEnemy,
  DraftGoal,
  DraftIntroductions,
  DraftOfficiallyDead,
  DraftQuirk,
  DraftTie,
  EnemyOffer,
  FinalTouchesCard,
  TieKind,
  VisibleOffer,
} from '../types';
import {
  BACKGROUND_MAX_LENGTH,
  CRIME_LINE_MAX_LENGTH,
  PRESTIGE_STORY_MAX_LENGTH,
  Stage,
} from '../types';
import { ApiError } from '@/lib/errors';
import { cgRecord } from '../cgRecord';
import { countNoun } from '../utils';
import { useShownPicks } from '../useShownPicks';

interface FinalTouchesStageProps {
  draft: CharacterDraft;
  onRegisterBeforeLeave?: (check: BeforeLeave) => (() => void) | void;
}

interface KeyedGoal {
  key: number;
  goal: DraftGoal;
}

/** The least an active goal holds; mirrors `MIN_ACTIVE_GOAL_POINTS` on the server. */
const MIN_GOAL_POINTS = 1;
/** Mirrors `GOAL_TITLE_MAX_LENGTH` on the server. */
const GOAL_TITLE_MAX_LENGTH = 200;

/** A goal as the leaf holds it; a draft saved before #5381 has neither text, and one
 * saved before the visibility keys existed is private. */
function goalFromDraft(goal: DraftGoal): DraftGoal {
  return {
    title: goal.title ?? '',
    description: goal.description ?? '',
    points: goal.points ?? 0,
    ...visibilityFromDraft(goal),
  };
}

/** Whether the player has written anything on a goal's row. */
function goalIsWritten(goal: DraftGoal): boolean {
  return goal.title.trim() !== '' || goal.description.trim() !== '';
}

/**
 * The goals as the draft stores them: a row with no title and no description is no goal,
 * and the server trims both texts, so they are trimmed here and the page's copy matches
 * what comes back.
 */
function goalsToSave(goals: DraftGoal[]): DraftGoal[] {
  return goals.filter(goalIsWritten).map((goal) => ({
    title: goal.title.trim(),
    description: goal.description.trim(),
    points: goal.points,
    ...visibilityFromDraft(goal),
  }));
}

/** A like or a struggle as the leaf holds it, its visibility in the server's one shape. */
function quirkFromDraft(quirk: DraftQuirk): DraftQuirk {
  return {
    kind: quirk.kind,
    name: quirk.name ?? '',
    description: quirk.description ?? '',
    ...visibilityFromDraft(quirk),
  };
}

/**
 * The likes and struggles as the draft stores them (#5381): a row with no name and no
 * description is no entry, and the server trims both texts.
 */
function quirksToSave(quirks: DraftQuirk[]): DraftQuirk[] {
  return quirks.filter(quirkIsWritten).map((quirk) => ({
    kind: quirk.kind,
    name: quirk.name.trim(),
    description: quirk.description.trim(),
    ...visibilityFromDraft(quirk),
  }));
}

/** The server's own sentence for a refused save, when it gave one. */
function refusalText(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  return error.fieldErrors?.draft_data?.join(' ') ?? error.detail;
}

/**
 * The personality grid's three groups (#5381), in the order the server sends the cards:
 * the group's key, the copy key of its heading and the heading's fallback word.
 * PLACEHOLDER headings: ApostateCD writes them.
 */
type PersonalityGroup = 'advantage' | 'neutral' | 'disadvantage';
const PERSONALITY_GROUPS: Record<PersonalityGroup, { copy: string; label: string }> = {
  advantage: { copy: 'finaltouches_personality_advantages', label: 'Advantages' },
  neutral: { copy: 'finaltouches_personality_neutral', label: 'Neutral' },
  disadvantage: { copy: 'finaltouches_personality_disadvantages', label: 'Disadvantages' },
};

/** A personality group's heading, in the page's copy once it loads. */
function personalityGroupHeading(
  group: string,
  copy: ReturnType<typeof useCGExplanations>['data']
): React.ReactNode {
  const words = PERSONALITY_GROUPS[group as PersonalityGroup];
  return <HelpWord copyKey={words.copy}>{copy?.[words.copy] ?? words.label}</HelpWord>;
}

/** Which group a personality card is in: an advantage costs its points, a disadvantage
 * gives them back (a negative price), and a neutral card is free. */
function personalityGroup(offer: VisibleOffer): PersonalityGroup {
  if (offer.cost_per_rank > 0) return 'advantage';
  return offer.cost_per_rank < 0 ? 'disadvantage' : 'neutral';
}

/** The legend under the grid, as the approved demo words it. */
const LEGEND = {
  advantage: 'Green is an advantage and costs its points.',
  disadvantage: 'Red is a disadvantage and gives them back.',
};

/**
 * The two kinds of quirk, in page order, each with the copy key of its heading. Until the
 * copy loads the heading reads the kind's own name for several (`ENTRY_LABELS`).
 */
const QUIRK_SECTIONS: ReadonlyArray<{ kind: QuirkKind; copy: string }> = [
  { kind: 'like', copy: 'finaltouches_likes_heading' },
  { kind: 'struggle', copy: 'finaltouches_struggles_heading' },
];

/** The four degrees, in order; labels mirror `EnemyDegree` on the server. */
const DEGREES: ReadonlyArray<{ value: string; label: string; gloss: string }> = [
  { value: 'annoyed', label: 'They want you annoyed', gloss: 'Watched, followed, reminded.' },
  {
    value: 'thwarted',
    label: 'They want you thwarted',
    gloss: 'Kept from doing what you came to do.',
  },
  {
    value: 'ruined',
    label: 'They want you ruined',
    gloss: 'Name, position, friends, gone. Dead, if that is what it takes.',
  },
  {
    value: 'destroy',
    label: 'They will relentlessly try to destroy you',
    gloss: 'A nemesis. They will not stop, and they will not be quiet about it.',
  },
];

const POWER_TIERS: ReadonlyArray<{ value: string; label: string }> = [
  { value: 'quiescent', label: 'Quiescent' },
  { value: 'prospect', label: 'Prospect' },
  { value: 'potential', label: 'Potential' },
  { value: 'puissant', label: 'Puissant' },
  { value: 'true', label: 'True' },
  { value: 'grand', label: 'Grand' },
];

const REACH_LABELS: Record<string, string> = {
  household: 'A household',
  house: 'A house or company',
  society: 'A society or church',
  realm: 'A realm',
};

// PLACEHOLDER: Apostate rewrite
const HOW_GOALS_WORK =
  'take points. During play a goal can be invoked to add its point ' +
  'value as a bonus to a roll. Goals are numbered as you add them, so a goal can be named ' +
  'in play. Add more, and change these, from your sheet as the character goes on.';

const ENEMY_INTRO =
  'A person or a group. Offered from your Lineage and your Beginning, or write your own. ' +
  'The price is what the world owes you for carrying them, and the worst of them mark you.';

const PUBLIC_LINE_HINT =
  "The public line. The name, the reach and the price are yours, your GM's and staff's.";

// PLACEHOLDER: Apostate rewrite
const MARK_HINT =
  "Reach is fixed by the group picked; only how badly is the player's choice. The two worst " +
  'degrees mark you with a Distinction, the way a Lineage answer can. A free-written enemy ' +
  'awards one point until staff place them.';

const SCALE_ROWS: Record<'group' | 'person', ReadonlyArray<{ value: string; label: string }>> = {
  group: [
    { value: 'household', label: 'A household' },
    { value: 'house', label: 'A house or company' },
    { value: 'society', label: 'A society or church' },
    { value: 'realm', label: 'A realm' },
  ],
  person: [
    { value: 'quiescent', label: 'Quiescent' },
    { value: 'prospect', label: 'Prospect' },
    { value: 'potential', label: 'Potential' },
    { value: 'puissant', label: 'Puissant' },
    { value: 'true', label: 'True' },
    { value: 'grand', label: 'Grand' },
  ],
};

const INTRODUCTIONS_INTRO =
  'These are optional IC introductions that can be answered IC as another way to help flesh ' +
  'out a character in their past. The First Journal is a white journal in the Great Archive, ' +
  'and would be a reference point to any other character that reads someone’s profile ' +
  'inside the Archive. Each of these count as journals mechanically, and award xp for ' +
  'writing them.';

const FIRST_JOURNAL = {
  institution: 'The Great Archive of Vellichor',
  frame:
    'The Great Archive strives to collect the stories of everyone that ever lived, and to ' +
    'record the journey of those on their Durance. In the First Journal, one responds to ' +
    'three questions in any manner they desire.',
  questions: [
    'What should the world know of you first?',
    'What is a day that made you who you are?',
    'What do you think of the City of Arx?',
  ],
};

const APPLICATION = {
  title: 'An Application to Shroudwatch Academy',
  frame:
    'All throughout the continent of Catenys, all who have their Glimpse and many who just ' +
    'hope for it perform a ritual to write an application to Shroudwatch Academy, burn it, ' +
    'and hope one day to receive word. Alarmingly, some people receive answers to ' +
    'applications they never recall writing at all, even if it seems exactly what they might ' +
    'have written.',
  questions: [
    'What dost thou hope to become?',
    'What are thy talents?',
    'What drives thee to distraction?',
  ],
};

const WHISPERS = {
  title: 'The Whispers - Rumors of Deeds and Misdeeds',
  frame:
    'Rumors of note about the character, and what they consider vile slander and what might ' +
    'be pleasant hyperbole.',
};

const EMPTY_INTRODUCTIONS: DraftIntroductions = {
  first_journal: ['', '', ''],
  application: ['', '', ''],
  whispers: '',
};

/** Officially dead (#4396): in-code twins of the seeded copy rows. */
const OFFICIALLY_DEAD = {
  heading: 'Officially dead',
  intro:
    'The world believes you dead. Name the face it meets instead: an established identity ' +
    'with a concept, a quote and a story of its own, worn from your first day. Your true ' +
    'name stays on the rolls of the dead until someone sees through the face.',
};

/** The card-unlocked chapter (#4846); every line PLACEHOLDER for ApostateCD's rewrite,
 * twins of `FINAL_TOUCHES_*` in `world/character_creation/constants.py`. */
const CARDS = {
  heading: 'What the cards leave to settle',
  intro:
    'A few of the cards you picked leave something for you to settle. Each one here can be ' +
    'skipped.',
  crimePrompt: 'The crime, if you care to name it.',
  crimeLineLabel: 'In a sentence',
  crimeHelp: 'Nothing follows from this unless a GM picks it up.',
  crimeBlank: 'Unnamed',
};

/** The crime as the leaf holds it: a kind or none yet, and the line. */
interface CrimeDraft {
  kind_id: number | null;
  line: string;
}

/** The crime as the draft stores it: whole when a kind is picked, null when not. */
function crimeToSave(crime: CrimeDraft): DraftCrime | null {
  return crime.kind_id === null ? null : { kind_id: crime.kind_id, line: crime.line };
}

function crimeFromDraft(crime: DraftCrime | null | undefined): CrimeDraft {
  return { kind_id: crime?.kind_id ?? null, line: crime?.line ?? '' };
}

/** The grants' asks (#4852); every line PLACEHOLDER for ApostateCD's rewrite, twins of the
 * `finaltouches_*` copy rows seeded in `world/seeds/character_creation.py`. */
const GRANTS = {
  prestigePrompt: 'What people say happened.',
  prestigeHelp: 'A sentence or two. This is the story attached to your name, not the truth of it.',
  organizationPrompt: 'The body that marked your coming of age takes you in.',
  organizationHelp:
    'Any organization of your realm that admits player characters, secret societies ' +
    'included. Skipped, the ritual stays a line in your story and no membership is made.',
  organizationNone: 'None',
  aspectPrompt: "Your mentor's lessons settle on {aspect}, the stronger Aspect of your Path.",
  aspectHelp: 'Applied for you.',
  aspectUnknown: "your Path's stronger Aspect",
};

/** The second face and the tie (#4856); every line PLACEHOLDER for ApostateCD's rewrite,
 * twins of the `alter_ego_*` and `finaltouches_tie_*` copy rows. */
const SECOND_FACE = {
  heading: 'A second face',
  intro:
    'Your best work goes by another name. Name the face some circles know, with a concept, ' +
    'a quote and a story of its own; the rest of the world meets you.',
};
const TIE = {
  prompt: 'The ones who remember you.',
  help: 'A place at the bottom rung, or a name they already know. Or neither.',
  none: 'None',
  membership: 'A place at the bottom rung',
  renown: 'A name they already know',
};

/** The stories as the draft stores them: a blank one is no story, so its key is dropped. */
function storiesToSave(stories: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(stories).filter(([, text]) => text.trim() !== ''));
}

const EMPTY_FACE: DraftOfficiallyDead = {
  face_name: '',
  concept: '',
  quote: '',
  background: '',
};

/**
 * A face as the leaf holds it. Only the four keys a face has are read: a draft saved
 * before #5381 may still carry the three removed answers on its face, and the server
 * refuses a face with any key it does not know.
 */
function faceFromDraft(face: DraftOfficiallyDead | null | undefined): DraftOfficiallyDead {
  return {
    face_name: face?.face_name ?? '',
    concept: face?.concept ?? '',
    quote: face?.quote ?? '',
    background: face?.background ?? '',
  };
}

/** The guise texts in sheet order: draft key, label, and whether a textarea suits it. */
const FACE_TEXTS: ReadonlyArray<{
  key: Exclude<keyof DraftOfficiallyDead, 'face_name'>;
  label: string;
  rows: number;
}> = [
  { key: 'concept', label: 'Concept', rows: 1 },
  { key: 'quote', label: 'Quote', rows: 1 },
  { key: 'background', label: 'The story the world knows', rows: 4 },
];

/** The face as the draft stores it: whole when named, null when the door is skipped. */
function faceToSave(face: DraftOfficiallyDead): DraftOfficiallyDead | null {
  return face.face_name.trim() ? face : null;
}

/** The stage's local state as the shape a save compares: what would be sent. */
interface StageState {
  quirks: DraftQuirk[];
  background: string;
  goals: DraftGoal[];
  enemy: DraftEnemy | null;
  intros: DraftIntroductions;
  face: DraftOfficiallyDead;
  crime: CrimeDraft;
  stories: Record<string, string>;
  orgPicks: Record<string, number | null>;
  alterEgo: DraftOfficiallyDead;
  ties: Record<string, DraftTie | null>;
}

function saveKey(state: StageState): string {
  return JSON.stringify({
    ...state,
    quirks: quirksToSave(state.quirks),
    goals: goalsToSave(state.goals),
    stories: storiesToSave(state.stories),
  });
}

function announceText(remaining: number): string {
  if (remaining < 0) return `${countNoun(Math.abs(remaining), 'point')} over.`;
  return `${countNoun(remaining, 'point')} ${remaining === 1 ? 'remains' : 'remain'}.`;
}

function priceFor(
  tables: CharacterDraft['enemy_price_tables'],
  kind: 'person' | 'group',
  scale: string,
  degree: string
): number {
  return tables[kind]?.[scale]?.[degree] ?? 1;
}

function awardLabel(points: number): string {
  return `Awards ${points} CG ${points === 1 ? 'point' : 'points'}`;
}

/**
 * The side panel's Enemy row (#5255): present only for a draft a held card asks an enemy
 * of, and blank until the enemy is named.
 */
function enemyRailRows(asked: boolean, line: string | undefined, award: number): RecordRow[] {
  if (!asked) return [];
  return [{ label: 'Enemy', value: line ? `${line} · ${awardLabel(award)}` : undefined }];
}

/** Which offer the draft's enemy pick is, if any (by kind, group id and name). */
function offerFor(enemy: DraftEnemy | null, offers: EnemyOffer[]): EnemyOffer | undefined {
  if (!enemy) return undefined;
  return offers.find(
    (o) =>
      o.kind === enemy.kind &&
      (enemy.organization_id !== null
        ? o.organization_id === enemy.organization_id &&
          (o.kind === 'group' || o.name === enemy.name)
        : o.organization_id === null && o.name === enemy.name)
  );
}

export function FinalTouchesStage({ draft, onRegisterBeforeLeave }: FinalTouchesStageProps) {
  const updateDraft = useUpdateDraft();
  const { data: copy } = useCGExplanations();
  // The points line reads the picks as the page shows them, so it moves with a click on
  // a personality card (#5141).
  const shown = useShownPicks(draft);
  const record = cgRecord(draft, { points: shown });
  const draftData = draft.draft_data;
  // The personality grid (#5381): the section is absent when staff have placed no card.
  const { data: personalityOffers } = useDraftOffers(draft.id, 'personality');
  const hasPersonalityCards = (personalityOffers?.offers.length ?? 0) > 0;

  // --- local state: the quirks, the goals, the enemy, the Introductions ---------------
  const [background, setBackground] = useState(draftData.background ?? '');
  const keyCounterRef = useRef(0);
  const [keyedQuirks, setKeyedQuirks] = useState<KeyedQuirk[]>(() =>
    (draftData.quirks ?? []).map((quirk) => ({
      key: keyCounterRef.current++,
      quirk: quirkFromDraft(quirk),
    }))
  );
  const [keyedGoals, setKeyedGoals] = useState<KeyedGoal[]>(() =>
    (draftData.goals ?? []).map((goal) => ({
      key: keyCounterRef.current++,
      goal: goalFromDraft(goal),
    }))
  );
  const [enemy, setEnemy] = useState<DraftEnemy | null>(draftData.enemy ?? null);
  const [enemyKind, setEnemyKind] = useState<'person' | 'group'>(draftData.enemy?.kind ?? 'group');
  const [intros, setIntros] = useState<DraftIntroductions>({
    ...EMPTY_INTRODUCTIONS,
    ...(draftData.introductions ?? {}),
  });
  const [face, setFace] = useState<DraftOfficiallyDead>(() =>
    faceFromDraft(draftData.officially_dead)
  );
  const [openFace, setOpenFace] = useState(
    (draftData.officially_dead?.face_name ?? '').trim() !== ''
  );
  // The second face (#4856): the door's shape under its own key.
  const [alterEgo, setAlterEgo] = useState<DraftOfficiallyDead>(() =>
    faceFromDraft(draftData.alter_ego)
  );
  const [openAlterEgo, setOpenAlterEgo] = useState(
    (draftData.alter_ego?.face_name ?? '').trim() !== ''
  );
  const [ties, setTies] = useState<Record<string, DraftTie | null>>(() => ({
    ...(draftData.ties ?? {}),
  }));
  const [crime, setCrime] = useState<CrimeDraft>(() => crimeFromDraft(draftData.crime));
  // The grants' answers (#4852), each keyed by the card's id as the draft stores them.
  const [stories, setStories] = useState<Record<string, string>>(() => ({
    ...(draftData.prestige_stories ?? {}),
  }));
  const [orgPicks, setOrgPicks] = useState<Record<string, number | null>>(() => ({
    ...(draftData.organizations ?? {}),
  }));
  const cards: FinalTouchesCard[] = draft.final_touches_cards ?? [];
  // The card-unlocked chapter (#4846): shown only when a held card unlocks a line or asks
  // a question; `ChapterOffers` itself renders nothing for an empty chapter.
  const { data: cardOffers } = useDraftOffers(draft.id, 'final_touches');
  const prompts = draft.final_touches_prompts ?? [];
  // The enemy (#5255): asked only of a draft holding a card that starts the character
  // with one, and headed by that card's name. The saved answer is kept either way.
  const enemyCards = cards.filter((card) => card.prompt === 'enemy');
  const enemyAsked = enemyCards.length > 0;
  // A card the route closes is absent from the offers and named nowhere (#4979), so only
  // a live line or a live prompt opens the chapter. The enemy has its own section below.
  const showCards =
    prompts.some((prompt) => prompt !== 'enemy') || (cardOffers?.offers.length ?? 0) > 0;
  const [openIntros, setOpenIntros] = useState<Record<string, boolean>>(() => ({
    first_journal: (draftData.introductions?.first_journal ?? []).some((a) => a.trim() !== ''),
    application: (draftData.introductions?.application ?? []).some((a) => a.trim() !== ''),
    whispers: (draftData.introductions?.whispers ?? '').trim() !== '',
  }));
  const [announce, setAnnounce] = useState('');
  // The server's sentence when it refuses the stage's save (#5381), until a save passes.
  // The ref lets a save that changes nothing about it leave the state alone.
  const [refusal, setRefusal] = useState<string | null>(null);
  const refusalRef = useRef<string | null>(null);
  const showRefusal = useCallback((text: string | null) => {
    if (refusalRef.current === text) return;
    refusalRef.current = text;
    setRefusal(text);
  }, []);

  const goals = useMemo(() => keyedGoals.map((kg) => kg.goal), [keyedGoals]);
  const quirks = useMemo(() => keyedQuirks.map((kq) => kq.quirk), [keyedQuirks]);
  // The total and the most one goal may hold are the server's, after the draft's cards.
  const { total: totalPoints, limit: pointLimit } = draft.goal_points;
  const usedPoints = goals.reduce((sum, g) => sum + g.points, 0);
  const overTotal = usedPoints > totalPoints;

  // --- save on leave -------------------------------------------------------------
  const payloadRef = useRef({
    quirks,
    background,
    goals,
    enemy,
    intros,
    face,
    crime,
    stories,
    orgPicks,
    alterEgo,
    ties,
  });
  payloadRef.current = {
    quirks,
    background,
    goals,
    enemy,
    intros,
    face,
    crime,
    stories,
    orgPicks,
    alterEgo,
    ties,
  };
  // What the server holds, as the stage's own state shape: the draft as it came in, then
  // each payload a save sent that the server accepted. A save is wanted when the page
  // differs from this. It is compared at the moment a save runs, never kept as a flag
  // cleared when a save answers: an edit made while a save was in flight differs from
  // what that save sent, and a flag cleared by the answer hid it, so the save its blur
  // asked for found nothing to send and the last edit was never saved.
  const savedKeyRef = useRef<string | null>(null);
  if (savedKeyRef.current === null) {
    savedKeyRef.current = saveKey({
      quirks: (draftData.quirks ?? []).map(quirkFromDraft),
      background: draftData.background ?? '',
      goals: (draftData.goals ?? []).map(goalFromDraft),
      enemy: draftData.enemy ?? null,
      intros: { ...EMPTY_INTRODUCTIONS, ...(draftData.introductions ?? {}) },
      face: faceFromDraft(draftData.officially_dead),
      crime: crimeFromDraft(draftData.crime),
      stories: draftData.prestige_stories ?? {},
      orgPicks: draftData.organizations ?? {},
      alterEgo: faceFromDraft(draftData.alter_ego),
      ties: draftData.ties ?? {},
    });
  }

  const save = useCallback<BeforeLeave>(
    async (options) => {
      // The page as it stands now; the refs hold the latest render's values.
      const sent = payloadRef.current;
      const sentKey = saveKey(sent);
      if (sentKey === savedKeyRef.current) {
        // What is on the page is what the server holds, so nothing stands refused.
        showRefusal(null);
        return true;
      }
      const {
        quirks: q,
        background: b,
        goals: g,
        enemy: e,
        intros: i,
        face: f,
        crime: c,
        stories: s,
        orgPicks: o,
        alterEgo: ae,
        ties: t,
      } = sent;
      try {
        await updateDraft.mutateAsync({
          draftId: draft.id,
          data: {
            draft_data: {
              background: b,
              quirks: quirksToSave(q),
              goals: goalsToSave(g),
              enemy: e,
              introductions: i,
              officially_dead: faceToSave(f),
              crime: crimeToSave(c),
              prestige_stories: storiesToSave(s),
              organizations: o,
              alter_ego: faceToSave(ae),
              ties: t,
            },
          },
        });
        // What was sent is now held; an edit made since differs from it and is still owed.
        savedKeyRef.current = sentKey;
        showRefusal(null);
        return true;
      } catch (error) {
        console.error('[FinalTouches] Auto-save failed:', error);
        showRefusal(refusalText(error));
        if (options?.quiet) return false;
        return window.confirm('Failed to save this stage. Discard changes and continue anyway?');
      }
    },
    [draft.id, updateDraft, showRefusal]
  );

  useEffect(() => {
    if (!onRegisterBeforeLeave) return;
    return onRegisterBeforeLeave(save) ?? undefined;
  }, [onRegisterBeforeLeave, save]);

  // --- likes and struggles -----------------------------------------------------------
  const addQuirk = (kind: QuirkKind) =>
    setKeyedQuirks((prev) => [
      ...prev,
      {
        key: keyCounterRef.current++,
        quirk: { kind, name: '', description: '', ...PRIVATE_ENTRY },
      },
    ]);
  const patchQuirk = (key: number, patch: Partial<DraftQuirk>) =>
    setKeyedQuirks((prev) =>
      prev.map((kq) => (kq.key === key ? { key, quirk: { ...kq.quirk, ...patch } } : kq))
    );
  const removeQuirk = (key: number) =>
    setKeyedQuirks((prev) => prev.filter((kq) => kq.key !== key));

  // --- goals ----------------------------------------------------------------------
  const applyGoals = (next: KeyedGoal[]) => {
    setKeyedGoals(next);
    const used = next.reduce((sum, kg) => sum + kg.goal.points, 0);
    setAnnounce(announceText(totalPoints - used));
  };
  const addGoal = () =>
    applyGoals([
      ...keyedGoals,
      {
        key: keyCounterRef.current++,
        goal: { title: '', description: '', points: MIN_GOAL_POINTS, ...PRIVATE_ENTRY },
      },
    ]);
  const patchGoal = (key: number, patch: Partial<DraftGoal>) =>
    applyGoals(
      keyedGoals.map((kg) => (kg.key === key ? { key, goal: { ...kg.goal, ...patch } } : kg))
    );
  const removeGoal = (key: number) => applyGoals(keyedGoals.filter((kg) => kg.key !== key));

  // --- enemy ----------------------------------------------------------------------
  const offers = draft.enemy_offers ?? [];
  const chosenOffer = offerFor(enemy, offers);
  const visibleOffers = offers.filter((o) => o.kind === enemyKind);
  const writtenOwn = enemy !== null && enemy.kind === enemyKind && !chosenOffer;
  let scale = '';
  if (enemy) {
    scale = enemy.kind === 'group' ? (chosenOffer?.reach ?? '') : enemy.power_tier;
  }
  const priceAt = (degree: string) =>
    scale
      ? priceFor(draft.enemy_price_tables ?? { group: {}, person: {} }, enemyKind, scale, degree)
      : 1;
  const chooseOffer = (offer: EnemyOffer) =>
    setEnemy({
      kind: offer.kind,
      organization_id: offer.organization_id,
      name: offer.name,
      power_tier: offer.kind === 'person' ? offer.power_tier || (enemy?.power_tier ?? '') : '',
      degree: enemy?.degree ?? '',
      why: enemy?.why ?? '',
      public_line: enemy?.public_line ?? '',
      // A Beginning's offer arrives with its reason set (#3709); otherwise keep the pick.
      reason_id: offer.reason_id ?? enemy?.reason_id ?? null,
    });
  const writeOwn = () =>
    setEnemy({
      kind: enemyKind,
      organization_id: null,
      name: '',
      power_tier: '',
      degree: enemy?.degree ?? '',
      why: enemy?.why ?? '',
      public_line: enemy?.public_line ?? '',
      reason_id: enemy?.reason_id ?? null,
    });
  // The shared reason list, filtered to the enemy's kind (#3709).
  const reasons = (draft.enemy_reasons ?? []).filter(
    (r) => r.fits === 'either' || r.fits === enemyKind
  );
  const patchEnemy = (patch: Partial<DraftEnemy>) =>
    setEnemy((prev) => (prev ? { ...prev, ...patch } : prev));
  const enemyLine =
    enemy && enemy.degree && (enemy.name || chosenOffer)
      ? `${DEGREES.find((d) => d.value === enemy.degree)?.label ?? enemy.degree}: ${
          chosenOffer?.name ?? enemy.name
        }`
      : undefined;
  const enemyAward = enemy && enemy.degree ? priceAt(enemy.degree) : 0;

  // --- introductions ----------------------------------------------------------------
  const firstJournalOffered = draft.introductions_offered?.first_journal ?? false;
  const firstName = draftData.first_name || 'Your';
  const setIntroAnswer = (kind: 'first_journal' | 'application', index: number, value: string) =>
    setIntros((prev) => {
      const next = [...prev[kind]];
      next[index] = value;
      return { ...prev, [kind]: next };
    });
  const toggleIntro = (kind: string) => setOpenIntros((prev) => ({ ...prev, [kind]: !prev[kind] }));
  // Skipping the door takes the option back: a skipped face is not a face.
  const toggleFace = () => {
    if (openFace) setFace(EMPTY_FACE);
    setOpenFace((prev) => !prev);
  };
  const toggleAlterEgo = () => {
    if (openAlterEgo) setAlterEgo(EMPTY_FACE);
    setOpenAlterEgo((prev) => !prev);
  };

  const rail = (
    <>
      <RecordRail
        rows={[
          ...record.head,
          {
            label: ENTRY_LABELS.goal.many,
            value: `${goals.length} ${
              goals.length === 1 ? ENTRY_LABELS.goal.oneLower : ENTRY_LABELS.goal.manyLower
            }, ${usedPoints} of ${totalPoints} points`,
          },
          ...enemyRailRows(enemyAsked, enemyLine, enemyAward),
          record.points,
        ]}
        ledger={stageEyebrow(draft.current_stage)}
      />
      <Marginalia id="note-finaltouches">
        <Note lead="Goals">{copy?.finaltouches_how_note ?? HOW_GOALS_WORK}</Note>
        {enemyAsked && (
          <Note lead="Enemy">{copy?.finaltouches_enemy_public_line_hint ?? PUBLIC_LINE_HINT}</Note>
        )}
      </Marginalia>
    </>
  );

  return (
    <ChapterLeaf
      stage={Stage.FINAL_TOUCHES}
      titleKey="finaltouches_heading"
      title={copy?.finaltouches_heading ?? "Actor's Sheet"}
      // The intro is the copy row's alone: its old in-code twin spoke of the three
      // questions, and the new words are ApostateCD's to write.
      intro={copy?.finaltouches_intro}
      introKey="finaltouches_intro"
      aside={rail}
      // With cards to show, the page takes the whole room as the Lineage stage does
      // (#5630): the grid widens with it and every other part keeps its reading width.
      grids={hasPersonalityCards}
    >
      <span className="vh" role="status">
        {announce}
      </span>

      {hasPersonalityCards && (
        <div className="personality-spread">
          <h2 className="section-h">
            <HelpWord copyKey="finaltouches_personality_heading">
              {copy?.finaltouches_personality_heading ?? 'Personality'}
            </HelpWord>
          </h2>
          <ChapterOffers
            draft={draft}
            chapter="personality"
            showOpener={false}
            firstLook={false}
            layout="grid"
            pricing="toned"
            terms={personalityOffers?.terms ?? []}
            groupBy={personalityGroup}
            groupHeading={(group) => personalityGroupHeading(group, copy)}
            syncErrorHint={copy?.offers_sync_error}
            wordPerRank={copy?.offers_word_per_rank}
            wordSpent={copy?.offers_word_spent}
            wordAwards={copy?.offers_word_awards}
            wordHeld={copy?.offers_word_held}
            className="personality"
          />
          <p className="legend">
            <ToneSentence
              tone="advantage"
              text={copy?.finaltouches_personality_legend_advantage ?? LEGEND.advantage}
            />{' '}
            <ToneSentence
              tone="disadvantage"
              text={copy?.finaltouches_personality_legend_disadvantage ?? LEGEND.disadvantage}
            />
          </p>
        </div>
      )}

      {QUIRK_SECTIONS.map((section) => (
        <QuirkSection
          key={section.kind}
          kind={section.kind}
          heading={
            <HelpWord copyKey={section.copy}>
              {copy?.[section.copy] ?? ENTRY_LABELS[section.kind].many}
            </HelpWord>
          }
          entries={keyedQuirks.filter((kq) => kq.quirk.kind === section.kind)}
          onAdd={() => addQuirk(section.kind)}
          onPatch={patchQuirk}
          onRemove={removeQuirk}
        />
      ))}

      <h2 className="section-h">
        <HelpWord copyKey="finaltouches_goals_heading">
          {copy?.finaltouches_goals_heading ?? ENTRY_LABELS.goal.many}
        </HelpWord>
        <small className={overTotal ? 'over' : undefined}>
          {usedPoints} / {totalPoints} goal points
        </small>
      </h2>
      <InstrumentFrame>
        {/* One list: a goal's number is its place in it, as the server numbers it. */}
        <div className="instr-group">
          {keyedGoals.map((kg, index) => {
            const written = goalIsWritten(kg.goal);
            return (
              <div className="stat-row goal-row" key={kg.key}>
                <span className="stat-name" aria-hidden="true">
                  {index + 1}.
                </span>
                <Field
                  id={`goal-${kg.key}-title`}
                  label={`${ENTRY_LABELS.goal.one} ${index + 1}`}
                  className="goal-title"
                >
                  <input
                    id={`goal-${kg.key}-title`}
                    type="text"
                    maxLength={GOAL_TITLE_MAX_LENGTH}
                    value={kg.goal.title}
                    onChange={(e) => patchGoal(kg.key, { title: e.target.value })}
                  />
                </Field>
                <Field
                  id={`goal-${kg.key}-description`}
                  label="Description"
                  className="goal-description"
                >
                  <textarea
                    id={`goal-${kg.key}-description`}
                    rows={3}
                    value={kg.goal.description}
                    onChange={(e) => patchGoal(kg.key, { description: e.target.value })}
                  />
                </Field>
                <Field id={`goal-${kg.key}-points`} label="Points" className="goal-points">
                  <input
                    id={`goal-${kg.key}-points`}
                    type="number"
                    min={MIN_GOAL_POINTS}
                    max={pointLimit}
                    required={written}
                    aria-invalid={written && kg.goal.points < MIN_GOAL_POINTS}
                    // An emptied box holds 0 while a new number is typed into it.
                    value={kg.goal.points === 0 ? '' : kg.goal.points}
                    onChange={(e) =>
                      patchGoal(kg.key, {
                        points: Math.max(
                          0,
                          Math.min(pointLimit, parseInt(e.target.value, 10) || 0)
                        ),
                      })
                    }
                  />
                </Field>
                <button type="button" className="btn-quiet" onClick={() => removeGoal(kg.key)}>
                  Remove
                </button>
                <EntryVisibilityControls
                  value={visibilityFromDraft(kg.goal)}
                  onChange={(next) => patchGoal(kg.key, next)}
                />
              </div>
            );
          })}
          <p className="ledger-line">
            <button type="button" className="btn-small" onClick={addGoal}>
              {ENTRY_LABELS.goal.add}
            </button>
          </p>
        </div>
      </InstrumentFrame>
      {refusal && (
        <p className="ledger-line" role="alert">
          {refusal}
        </p>
      )}

      {showCards && (
        <>
          <h2 className="section-h">
            <HelpWord copyKey="finaltouches_cards_heading">
              {copy?.finaltouches_cards_heading ?? CARDS.heading}
            </HelpWord>
          </h2>
          <p>{copy?.finaltouches_cards_intro ?? CARDS.intro}</p>
          <ChapterOffers
            draft={draft}
            chapter="final_touches"
            headingTag={copy?.offers_chip_distinctions ?? 'Distinctions'}
            syncErrorHint={copy?.offers_sync_error ?? 'That pick did not save. Try again.'}
            wordBundled={copy?.offers_word_bundled}
            wordPerRank={copy?.offers_word_per_rank}
            wordSpent={copy?.offers_word_spent}
            wordAwards={copy?.offers_word_awards}
            wordSeeMore={copy?.offers_word_see_more}
            wordHeld={copy?.offers_word_held}
            className="conditional"
          />
          {prompts.includes('crime') && (
            <div className="conditional">
              <Field id="crime-kind" label={copy?.finaltouches_crime_prompt ?? CARDS.crimePrompt}>
                <select
                  id="crime-kind"
                  value={crime.kind_id ?? ''}
                  onChange={(e) =>
                    setCrime((prev) => ({
                      ...prev,
                      kind_id: e.target.value ? Number(e.target.value) : null,
                    }))
                  }
                >
                  <option value="">{copy?.finaltouches_crime_blank ?? CARDS.crimeBlank}</option>
                  {draft.crime_kinds.map((kind) => (
                    <option key={kind.id} value={kind.id}>
                      {kind.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field
                id="crime-line"
                label={copy?.finaltouches_crime_line_label ?? CARDS.crimeLineLabel}
                hint={copy?.finaltouches_crime_help ?? CARDS.crimeHelp}
              >
                <input
                  id="crime-line"
                  type="text"
                  maxLength={CRIME_LINE_MAX_LENGTH}
                  value={crime.line}
                  onChange={(e) => setCrime((prev) => ({ ...prev, line: e.target.value }))}
                />
              </Field>
            </div>
          )}
          {cards.map((card) => {
            const key = String(card.distinction_id);
            if (card.prompt === 'prestige_story') {
              return (
                <div key={`${key}-story`} className="conditional">
                  <p>
                    <b>{card.name}</b>
                  </p>
                  <Field
                    id={`prestige-story-${key}`}
                    label={copy?.finaltouches_prestige_prompt ?? GRANTS.prestigePrompt}
                    hint={copy?.finaltouches_prestige_help ?? GRANTS.prestigeHelp}
                  >
                    <input
                      id={`prestige-story-${key}`}
                      type="text"
                      maxLength={PRESTIGE_STORY_MAX_LENGTH}
                      value={stories[key] ?? ''}
                      onChange={(e) => setStories((prev) => ({ ...prev, [key]: e.target.value }))}
                    />
                  </Field>
                </div>
              );
            }
            if (card.prompt === 'organization') {
              return (
                <div key={`${key}-organization`} className="conditional">
                  <p>
                    <b>{card.name}</b>
                  </p>
                  <Field
                    id={`organization-${key}`}
                    label={copy?.finaltouches_organization_prompt ?? GRANTS.organizationPrompt}
                    hint={copy?.finaltouches_organization_help ?? GRANTS.organizationHelp}
                  >
                    <select
                      id={`organization-${key}`}
                      value={orgPicks[key] ?? ''}
                      onChange={(e) =>
                        setOrgPicks((prev) => ({
                          ...prev,
                          [key]: e.target.value ? Number(e.target.value) : null,
                        }))
                      }
                    >
                      <option value="">
                        {copy?.finaltouches_organization_none ?? GRANTS.organizationNone}
                      </option>
                      {(draft.organization_choices ?? []).map((org) => (
                        <option key={org.id} value={org.id}>
                          {org.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                </div>
              );
            }
            if (card.prompt === 'tie') {
              const tie = ties[key] ?? null;
              const kinds: Array<{ value: TieKind; label: string }> = [
                { value: 'membership', label: copy?.finaltouches_tie_membership ?? TIE.membership },
                { value: 'renown', label: copy?.finaltouches_tie_renown ?? TIE.renown },
              ];
              return (
                <div key={`${key}-tie`} className="conditional">
                  <p>
                    <b>{card.name}</b>
                  </p>
                  <Field
                    id={`tie-${key}`}
                    label={copy?.finaltouches_tie_prompt ?? TIE.prompt}
                    hint={copy?.finaltouches_tie_help ?? TIE.help}
                  >
                    <select
                      id={`tie-${key}`}
                      value={tie?.organization_id ?? ''}
                      onChange={(e) =>
                        setTies((prev) => ({
                          ...prev,
                          [key]: e.target.value
                            ? {
                                organization_id: Number(e.target.value),
                                kind: tie?.kind ?? 'membership',
                              }
                            : null,
                        }))
                      }
                    >
                      <option value="">{copy?.finaltouches_tie_none ?? TIE.none}</option>
                      {card.choices.map((org) => (
                        <option key={org.id} value={org.id}>
                          {org.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                  {tie && (
                    <ChoiceRow<TieKind>
                      label={card.name}
                      options={kinds}
                      value={tie.kind}
                      onChange={(value) => {
                        if (value) setTies((prev) => ({ ...prev, [key]: { ...tie, kind: value } }));
                      }}
                    />
                  )}
                </div>
              );
            }
            if (card.prompt === 'path_aspect') {
              const aspect =
                card.detail || (copy?.finaltouches_aspect_unknown ?? GRANTS.aspectUnknown);
              return (
                <div key={`${key}-aspect`} className="conditional">
                  <p>
                    <b>{card.name}</b>
                  </p>
                  <p>
                    {(copy?.finaltouches_aspect_prompt ?? GRANTS.aspectPrompt).replace(
                      '{aspect}',
                      aspect
                    )}
                  </p>
                  <p className="hint">{copy?.finaltouches_aspect_help ?? GRANTS.aspectHelp}</p>
                </div>
              );
            }
            return null;
          })}
        </>
      )}

      {enemyAsked && (
        <>
          <h2 className="section-h">{enemyCards.map((card) => card.name).join(', ')}</h2>
          <p>{copy?.finaltouches_enemy_intro ?? ENEMY_INTRO}</p>
          <ChoiceRow<'person' | 'group'>
            label="Kind of enemy"
            options={[
              { value: 'person', label: 'A person' },
              { value: 'group', label: 'A group' },
            ]}
            value={enemyKind}
            onChange={(value) => {
              if (value) setEnemyKind(value);
            }}
          />
          <EntryList label="Enemies offered">
            {visibleOffers.map((offer) => {
              const chosen = chosenOffer === offer;
              return (
                <Entry
                  key={`${offer.kind}-${offer.organization_id ?? 'x'}-${offer.name}`}
                  name={offer.name}
                  gloss={offer.why || undefined}
                  tag={
                    offer.kind === 'group'
                      ? `${REACH_LABELS[offer.reach] ?? offer.reach} · from your ${offer.source === 'lineage' ? 'Lineage' : 'Beginning'}`
                      : `${offer.power_tier ? POWER_TIERS.find((t) => t.value === offer.power_tier)?.label : 'Rate their power'} · from your ${offer.source === 'lineage' ? 'Lineage' : 'Beginning'}`
                  }
                  chosen={chosen}
                  open={chosen}
                  onChoose={() => chooseOffer(offer)}
                  onSetAside={() => setEnemy(null)}
                >
                  <EntryDoors
                    chooseLabel="Name them"
                    chosen={chosen}
                    onChoose={() => chooseOffer(offer)}
                    onSetAside={() => setEnemy(null)}
                  />
                </Entry>
              );
            })}
            <Entry
              name={enemyKind === 'group' ? 'Another group' : 'Someone else'}
              gloss="write who, and staff place them at review"
              tag="Free-written · priced at review"
              chosen={writtenOwn}
              open={writtenOwn}
              onChoose={writeOwn}
              onSetAside={() => setEnemy(null)}
            >
              <EntryDoors
                chooseLabel="Write your own"
                chosen={writtenOwn}
                onChoose={writeOwn}
                onSetAside={() => setEnemy(null)}
              />
              {writtenOwn && (
                <Field id="enemy-name" label="Who">
                  <input
                    id="enemy-name"
                    type="text"
                    value={enemy?.name ?? ''}
                    onChange={(e) => patchEnemy({ name: e.target.value })}
                  />
                </Field>
              )}
            </Entry>
          </EntryList>

          {enemy && enemy.kind === enemyKind && (
            <>
              {enemy.kind === 'person' && !chosenOffer?.power_tier && (
                <ChoiceRow<string>
                  label="How strong they are"
                  options={[...POWER_TIERS]}
                  value={enemy.power_tier || null}
                  onChange={(value) => patchEnemy({ power_tier: value ?? '' })}
                />
              )}
              {reasons.length > 0 && (
                <div className="field">
                  <label id="enemy-reason-label">
                    <HelpWord copyKey="finaltouches_enemy_reason_prompt">
                      {copy?.finaltouches_enemy_reason_prompt ?? 'Why they want it'}
                    </HelpWord>
                    <span className="tags">
                      <span className="tag soft">
                        {copy?.finaltouches_enemy_reason_chip ?? 'pick one, or none'}
                      </span>
                    </span>
                  </label>
                  <ChoiceRow<number>
                    label="Why they want it"
                    labelledBy="enemy-reason-label"
                    options={reasons.map((r) => ({
                      value: r.id,
                      label: r.name,
                      title: r.player_line,
                    }))}
                    value={enemy.reason_id}
                    onChange={(value) => patchEnemy({ reason_id: value })}
                    clearable
                  />
                </div>
              )}
              {enemy.reason_id !== null && (
                <ChapterOffers
                  draft={draft}
                  chapter="enemy"
                  filter={(o) => o.opener_key === `reason:${enemy.reason_id}`}
                  heading={
                    copy?.finaltouches_enemy_reason_offers_heading ?? 'What it left you with'
                  }
                  headingTag={
                    copy?.finaltouches_enemy_reason_offers_chip ?? 'offered by your reason'
                  }
                  showOpener={false}
                  syncErrorHint={copy?.offers_sync_error ?? 'That pick did not save. Try again.'}
                  wordBundled={copy?.offers_word_bundled}
                  wordPerRank={copy?.offers_word_per_rank}
                  wordSpent={copy?.offers_word_spent}
                  wordAwards={copy?.offers_word_awards}
                  wordSeeMore={copy?.offers_word_see_more}
                  wordHeld={copy?.offers_word_held}
                  className="conditional"
                />
              )}
              <Field
                id="enemy-why"
                label={copy?.finaltouches_enemy_why_prompt ?? 'In your own words'}
              >
                <textarea
                  id="enemy-why"
                  rows={3}
                  value={enemy.why}
                  onChange={(e) => patchEnemy({ why: e.target.value })}
                />
              </Field>
              <div className="field">
                <label id="enemy-degree-label">
                  <HelpWord copyKey="finaltouches_enemy_degree_prompt">
                    {copy?.finaltouches_enemy_degree_prompt ?? 'How badly'}
                  </HelpWord>
                </label>
                <ChoiceRow<string>
                  label="How badly"
                  labelledBy="enemy-degree-label"
                  options={DEGREES.map((d) => {
                    const grant = draft.enemy_degree_grants?.[d.value];
                    return {
                      value: d.value,
                      label: `${d.label} · ${awardLabel(priceAt(d.value))}${grant ? ` · bundles ${grant}` : ''}`,
                      title: d.gloss,
                    };
                  })}
                  value={enemy.degree || null}
                  onChange={(value) => patchEnemy({ degree: value ?? '' })}
                />
                <span className="hint">
                  {!scale && enemy.kind === 'person' ? 'Rate their power to see the price. ' : ''}
                  {copy?.finaltouches_enemy_mark_hint ?? MARK_HINT}
                </span>
              </div>
              <div className="field">
                <label id="enemy-scales-label">
                  <HelpWord copyKey="finaltouches_enemy_scales_heading">
                    {copy?.finaltouches_enemy_scales_heading ?? 'The two scales'}
                  </HelpWord>
                </label>
                {(['group', 'person'] as const).map((kind) => (
                  <table className="price-grid" key={kind} aria-labelledby="enemy-scales-label">
                    <thead>
                      <tr>
                        <th scope="col">{kind === 'group' ? 'A group' : 'A person'}</th>
                        {DEGREES.map((d) => (
                          <th scope="col" key={d.value}>
                            {d.value[0].toUpperCase() + d.value.slice(1)}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {SCALE_ROWS[kind].map((row) => (
                        <tr key={row.value}>
                          <th scope="row">{row.label}</th>
                          {DEGREES.map((d) => {
                            const on =
                              enemy.kind === kind &&
                              scale === row.value &&
                              enemy.degree === d.value;
                            return (
                              <td key={d.value} className={on ? 'on' : undefined}>
                                {priceFor(draft.enemy_price_tables, kind, row.value, d.value)}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ))}
              </div>
              <Field
                id="enemy-public-line"
                label={copy?.finaltouches_enemy_public_line_prompt ?? 'As the sheet will say it'}
                hint={copy?.finaltouches_enemy_public_line_hint ?? PUBLIC_LINE_HINT}
              >
                <input
                  id="enemy-public-line"
                  type="text"
                  value={enemy.public_line}
                  onChange={(e) => patchEnemy({ public_line: e.target.value })}
                />
              </Field>
            </>
          )}
        </>
      )}

      {/* The character's Background (#5178, owner ruling 2026-11-17): one box, the only
          free text about the life; a second face writes its own inside its door below. */}
      <h2 className="section-h" id="background-heading">
        <HelpWord copyKey="finaltouches_background_heading">
          {copy?.finaltouches_background_heading ?? 'Background'}
        </HelpWord>
      </h2>
      <div className="field">
        <textarea
          id="background"
          className="background-text"
          aria-labelledby="background-heading"
          rows={8}
          maxLength={BACKGROUND_MAX_LENGTH}
          placeholder={
            copy?.finaltouches_background_placeholder ??
            'You can write an optional description of the character’s background, and it will be listed as their Background on the character sheet.'
          }
          value={background}
          onChange={(e) => setBackground(e.target.value)}
        />
      </div>

      {prompts.includes('officially_dead') && (
        <IntroductionBlock
          id="officially_dead"
          title={copy?.officially_dead_heading ?? OFFICIALLY_DEAD.heading}
          frame={copy?.officially_dead_intro ?? OFFICIALLY_DEAD.intro}
          open={openFace}
          onToggle={toggleFace}
        >
          <FaceForm
            idPrefix="face"
            nameLabel="The face the world meets"
            face={face}
            onChange={setFace}
          />
        </IntroductionBlock>
      )}
      {prompts.includes('alter_ego') && (
        <IntroductionBlock
          id="alter_ego"
          title={copy?.alter_ego_heading ?? SECOND_FACE.heading}
          frame={copy?.alter_ego_intro ?? SECOND_FACE.intro}
          open={openAlterEgo}
          onToggle={toggleAlterEgo}
        >
          <FaceForm
            idPrefix="alter-ego"
            nameLabel="The name the other circles know"
            face={alterEgo}
            onChange={setAlterEgo}
          />
        </IntroductionBlock>
      )}

      <h2 className="section-h">
        <HelpWord copyKey="introductions_heading">
          {copy?.introductions_heading ?? 'The Introductions'}
        </HelpWord>
      </h2>
      <p>{copy?.introductions_intro ?? INTRODUCTIONS_INTRO}</p>

      {firstJournalOffered && (
        <IntroductionBlock
          id="first_journal"
          title={`${firstName}'s First Journal`}
          institution={copy?.first_journal_institution ?? FIRST_JOURNAL.institution}
          frame={copy?.first_journal_frame ?? FIRST_JOURNAL.frame}
          open={openIntros.first_journal}
          onToggle={() => toggleIntro('first_journal')}
        >
          {FIRST_JOURNAL.questions.map((question, index) => (
            <Field
              key={question}
              id={`first-journal-${index}`}
              label={copy?.[`first_journal_q${index + 1}`] ?? question}
            >
              <textarea
                id={`first-journal-${index}`}
                rows={3}
                value={intros.first_journal[index] ?? ''}
                onChange={(e) => setIntroAnswer('first_journal', index, e.target.value)}
              />
            </Field>
          ))}
        </IntroductionBlock>
      )}

      <IntroductionBlock
        id="application"
        title={copy?.application_title ?? APPLICATION.title}
        frame={copy?.application_frame ?? APPLICATION.frame}
        open={openIntros.application}
        onToggle={() => toggleIntro('application')}
      >
        {APPLICATION.questions.map((question, index) => (
          <Field
            key={question}
            id={`application-${index}`}
            label={copy?.[`application_q${index + 1}`] ?? question}
          >
            <textarea
              id={`application-${index}`}
              rows={3}
              value={intros.application[index] ?? ''}
              onChange={(e) => setIntroAnswer('application', index, e.target.value)}
            />
          </Field>
        ))}
      </IntroductionBlock>

      <IntroductionBlock
        id="whispers"
        title={copy?.whispers_title ?? WHISPERS.title}
        frame={copy?.whispers_frame ?? WHISPERS.frame}
        open={openIntros.whispers}
        onToggle={() => toggleIntro('whispers')}
      >
        <Field id="whispers-text" label="One rumor per line">
          <textarea
            id="whispers-text"
            rows={4}
            value={intros.whispers}
            onChange={(e) => setIntros((prev) => ({ ...prev, whispers: e.target.value }))}
          />
        </Field>
      </IntroductionBlock>
    </ChapterLeaf>
  );
}

/**
 * One sentence of the grid's legend, its first word in the tone it explains. The word
 * is coloured wherever the sentence comes from, so a reworded copy row keeps its key.
 */
function ToneSentence({ tone, text }: { tone: 'advantage' | 'disadvantage'; text: string }) {
  const [lead, ...rest] = text.trim().split(' ');
  if (!lead) return null;
  return (
    <>
      <span className={tone}>{lead}</span>
      {rest.length > 0 && ` ${rest.join(' ')}`}
    </>
  );
}

interface FaceFormProps {
  idPrefix: string;
  nameLabel: string;
  face: DraftOfficiallyDead;
  onChange: React.Dispatch<React.SetStateAction<DraftOfficiallyDead>>;
}

/** A face's name and its guise texts (#4396, #4856): the door and the second face share it. */
function FaceForm({ idPrefix, nameLabel, face, onChange }: FaceFormProps) {
  return (
    <>
      <Field id={`${idPrefix}-name`} label={nameLabel}>
        <input
          id={`${idPrefix}-name`}
          type="text"
          maxLength={255}
          value={face.face_name}
          onChange={(e) => onChange((prev) => ({ ...prev, face_name: e.target.value }))}
        />
      </Field>
      {FACE_TEXTS.map(({ key, label, rows }) => (
        <Field key={key} id={`${idPrefix}-${key}`} label={label}>
          <textarea
            id={`${idPrefix}-${key}`}
            rows={rows}
            value={face[key]}
            onChange={(e) => onChange((prev) => ({ ...prev, [key]: e.target.value }))}
          />
        </Field>
      ))}
    </>
  );
}

interface IntroductionBlockProps {
  id: string;
  title: string;
  institution?: string;
  frame: string;
  open: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}

/** One Introduction: its title, its frame, and a Skip door that folds the questions away. */
function IntroductionBlock({
  id,
  title,
  institution,
  frame,
  open,
  onToggle,
  children,
}: IntroductionBlockProps) {
  return (
    <section className="introduction" aria-labelledby={`intro-${id}-title`}>
      <div className="entry-act">
        <h3 className="section-h" id={`intro-${id}-title`}>
          <HelpWord>{title}</HelpWord>
          {institution && <small> · {institution}</small>}
        </h3>
        <button type="button" className="btn-small" aria-pressed={!open} onClick={onToggle}>
          {open ? 'Skip' : 'Write it'}
        </button>
      </div>
      <p className="hint">{frame}</p>
      {open && children}
    </section>
  );
}
