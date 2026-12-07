from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0159_backfill_friend_and_consent_faces"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="friendship",
            name="unique_friendship",
        ),
        migrations.AlterUniqueTogether(
            name="socialconsentblacklist",
            unique_together=set(),
        ),
        migrations.AlterUniqueTogether(
            name="socialconsentwhitelist",
            unique_together=set(),
        ),
        migrations.AddConstraint(
            model_name="friendship",
            constraint=models.UniqueConstraint(
                condition=models.Q(("friend_persona__isnull", False)),
                fields=("friender_tenure", "friend_tenure", "friend_persona"),
                name="unique_friendship_face",
            ),
        ),
        migrations.AddConstraint(
            model_name="socialconsentblacklist",
            constraint=models.UniqueConstraint(
                condition=models.Q(("blocked_persona__isnull", False)),
                fields=(
                    "owner_tenure",
                    "blocked_tenure",
                    "blocked_persona",
                    "category",
                ),
                name="unique_consent_blacklist_face",
            ),
        ),
        migrations.AddConstraint(
            model_name="socialconsentwhitelist",
            constraint=models.UniqueConstraint(
                condition=models.Q(("allowed_persona__isnull", False)),
                fields=(
                    "owner_tenure",
                    "allowed_tenure",
                    "allowed_persona",
                    "category",
                ),
                name="unique_consent_whitelist_face",
            ),
        ),
    ]
