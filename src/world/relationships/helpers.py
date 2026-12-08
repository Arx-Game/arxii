"""Helper functions for the relationships system."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona


def get_relationship_tier(
    character_a: CharacterSheet | ObjectDB,
    character_b: CharacterSheet | ObjectDB,
    *,
    face_b: Persona | None = None,
) -> int:
    """The lower claimed tier of a mutual Mentor/Student tie, else 0 (#3957).

    Training's mentor multiplier reads this as ``(tier + 1)``: it rewards a real
    mentorship, which is two sides that both said so and both invested.

    ``face_b`` is the face the mentor teaches under (#5403), else the one worn now. Training
    is worked out between sessions, so any face of ``character_a`` that holds the tie
    counts; the two sides must be between the same two faces.

    Takes a sheet or a character on either side and narrows to the sheet itself — the
    annotation says both because both arrive (#3957 final review); a bare ``ObjectDB``
    annotation over an ``isinstance`` narrow claims a shape the callers do not honour.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.relationships.constants import TypeFamily  # noqa: PLC0415
    from world.relationships.faces import presented_face  # noqa: PLC0415
    from world.relationships.models import CharacterRelationship  # noqa: PLC0415
    from world.relationships.services import is_mutual  # noqa: PLC0415
    from world.scenes.services import faces_known_as  # noqa: PLC0415

    def _sheet(character):
        if isinstance(character, CharacterSheet):
            return character
        return character.character_sheet

    sheet_a, sheet_b = _sheet(character_a), _sheet(character_b)
    if sheet_a is None or sheet_b is None:
        return 0
    face_b = face_b or presented_face(sheet_b)
    if face_b is None:
        return 0
    sides = CharacterRelationship.objects.filter(
        source=sheet_a, target_persona_id__in=faces_known_as(sheet_a, face_b)
    )
    best = 0
    for side in sides:
        # Bound once: ``reverse`` is a plain property (#3957 review -- an idmapper-shared
        # instance must not carry an uninvalidated cache), so reading it twice would cost
        # two identical queries per call.
        other = side.reverse
        if other is None:
            continue
        teaching_labels = side.open_labels().filter(type__family=TypeFamily.TEACHING)
        # any() short-circuits at the first mutual match -- is_mutual's own two queries
        # only run per label up to that point, not for the whole teaching_labels set.
        if any(is_mutual(side, label.type) for label in teaching_labels):
            best = max(best, min(side.tier, other.tier))
    return best


def pair_tier(holder: CharacterSheet, maker: Persona) -> int:
    """The highest relationship tier the pair's added depth reaches, 0 with no tie (#4500).

    A tie is each character's directed side toward the other. The pair depth is the two
    sides' depth added together (``CharacterRelationship.pair_depth``); the pair tier is
    the highest ``RelationshipTier`` whose ``depth_threshold`` that depth meets. It reads
    the depth the pair has built through play, not the tier either side has claimed, which
    is why it sits beside ``get_relationship_tier`` (a mutual Mentor/Student read) and not
    in place of it. "Made by a tie" reads it because making a piece to order is something
    both characters take part in.

    The pair is the face the holder wears and ``maker``, the face the piece was made under
    (#5403), or a face the holder has discovered is the same person.
    """
    from world.relationships.faces import presented_face, sides_that_count  # noqa: PLC0415
    from world.relationships.models import CharacterRelationship, RelationshipTier  # noqa: PLC0415

    face = presented_face(holder)
    if face is None:
        return 0
    mine = list(sides_that_count(holder, maker.character_sheet, holder_face=face, other_face=maker))
    theirs = list(CharacterRelationship.objects.filter(source_persona=maker, target_persona=face))
    if not mine and not theirs:
        return 0
    depth = max((side.depth for side in mine), default=0) + sum(side.depth for side in theirs)
    tier = (
        RelationshipTier.objects.filter(depth_threshold__lte=depth).order_by("-tier_number").first()
    )
    return tier.tier_number if tier is not None else 0
