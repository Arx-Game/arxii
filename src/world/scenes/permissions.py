from collections.abc import Mapping
from typing import cast

from django.db import models
from evennia.accounts.models import AccountDB
from rest_framework import permissions
from rest_framework.exceptions import ParseError, UnsupportedMediaType
from rest_framework.request import Request
from rest_framework.views import APIView

from world.scenes.models import Persona, Scene, SceneParticipation


class IsSceneOwnerOrStaff(permissions.IsAuthenticated):
    """
    Permission to check if user is scene owner (via participation) or staff.
    Used for editing a scene and for cutting the poses captured before it began. Anonymous
    callers are refused up front (``IsAuthenticated``), before the object check reads their
    participations.
    """

    def has_object_permission(self, request: Request, view: APIView, obj: Scene) -> bool:
        # Staff can always modify scenes
        if request.user.is_staff:
            return True

        # Check if user is a scene owner
        return SceneParticipation.objects.filter(
            scene=obj,
            account=request.user,
            is_owner=True,
        ).exists()


class IsSceneOwnerOrStaffOrGMSettingLevel(IsSceneOwnerOrStaff):
    """
    Partial updates of a scene (#5405): its owner or staff may change it, and a scene GM who
    is not the owner may send a change that holds ``level`` and nothing else. Who may set a
    level at all is the serializer's check.
    """

    def has_object_permission(self, request: Request, view: APIView, obj: Scene) -> bool:
        if super().has_object_permission(request, view, obj):
            return True
        if not obj.is_gm(cast(AccountDB, request.user)):
            return False
        # The body is read only for a GM, so anyone else is refused before it is parsed.
        try:
            data = request.data
        except (ParseError, UnsupportedMediaType):
            return False
        return isinstance(data, Mapping) and set(data) == {"level"}


class IsSceneGMOrOwnerOrStaff(permissions.IsAuthenticated):
    """
    Permission to check if user is scene GM, owner, or staff.
    Used for scene management actions that GMs should also be able to do.
    """

    def has_object_permission(self, request: Request, view: APIView, obj: Scene) -> bool:
        # Staff can always do anything
        if request.user.is_staff:
            return True

        # Check if user is a scene GM or owner
        return (
            SceneParticipation.objects.filter(scene=obj, account=request.user)
            .filter(models.Q(is_gm=True) | models.Q(is_owner=True))
            .exists()
        )


class CanCreatePersonaInScene(permissions.BasePermission):
    """
    Permission to check if user can create personas in a scene.
    Users can create personas if they're scene participants or staff.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        # Staff can always create personas
        if request.user.is_staff:
            return True

        # For create operations, check the user owns the character sheet's character
        if request.method == "POST":
            character_sheet_id = request.data.get("character_sheet")
            if character_sheet_id:
                from world.roster.models import RosterTenure  # noqa: PLC0415

                # CharacterSheet shares pk with ObjectDB, so character_sheet_id == character_id
                return RosterTenure.objects.filter(
                    roster_entry__character_sheet_id=character_sheet_id,
                    player_data__account=request.user,
                    end_date__isnull=True,
                ).exists()

        return True  # For list/other operations

    def has_object_permission(self, request: Request, view: APIView, obj: Persona) -> bool:
        # Staff can always modify personas
        if request.user.is_staff:
            return True

        # Check if user owns the character behind this persona
        from world.roster.models import RosterTenure  # noqa: PLC0415

        return RosterTenure.objects.filter(
            roster_entry__character_sheet__character=obj.character_sheet.character,
            player_data__account=request.user,
            end_date__isnull=True,
        ).exists()


class ReadOnlyOrSceneParticipant(permissions.BasePermission):
    """
    Read-only access for everyone; write access only to scene participants.

    Used for scene viewing: anyone can view public scenes, but only participants
    can modify.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        # Read permissions for any request
        if request.method in permissions.SAFE_METHODS:
            return True

        # Write permissions require authentication
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Scene) -> bool:
        # Read permissions for safe methods
        if request.method in permissions.SAFE_METHODS:
            # DRF types request.user as AbstractBaseUser | AnonymousUser; at runtime it is an
            # AccountDB (or AnonymousUser), and is_viewable_by handles the anonymous case.
            return obj.is_viewable_by(request.user)  # type: ignore[invalid-argument-type]

        # Write permissions require scene participation or staff
        return (
            request.user.is_staff
            or SceneParticipation.objects.filter(scene=obj, account=request.user).exists()
        )
