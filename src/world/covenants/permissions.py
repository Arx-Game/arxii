"""Permission classes for the covenants app."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rest_framework import permissions
from rest_framework.request import Request

from world.covenants.models import CharacterCovenantRole
from world.roster.selectors import played_by

if TYPE_CHECKING:
    from web.api.mixins import ActingPersonaMixin


def acting_memberships(view: object) -> dict[int, CharacterCovenantRole]:
    """``covenant_id -> active membership`` of the character the request acts as (#5593).

    Covenant capabilities and kick, invite and rank authority belong to the acting
    character alone (``ActingPersonaMixin.acting_persona``), never to another character
    the account plays (#5288). Read from the character's cached role handler
    (``character.covenant_roles``), so a list of rows costs nothing here. Empty when the
    request acts as nobody.
    """
    persona = cast("ActingPersonaMixin", view).acting_persona
    if persona is None:
        return {}
    roles = persona.character_sheet.character.covenant_roles
    return {membership.covenant_id: membership for membership in roles.active_memberships}


class IsOwnMembership(permissions.BasePermission):
    """Permits action on a CharacterCovenantRole only if the requesting user
    currently plays the membership's character_sheet (active RosterTenure).

    This is ownership, not authority: leaving, engaging or disengaging one's own
    membership is a player's say over any character they play, so it reads the tenure
    and not the selection. Kick and rank authority are the acting character's alone
    (``CanKickFromCovenant``, ``CanManageCovenantRanks``, #5288).

    Mirrors the list-view scoping predicate exactly: ``played_by(user)``.
    """

    def has_object_permission(
        self,
        request: Request,
        view: object,
        obj: CharacterCovenantRole,
    ) -> bool:
        if request.user.is_staff:
            return True
        return CharacterCovenantRole.objects.filter(played_by(request.user), pk=obj.pk).exists()


class CanKickFromCovenant(permissions.BasePermission):
    """Permits kicking ``obj`` (a target CharacterCovenantRole) only if the character the
    request acts as is an active member of the same covenant whose rank has can_kick=True.

    Only the acting character holds the authority; a second character on the account
    with a kick rank does not lend it (#5288). The acting membership is
    ``acting_memberships(view)``.

    Tier precedence (equal/higher-rank target) is enforced by the service layer
    (kick_member raises CannotKickEqualOrHigherRankError → 400), not here.
    This permission answers only: "is the acting character a kicker at all?"
    """

    def has_object_permission(
        self,
        request: Request,
        view: object,
        obj: CharacterCovenantRole,
    ) -> bool:
        if request.user.is_staff:
            return True
        actor = acting_memberships(view).get(obj.covenant_id)
        # Exclude the target's own membership (can't kick yourself via this path).
        return actor is not None and actor.pk != obj.pk and actor.rank.can_kick


class CanInviteToCovenant(permissions.BasePermission):
    """Permits inviting to ``obj`` (a Covenant) only if the character the request acts as
    is an active member whose rank has can_invite=True.

    Object-level: ``obj`` is a Covenant instance; checks the acting character's
    membership in that covenant (the account's selected character, #5288).

    Retained permission seam delegating to ``can_invite_to_covenant``; currently NOT
    attached to any ViewSet. Induction-draft authorization is enforced by
    ``world.covenants.services.assert_initiator_can_induct`` (dispatched via
    ``Ritual.draft_validator_path``). ``is_staff`` receives a bypass here but NOT in
    the induction-draft path — see ``docs/architecture/covenants-slice-b-design.md``.
    """

    def has_object_permission(
        self,
        request: Request,
        view: object,
        obj: object,
    ) -> bool:
        from world.covenants.models import Covenant  # noqa: PLC0415
        from world.covenants.services import can_invite_to_covenant  # noqa: PLC0415

        if not isinstance(obj, Covenant):
            return False
        if request.user.is_staff:
            return True
        actor = acting_memberships(view).get(obj.pk)
        if actor is None:
            return False
        return can_invite_to_covenant(obj, character_sheet=actor.character_sheet)


class CanManageCovenantRanks(permissions.BasePermission):
    """Permits rank-management actions only if the character the request acts as is an
    active member of the relevant covenant whose rank has can_manage_ranks=True (the
    account's selected character, #5288).

    When used on a CovenantRank detail action the covenant is obtained from
    ``obj.covenant``; when used on a Covenant action it is ``obj`` directly.
    """

    def has_permission(self, request: Request, view: object) -> bool:
        # List/create actions: require authentication; object-level enforces the rest.
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(
        self,
        request: Request,
        view: object,
        obj: object,
    ) -> bool:
        if request.user.is_staff:
            return True
        # Support both CovenantRank objects (obj.covenant) and Covenant objects (obj).
        from world.covenants.models import Covenant, CovenantRank  # noqa: PLC0415

        if isinstance(obj, CovenantRank):
            covenant = obj.covenant
        elif isinstance(obj, Covenant):
            covenant = obj
        else:
            return False
        actor = acting_memberships(view).get(covenant.pk)
        return actor is not None and actor.rank.can_manage_ranks
