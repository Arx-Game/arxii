"""REST clients for the tests of anything a player or staff member asks the web API (#5683)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.http.request import HttpHeaders
from rest_framework.test import APIClient

from web.api.mixins import ACTING_CHARACTER_HEADER

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB

    from typeclasses.characters import Character


class ApiClientMixin:
    """Gives a test case its REST clients. ``JourneyCase`` inherits it.

    ``self.api_as(character).get(url)`` asks as a character, and ``self.api(account)`` as
    an account whose request names no character. A test writes the acting-character header
    itself only when the header is what it tests.
    """

    @staticmethod
    def api(account: AccountDB | None = None) -> APIClient:
        """A REST client, signed in as ``account`` when one is given."""
        client = APIClient()
        if account is not None:
            client.force_authenticate(user=account)
        return client

    @classmethod
    def api_as(cls, character: Character) -> APIClient:
        """A REST client for the browser tab ``character`` is played in.

        It is signed in as the account playing the character now
        (``Character.active_account``, so a lent character's borrower), and every request
        it sends names the character, as ``apiFetch`` does.
        """
        account = character.active_account
        if account is None:
            msg = f"Nobody plays {character.key}, so no browser tab can act as this character."
            raise ValueError(msg)
        client = cls.api(account)
        header = HttpHeaders.to_wsgi_name(ACTING_CHARACTER_HEADER)
        client.credentials(**{header: str(character.pk)})
        return client
