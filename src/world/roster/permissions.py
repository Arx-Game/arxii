from typing import cast

from django.core.exceptions import ObjectDoesNotExist
from evennia.accounts.models import AccountDB
from rest_framework import permissions
from rest_framework.request import Request
from rest_framework.views import APIView

from world.roster.models import RosterApplication, RosterTenure, TenureMedia
from world.roster.services.gallery import can_manage_gallery, entry_of


class IsOwnerOrStaff(permissions.BasePermission):
    """
    Permission to check if user owns the object or is staff.
    Used for Media and other user-owned resources.
    """

    def has_object_permission(self, request: Request, view: APIView, obj: object) -> bool:
        # Staff can always modify anything
        if request.user.is_staff:
            return True

        # Check if user owns this object through player_data relationship.
        # player_data can be None for staff-authored rows (e.g. Media with no
        # owning player) -- treat that as "not owned by this requester" rather
        # than raising AttributeError.
        return obj.player_data is not None and obj.player_data.account == request.user


class IsPlayerOrStaff(permissions.BasePermission):
    """
    Permission to check if user is the current player of a character or staff.
    Used for roster entry modifications that require character tenure.
    """

    def has_object_permission(self, request: Request, view: APIView, obj: object) -> bool:
        # Staff can always modify roster entries
        if request.user.is_staff:
            return True

        # Check if user has an active tenure for this roster entry's character
        try:
            player_data = request.user.player_data
            return RosterTenure.objects.filter(
                roster_entry=obj,
                player_data=player_data,
                start_date__isnull=False,
                end_date__isnull=True,
            ).exists()
        except AttributeError:
            # No player_data
            return False


class ReadOnlyOrOwner(permissions.BasePermission):
    """
    Permission for read-only access to everyone, but write access only to owners.
    Used for Media viewsets where anyone can view but only owners can modify.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        # Read permissions for any request
        if request.method in permissions.SAFE_METHODS:
            return True

        # Write permissions require authentication
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: object) -> bool:
        # Read permissions for safe methods
        if request.method in permissions.SAFE_METHODS:
            return True

        # Write permissions require ownership or staff. player_data can be None
        # for staff-authored rows (e.g. Media with no owning player) -- treat
        # that as "not owned by this requester" rather than raising AttributeError.
        return request.user.is_staff or (
            obj.player_data is not None and obj.player_data.account == request.user
        )


class StaffOnlyWrite(permissions.BasePermission):
    """
    Permission for read-only access to everyone, but write access only to staff.
    Used for roster entries and other administrative resources.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        # Read permissions for any request
        if request.method in permissions.SAFE_METHODS:
            return True

        # Write permissions require staff
        return bool(request.user and request.user.is_staff)

    def has_object_permission(self, request: Request, view: APIView, obj: object) -> bool:
        # Read permissions for safe methods
        if request.method in permissions.SAFE_METHODS:
            return True

        # Write permissions require staff
        return request.user.is_staff


class CanApproveApplications(permissions.BasePermission):
    """Allow only reviewers (PlayerData.can_approve_applications; staff today)."""

    message = "You do not have permission to review roster applications."

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        if not (user and user.is_authenticated):
            return False
        try:
            player_data = user.player_data
        except ObjectDoesNotExist:
            return False
        return player_data.can_approve_applications()


class IsApplicant(permissions.IsAuthenticated):
    """Allow only the player who filed the application; staff answer it, they never withdraw it."""

    message = "Only the player who applied can withdraw an application."

    def has_object_permission(self, request: Request, view: APIView, obj: object) -> bool:
        return isinstance(obj, RosterApplication) and obj.player_data.account_id == request.user.pk


class CanManageGallery(permissions.BasePermission):
    """Anyone with an account reads a gallery; its character's player or staff change it.

    Reads need an account because no art is shown to anyone without one (#3904, #4151).
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: object) -> bool:
        if request.method in permissions.SAFE_METHODS:
            return True
        if not isinstance(obj, TenureMedia):
            return False
        return can_manage_gallery(cast(AccountDB, request.user), entry_of(obj))


class IsGMOrGuide(permissions.BasePermission):
    """Pass for staff, GMs and active Guides: the people who may browse and borrow NPCs."""

    message = "You must be a GM or a Guide to use this endpoint."

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if user.is_staff or user.gm_profile_or_none is not None:
            return True
        from world.gm.models import GuideProfile  # noqa: PLC0415

        return GuideProfile.objects.filter(account=user, is_active=True).exists()
