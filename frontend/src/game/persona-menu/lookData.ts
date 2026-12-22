/**
 * What `look` and `glance` send beside their text (#5403): `data.character_look` is the
 * parts of one character as this viewer sees them, `data.sights` the sight techniques the
 * viewer can cast and study with, and `data.findings` the hidden things a sense caught
 * (#5423). All are absent for a room or an object.
 */

import type { AuraPicture } from '@/magic/auraPicture';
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

/** An aura as a look read it. */
export interface AuraReading {
  /** How the aura splits between the affinities. */
  words: string;
  /** Null for a character with no resonance in their aura. */
  picture: AuraPicture | null;
  /** What they feel, and how deeply, one line each. */
  feelings: string[];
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
  /** What aura sight read (#5642); null when it read nothing. */
  aura: AuraReading | null;
  scars: { eye_line: string; sight_line: string }[];
  perks: { name: string; line: string }[];
  /** The category line of each hidden thing a sense caught, in the order a study numbers them. */
  findings?: string[];
}

/** One thing a look or a study found: its kind, its line, and the handle a study names it by. */
export interface FindingLine {
  kind: string;
  /** Opaque: names the finding to the server, and nothing else. */
  handle: string;
  text: string;
}

/** What one study asks: a purpose (a named question or a finding's handle), and a sight
 * technique to cast first. Neither is a general study. */
export interface StudyChoice {
  purpose?: string;
  technique_id?: number;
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

export function readFindings(data: Record<string, unknown> | null | undefined): FindingLine[] {
  const findings = data?.findings;
  return Array.isArray(findings) ? (findings as FindingLine[]) : [];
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
