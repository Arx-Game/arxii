"""What the covenant commands are typed with (#1346, #5350).

``OwnCovenant`` finds one of the actor's active covenant memberships by the covenant's name.
The web names the covenant by its id under ``covenant_id``. ``CovenantMember`` finds a fellow
member by the face they swore under, and ``CovenantRankNamed`` a rank of the covenant. An act
left without a covenant takes the actor's only membership (``acting_membership``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.errors import NOT_ABLE_MESSAGE, TARGET_INVALID_MESSAGE, TARGET_MISSING_MESSAGE
from actions.inputs.shapes import Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult
from world.covenants.models import CharacterCovenantRole, CovenantRank

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

NOT_IN_A_COVENANT = "You are not a member of any covenant."


def _memberships(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """The actor's active memberships. A character and its sheet share one number."""
    return CharacterCovenantRole.objects.filter(
        character_sheet_id=actor.pk, left_at__isnull=True
    ).select_related("covenant", "rank", "covenant_role")


@dataclass(frozen=True)
class OwnCovenant(Shape):
    """One of the actor's active memberships, found by its covenant's name or the covenant's
    number. The value is the membership."""

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return isinstance(value, CharacterCovenantRole) and (
            value.pk is not None and _memberships(actor).filter(pk=value.pk).exists()
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        typed = text.strip().lstrip("#")
        rows = list(_memberships(actor))
        if typed.isascii() and typed.isdigit():
            by_number = [row for row in rows if row.covenant_id == int(typed)]
            if by_number:
                return by_number
        return best_named(text, rows, lambda each: [each.covenant.name])

    def offered(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
    ) -> list[Any] | None:
        return list(_memberships(actor))

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        covenant_id = id_kwarg(raw_id)
        if covenant_id is None:
            return None
        return _memberships(actor).filter(covenant_id=covenant_id).first()


def _covenants_in_reach(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """The numbers of every covenant the actor belongs to."""
    return _memberships(actor).values("covenant_id")


@dataclass(frozen=True)
class CovenantMember(Shape):
    """A member of one of the actor's covenants, found by the face they swore under (#5403):
    a member sworn under another face is not found by this one. The value is the member's
    membership, and an act that names a covenant too checks the two agree."""

    def _rows(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM
        return CharacterCovenantRole.objects.filter(
            covenant_id__in=_covenants_in_reach(actor), left_at__isnull=True
        ).select_related("covenant", "rank", "character_sheet__character", "sworn_as")

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return (
            isinstance(value, CharacterCovenantRole)
            and value.pk is not None
            and self._rows(actor).filter(pk=value.pk).exists()
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        from world.scenes.name_search import face_called, matches_typed_name  # noqa: PLC0415

        typed = text.strip()
        found = []
        for row in self._rows(actor):
            character = row.character_sheet.character
            if matches_typed_name(actor, character, typed) and (
                face_called(actor, character, typed).pk == row.sworn_as_id
            ):
                found.append(row)
        return found

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        return None


@dataclass(frozen=True)
class CovenantRankNamed(Shape):
    """A rank of any covenant the actor belongs to, by its name or number. A name that two of her
    covenants share is the pick rule's numbered list."""

    def _rows(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM
        return CovenantRank.objects.filter(covenant_id__in=_covenants_in_reach(actor))

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return (
            isinstance(value, CovenantRank)
            and value.pk is not None
            and self._rows(actor).filter(pk=value.pk).exists()
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        rows = list(self._rows(actor))
        typed = text.strip().lstrip("#")
        if typed.isascii() and typed.isdigit():
            by_number = [row for row in rows if row.pk == int(typed)]
            if by_number:
                return by_number
        return best_named(text, rows, lambda each: [each.name])

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        row_id = id_kwarg(raw_id)
        if row_id is None:
            return None
        return CovenantRank.objects.filter(
            pk=row_id, covenant_id__in=_memberships(actor).values("covenant_id")
        ).first()


def acting_membership(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    kwargs: dict[str, Any],
) -> tuple[CharacterCovenantRole | None, ActionResult | None]:
    """The membership an act is for: the covenant named, else the actor's only one.

    With none the actor is told so, and with several they are asked to choose one.
    """
    named = kwargs.get("covenant")
    if isinstance(named, CharacterCovenantRole):
        return named, None
    held = list(_memberships(actor))
    if not held:
        return None, ActionResult(success=False, message=NOT_IN_A_COVENANT)
    if len(held) > 1:
        return None, ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
    return held[0], None


def authority_in(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    membership: CharacterCovenantRole,
    capability: str,
) -> tuple[CharacterCovenantRole | None, ActionResult | None]:
    """The actor's own membership in the covenant, if its rank carries ``capability``."""
    from world.covenants.selectors import resolve_actor_membership  # noqa: PLC0415

    held = resolve_actor_membership(
        covenant=membership.covenant,
        character_sheets=[actor.character_sheet],
        capability=capability,
    )
    if held is None:
        return None, ActionResult(success=False, message=NOT_ABLE_MESSAGE)
    return held, None


def member_of_named_covenant(
    kwargs: dict[str, Any],
) -> tuple[CharacterCovenantRole | None, ActionResult | None]:
    """The member typed, refused as not a valid target when the covenant also typed is not
    the one they swore into."""
    target = kwargs["target"]
    named = kwargs.get("covenant")
    if isinstance(named, CharacterCovenantRole) and named.covenant_id != target.covenant_id:
        return None, ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
    return target, None
