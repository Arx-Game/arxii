"""Staff inbox API endpoint."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from typing import Any

from django.core.paginator import EmptyPage, Paginator
from rest_framework.permissions import IsAdminUser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from world.player_submissions.constants import SubmissionCategory
from world.staff_inbox.filters import StaffInboxFilterSerializer
from world.staff_inbox.services import (
    get_account_submission_history,
    get_staff_inbox,
)
from world.staff_inbox.types import InboxItem


class StaffInboxView(APIView):
    """Aggregated inbox of items needing staff attention."""

    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        filter_serializer = StaffInboxFilterSerializer(data=request.query_params)
        filter_serializer.is_valid(raise_exception=True)
        data = filter_serializer.validated_data
        categories = data.get("categories")
        page_num = data["page"]
        page_size = data["page_size"]

        # Every open item is read once: the counts beside each category filter
        # come from the whole inbox, and the page from the chosen categories.
        everything = get_staff_inbox(include_ignored=data["include_ignored"])
        counted = Counter(item.source_type for item in everything)
        category_counts = {category: counted[category] for category in SubmissionCategory.values}
        items = (
            [item for item in everything if item.source_type in categories]
            if categories
            else everything
        )
        paginator = Paginator(items, page_size)
        try:
            page = paginator.page(page_num)
        except EmptyPage:
            page = paginator.page(paginator.num_pages) if paginator.num_pages > 0 else None

        results = [asdict(item) for item in page.object_list] if page else []
        next_page = page.next_page_number() if page and page.has_next() else None
        prev_page = page.previous_page_number() if page and page.has_previous() else None
        current_page = page.number if page else page_num

        # Match the StandardResultsSetPagination shape used across the
        # rest of the project (see world.stories.pagination).
        return Response(
            {
                "count": paginator.count,
                "next": self._build_page_url(request, next_page) if next_page else None,
                "previous": (self._build_page_url(request, prev_page) if prev_page else None),
                "page_size": page_size,
                "num_pages": paginator.num_pages,
                "current_page": current_page,
                "category_counts": category_counts,
                "results": results,
            },
        )

    def _build_page_url(self, request: Request, page: int) -> str:
        """Build the URL for a specific page, preserving query params."""
        params = request.query_params.copy()
        params["page"] = str(page)
        return request.build_absolute_uri(f"{request.path}?{params.urlencode()}")


class AccountHistoryView(APIView):
    """Staff-only view of all submissions related to an account."""

    permission_classes = [IsAdminUser]

    def get(self, request: Request, account_id: int) -> Response:
        history = get_account_submission_history(account_id=account_id)
        return Response(
            {key: self._serialize_category(entry) for key, entry in history.items()},
        )

    def _serialize_category(self, entry: dict[str, Any]) -> dict[str, Any]:
        items: list[InboxItem] = entry["items"]
        return {
            "items": [asdict(i) for i in items],
            "total": entry["total"],
            "truncated": entry["truncated"],
        }
