"""Custom exception handling for API views."""

import logging
import re

from django.conf import settings
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import ErrorDetail
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)

# What ``get_object_or_404`` says. It names a model, which means nothing to a reader (#5833).
_FRAMEWORK_NOT_FOUND = re.compile(r"No \w+ matches the given query\.")

# Field names whose words would not mean much to a reader.
_FIELD_WORDS = {
    "character_sheet": "character",
    "item_instance": "item",
    "room_profile": "room",
    "roster_entry": "character",
    # A tenure is one player's time with a character, and the picker shows the character.
    "allowed_tenure": "character",
    "blocked_tenure": "character",
    "recipient_tenure": "recipient",
    "sender_tenure": "sender",
}

# What a refusal under no field is about.
_NO_FIELD_WORDS = "answer"

_MISSING = "{label} is missing."
_GONE = "That {words} was not found."
_UNREAD = "{label} was not understood."

# The framework's own sentences say "this field" or "pk", and the pages print them as they
# are. Each is said again with the name of the thing in words. A sentence of the game's own
# matches none of these and is left as it was written.
_STOCK_SENTENCES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(stock), plain)
    for stock, plain in (
        (r"This field is required\.", _MISSING),
        (r"This field may not be (null|blank)\.", _MISSING),
        (r"This list may not be empty\.", _MISSING),
        (r"No file was submitted\.", _MISSING),
        (r"This field must be unique\.", "There is already one with that {words}."),
        (r"The fields .* must make a unique set\.", "That is already there."),
        (r'Invalid pk ".*" - object does not exist\.', _GONE),
        (r"Object with \w+=.* does not exist\.", _GONE),
        (r"Incorrect type\. Expected .*", _UNREAD),
        (r"Invalid data\. Expected .*", _UNREAD),
        (r"Expected a list of items but got type .*", _UNREAD),
        (r"A valid (big)?integer is required\.", "{label} must be a whole number."),
        (r"A valid number is required\.", "{label} must be a number."),
        (r"Must be a valid boolean\.", "{label} must be yes or no."),
        (r'".*" is not a valid choice\.', "That is not one of the choices for {words}."),
        (
            r"Ensure this field has no more than (?P<n>\d+) characters\.",
            "{label} is too long. The limit is {n} characters.",
        ),
        (
            r"Ensure this field has at least (?P<n>\d+) characters\.",
            "{label} is too short. It needs at least {n} characters.",
        ),
        (
            r"Ensure this value is less than or equal to (?P<n>[\d.-]+)\.",
            "{label} can be {n} at most.",
        ),
        (
            r"Ensure this value is greater than or equal to (?P<n>[\d.-]+)\.",
            "{label} must be {n} or more.",
        ),
    )
)


def _field_words(field: str) -> str:
    """The name of a field as words: ``reporter_persona`` is "reporter persona"."""
    if field in ("", "detail", "non_field_errors"):
        return _NO_FIELD_WORDS
    name = re.sub(r"_(id|ids|pk)$", "", field)
    return _FIELD_WORDS.get(name, name.replace("_", " "))


def plain_errors(errors: object, field: str = "") -> object:
    """``errors`` in the same shape, with each stock sentence said in plain words.

    ``field`` is the name the sentences are filed under. A serializer's errors that are
    answered by hand, past the exception handler, go through here too.
    """
    if isinstance(errors, dict):
        # A list field files its own errors under the row's number.
        return {
            key: plain_errors(value, key if isinstance(key, str) else field)
            for key, value in errors.items()
        }
    if isinstance(errors, list):
        return [plain_errors(value, field) for value in errors]
    if not isinstance(errors, str):
        return errors
    for stock, plain in _STOCK_SENTENCES:
        match = stock.fullmatch(errors)
        if match is not None:
            words = _field_words(field)
            said = plain.format(
                label=words[:1].upper() + words[1:], words=words, **match.groupdict()
            )
            code = errors.code if isinstance(errors, ErrorDetail) else None
            return ErrorDetail(said, code=code)
    return errors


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
        response.data = plain_errors(response.data)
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
