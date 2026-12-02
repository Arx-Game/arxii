"""Permission classes for the covenants app."""

from __future__ import annotations

from rest_framework import permissions
from rest_framework.request import Request

from world.covenants.models import CharacterCovenantRole


class IsOwnMembership(permissions.BasePermission):
    """Permits action on a CharacterCovenantRole only if the requesting user
    currently plays the membership's character_sheet (active RosterTenure).

    This is ownership, not authority: leaving, engaging or disengaging one's own
    membership is a player's say over any character they play, so it reads the tenure
    and not the selection. Kick and rank authority are the acting character's alone
    (``CanKickFromCovenant``, ``CanManageCovenantRanks``, #5288).

    Mirrors the Slice A list-view scoping predicate exactly:
        character_sheet__roster_entry__tenures__end_date__isnull=True
        character_sheet__roster_entry__tenures__player_data__account=user
    """

    def has_object_permission(
        self,
        request: Request,
        view: object,
        obj: CharacterCovenantRole,
    ) -> bool:
        if request.user.is_staff:
            return True
        # Walk the same chain as CharacterCovenantRoleViewSet.get_queryset:
        #   CharacterSheet → RosterEntry → RosterTenure → PlayerData → Account
        return CharacterCovenantRole.objects.filter(
            pk=obj.pk,
            character_sheet__roster_entry__tenures__end_date__isnull=True,
            character_sheet__roster_entry__tenures__player_data__account=request.user,
        ).exists()


class CanKickFromCovenant(permissions.BasePermission):
    """Permits kicking ``obj`` (a target CharacterCovenantRole) only if the character the
    request acts as is an active member of the same covenant whose rank has can_kick=True.

    Only the acting character (the account's selected character) holds the authority; a
    second character on the account with a kick rank does not lend it (#5288). The
    acting membership is ``request.user.cached_covenant_memberships``.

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
        actor = request.user.cached_covenant_memberships.get(obj.covenant_id)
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
        actor = request.user.cached_covenant_memberships.get(obj.pk)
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
        actor = request.user.cached_covenant_memberships.get(covenant.pk)
        return actor is not None and actor.rank.can_manage_ranks
