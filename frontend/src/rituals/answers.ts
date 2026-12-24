/**
 * Reading the answers off a ritual's form: which fields are asked now, whether they are all
 * answered, and what to send. Shared by the dialogs that begin, answer and perform a ritual.
 */

import type { RitualField } from './types';

export type FieldValues = Record<string, string | number | null>;

/** The id key a reference of each kind carries. */
const REFERENCE_ID_KEYS: Record<string, string> = {
  COVENANT: 'ref_covenant_id',
  COVENANT_ROLE: 'ref_covenant_role_id',
  ORGANIZATION: 'ref_organization_id',
};

const isAnswered = (value: string | number | null | undefined) =>
  value !== null && value !== undefined && String(value).trim() !== '';

/** The fields asked for now: a field with `show_if` only while the other answers match. */
export function askedFields(fields: RitualField[], values: FieldValues): RitualField[] {
  return fields.filter((field) =>
    Object.entries(field.show_if ?? {}).every(
      ([other, wanted]) => String(values[other]) === String(wanted)
    )
  );
}

export function allAnswered(fields: RitualField[], values: FieldValues): boolean {
  return askedFields(fields, values).every(
    (field) => field.required !== true || isAnswered(values[field.name])
  );
}

/**
 * The answers as the server takes them: a field with `emits_reference` becomes a typed
 * reference, any other a plain value. An unanswered field, or one no longer asked, is left out.
 */
export function splitAnswers(fields: RitualField[], values: FieldValues) {
  const kwargs: Record<string, unknown> = {};
  const references: Array<Record<string, unknown>> = [];
  for (const { name, emits_reference: kind } of askedFields(fields, values)) {
    const value = values[name];
    if (!isAnswered(value)) continue;
    if (kind) {
      references.push({ kind, [REFERENCE_ID_KEYS[kind]]: value });
    } else {
      kwargs[name] = value;
    }
  }
  return {
    kwargs: Object.keys(kwargs).length > 0 ? kwargs : undefined,
    references: references.length > 0 ? references : undefined,
  };
}

/**
 * `values` with one answer changed, and every answer that was picked from a list the changed
 * one decides (`depends_on`) cleared.
 */
export function withoutOutdated(
  fields: RitualField[],
  values: FieldValues,
  changed: string[]
): FieldValues {
  const outdated = fields.filter((f) => f.depends_on && changed.includes(f.depends_on));
  return { ...values, ...Object.fromEntries(outdated.map((f) => [f.name, null])) };
}
