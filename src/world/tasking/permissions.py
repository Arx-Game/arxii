"""Permission classes for the tasking board API."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rest_framework.permissions import SAFE_METHODS, BasePermission

if TYPE_CHECKING:
    from rest_framework.request import Request
    from rest_framework.views import APIView

    from world.tasking.views import OrgTaskViewSet


_CREATE_ACTION = "create"


class IsOrgLeaderForCreate(BasePermission):
    """Reads pass (queryset scoping handles visibility); creating a task needs
    org leadership. The assign action gates separately (any active member)."""

    message = "Only the organization's leadership can issue tasks."

    def has_permission(self, request: Request, view: APIView) -> bool:
        task_view = cast("OrgTaskViewSet", view)
        if request.method in SAFE_METHODS or task_view.action != _CREATE_ACTION:
            return True
        from world.societies.houses.services import is_org_leader  # noqa: PLC0415
        from world.societies.models import Organization  # noqa: PLC0415

        persona = task_view.acting_persona
        if persona is None:
            return False
        org_id = request.data.get("org")
        org = Organization.objects.filter(pk=org_id).first() if org_id else None
        if org is None:
            return False
        return is_org_leader(persona, org)
