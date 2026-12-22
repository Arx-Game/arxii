"""Studying a person or a thing: what can be found, how well it reads, and who notices (#5423).

One act, one roll. A viewer gets one roll against a face or a thing per scene, or per day
where there is no scene (``world.forms.services.looks``). The look, every study and identify
read that same stored roll.

**Findings.** On a person: her aura, scar detail, perks and true nature (a sense reads these
whole, in the look), a hidden condition (a curse, a compulsion, corruption), an enchantment
on something she wears, her identity under a mask, and what she feels, which aura sight reads
in a look (#5617) and Empathy in a study for mood. On a thing: its enchantments and its
credits. Each finding has a kind (``StudyKind``), the sight capability
it needs (or none: plain eyes and skill), how many success levels it is concealed by, and
whether reading it is invasive.

**Reading level.** The stored success level, raised by the viewer's capability for the kind
(``sight_levels``), lowered by the finding's concealment. A finding reads at a level above 0.
A required sight at 0 reads nothing of its kind, whatever the roll. A study that finds
nothing reads the same as one that fails.

**Noticing.** An ordinary look at a description alerts nobody. When the look's one roll is
first made and it sees through something or a sense reads something, the target may notice
(``target_may_notice``). An invasive study gets one more notice roll the first time each
finding is studied this scene, which the room remembers in memory
(``Room.line_cooldowns``); ``discreet`` asks that roll at Hard, and the ``study`` lever
targets ease or harden it. Benign study (mood, credits, an item nobody wears)
never sets off a notice roll.

Findings never leave the server with an id or a name in them: the client gets a kind, a
category line and an opaque handle (``FindingLine``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import random
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.conditions.constants import SIGHT_CAPABILITY_NAMES
from world.conditions.sight import is_up, sight_levels, sight_values
from world.conditions.types import SightValues
from world.forms.constants import StudyKind
from world.forms.services.looks import (
    LookKey,
    drawn_reveal,
    face_roll_once,
    item_look_key,
    look_key,
    roll_once,
    sees_everything,
    target_may_notice,
)
from world.forms.types import NOTHING_REVEALED, AppearanceReveal, FindingLine, StudyResult
from world.magic.types.aura_picture import AuraReading
from world.magic.types.sight import SightRead, SightScarLine
from world.scenes.action_constants import DifficultyChoice

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.character_sheets.types import PronounsData
    from world.combat.models import CombatParticipant, CombatRoundAction
    from world.conditions.models import ConditionInstance, ConditionTemplate
    from world.forms.models import LookResult
    from world.forms.services.appearance import FaceRead
    from world.items.models import ItemInstance

#: A finding reads at a reading level above this (a success).
READS_ABOVE = 0

# Player-facing wording ruled by the owner on PR #5508 (2026-12-12); pronouns follow the target.
#: The category line for a hidden curse, compulsion or corruption on a person.
HIDDEN_CONDITION_LINE = "There's something strange about {object}."
#: The category line for an enchantment on something a person wears.
ENCHANTMENT_LINE = "{subject} {wears} an enchanted item."
#: What a study that found nothing, or failed, tells the studier.
NOTHING_COMES_CLEAR = "You see nothing more."
#: What the studier reads on telling the target of a compulsion she found; the target gets
#: no line (she becomes aware of it).
TOLD_THEM_LINE = "You tell {name} what you see."
#: The studier's answer when she has no Empathy to read a mood with.
NO_EMPATHY_LINE = "You lack the empathy to read others."
#: The answer for an identity study at a face that wears no mask, and at her own face.
NO_MASK_LINE = "They wear no mask."
OWN_FACE_LINE = "You wear no mask."
SETTLED_MOOD_LINE = "You sense nothing special."
#: A threat read outside a fight: the face's name and the band ``consider`` reports.
THREAT_LINE = "{name} is {band}."

#: What the target of an invasive study privately reads on noticing it, by kind.
_NOTICED_LINES = {
    StudyKind.IDENTITY: "{name} studies your face.",
    StudyKind.HIDDEN_CONDITION: "{name} studies you.",
    StudyKind.ENCHANTMENT: "{name} studies your attire.",
}

#: The specialization a mood study needs (#2994). Content: an unauthored one gates mood off.
MOOD_SPECIALIZATION_NAME = "Empathy"

#: Named questions a study asks of a person or a thing, as the client and telnet send them.
PERSON_PURPOSES = (StudyKind.IDENTITY, StudyKind.MOOD, StudyKind.THREAT)
ITEM_PURPOSES = (StudyKind.CREDITS, StudyKind.ENCHANTMENT)

#: The level a thing nobody holds is read at: difficulty never scales to the roller.
_UNHELD_ITEM_LEVEL = 1


@dataclass(frozen=True)
class Finding:
    """One thing a viewer could find on a face or a thing. Server side only."""

    kind: str
    #: Names it to the server ("condition:12"); hashed into the client's handle.
    key: str
    #: The capability that must be above 0 to read it, or None for plain eyes and skill.
    required: str | None
    invasive: bool
    #: The category line a look or a general study shows; blank for whole readings.
    line: str = ""
    instance: ConditionInstance | None = None
    template: ConditionTemplate | None = None
    #: Concealment in success levels, read only when the reading is needed.
    concealment: Callable[[], int] = lambda: 0


def handle_for(result: LookResult, key: str) -> str:
    """The opaque handle the client names a finding by: stable for one stored roll."""
    return hashlib.sha256(f"{result.pk}:{key}".encode()).hexdigest()[:16]


def capability_level(sheet: CharacterSheet, sight: SightValues, name: str | None) -> Decimal:
    """The viewer's level on the capability ``name`` (a sight from ``sight``, any other read
    whole); 0 when it is not authored."""
    if name is None:
        return Decimal(0)
    if name in SIGHT_CAPABILITY_NAMES:
        return sight.value(name)
    from world.conditions.models import CapabilityType  # noqa: PLC0415
    from world.conditions.services import get_effective_capability_level  # noqa: PLC0415

    capability = CapabilityType.objects.filter(name=name).first()
    return Decimal(0) if capability is None else get_effective_capability_level(sheet, capability)


def findable(sheet: CharacterSheet, sight: SightValues, finding: Finding) -> bool:
    """A finding with no required capability is open to anyone; one that needs a capability
    is closed to a viewer at 0 (rule 16: a sight at 0 reads nothing of its kind)."""
    return finding.required is None or capability_level(sheet, sight, finding.required) > 0


def reading_level(
    result: LookResult, sheet: CharacterSheet, sight: SightValues, finding: Finding
) -> int:
    """The stored roll, raised by the viewer's capability for the finding, less its
    concealment."""
    raised = sight_levels(capability_level(sheet, sight, finding.required))
    return result.success_level + raised - finding.concealment()


def reads(result: LookResult, sheet: CharacterSheet, sight: SightValues, finding: Finding) -> bool:
    """Whether the viewer reads ``finding`` on the stored roll ``result``."""
    return findable(sheet, sight, finding) and (
        reading_level(result, sheet, sight, finding) > READS_ABOVE
    )


# --- Concealment ------------------------------------------------------------------------------


def condition_concealment(instance: ConditionInstance) -> int:
    """How many success levels a hidden condition is concealed by (#5423).

    Its subtlety (tenths of a level, ``subtlety_tenths``), plus how far its caster's
    opposition on the condition's detection check sits above Normal at the bearer's level,
    read as levels by ``difficulty_level_for_points``. A hold nobody else cast has only its
    subtlety. PLACEHOLDER rule for tuning.
    """
    from world.checks.services import difficulty_level_for_points  # noqa: PLC0415
    from world.conditions.services import caster_opposition  # noqa: PLC0415
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )

    template = instance.condition
    levels = template.subtlety_tenths // 10
    caster = instance.source_character
    check_type = template.break_free_check_type or template.resist_check_type
    if caster is None or check_type is None or caster.pk == instance.target_id:
        return levels
    points = caster_opposition(instance, check_type)
    above = difficulty_level_for_points(points) - get_character_path_level(instance.target)
    return levels + max(0, above)


# --- Person findings --------------------------------------------------------------------------


def _hidden_kind(instance: ConditionInstance) -> str | None:
    """The kind of hidden thing ``instance`` is on its bearer, or None when it is not hidden."""
    template = instance.condition
    if template.is_visible_to_others:
        return None
    if instance.source_item_id is not None:
        return StudyKind.ENCHANTMENT
    category = template.category
    if (
        category.alters_behavior
        or category.revealed_by_id is not None
        or template.corruption_resonance_id is not None
    ):
        return StudyKind.HIDDEN_CONDITION
    return None


#: The subject pronoun that takes a plural verb ("they wear").
_PLURAL_SUBJECT = "they"


def _verb_for(subject: str) -> str:
    return "wear" if subject.strip().lower() == _PLURAL_SUBJECT else "wears"


def hidden_findings(target_sheet: CharacterSheet, pronouns: PronounsData) -> list[Finding]:
    """The hidden conditions and worn enchantments on ``target_sheet`` now, oldest first."""
    now = timezone.now()
    findings: list[Finding] = []
    instances = sorted(target_sheet.character.conditions.current(), key=lambda i: i.pk)
    for instance in instances:
        if not is_up(instance, now):
            continue
        kind = _hidden_kind(instance)
        if kind is None:
            continue
        revealed_by = instance.condition.category.revealed_by
        if kind == StudyKind.ENCHANTMENT:
            line = ENCHANTMENT_LINE.format(
                subject=pronouns["subject"].capitalize(), wears=_verb_for(pronouns["subject"])
            )
            key = f"enchantment:{instance.pk}"
        else:
            line = HIDDEN_CONDITION_LINE.format(object=pronouns["object"])
            key = f"condition:{instance.pk}"
        findings.append(
            Finding(
                kind=kind,
                key=key,
                required=revealed_by.name if revealed_by is not None else None,
                invasive=True,
                line=line,
                instance=instance,
                template=instance.condition,
                concealment=lambda instance=instance: condition_concealment(instance),
            )
        )
    return findings


# --- The look ---------------------------------------------------------------------------------


def _shown_name(face: FaceRead) -> str:
    """The name of the face shown, or the character's own where there is none."""
    return face.persona.name if face.persona is not None else face.sheet.character.key


def _aura_reading(viewer_sheet: CharacterSheet, face: FaceRead) -> AuraReading | None:
    """What aura sight reads of ``face``: how much of her aura is each affinity, the picture of
    the aura with every resonance named, and what she feels and how deeply (#5617, #5642).
    None when there is nothing to read, so the look does not roll for it.

    The picture shows what is kindled now and how far Soulfray has gone; giving that away is
    the point (owner ruling 2026-12-22). A mask hides none of it, an aura veil all of it. Her
    own look leaves the feelings out, because ``feel`` lists them with her reasons."""
    from world.magic.services.aura_picture import aura_picture  # noqa: PLC0415
    from world.magic.services.drift import aura_in_words  # noqa: PLC0415
    from world.magic.services.moods import sensed_feeling_lines  # noqa: PLC0415

    words = aura_in_words(face.sheet.aura_or_none)
    feelings: list[str] = []
    if viewer_sheet.pk != face.sheet.pk:
        feelings = sensed_feeling_lines(face.sheet, _shown_name(face))
    picture = aura_picture(face.sheet, live=True)
    if not (words or feelings or picture):
        return None
    return AuraReading(
        words=f"{words}." if words else "", feelings=tuple(feelings), picture=picture
    )


def _scar_lines(face: FaceRead, reveal: AppearanceReveal) -> list[SightScarLine]:
    return [
        SightScarLine(eye_line=mark.eye_line, sight_line=mark.sight_line)
        for mark in face.scar_marks
        if not mark.kept_from(reveal) and (mark.eye_line or mark.sight_line)
    ]


def _perk_lines(face: FaceRead) -> list:
    from world.magic.services.perks import shown_perk_text  # noqa: PLC0415

    persona = face.persona
    if persona is None:
        return []
    return shown_perk_text(persona, persona.name, pronouns=face.pronouns).sight_lines


def _everything_read(viewer_sheet: CharacterSheet, sight: SightValues, face: FaceRead) -> SightRead:
    """Her own look, or staff's: every detail, and every sense she has up reads whole."""
    from world.forms.services.looks import SEES_EVERYTHING  # noqa: PLC0415

    return SightRead(
        reveal=SEES_EVERYTHING,
        aura=_aura_reading(viewer_sheet, face) if sight.aura_sight > 0 else None,
        scars=_scar_lines(face, SEES_EVERYTHING) if sight.scar_sight > 0 else [],
        perks=_perk_lines(face) if sight.perk_sight > 0 else [],
    )


def _findable_hidden(
    viewer_sheet: CharacterSheet, sight: SightValues, face: FaceRead
) -> list[Finding]:
    """The hidden things on ``face`` that a sense the viewer has up could read."""
    if not sight.senses:
        return []
    return [
        f for f in hidden_findings(face.sheet, face.pronouns) if findable(viewer_sheet, sight, f)
    ]


def _aura_past_veil(
    aura: AuraReading | None, level: int, sight: SightValues, target_sheet: CharacterSheet
) -> AuraReading | None:
    """The aura reading if the roll and aura sight beat the target's aura veil, else None."""
    if aura is None:
        return None
    veil = sight_levels(sight_values(target_sheet).aura_veil)
    return aura if level + sight_levels(sight.aura_sight) - veil > READS_ABOVE else None


def _scars_up(face: FaceRead, sight: SightValues) -> bool:
    """Whether scar sight is up and ``face`` has a scar with a line for it."""
    return sight.scar_sight > 0 and any(m.eye_line or m.sight_line for m in face.scar_marks)


def _scars_and_perks(
    face: FaceRead,
    reveal: AppearanceReveal,
    level: int,
    sight: SightValues,
    perks: list,
) -> tuple[list[SightScarLine], list]:
    """The scar lines and perk lines the roll, raised by each sight, reads."""
    scars = (
        _scar_lines(face, reveal)
        if _scars_up(face, sight) and level + sight_levels(sight.scar_sight) > READS_ABOVE
        else []
    )
    if level + sight_levels(sight.perk_sight) <= READS_ABOVE:
        perks = []
    return scars, perks


def read_look(viewer_sheet: CharacterSheet, face: FaceRead) -> SightRead:
    """What a look the player chose shows of ``face``, and what her senses read (#5423).

    Rolls once, the first time anything here needs a roll: a detail the face hides, or
    something a sense she has up could read (an aura with something in it, a feeling, a scar
    with a line, a perk she shows, a hidden thing on her). With nothing to read there is no roll
    and no row. True sight raises the roll for the hidden details; each other sense raises
    it for its own reading, and the target's aura veil lowers the aura's. When the roll is
    made here and it shows anything, the target may notice (rule 29, 29a).
    """
    target_sheet = face.sheet
    sight = sight_values(viewer_sheet)
    if sees_everything(viewer_sheet, target_sheet):
        return _everything_read(viewer_sheet, sight, face)
    if face.persona is None:
        return SightRead(reveal=NOTHING_REVEALED)

    revealable = face.revealable_keys
    aura = _aura_reading(viewer_sheet, face) if sight.aura_sight > 0 else None
    perks = _perk_lines(face) if sight.perk_sight > 0 else []
    hidden = _findable_hidden(viewer_sheet, sight, face)
    if not (revealable or aura or _scars_up(face, sight) or perks or hidden):
        return SightRead(reveal=NOTHING_REVEALED)

    key = look_key(viewer_sheet, target_sheet)
    result, created = face_roll_once(key, target_sheet) if key is not None else (None, False)
    if key is None or result is None:
        return SightRead(reveal=NOTHING_REVEALED)

    level = result.success_level
    reveal = (
        drawn_reveal(result, revealable, level + sight_levels(sight.true_sight))
        if revealable
        else NOTHING_REVEALED
    )
    aura = _aura_past_veil(aura, level, sight, target_sheet)
    scars, perks = _scars_and_perks(face, reveal, level, sight, perks)
    findings = [
        FindingLine(kind=f.kind, handle=handle_for(result, f.key), text=f.line)
        for f in hidden
        if reads(result, viewer_sheet, sight, f)
    ]
    if created and (reveal.keys or aura or scars or perks or findings):
        target_may_notice(key, target_sheet)
    return SightRead(reveal=reveal, aura=aura, scars=scars, perks=perks, findings=findings)


# --- Studying a person ------------------------------------------------------------------------


def _first_study(viewer_sheet: CharacterSheet, result: LookResult, key: str) -> bool:
    """Record that ``key`` was studied on ``result``; True the first time this scene.

    The record is the viewer's room's, in memory (``Room.line_cooldowns``, owner ruling on
    PR #5508): a restart, or the scene finishing, forgets it. A viewer in no room studies
    for the first time every time.
    """
    from world.narrative.line_cooldowns import (  # noqa: PLC0415
        STUDIED_FINDING_MINUTES,
        studied_finding_key,
    )

    room = viewer_sheet.character.location
    if room is None or not hasattr(room, "line_cooldowns"):
        return True
    record = room.line_cooldowns
    studied = studied_finding_key(result.pk, key)
    now = timezone.now()
    if record.is_waiting(studied, now):
        return False
    record.start(studied, now, STUDIED_FINDING_MINUTES)
    return True


def _notice_study(
    key: LookKey,
    target_sheet: CharacterSheet,
    *,
    kind: str,
    discreet: bool,
) -> None:
    """The target's roll to notice an invasive study (rule 28). Harder when discreet."""
    from world.mechanics.constants import (  # noqa: PLC0415
        STUDY_CATEGORY_NAME,
        STUDY_DISCREET_TARGET_NAME,
        STUDY_SENSE_TARGET_NAME,
    )
    from world.mechanics.levers import lever_total  # noqa: PLC0415

    ease = lever_total(target_sheet, STUDY_CATEGORY_NAME, STUDY_SENSE_TARGET_NAME) - lever_total(
        key.viewer, STUDY_CATEGORY_NAME, STUDY_DISCREET_TARGET_NAME
    )
    line = _NOTICED_LINES.get(kind, _NOTICED_LINES[StudyKind.HIDDEN_CONDITION])
    target_may_notice(
        key,
        target_sheet,
        line=line,
        word=DifficultyChoice.HARD if discreet else DifficultyChoice.NORMAL,
        ease=ease,
    )


def _filled_sight_text(template: ConditionTemplate, face: FaceRead) -> str:
    from world.magic.services.sight_reading import filled_line  # noqa: PLC0415

    persona = face.persona
    name = persona.name if persona is not None else ""
    return filled_line(template.sight_text, name, lambda: face.pronouns)


def _finding_answer(finding: Finding, face: FaceRead) -> str:
    """What a successful study of a hidden condition or an enchantment reads."""
    template = finding.template
    if template is None:
        return NOTHING_COMES_CLEAR
    return _filled_sight_text(template, face) or template.name


def _tell_target(finding: Finding) -> bool:
    """Make the bearer aware of a behaviour-altering condition the study found (#2706)."""
    instance = finding.instance
    if instance is None or not instance.condition.category.alters_behavior:
        return False
    if not instance.is_aware:
        instance.is_aware = True
        instance.save(update_fields=["is_aware"])
    return True


def study_person(  # noqa: PLR0913 - one entry point for every study of a person
    viewer_sheet: CharacterSheet,
    target_sheet: CharacterSheet,
    *,
    purpose: str = "",
    guess: str | None = None,
    discreet: bool = False,
    tell: bool = False,
) -> StudyResult:
    """Study ``target_sheet`` for ``purpose`` (#5423).

    ``purpose`` is blank for a general study, which lists the category of each hidden thing
    the viewer can find, by plain eyes or her senses; ``identity`` or ``mood`` for a named
    question; or a finding's handle from a look or a general study. The caller has
    established that the viewer can see the target.
    """
    from world.covenants.perks.constants import Situation  # noqa: PLC0415
    from world.forms.services.appearance import FaceRead  # noqa: PLC0415
    from world.magic.services.kindling_moments import kindle_situation  # noqa: PLC0415

    face = FaceRead(target_sheet)
    if purpose in PERSON_PURPOSES:
        return _named_question(
            viewer_sheet, target_sheet, face, purpose=purpose, guess=guess, discreet=discreet
        )

    key = look_key(viewer_sheet, target_sheet)
    if key is None:
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    sight = sight_values(viewer_sheet)
    hidden = [
        f for f in hidden_findings(target_sheet, face.pronouns) if findable(viewer_sheet, sight, f)
    ]
    result, created = face_roll_once(key, target_sheet)
    if result is None:
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)

    if not purpose:
        lines = [
            FindingLine(kind=f.kind, handle=handle_for(result, f.key), text=f.line)
            for f in hidden
            if reads(result, viewer_sheet, sight, f)
        ]
        return _listed(key, target_sheet, lines, first_roll=created)

    finding = _named_finding(result, viewer_sheet, sight, hidden, purpose)
    if finding is None:
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    if _first_study(viewer_sheet, result, finding.key) and finding.invasive:
        _notice_study(key, target_sheet, kind=finding.kind, discreet=discreet)
    if not reads(result, viewer_sheet, sight, finding):
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    # Only the first read of a hidden condition in a scene kindles the viewer (#5618). A study
    # that read nothing does not use it up.
    if finding.kind == StudyKind.HIDDEN_CONDITION and _first_study(
        viewer_sheet, result, f"read:{finding.key}"
    ):
        kindle_situation([viewer_sheet], Situation.HIDDEN_CONDITION_FOUND)
    message = _finding_answer(finding, face)
    if tell and _tell_target(finding):
        message = f"{message}\n{TOLD_THEM_LINE.format(name=_shown_name(face))}"
    return StudyResult(success=True, message=message)


def _named_question(  # noqa: PLR0913 - the named questions share study_person's arguments
    viewer_sheet: CharacterSheet,
    target_sheet: CharacterSheet,
    face: FaceRead,
    *,
    purpose: str,
    guess: str | None,
    discreet: bool,
) -> StudyResult:
    """Identity, mood or threat: the questions a study asks by name."""
    if purpose == StudyKind.IDENTITY:
        return _study_identity(viewer_sheet, target_sheet, guess=guess, discreet=discreet)
    if purpose == StudyKind.MOOD:
        return _study_mood(viewer_sheet, target_sheet, face)
    return _study_threat(viewer_sheet, target_sheet, face)


def _listed(
    key: LookKey, target_sheet: CharacterSheet, lines: list[FindingLine], *, first_roll: bool
) -> StudyResult:
    """A general study's answer: the category line of each thing found, numbered as a look
    numbers them. The roll made here and finding something may be noticed, as a look's is."""
    if not lines:
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    if first_roll:
        target_may_notice(key, target_sheet)
    numbered = [f"{number}. {line.text}" for number, line in enumerate(lines, start=1)]
    return StudyResult(success=True, message="\n".join(numbered), findings=lines)


def _named_finding(
    result: LookResult,
    viewer_sheet: CharacterSheet,
    sight: SightValues,
    hidden: list[Finding],
    purpose: str,
) -> Finding | None:
    """The finding ``purpose`` names: its handle (the web), its number among the lines the
    viewer reads (telnet, ``study <name> for 2``), or the name of the worn piece an
    enchantment is on (telnet, ``study <name> for charm``)."""
    by_handle = next((f for f in hidden if handle_for(result, f.key) == purpose), None)
    if by_handle is not None:
        return by_handle
    readable = [f for f in hidden if reads(result, viewer_sheet, sight, f)]
    text = purpose.strip().lower()
    if text.isdigit():
        index = int(text) - 1
        return readable[index] if 0 <= index < len(readable) else None
    for finding in hidden:
        item = finding.instance.source_item if finding.instance is not None else None
        if item is not None and text and text in item.display_name.lower():
            return finding
    return None


def _study_identity(
    viewer_sheet: CharacterSheet,
    target_sheet: CharacterSheet,
    *,
    guess: str | None,
    discreet: bool,
) -> StudyResult:
    """Who is under the face (#1107): Identify, as a purpose of study, on the one roll.

    A name put to the face kindles the viewer, true or false (#5618). It cannot kindle her for
    the same face twice: a true name is known from then on, and a false one is not given again.
    """
    from world.covenants.perks.constants import Situation  # noqa: PLC0415
    from world.forms.services.identification import (  # noqa: PLC0415
        attempt_identification,
        is_masked_from,
    )
    from world.forms.types import IdentificationOutcome  # noqa: PLC0415
    from world.magic.services.kindling_moments import kindle_situation  # noqa: PLC0415

    if not is_masked_from(viewer_sheet, target_sheet):
        return StudyResult(success=False, message=NO_MASK_LINE)
    key = look_key(viewer_sheet, target_sheet)
    if key is None:
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    result, _created = face_roll_once(key, target_sheet)
    first = result is not None and _first_study(viewer_sheet, result, f"identity:{key.persona.pk}")
    # A true name and a false one read and kindle alike (#5618).
    named = (IdentificationOutcome.SUCCESS, IdentificationOutcome.BOTCH_FAKE_ID)
    with transaction.atomic():
        outcome = attempt_identification(
            viewer_sheet.character, target_sheet.character, guess_name=guess, first_study=first
        )
        if outcome.outcome in named:
            kindle_situation([viewer_sheet], Situation.MASKED_FACE_NAMED)
    if first:
        _notice_study(key, target_sheet, kind=StudyKind.IDENTITY, discreet=discreet)
    # A false name carries the flag a true one does: the web client shows a false flag as an
    # error, which would tell the player the name is wrong (#5618).
    return StudyResult(success=outcome.outcome in named, message=outcome.player_message)


def _empathy_level(value: int) -> Decimal:
    """An Empathy specialization value as a level on the check curve: its skill points, read
    on the CHECK rows (a specialization scales like a skill)."""
    from world.checks.levels import points_to_level  # noqa: PLC0415
    from world.traits.models import PointConversionRange, TraitType  # noqa: PLC0415

    return points_to_level(PointConversionRange.calculate_points(TraitType.SKILL, value))


def _empathy_value(viewer_sheet: CharacterSheet) -> int:
    from world.skills.models import CharacterSpecializationValue  # noqa: PLC0415

    row = (
        CharacterSpecializationValue.objects.filter(
            character=viewer_sheet,
            specialization__name__iexact=MOOD_SPECIALIZATION_NAME,
            value__gte=1,
        )
        .order_by("-value")
        .first()
    )
    return row.value if row is not None else 0


def can_read_mood(viewer_sheet: CharacterSheet) -> bool:
    """Whether the viewer holds the Empathy specialization mood needs (#2994)."""
    return _empathy_value(viewer_sheet) > 0


def _study_mood(
    viewer_sheet: CharacterSheet, target_sheet: CharacterSheet, face: FaceRead
) -> StudyResult:
    """What the target feels and how deeply (#2994, #5617): benign, read on the one roll,
    raised by Empathy."""
    empathy = _empathy_value(viewer_sheet)
    if empathy <= 0:
        return StudyResult(success=False, message=NO_EMPATHY_LINE)
    key = look_key(viewer_sheet, target_sheet)
    if key is None:
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    result, _created = face_roll_once(key, target_sheet)
    if (
        result is None
        or result.success_level + sight_levels(_empathy_level(empathy)) <= READS_ABOVE
    ):
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    from world.magic.services.moods import sensed_feeling_lines  # noqa: PLC0415

    # Every feeling she carries, deepest first (#5614).
    lines = sensed_feeling_lines(target_sheet, _shown_name(face))
    return StudyResult(success=True, message="\n".join(lines) or SETTLED_MOOD_LINE)


def _fight_reading(viewer_sheet: CharacterSheet, target_sheet: CharacterSheet) -> str | None:
    """``consider_opponent``'s reading when the viewer fights the target as an opponent."""
    from world.combat.consider import consider_opponent  # noqa: PLC0415
    from world.combat.models import CombatOpponent, CombatParticipant  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    participant = (
        CombatParticipant.objects.filter(character_sheet=viewer_sheet)
        .exclude(encounter__status=RoundStatus.COMPLETED)
        .select_related("encounter")
        .order_by("-pk")
        .first()
    )
    if participant is None:
        return None
    opponent = CombatOpponent.objects.filter(
        encounter_id=participant.encounter_id, persona__character_sheet=target_sheet
    ).first()
    if opponent is None:
        return None
    return consider_opponent(participant, opponent).prose


def _study_threat(
    viewer_sheet: CharacterSheet, target_sheet: CharacterSheet, face: FaceRead
) -> StudyResult:
    """How dangerous the target is next to the viewer (#2716, #5423), benign and unnoticed.

    In a fight on an opponent it is ``consider_opponent``'s reading. Anywhere else it reads the
    look's one roll through consider's own bands: the gap between the two characters' levels,
    and a failed roll reports a confidently wrong band, the same wrong band each time the
    roll is read. Fine bands need an assessing covenant role and a face the viewer is cleared
    to see under; a mask she has not seen through reads in the coarse bands only.
    """
    from world.combat.consider import (  # noqa: PLC0415
        _has_engaged_assessment_role,
        band_prose,
        read_band,
    )
    from world.forms.services.identification import sees_real_face  # noqa: PLC0415
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )

    in_fight = _fight_reading(viewer_sheet, target_sheet)
    if in_fight is not None:
        return StudyResult(success=True, message=in_fight)
    key = look_key(viewer_sheet, target_sheet)
    if key is None:
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    result, _created = face_roll_once(key, target_sheet)
    if result is None:
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    fine = _has_engaged_assessment_role(viewer_sheet) and sees_real_face(viewer_sheet, target_sheet)
    gap = get_character_path_level(target_sheet.character) - get_character_path_level(
        viewer_sheet.character
    )
    _true, reported = read_band(
        gap,
        result.success_level,
        viewer_sheet,
        fine=fine,
        chooser=random.Random(result.pk).choice,  # noqa: S311 - a story pick, not security
    )
    band = band_prose(reported, fine=fine)
    return StudyResult(success=True, message=THREAT_LINE.format(name=_shown_name(face), band=band))


# --- Studying a thing -------------------------------------------------------------------------


def _item_wearer_sheet(item: ItemInstance) -> CharacterSheet | None:
    """The character wearing or carrying ``item``, or None when nobody holds it."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    game_object = item.game_object
    holder = game_object.db_location if game_object is not None else None
    if holder is None:
        return None
    try:
        return holder.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


def _is_worn(item: ItemInstance) -> bool:
    return item.equipped_slots.exists()


def item_findings(item: ItemInstance, viewer_sheet: CharacterSheet) -> list[Finding]:
    """What a study can find on ``item``: each enchantment it gives its wearer, and its
    credits when the viewer is not one of the people they name."""
    from world.items.services.crafted_display import credit_sentences, is_credited  # noqa: PLC0415

    wearer = _item_wearer_sheet(item)
    invasive = wearer is not None and wearer.pk != viewer_sheet.pk and _is_worn(item)
    findings = []
    for row in item.worn_conditions.select_related("condition__category__revealed_by"):
        template = row.condition
        revealed_by = template.category.revealed_by
        findings.append(
            Finding(
                kind=StudyKind.ENCHANTMENT,
                key=f"item-enchantment:{row.pk}",
                required=revealed_by.name if revealed_by is not None else None,
                invasive=invasive,
                template=template,
                concealment=lambda template=template: template.subtlety_tenths // 10,
            )
        )
    if credit_sentences(item) and not is_credited(item, viewer_sheet):
        findings.append(
            Finding(kind=StudyKind.CREDITS, key="credits", required=None, invasive=False)
        )
    return findings


def _item_level(item: ItemInstance) -> int:
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )

    wearer = _item_wearer_sheet(item)
    return _UNHELD_ITEM_LEVEL if wearer is None else get_character_path_level(wearer.character)


def _item_answer(item: ItemInstance, finding: Finding) -> str:
    """What a successful study of one finding on ``item`` reads: credits or an enchantment."""
    from world.items.services.crafted_display import credit_sentences  # noqa: PLC0415

    if finding.kind == StudyKind.CREDITS:
        return " ".join(credit_sentences(item))
    if finding.template is None:
        return ""
    return finding.template.sight_text.strip() or finding.template.name


def study_item(
    viewer_sheet: CharacterSheet,
    item: ItemInstance,
    *,
    purpose: str = "",
    discreet: bool = False,
) -> StudyResult:
    """Study ``item`` for its credits, its enchantments, or both when ``purpose`` is blank.

    The caller has established that the viewer can see the item. An enchantment on a piece
    someone else is wearing is invasive: its wearer may notice, once per scene.
    """
    sight = sight_values(viewer_sheet)
    wanted = [
        f
        for f in item_findings(item, viewer_sheet)
        if (not purpose or f.kind == purpose) and findable(viewer_sheet, sight, f)
    ]
    if not wanted:
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    key = item_look_key(viewer_sheet, item)
    result, _created = roll_once(key, level=_item_level(item))
    if result is None:
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    wearer = _item_wearer_sheet(item)
    answers = []
    for finding in wanted:
        first = _first_study(viewer_sheet, result, finding.key)
        if first and finding.invasive and wearer is not None:
            _notice_wearer(viewer_sheet, wearer, discreet=discreet)
        if not reads(result, viewer_sheet, sight, finding):
            continue
        answer = _item_answer(item, finding)
        if answer:
            answers.append(answer)
    if not answers:
        return StudyResult(success=False, message=NOTHING_COMES_CLEAR)
    return StudyResult(success=True, message="\n".join(answers))


def _notice_wearer(viewer_sheet: CharacterSheet, wearer: CharacterSheet, *, discreet: bool) -> None:
    """The wearer's roll to notice a study of an enchantment on something she wears."""
    key = look_key(viewer_sheet, wearer)
    if key is None:
        return
    _notice_study(key, wearer, kind=StudyKind.ENCHANTMENT, discreet=discreet)


# --- A study made with a sight, in a fight -----------------------------------------------------


def study_after_cast(participant: CombatParticipant, action: CombatRoundAction) -> None:
    """Run the study a caster made with the sight her round just resolved (#5423).

    Called by round resolution right after the caster's main action, so a study made with a
    sight in a fight takes one round, as it does out of one. The answer goes to the caster
    alone. A study whose target has gone reads like a look at someone who is not here.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    from actions.constants import CANNOT_SEE_THEM_MESSAGE  # noqa: PLC0415
    from actions.definitions.perception import look_target_visible  # noqa: PLC0415
    from actions.errors import TARGET_UNAVAILABLE_MESSAGE  # noqa: PLC0415
    from actions.prerequisites import resolve_actor_sheet  # noqa: PLC0415
    from world.items.models import ItemInstance  # noqa: PLC0415

    room = participant.encounter.room
    if room is None:
        return
    sheet = participant.character_sheet
    study = room.studies_after_cast.take(sheet.pk, action.focused_action_id)
    if study is None:
        return
    caster = sheet.character
    if study.item_pk is not None:
        item = ItemInstance.objects.filter(pk=study.item_pk).first()
        outcome = (
            study_item(sheet, item, purpose=study.purpose, discreet=study.discreet)
            if item is not None
            else StudyResult(success=False, message=TARGET_UNAVAILABLE_MESSAGE)
        )
    else:
        target = ObjectDB.objects.filter(pk=study.target_pk).first()
        target_sheet = resolve_actor_sheet(target) if target is not None else None
        if target_sheet is None or not look_target_visible(caster, target):
            outcome = StudyResult(success=False, message=CANNOT_SEE_THEM_MESSAGE)
        else:
            outcome = study_person(
                sheet,
                target_sheet,
                purpose=study.purpose,
                guess=study.guess,
                discreet=study.discreet,
                tell=study.tell,
            )
    caster.msg(outcome.message)
