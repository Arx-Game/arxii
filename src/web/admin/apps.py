"""Django app configuration for custom admin functionality."""

from django.apps import AppConfig


class AdminConfig(AppConfig):
    """Configuration for the web.admin app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "web.admin"
    label = "web_admin"  # Avoid conflict with django.contrib.admin
    verbose_name = "Admin Customizations"

    def ready(self):
        """Import checks module and patch Evennia/Django admin classes.

        Evennia and Django built-in admin classes (ObjectAdmin, AccountAdmin,
        ScriptAdmin, TagAdmin, GroupAdmin) live in site-packages and can't be
        edited directly. We monkey-patch ``autocomplete_fields`` onto them
        for FKs to large tables, so the system check passes and the admin
        pages render efficiently.
        """
        # Lazy imports are required in ready() to avoid circular import issues.
        from web.admin import checks  # noqa: F401, PLC0415

        _patch_external_admins()
        _attach_credit_admin_extras()
        _enable_save_as_new()


def _patch_external_admins():
    """Add autocomplete_fields to Evennia/Django built-in admin classes.

    These classes live in site-packages and can't be edited directly. The
    fields listed below all point to large-table models (ObjectDB, AccountDB,
    ScriptDB, CharacterSheet, PlayerData, Scene, ItemInstance) that would
    crash the browser with a default ``<select>`` widget.

    Reverse relations (OneToOneRel, ManyToManyRel) can't use
    ``autocomplete_fields`` or ``raw_id_fields`` — those are exempted via
    ``large_table_widget_exempt`` so the system check passes without error.
    """
    # Lazy imports are required here because these admin classes import models
    # that may not be fully loaded at AppConfig.ready() time.
    from django.contrib.auth.admin import GroupAdmin  # noqa: PLC0415
    from evennia.web.admin.accounts import AccountAdmin  # noqa: PLC0415
    from evennia.web.admin.objects import ObjectAdmin  # noqa: PLC0415
    from evennia.web.admin.scripts import ScriptAdmin  # noqa: PLC0415
    from evennia.web.admin.tags import TagAdmin  # noqa: PLC0415

    # Evennia's ObjectDB admin
    # item_instance and sheet_data are reverse OneToOneRel — can't use autocomplete
    ObjectAdmin.autocomplete_fields = ()
    ObjectAdmin.large_table_widget_exempt = ["item_instance", "sheet_data"]

    # Evennia's AccountDB admin
    # participated_scenes is a reverse ManyToManyRel; player_data is reverse OneToOneRel
    AccountAdmin.autocomplete_fields = ()
    AccountAdmin.large_table_widget_exempt = ["participated_scenes", "player_data"]

    # Evennia's ScriptDB admin
    ScriptAdmin.autocomplete_fields = ("db_account",)

    # Evennia's Tag admin
    TagAdmin.autocomplete_fields = ("accountdb", "objectdb", "scriptdb")

    # Django's built-in Group admin — Group.user points to User (AccountDB)
    GroupAdmin.autocomplete_fields = ("user",)


def _attach_credit_admin_extras():
    """Attach the credit-status filter + column to every registered credited admin (#3020).

    Runs at ready() time, after admin autodiscovery (django.contrib.admin
    precedes web.admin in INSTALLED_APPS), so the registry is complete -
    the same window ``_patch_external_admins`` uses. Mutates the registered
    ModelAdmin INSTANCES, so Django's own admin checks still validate the
    result. Idempotent via the membership guards. A proxy of a credited model
    (#5041) counts as credited. Credited models with no
    registered admin are skipped - the Authoring Workbench is their surface.
    """
    from django.contrib import admin  # noqa: PLC0415

    from core.app_domains import credited_content_models  # noqa: PLC0415
    from world.contributors.admin import (  # noqa: PLC0415
        CreditStatusListFilter,
        credit_status,
    )

    credited = set(credited_content_models())
    # Keyed on the concrete model so a proxy's own page (an ItemTemplate family, #5041)
    # gets the same column and filter as its concrete model's page.
    for model, instance in admin.site._registry.items():  # noqa: SLF001
        if model._meta.concrete_model not in credited:  # noqa: SLF001
            continue
        if CreditStatusListFilter not in instance.list_filter:
            instance.list_filter = [*instance.list_filter, CreditStatusListFilter]
        if credit_status not in instance.list_display:
            instance.list_display = [*instance.list_display, credit_status]


def _enable_save_as_new():
    """Give every first-party change form a "Save as new" button (#4094).

    On a saved row's page Django's third submit button is "Save and add another",
    which leaves the row and opens an add page; for the common chore of entering
    rows that differ by one field (a ladder of ranks, a set of particles, variants
    of a template) the row in hand is the better start. ``save_as`` swaps the button
    for "Save as new", which posts the form as it stands, inlines included, and
    creates a new row from it. (An add page keeps "Save and add another", which
    since #5594 opens the next add page filled in: ``web.admin.add_another``.) Set
    on the registered
    instances for ``arxii`` models only, at ready() with the other registry-wide
    extras; Evennia's and Django's own admins keep their defaults. An admin that
    refuses adds (``has_add_permission`` False) never shows the button, since
    Django gates it on add permission.
    """
    from django.contrib import admin  # noqa: PLC0415

    from world.apps import ArxiiConfig  # noqa: PLC0415

    for model, instance in admin.site._registry.items():  # noqa: SLF001
        if model._meta.app_label == ArxiiConfig.label:  # noqa: SLF001
            instance.save_as = True
