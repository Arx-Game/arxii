"""Custom django-allauth adapters for Arx II."""

import json
import logging

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.headless.base.response import ForbiddenResponse
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from evennia.utils.utils import class_from_module

from evennia_extensions.ban_list import REFUSED_LINE, is_banned
from evennia_extensions.models import PlayerData
from server.portal.client_address import proxied_client_address
from world.registration import services as registration_services
from world.registration.models import get_registration_config

#: The code of a refused sign-in. ``AuthCallbackPage.tsx`` reads it off the address a
#: Google, Discord or Facebook sign-in comes back to.
SIGN_IN_REFUSED = "sign_in_refused"

logger = logging.getLogger(__name__)


class ArxAccountAdapter(DefaultAccountAdapter):
    """Custom account adapter for Arx II that creates PlayerData on signup."""

    #: The sign-in page sends a username and an email address in one field (#5788).
    error_messages = {
        **DefaultAccountAdapter.error_messages,
        "username_password_mismatch": "The username, email address or password is wrong.",
    }

    def pre_login(self, request, user, **kwargs):
        """Refuse a banned account, then discard allauth's signup email cache.

        Every web sign-in passes here once its credentials are accepted (#5679). The
        refusal is shaped as allauth's own errors are, so the sign-in page shows its line.
        A sign-in through another site is a page load and not a request from our client:
        allauth sends the browser back to our client with the code of a ``ValidationError``.

        Allauth caches signup EmailAddress objects on the user. Evennia's
        identity map keeps that user across requests, so a confirmation in
        another request or worker can leave login seeing an unverified address.
        Clearing it makes the manager read the database, including for email
        changes later in this session. Replacing it with a snapshot here would
        strand a newly added address until the next login.
        """
        if is_banned(user.username, self.get_client_ip(request)):
            if (kwargs.get("signal_kwargs") or {}).get("sociallogin"):
                raise ValidationError(REFUSED_LINE, code=SIGN_IN_REFUSED)
            refusal = {"message": REFUSED_LINE, "code": SIGN_IN_REFUSED}
            raise ImmediateHttpResponse(
                JsonResponse({"status": 403, "errors": [refusal]}, status=403)
            )
        EmailAddress.objects.fill_cache_for_user(user, None)
        return super().pre_login(request, user, **kwargs)

    def send_mail(self, template_prefix, email, context):
        """Account mail is best-effort: a failed send never fails the request (#3193).

        On 2026-08-16 an SMTP timeout inside the signup verification send
        propagated out of ``/api/auth/browser/v1/auth/signup`` as an HTML 500,
        after the account row and invite redemption had already committed — the
        user got a real account and an apparent failure, and the retry read as
        "username taken". The same send also runs at login
        (``send_verification_email_at_login``), where a mail outage blocked
        existing users from signing in. So every allauth account send
        (verification, password reset) is caught here: the failure is logged
        and recorded staff-visibly via ``record_mail_failure``, and the request
        completes. Staff can hand over a verification link directly (the
        ``/api/staff/verification-link/`` surface), and the next login retries
        the send anyway.
        """
        try:
            super().send_mail(template_prefix, email, context)
        except Exception as exc:
            logger.exception("Account mail send failed (%s to %s)", template_prefix, email)
            registration_services.record_mail_failure(email, template_prefix, exc)

    def is_open_for_signup(self, request):
        """Registration is closed by default; a valid invite opens it (#3054).

        Seam decision: the headless signup endpoint
        (``allauth.headless.account.views.SignupView.post``) calls this hook
        AFTER ``RESTView.handle()`` has already JSON-decoded the POST body
        into ``self.data`` (to build/validate ``SignupInput``) but BEFORE
        ``post()`` does anything else — so the validated ``SignupInput`` is
        not passed to this hook, only ``request``. Django's
        ``HttpRequest.body`` is a cached property (read once, stashed on
        ``request._body``); ``RESTView._parse_json`` already triggered that
        cache by decoding it, so re-parsing it here is a free re-read of the
        same bytes, not a second consumption of the request stream. Proven
        against the real endpoint by the journey tests in
        ``world/registration/tests/test_signup_journey.py``.

        Returns a bare bool — never distinguishes *why* signup is refused
        (no invite / wrong email / expired / revoked), so allauth's
        ``ForbiddenResponse`` is the same neutral rejection for every
        invite-failure mode (leak-analysis: no oracle for probing which
        emails hold invites). A banned address or name (#5679) gets that answer too, here
        because ``pre_login`` runs after the account is made and the invite is spent.
        """
        username, email, token = self._signup_fields_from_request(request)
        if is_banned(username, self.get_client_ip(request)):
            return False
        if get_registration_config().registration_open:
            return True
        return registration_services.signup_allowed(email, token)

    @staticmethod
    def _signup_fields_from_request(request) -> tuple[str, str, str]:
        """Best-effort read of ``username``, ``email`` and ``invite_token`` from the JSON body."""
        body = request.body
        if not body:
            return "", "", ""
        try:
            data = json.loads(body.decode("utf-8"))
        except ValueError:
            return "", "", ""
        if not isinstance(data, dict):
            return "", "", ""
        return tuple(str(data.get(field) or "") for field in ("username", "email", "invite_token"))

    def get_client_ip(self, request) -> str:
        """Prefer ``X-Real-IP`` (#3591): allauth's per-IP rate limits and address bans key on it.

        The parent reads the first ``X-Forwarded-For`` entry, which the client
        controls. The proxy sets ``X-Real-IP``, which it cannot forge
        (``server.portal.client_address``). Dev and tests have no proxy, so the
        parent's behaviour stands. An ``X-Real-IP`` that is not a valid IP address is
        ignored and the parent's X-Forwarded-For/REMOTE_ADDR path runs instead.
        """
        real_ip = proxied_client_address(request.META.get("HTTP_X_REAL_IP"))
        return real_ip or super().get_client_ip(request)

    def new_user(self, request):
        """Instantiate the configured Account typeclass, not the base ``AccountDB``.

        allauth's default is ``get_user_model()()``. Evennia pins
        ``db_typeclass_path`` to whatever class an instance was built as, so a
        ``db_typeclass_path`` reads ``evennia.accounts.models.AccountDB`` (the
        base model, not ``typeclasses.accounts.Account``), loads as that on
        every later load, and never
        gains the ``Account`` typeclass (no ``puppet``, no
        ``get_available_characters``, no persona cache). That was Sentry
        ARX2-8 (2026-09-02): the first outside player's account, made by
        signup, 500'd on every events list. Proven end to end by the signup
        journey test. Existing ``AccountDB`` rows are repointed by hand (the ops panel's
        ``typeclassed-accounts`` probe names them; no data migration for a
        handful of pre-launch rows, ADR-0260).
        """
        del request  # Signature fixed by allauth; the typeclass does not vary per request.
        return class_from_module(settings.BASE_ACCOUNT_TYPECLASS)()

    def save_user(self, request, user, form, commit=True):
        """Use the invite up, then save the user and create their PlayerData.

        ``is_open_for_signup`` has passed by now, but somebody else may have used the same
        link since. The later signup gets the refusal it would have had there (#6087).
        """
        if not commit:
            return super().save_user(request, user, form, commit)
        _username, email, token = self._signup_fields_from_request(request)
        with transaction.atomic():
            invite = registration_services.redeem_invite(token, email) if token else None
            if token and invite is None and not get_registration_config().registration_open:
                raise ImmediateHttpResponse(ForbiddenResponse(request))
            user = super().save_user(request, user, form, commit)
            PlayerData.objects.get_or_create(account=user)
            if invite is not None:
                registration_services.record_invited_account(invite, user)
        return user
