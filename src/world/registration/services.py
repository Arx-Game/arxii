"""Service functions for invitation-gated account registration (#3054).

Mutations go through this module, never direct model writes from views or
the adapter — mirrors the project's action/service-function convention.
"""

from datetime import timedelta
import logging
import secrets

from allauth.account.models import EmailAddress, EmailConfirmationHMAC
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from evennia.accounts.models import AccountDB

from world.registration.constants import DEFAULT_INVITE_DURATION_DAYS
from world.registration.models import AccountInvite, AccountMailFailure

logger = logging.getLogger(__name__)

TOKEN_BYTES = 32


class AlreadyVerifiedError(Exception):
    """The address already belongs to a verified account — no link to hand out."""


def issue_invite(email: str, invited_by: AccountDB, note: str = "") -> AccountInvite:
    """Issue an invite for ``email`` and email the redemption link to it.

    With a blank ``email`` every call makes a new link, and staff send it themselves (#6087).

    An already-active (redeemable) invite for the same email is returned
    unchanged rather than duplicated (active-invite dedup); an email with
    only dead invites (redeemed/revoked/expired) gets a fresh row. Either way
    the invitee is mailed, because "invite this person" means the same thing
    to staff whichever branch runs, and re-issuing is the natural way to say
    "send it again".
    """
    normalized_email = email.strip().lower()
    existing = (
        AccountInvite.objects.filter(
            email__iexact=normalized_email,
            redeemed_at__isnull=True,
            revoked_at__isnull=True,
        )
        .order_by("-created_at")
        .first()
        if normalized_email
        else None
    )
    if existing is not None and not existing.is_expired:
        send_invite_email(existing)
        return existing

    invite = AccountInvite.objects.create(
        email=normalized_email,
        token=secrets.token_urlsafe(TOKEN_BYTES),
        invited_by=invited_by,
        expires_at=timezone.now() + timedelta(days=DEFAULT_INVITE_DURATION_DAYS),
        note=note,
    )
    if normalized_email:
        send_invite_email(invite)
    return invite


def send_invite_email(invite: AccountInvite) -> bool:
    """Mail ``invite``'s redemption link to the address it is bound to.

    Returns True when the send succeeded, False when it did not. Reports
    failure rather than raising: the invite row is already committed and still
    valid, and the staff page keeps a Copy Link button precisely so a bounced
    send stays recoverable by hand. The service swallows both of the failure
    modes that matter (template render and SMTP), so nothing propagates here.
    Never call this for an invite that is not redeemable or has no address.
    """
    from world.registration.email_service import RegistrationEmailService  # noqa: PLC0415

    return RegistrationEmailService.send_account_invite(invite)


@transaction.atomic
def revoke_invite(invite: AccountInvite, by: AccountDB) -> AccountInvite:  # noqa: ARG001
    """Revoke an un-redeemed invite. ``by`` is accepted for future audit-log use."""
    invite.revoked_at = timezone.now()
    invite.save(update_fields=["revoked_at"])
    return invite


def _is_possible_token(token: str) -> bool:
    """Whether ``token`` is made of characters an invite token can hold.

    Issued tokens are URL-safe text. PostgreSQL refuses to look up some of the others,
    a NUL or a lone surrogate, with an error instead of "no such row" (#5751).
    """
    return bool(token) and token.isascii() and token.isprintable()


def signup_allowed(email: str, token: str) -> bool:
    """True when ``token`` is a currently-redeemable invite that admits ``email``.

    Never distinguishes *why* a token fails (no invite / wrong email /
    expired / revoked / already redeemed) — the adapter surfaces one neutral
    rejection for all of them (leak-analysis: no oracle for probing which
    emails hold invites).
    """
    return _redeemable_invite(token, email) is not None


def _redeemable_invite(token: str, email: str) -> AccountInvite | None:
    """The invite ``token`` names, when it can still be used and admits ``email``."""
    if not email or not _is_possible_token(token):
        return None
    try:
        invite = AccountInvite.objects.get(token=token)
    except AccountInvite.DoesNotExist:
        return None
    if invite.email and invite.email.lower() != email.strip().lower():
        return None
    return invite if invite.is_redeemable else None


def redeem_invite(token: str, email: str) -> AccountInvite | None:
    """Use the invite up, or return ``None`` when it no longer admits ``email``.

    Called from ``ArxAccountAdapter.save_user`` before the account is made and in the
    same transaction, so a signup that fails gives the invite back. The database
    decides who was first: of two people who use one link at the same moment, the
    second waits for the first and then finds it used (#6087). The shared row in
    memory is left alone until ``record_invited_account``, because a rollback would
    not undo a change there.
    """
    invite = _redeemable_invite(token, email)
    if invite is None:
        return None
    now = timezone.now()
    used = AccountInvite.objects.filter(
        pk=invite.pk, redeemed_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now
    ).update_with_reason(
        reason="the database settles which of two signups used the invite first",
        redeemed_at=now,
    )
    return invite if used else None


def record_invited_account(invite: AccountInvite, account: AccountDB) -> None:
    """Record the account that a redeemed invite made."""
    invite.redeemed_at = timezone.now()
    invite.redeemed_by = account
    invite.save(update_fields=["redeemed_at", "redeemed_by"])


def record_mail_failure(email: str, template_prefix: str, error: Exception) -> AccountMailFailure:
    """Persist a failed account-mail send so staff can see the outage (#3193).

    Called from ``ArxAccountAdapter.send_mail``'s catch — the request that
    triggered the send has already succeeded on its own terms, so this row is
    the only durable trace the send did not happen.
    """
    return AccountMailFailure.objects.create(
        email=email,
        template_prefix=template_prefix,
        error=f"{type(error).__name__}: {error}",
    )


def build_verification_link(email: str) -> str:
    """Return the email-verification URL for an unverified account address (#3193).

    Staff-facing: email should not be the only route to a verified account, so
    the staff invites page can copy this link and hand it over directly (the
    same trust model as the invite link staff already paste by hand). Uses
    allauth's HMAC confirmation key — generated on demand, no DB row, and
    time-bounded by ``ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS``.

    Raises:
        EmailAddress.DoesNotExist: No account has this address.
        AlreadyVerifiedError: The address is already verified.
    """
    normalized_email = email.strip().lower()
    address = EmailAddress.objects.get(email__iexact=normalized_email)
    if address.verified:
        raise AlreadyVerifiedError(normalized_email)
    key = EmailConfirmationHMAC(address).key
    return settings.HEADLESS_FRONTEND_URLS["account_confirm_email"].format(key=key)
