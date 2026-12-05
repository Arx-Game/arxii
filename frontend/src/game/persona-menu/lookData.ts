/**
 * What `look` and `glance` send beside their text (#5403): `data.character_look` is the
 * parts of one character as this viewer sees them, and `data.sights` the sights the viewer
 * can cast before looking again. Both are absent for a room or an object.
 */

import type { SoulfrayWarningData } from '@/scenes/actionTypes';

export interface LookBoxLine {
  label: string;
  value: string;
  /** The real value this viewer saw through to; empty when none. */
  real: string;
}

/** One line under Oddities, or one marking. */
export interface LookOddity {
  text: string;
  /** Only this viewer's reveal shows the line. */
  revealed: boolean;
}

export interface CharacterLook {
  box: LookBoxLine[];
  oddities: LookOddity[];
  description: string;
  description_written: boolean;
  health: string;
  status: string;
  allegiance: string;
  wearing: string;
  markings: LookOddity[];
  extras: string[];
  aura: string;
  scars: { eye_line: string; sight_line: string }[];
  perks: { name: string; line: string }[];
}

export interface SightChoice {
  technique_id: number;
  name: string;
  /** The status chips shown once the sight is cast. */
  chips: string[];
}

export function readCharacterLook(
  data: Record<string, unknown> | null | undefined
): CharacterLook | null {
  const look = data?.character_look;
  if (typeof look !== 'object' || look === null) return null;
  return Array.isArray((look as CharacterLook).box) ? (look as CharacterLook) : null;
}

export function readSightChoices(data: Record<string, unknown> | null | undefined): SightChoice[] {
  const sights = data?.sights;
  return Array.isArray(sights) ? (sights as SightChoice[]) : [];
}

/** The warning a refused cast carries when it would cost Soulfray; null for any other result. */
export function readSoulfrayWarning(
  data: Record<string, unknown> | null | undefined
): SoulfrayWarningData | null {
  const warning = data?.soulfray_warning;
  if (typeof warning !== 'object' || warning === null) return null;
  return typeof (warning as SoulfrayWarningData).stage_name === 'string'
    ? (warning as SoulfrayWarningData)
    : null;
}
