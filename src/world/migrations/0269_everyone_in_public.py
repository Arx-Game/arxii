"""Every existing account joins the Public channel (#6266).

New accounts join when they are created. This adds the accounts made before that, except
any banned from Public. Nobody is chosen to speak: the character a player next enters the
world as is offered then. Everyone starts caught up, with nothing unread.
"""

# seed-data-ok: one subscription for each account the database already holds, not content.

from __future__ import annotations

from django.db import migrations
from django.utils import timezone


def join_public(apps, schema_editor):
    alias = schema_editor.connection.alias
    public = (
        apps.get_model("arxii", "Channel")
        .objects.using(alias)
        .filter(name="Public", kind="public")
        .first()
    )
    if public is None:
        return  # A fresh database: accounts join as they are made.
    subscriptions = apps.get_model("arxii", "ChannelSubscription").objects.using(alias)
    bans = apps.get_model("arxii", "ChannelBan").objects.using(alias)
    missing = (
        apps.get_model("accounts", "AccountDB")
        .objects.using(alias)
        .exclude(pk__in=subscriptions.filter(channel=public).values("account_id"))
        .exclude(pk__in=bans.filter(channel=public).values("account_id"))
    )
    now = timezone.now()
    subscriptions.bulk_create(
        subscriptions.model(account_id=pk, channel=public, last_read_at=now)
        for pk in missing.values_list("pk", flat=True)
    )


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0268_gender_height_values"),
    ]

    operations = [
        migrations.RunPython(join_public, migrations.RunPython.noop),
    ]
