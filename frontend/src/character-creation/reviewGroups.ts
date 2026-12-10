/**
 * What Review lists for each stage, and what is left unspent (#5203).
 *
 * Review shows the whole character grouped by the stage that asks for each answer, so a
 * player can check every answer before submitting and open its stage from the group.
 * The names come from the draft and from the whole character the server builds for it
 * (`GET .../drafts/{id}/review/`, the waiting sheet's payload); nothing here looks a name
 * up a second time.
 */
import type { CharacterSheetPayload } from '@/character_sheets/api';
import type { DraftMarking } from './api';
import { AXIS_DISPLAY_NAME } from './components/gift/glimpseParts';
import { MAGIC_SKILL_CATEGORY, STAT_CATEGORIES } from './constants';
import {
  LIFE_STAGE_LABELS,
  resolveFamilyPath,
  Stage,
  type CharacterDraft,
  type SkillPointBudget,
} from './types';
import { capitalize, countNoun, draftFullName, formatHeight } from './utils';

/** One answer: its label and value, `undefined` while the stage has not been answered. */
export interface ReviewRow {
  label: string;
  value?: string;
}

/** Prose the player wrote on a stage, quoted under its group. */
export interface ReviewProse {
  label: string;
  text: string;
}

export interface ReviewGroup {
  stage: Stage;
  rows: ReviewRow[];
  prose: ReviewProse[];
}

/** The parts of the server's whole-character payload Review reads. */
export type ReviewSheet = Pick<
  CharacterSheetPayload,
  | 'identity'
  | 'appearance'
  | 'stats'
  | 'skills'
  | 'magic'
  | 'beats'
  | 'combat_style'
  | 'actor_sheet'
>;

const joined = (names: string[]): string | undefined =>
  names.length > 0 ? names.join(', ') : undefined;

function lineageRows(draft: CharacterDraft, sheet: ReviewSheet | undefined): ReviewRow[] {
  const path = resolveFamilyPath(draft);
  const surname = draft.surname || undefined;
  const rows: ReviewRow[] = [
    path === 'none' ? { label: 'Surname', value: surname } : { label: 'Family', value: surname },
  ];
  const card = sheet?.identity.tarot_card?.name;
  if (path === 'none' || card) {
    const reversed = draft.draft_data.tarot_reversed ? ' (reversed)' : '';
    rows.push({ label: 'Tarot card', value: card ? `${card}${reversed}` : undefined });
  }
  for (const beat of sheet?.beats ?? []) {
    const stage = LIFE_STAGE_LABELS[beat.life_stage];
    rows.push({
      label: stage ? `${stage}: ${beat.name}` : beat.name,
      value: beat.unknown ? 'Unknown' : joined(beat.answers),
    });
  }
  return rows;
}

function giftRows(draft: CharacterDraft, sheet: ReviewSheet | undefined): ReviewRow[] {
  const gift = sheet?.magic?.gifts[0];
  const rows: ReviewRow[] = [
    { label: 'Tradition', value: draft.selected_tradition?.name },
    { label: 'Gift', value: gift?.name },
    { label: 'Techniques', value: joined((gift?.techniques ?? []).map((t) => t.name)) },
    // The resonances picked on the Gift stage; a gift's own list is empty before approval.
    { label: 'Resonances', value: joined((sheet?.magic?.resonances ?? []).map((r) => r.name)) },
  ];
  if (sheet?.combat_style) rows.push({ label: 'Fighting style', value: sheet.combat_style.name });
  for (const skill of sheet?.skills ?? []) {
    if (skill.skill.category === MAGIC_SKILL_CATEGORY && skill.value > 0) {
      rows.push({ label: skill.skill.name, value: String(skill.value) });
    }
  }
  const tags = sheet?.magic?.aura?.glimpse_tags ?? [];
  for (const tag of tags) {
    rows.push({
      label: AXIS_DISPLAY_NAME[tag.axis as keyof typeof AXIS_DISPLAY_NAME] || 'Glimpse',
      value: tag.name,
    });
  }
  return rows;
}

function attributeRows(sheet: ReviewSheet | undefined): ReviewRow[] {
  // The payload's object order is not the stage's; list them as the Attributes stage does.
  const stats: Record<string, number> = sheet?.stats ?? {};
  const order: string[] = STAT_CATEGORIES.flatMap((c) => c.stats);
  const names = [
    ...order.filter((name) => name in stats),
    ...Object.keys(stats).filter((name) => !order.includes(name)),
  ];
  const rows: ReviewRow[] = names.map((name) => ({
    label: capitalize(name),
    value: String(stats[name]),
  }));
  for (const skill of sheet?.skills ?? []) {
    if (skill.skill.category === MAGIC_SKILL_CATEGORY || skill.value <= 0) continue;
    rows.push({ label: skill.skill.name, value: String(skill.value) });
    for (const spec of skill.specializations) {
      if (spec.value > 0)
        rows.push({ label: `${skill.skill.name}: ${spec.name}`, value: String(spec.value) });
    }
  }
  return rows;
}

function appearanceRows(
  draft: CharacterDraft,
  sheet: ReviewSheet | undefined,
  markings: DraftMarking[]
): ReviewRow[] {
  const birthday =
    draft.birthday_month && draft.birthday_day
      ? `${draft.ic_month_names[draft.birthday_month - 1]} ${draft.birthday_day} (${draft.birthday_month}/${draft.birthday_day})`
      : undefined;
  const height = draft.height_inches
    ? [formatHeight(draft.height_inches), draft.height_band?.display_name]
        .filter(Boolean)
        .join(', ')
    : undefined;
  return [
    { label: 'Age', value: draft.age?.toString() },
    { label: 'Birthday', value: birthday },
    { label: 'Height', value: height },
    { label: 'Build', value: draft.build?.display_name },
    ...(sheet?.appearance.form_traits ?? []).map((t) => ({ label: t.trait, value: t.value })),
    ...(markings.length > 0
      ? [{ label: 'Markings', value: joined(markings.map((m) => m.name)) }]
      : []),
    ...(sheet && sheet.appearance.striking_features.length > 0
      ? [
          {
            label: 'Striking features',
            value: sheet.appearance.striking_features
              .map((f) => `${f.feature} (${f.qualities.join(', ')})`)
              .join(', '),
          },
        ]
      : []),
  ];
}

/** Every stage's answers, in the order the stages come, Review itself excluded. */
export function reviewGroups(
  draft: CharacterDraft,
  sheet: ReviewSheet | undefined,
  markings: DraftMarking[],
  copy: Record<string, string> | undefined
): ReviewGroup[] {
  const data = draft.draft_data;
  const prose = (label: string, text: string | undefined): ReviewProse[] =>
    text?.trim() ? [{ label, text }] : [];
  const worship = draft.public_worship?.name;
  const enemy = sheet?.actor_sheet.enemy;
  return [
    {
      stage: Stage.ORIGIN,
      rows: [
        { label: 'Name', value: draftFullName(draft, '') || undefined },
        { label: 'Homeland', value: draft.selected_area?.name },
      ],
      prose: [],
    },
    {
      stage: Stage.HERITAGE,
      rows: [
        { label: 'Beginning', value: draft.selected_beginnings?.name },
        { label: 'Species', value: draft.selected_species?.name },
        { label: 'Gender', value: draft.selected_gender?.display_name },
      ],
      prose: [],
    },
    { stage: Stage.LINEAGE, rows: lineageRows(draft, sheet), prose: [] },
    { stage: Stage.PATH, rows: [{ label: 'Path', value: draft.selected_path?.name }], prose: [] },
    {
      stage: Stage.GIFT,
      rows: giftRows(draft, sheet),
      prose: [
        ...prose('Motif', data.motif_description),
        ...prose(
          copy?.review_glimpse_label ?? 'What your character would speak of themselves',
          data.glimpse_story
        ),
      ],
    },
    { stage: Stage.ATTRIBUTES, rows: attributeRows(sheet), prose: [] },
    {
      stage: Stage.APPEARANCE,
      rows: appearanceRows(draft, sheet, markings),
      prose: prose('Description', data.description),
    },
    {
      stage: Stage.IDENTITY,
      rows: [
        { label: 'Concept', value: data.concept?.trim() || undefined },
        { label: 'Quote', value: data.quote?.trim() || undefined },
        { label: 'Worship', value: worship },
        ...(draft.secret_worship
          ? [{ label: 'Secret worship', value: draft.secret_worship.name }]
          : []),
      ],
      prose: [],
    },
    {
      stage: Stage.FINAL_TOUCHES,
      rows: enemy ? [{ label: 'Enemy', value: enemy.name }] : [],
      prose: prose('Background', data.background),
    },
  ];
}

/**
 * One thing left unspent that the player could still use, and the stage that spends it.
 * CG points are spent on many stages, so they name none.
 */
export interface UnspentItem {
  text: string;
  stage?: Stage;
}

/**
 * Everything left unspent that the player could still use (#5203; owner ruling
 * 2026-12-09: points and picks only, never a blank optional answer). A pool the stage
 * requires to be spent in full is not listed: an unspent one already stops Submit.
 */
export function unspentItems(
  draft: CharacterDraft,
  cgRemaining: number,
  conversionRate: number,
  skillBudget: SkillPointBudget | undefined
): UnspentItem[] {
  const items: UnspentItem[] = [];
  const data = draft.draft_data;
  if (cgRemaining > 0) {
    items.push({
      text: `${countNoun(cgRemaining, 'CG point')}, which become ${cgRemaining * conversionRate} XP when the character is approved`,
    });
  }
  if (draft.career_points_unspent > 0) {
    items.push({
      text: countNoun(draft.career_points_unspent, 'career point'),
      stage: Stage.LINEAGE,
    });
  }
  if (skillBudget) {
    const sum = (values: Record<string, number> | undefined) =>
      Object.values(values ?? {}).reduce((total, value) => total + value, 0);
    const left = skillBudget.total_points - sum(data.skills) - sum(data.specializations);
    if (left > 0) items.push({ text: countNoun(left, 'skill point'), stage: Stage.ATTRIBUTES });
  }
  const picksLeft = draft.starting_technique_picks - (data.selected_technique_ids ?? []).length;
  if (data.selected_gift_id && picksLeft > 0) {
    items.push({ text: countNoun(picksLeft, 'technique pick'), stage: Stage.GIFT });
  }
  const goalPointsUsed = (data.goals ?? []).reduce((total, goal) => total + (goal.points || 0), 0);
  const goalPointsLeft = draft.goal_points.total - goalPointsUsed;
  if (goalPointsLeft > 0) {
    items.push({ text: countNoun(goalPointsLeft, 'goal point'), stage: Stage.FINAL_TOUCHES });
  }
  return items;
}
