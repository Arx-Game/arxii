"""Fuzz: the account gate's rules that hold for any invite, any request and any address.

The statements, from the docstrings of ``world.registration.models``,
``evennia_extensions.adapters.ArxAccountAdapter`` and issues #3054 and #3591:

    An invite "can still be used" only while it is not redeemed, not revoked and not expired.
    A revoked invite reads as revoked whatever else is true of it, and a used one as redeemed
        even after its date. That order was stated only by the unit test this replaces.
    "Registration is closed by default; a valid per-email invite opens it." The email and
        token are a "best-effort read", so a body that is not a signup is refused, never an
        error.
    allauth's per-address limits use ``X-Real-IP``, which the client cannot forge. "An
        ``X-Real-IP`` that is not a valid IP address is ignored" and allauth's own reading
        (the first forwarded address, else the connection's) stands.
"""

from __future__ import annotations

from datetime import timedelta
import ipaddress
import json

from django.test import RequestFactory
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.adapters import ArxAccountAdapter
from world.registration.factories import AccountInviteFactory
from world.registration.models import AccountInvite

SIGNUP = "/api/auth/browser/v1/auth/signup"

addresses = st.ip_addresses()
#: Anything a JSON field can hold. NUL and lone surrogates are left out: see the PR (#5697).
fields = (
    st.none()
    | st.integers()
    | st.lists(st.integers(), max_size=2)
    | st.text(st.characters(codec="utf-8", exclude_characters="\x00"), max_size=30)
)


def _not_an_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text.strip())
    except ValueError:
        return True
    return False


class AnInvitesState(HypothesisTestCase):
    @given(hours_left=st.integers(-1000, 1000).filter(bool))
    @example(hours_left=720)
    @example(hours_left=-24)
    def test_status_and_whether_it_still_works(self, hours_left: int) -> None:
        now = timezone.now()
        unused = "expired" if hours_left < 0 else "pending"
        for revoked, redeemed, status in (
            (False, False, unused),
            (False, True, "redeemed"),
            (True, False, "revoked"),
            (True, True, "revoked"),
        ):
            with self.subTest(revoked=revoked, redeemed=redeemed):
                invite = AccountInvite(
                    email="friend@example.com",
                    expires_at=now + timedelta(hours=hours_left),
                    revoked_at=now if revoked else None,
                    redeemed_at=now if redeemed else None,
                )
                assert invite.status == status
                assert invite.is_redeemable is (status == "pending")


class AClosedGate(HypothesisTestCase):
    @settings(max_examples=30)
    @given(email=fields, token=fields, use_email=st.booleans(), use_token=st.booleans())
    @example(email="", token="", use_email=True, use_token=True)
    @example(email="friend@example.com", token="", use_email=False, use_token=False)
    @example(email="other@example.com", token="", use_email=False, use_token=True)
    @example(email="", token="", use_email=False, use_token=True)
    @example(email="", token="not-a-real-token", use_email=True, use_token=False)
    def test_only_the_invited_address_with_its_token_opens_it(
        self, email: object, token: object, use_email: bool, use_token: bool
    ) -> None:
        flush_cache()
        invite = AccountInviteFactory(email="friend@example.com")
        payload = {
            "email": invite.email if use_email else email,
            "invite_token": invite.token if use_token else token,
        }
        request = RequestFactory().post(
            SIGNUP, data=json.dumps(payload), content_type="application/json"
        )

        opened = ArxAccountAdapter().is_open_for_signup(request)

        assert opened is (use_email and use_token)

    @settings(max_examples=30)
    @given(body=st.binary(max_size=200))
    @example(body=b"")
    @example(body=b"[]")
    @example(body=b"null")
    @example(body=b'{"email": null, "invite_token": 7}')
    @example(body=b'{"email": "x@example.com"}')
    def test_a_body_that_is_not_an_invited_signup_is_refused(self, body: bytes) -> None:
        request = RequestFactory().post(SIGNUP, data=body, content_type="application/json")

        assert ArxAccountAdapter().is_open_for_signup(request) is False


class TheAddressTheLimitsCount(HypothesisTestCase):
    @given(real=addresses, claimed=addresses, connection=addresses)
    @example(
        real=ipaddress.ip_address("203.0.113.7"),
        claimed=ipaddress.ip_address("198.51.100.9"),
        connection=ipaddress.ip_address("127.0.0.1"),
    )
    @example(
        real=ipaddress.ip_address("2001:db8::1"),
        claimed=ipaddress.ip_address("198.51.100.9"),
        connection=ipaddress.ip_address("127.0.0.1"),
    )
    def test_the_proxys_address_wins_over_what_the_client_claims(
        self, real, claimed, connection
    ) -> None:
        request = RequestFactory().get(
            "/",
            HTTP_X_REAL_IP=str(real).upper(),
            HTTP_X_FORWARDED_FOR=f"{claimed}, {real}",
            REMOTE_ADDR=str(connection),
        )

        assert ArxAccountAdapter().get_client_ip(request) == str(real)

    @given(
        junk=st.none() | st.text(st.characters(codec="ascii"), max_size=30).filter(_not_an_address),
        claimed=st.none() | addresses,
        connection=addresses,
    )
    @example(
        junk=None,
        claimed=ipaddress.ip_address("198.51.100.9"),
        connection=ipaddress.ip_address("127.0.0.1"),
    )
    @example(junk=None, claimed=None, connection=ipaddress.ip_address("192.0.2.4"))
    @example(junk="not-an-ip", claimed=None, connection=ipaddress.ip_address("192.0.2.4"))
    @example(
        junk="not-an-ip",
        claimed=ipaddress.ip_address("198.51.100.9"),
        connection=ipaddress.ip_address("127.0.0.1"),
    )
    def test_without_a_valid_one_allauths_own_reading_stands(
        self, junk, claimed, connection
    ) -> None:
        headers = {"REMOTE_ADDR": str(connection)}
        if junk is not None:
            headers["HTTP_X_REAL_IP"] = junk
        if claimed is not None:
            headers["HTTP_X_FORWARDED_FOR"] = f"{claimed}, {connection}"
        request = RequestFactory().get("/", **headers)

        expected = connection if claimed is None else claimed
        assert ArxAccountAdapter().get_client_ip(request) == str(expected)
