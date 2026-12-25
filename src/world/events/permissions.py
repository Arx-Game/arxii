from evennia.accounts.models import AccountDB
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from world.events.models import Event, EventInvitation
from world.roster.models import RosterEntry
from world.scenes.models import Scene


def _is_event_host_or_staff(request: Request, event: Event) -> bool:
    """Check if the requesting user is a host of the event or staff."""
    if request.user.is_staff:
        return True
    active_entries = RosterEntry.objects.for_account(request.user)
    return event.hosts.filter(
        persona__character_sheet__roster_entry__in=active_entries,
    ).exists()


def is_event_host_gm_or_staff(user: AccountDB, event: Event) -> bool:
    """Whether ``user`` runs the event: a host, a GM of its active scene, or staff."""
    if user.is_staff:
        return True
    active_entries = RosterEntry.objects.for_account(user)
    if event.hosts.filter(
        persona__character_sheet__roster_entry__in=active_entries,
    ).exists():
        return True
    # Check if user is a GM in the event's active scene
    return Scene.objects.filter(
        event=event,
        is_active=True,
        participations__account=user,
        participations__is_gm=True,
    ).exists()


class IsEventHostOrStaff(BasePermission):
    """Allow access to event hosts or staff."""

    def has_object_permission(self, request: Request, view: APIView, obj: Event) -> bool:
        return _is_event_host_or_staff(request, obj)


class IsInvitationEventHostOrStaff(BasePermission):
    """Allow access to hosts of the invitation's parent event, or staff."""

    def has_object_permission(self, request: Request, view: APIView, obj: EventInvitation) -> bool:
        return _is_event_host_or_staff(request, obj.event)


class IsEventHostGMOrStaff(BasePermission):
    """Allow access to event hosts, scene GMs, or staff.

    Extends host check with GM check: if the event has an active scene and
    the requesting user is a GM in that scene, permission is granted.
    """

    def has_object_permission(self, request: Request, view: APIView, obj: Event) -> bool:
        return is_event_host_gm_or_staff(request.user, obj)
