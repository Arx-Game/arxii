"""Custom exception handling for API views."""

import logging
import re

from django.conf import settings
from django.http import Http404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)

# What ``get_object_or_404`` says. It names a model, which means nothing to a reader (#5833).
_FRAMEWORK_NOT_FOUND = re.compile(r"No \w+ matches the given query\.")


def custom_exception_handler(exc, context):
    """
    Custom exception handler for DRF.

    Handled DRF exceptions (4xx) are logged at DEBUG: they're correct responses
    to bad input, not server errors. Unhandled exceptions become 5xx and are
    logged at ERROR with full traceback.
    """
    if isinstance(exc, Http404) and _FRAMEWORK_NOT_FOUND.fullmatch(str(exc)):
        exc = Http404()  # no sentence of its own, so the answer is "Not found."
    response = exception_handler(exc, context)

    view = context.get("view", "unknown")

    if response is not None:
        logger.debug(
            "API exception in %s: %s (status %s)",
            view,
            exc,
            response.status_code,
        )
        return response

    logger.exception("Unhandled API exception in %s: %s", view, exc)

    if settings.DEBUG:
        err_message = str(exc)
    else:
        err_message = "An unexpected error occurred"
    return Response(
        {
            "error": "Internal server error",
            "detail": err_message,
        },
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
