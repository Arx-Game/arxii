"""The staff account of the end-to-end walk, on the walk's own database.

Only ``tools/new-player-walk.sh`` uses it. It refuses any database that is not named for a
walk or a test. The rooms and missions the walk visits come from migration 0227 (#5747).
"""

from __future__ import annotations

from django.db import connection

_THROWAWAY_PREFIXES = ("rt_", "npwalk_", "test_")


def _refuse_a_real_database() -> None:
    name = str(connection.settings_dict["NAME"])
    if not name.startswith(_THROWAWAY_PREFIXES):
        msg = f"The walk's staff account goes in a throwaway database, not {name}."
        raise RuntimeError(msg)


def seed_walk_staff(username: str, password: str) -> None:
    """Make the verified superuser who invites, reviews and approves in the walk."""
    from allauth.account.models import EmailAddress  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    _refuse_a_real_database()
    email = f"{username}@example.com"
    staff = AccountDB.objects.filter(username=username).first()
    if staff is None:
        staff = create.create_account(username, email, password)
    staff.is_staff = staff.is_superuser = True
    staff.save()
    EmailAddress.objects.update_or_create(
        user=staff, email=email, defaults={"verified": True, "primary": True}
    )
