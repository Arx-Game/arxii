"""Models for invitation-gated account registration (#3054).

``RegistrationConfig`` is the DB-singleton open/closed toggle (mirrors
``world.scenes.models.SceneRoundDefaultsConfig`` — staff flip it via admin,
no deploy). ``AccountInvite`` is a staff-issued, single-use
invitation; see ``world.registration.services`` for the mutation surface
(issue/revoke/redeem) and ``evennia_extensions.adapters.ArxAccountAdapter``
for where the gate is enforced.
"""

from django.db import models
from django.utils import timezone

from core.managers import ArxSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from world.registration.constants import InviteStatus

# Lazy model reference (Django app_label.ModelName), extracted to satisfy S1192.
ACCOUNT_DB_MODEL = "accounts.AccountDB"


class RegistrationConfig(SharedMemoryModel):
    """Singleton (pk=1) staff-tunable toggle for open account registration."""

    objects = ArxSharedMemoryManager()

    registration_open = models.BooleanField(
        default=False,
        help_text="When True, anyone can self-register; no invite required.",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        ACCOUNT_DB_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="registration_config_updates",
    )

    class Meta:
        verbose_name = "Registration Config"
        verbose_name_plural = "Registration Config"

    def __str__(self) -> str:
        state = "open" if self.registration_open else "closed"
        return f"RegistrationConfig(pk={self.pk}, {state})"


def get_registration_config() -> RegistrationConfig:
    """Return the singleton row, creating it (closed by default) on first use."""
    obj = RegistrationConfig.objects.cached_singleton()
    if obj is None:
        obj, _ = RegistrationConfig.objects.get_or_create(pk=1)
    return obj


class AccountInvite(SharedMemoryModel):
    """A staff-issued, single-use invitation to register an account.

    With an ``email`` it admits that address only. Without one it is a link that
    admits the first person to sign up with it, whoever that is (#6087). Either way
    it makes one account, and the row says which one and who issued it. Expiry is a
    plain column checked at signup time, not a scheduled sweep — an expired row
    simply stops being redeemable.
    """

    email = models.EmailField(
        db_index=True,
        blank=True,
        default="",
        help_text="The only address that may use it. Blank: the first person to use the link.",
    )
    token = models.CharField(max_length=64, unique=True, db_index=True)
    invited_by = models.ForeignKey(
        ACCOUNT_DB_MODEL,
        on_delete=models.PROTECT,
        related_name="issued_account_invites",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    expires_at = models.DateTimeField(help_text="Invite cannot be redeemed after this time.")
    redeemed_at = models.DateTimeField(null=True, blank=True)
    redeemed_by = models.ForeignKey(
        ACCOUNT_DB_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Why this person was invited (staff-only, never shown to the invitee).",
    )

    class Meta:
        verbose_name = "Account Invite"
        verbose_name_plural = "Account Invites"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"AccountInvite({self.email or 'link'}, {self.status})"

    @property
    def is_redeemed(self) -> bool:
        return self.redeemed_at is not None

    @property
    def is_revoked(self) -> bool:
        return self.revoked_at is not None

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def is_redeemable(self) -> bool:
        """True when this invite can still be used to satisfy the signup gate."""
        return not self.is_redeemed and not self.is_revoked and not self.is_expired

    @property
    def status(self) -> str:
        """Derived state for staff display — never stored, always computed."""
        if self.is_revoked:
            return InviteStatus.REVOKED
        if self.is_redeemed:
            return InviteStatus.REDEEMED
        if self.is_expired:
            return InviteStatus.EXPIRED
        return InviteStatus.PENDING


class AccountMailFailure(SharedMemoryModel):
    """A failed outbound account-mail send, recorded so staff can see it (#3193).

    Account mail (verification at signup/login, password reset) is best-effort:
    ``ArxAccountAdapter.send_mail`` catches provider failures instead of letting
    them 500 the request, and writes a row here so a silent mail outage shows
    up in the admin rather than staying invisible until players complain.
    """

    email = models.EmailField(db_index=True)
    template_prefix = models.CharField(
        max_length=100,
        help_text="Allauth mail template prefix, e.g. account/email/email_confirmation_signup.",
    )
    error = models.TextField(help_text="Exception type and message from the failed send.")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Account Mail Failure"
        verbose_name_plural = "Account Mail Failures"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"AccountMailFailure({self.email}, {self.template_prefix})"
