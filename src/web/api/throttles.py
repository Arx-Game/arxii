"""Rate limits for API views anyone can call before signing in."""

from typing import Any

from allauth.account.adapter import get_adapter
from django.conf import settings
from rest_framework.throttling import SimpleRateThrottle


class AccountLookupThrottle(SimpleRateThrottle):
    """One allowance per caller address for the sign-up lookups; best-effort cache history."""

    scope = "account_lookup"

    def get_rate(self) -> str:
        return settings.ACCOUNT_LOOKUP_RATE

    def get_cache_key(self, request: Any, view: Any) -> str:  # noqa: ARG002 - DRF signature
        # The address allauth's own limits use: the proxy sets it, the caller cannot (#3591).
        address = get_adapter().get_client_ip(request)
        return self.cache_format % {"scope": self.scope, "ident": address}
