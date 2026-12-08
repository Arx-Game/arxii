from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0160_relationship_face_constraints"),
    ]

    operations = [
        migrations.AddField(
            model_name="friendship",
            name="friend_face_name",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                help_text="The friended face's name, still shown if that face is removed.",
                max_length=255,
            ),
        ),
        migrations.AddField(
            model_name="friendship",
            name="friend_persona",
            field=models.ForeignKey(
                blank=True,
                help_text="The face that was friended.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="friendships_naming",
                to="arxii.persona",
            ),
        ),
        migrations.AddField(
            model_name="socialconsentblacklist",
            name="blocked_face_name",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                help_text="The refused face's name, still shown if that face is removed.",
                max_length=255,
            ),
        ),
        migrations.AddField(
            model_name="socialconsentblacklist",
            name="blocked_persona",
            field=models.ForeignKey(
                blank=True,
                help_text="The face that was refused.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="consent_blacklisted",
                to="arxii.persona",
            ),
        ),
        migrations.AddField(
            model_name="socialconsentwhitelist",
            name="allowed_face_name",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                help_text="The admitted face's name, still shown if that face is removed.",
                max_length=255,
            ),
        ),
        migrations.AddField(
            model_name="socialconsentwhitelist",
            name="allowed_persona",
            field=models.ForeignKey(
                blank=True,
                help_text="The face that is admitted.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="consent_whitelisted",
                to="arxii.persona",
            ),
        ),
    ]
