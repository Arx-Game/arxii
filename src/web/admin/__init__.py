"""Custom Django admin site for Arx II with app grouping."""

from django.conf import settings
from django.contrib import admin
from django.urls import reverse

from core.app_domains import domain_of


def with_mixin_first(mixin: type, admin_class: type[admin.ModelAdmin]) -> type[admin.ModelAdmin]:
    """``admin_class`` rebuilt with ``mixin`` first in its MRO, under its own name.

    First in the MRO so the admin's own override of a hook runs inside the mixin's and
    cannot skip it. ``register`` builds every site-wide admin behaviour this way
    (refused-save restore, credit defaults, "Save and add another"), so no admin lists
    one of those mixins itself.
    """
    if issubclass(admin_class, mixin):
        return admin_class
    return type(
        admin_class.__name__,
        (mixin, admin_class),
        {
            "__module__": admin_class.__module__,
            "__qualname__": admin_class.__qualname__,
            "__doc__": admin_class.__doc__,
        },
    )


class ArxAdminSite(admin.AdminSite):
    """
    Custom admin site that draws each first-party sub-package as its own block, sorts
    the blocks into named groups (``APP_GROUPS``) and folds the smallest blocks into a
    neighbour (``BLOCK_MERGES``).
    """

    site_header = "Arx II Administration"
    site_title = "Arx II Admin"
    index_title = "Game Management"

    def login(self, request, extra_context=None):
        """Route admin sign-in through allauth so 2FA staff can't skip it.

        Django's stock ``AdminSite.login`` calls ``auth.login()`` directly and
        never runs allauth's login stages, so a 2FA-enrolled staff account
        could be entered here on its password alone. allauth's decorator
        sends an anonymous visitor to ``settings.LOGIN_URL`` (the React
        ``/login`` page) with ``?next=``, and the site login carries the 2FA
        stage (#3591, decision 11).

        The import is deferred: this module is imported from
        ``server/conf/settings.py`` itself, before Django's app registry is
        ready, and ``allauth.account.decorators`` transitively imports
        ``django.contrib.auth.base_user`` at module load time.
        """
        from allauth.account.decorators import secure_admin_login  # noqa: PLC0415

        return secure_admin_login(super().login)(request, extra_context)

    def index(self, request, extra_context=None):
        """The front page, with the Combat roles panel above the app groups (#4857).

        It lists the pages in use; ``?all=1`` lists every page (#5600).
        """
        from web.admin.combat_roles import combat_roles_links  # noqa: PLC0415

        context = {
            "combat_roles_links": combat_roles_links(request.user),
            "is_front_page": True,
            "show_all_pages": request.GET.get("all") == "1",
            **(extra_context or {}),
        }
        return super().index(request, context)

    def each_context(self, request):
        """Django's context for every admin page, plus whether the short list hides a page."""
        from web.admin.pages_in_use import some_pages_hidden  # noqa: PLC0415

        context = super().each_context(request)
        context["some_pages_hidden"] = some_pages_hidden(context["available_apps"])
        return context

    def admin_view(self, view, cacheable=False):
        """Send an anonymous visitor straight to the site login, not `/admin/login/`.

        Django's stock ``admin_view`` gates every staff page behind
        ``has_permission`` and, on an anonymous request, redirects hard-coded to
        ``reverse("admin:login")``. That would still show the correct login page
        eventually -- our overridden ``login`` above forwards there -- but only
        after a redundant hop through the admin's own login URL. Redirecting
        straight to ``settings.LOGIN_URL`` here collapses that into the single
        redirect players and staff otherwise get everywhere else in the site
        (#3591, decision 11).

        Only the anonymous case is short-circuited. A signed-in request (wrong
        permissions, inactive staff, or anything else) falls straight through to
        Django's own wrapped view, which still runs ``has_permission``,
        ``csrf_protect``, and ``never_cache``, and still reaches ``login()`` ->
        allauth's ``secure_admin_login`` -> ``PermissionDenied`` -> a 403 for a
        signed-in non-staff user. Redirecting that case to the site login too
        would drop the 403 and risk a redirect loop if the login page ever
        auto-forwards an already-signed-in visitor to ``next``.
        """
        wrapped = super().admin_view(view, cacheable)

        def redirect_anonymous_to_site_login(request, *args, **kwargs):
            if request.user.is_anonymous:
                # Deferred like Django's own admin_view defers this same import:
                # it keeps django.contrib.admin from pulling in
                # django.contrib.auth.models at import time.
                from django.contrib.auth.views import redirect_to_login  # noqa: PLC0415

                if request.path != reverse("admin:logout", current_app=self.name):
                    return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
            return wrapped(request, *args, **kwargs)

        return redirect_anonymous_to_site_login

    def register(self, model_or_iterable, admin_class=None, **options):
        """Register as Django does, with every admin over shared rows protected (#4626).

        Every model here is an identity-mapped ``SharedMemoryModel`` (ADR-0008), and
        validating an admin form writes the posted values onto the one cached object
        every reader shares. ``with_refused_save_restore`` puts
        ``RefusedSaveRestoreMixin`` first in the admin's MRO, so a refused or failed
        save on its change page or list edit leaves the rows as stored. Done here, the
        one door every registration (ours, Evennia's, ``@admin.register``) comes
        through, so no admin has to remember it; ADR-4626. The same door gives every
        admin over credited rows ``AutomaticCreditMixin``, so the credit fields are on
        no form, are set on save and show on the row's History page
        (``automatic_credit``, #5596), and every first-party admin
        ``AddAnotherKeepsFieldsMixin``, so "Save and add another" opens the next add
        page holding the saved row's values (``add_another``, #5594), and
        ``RecordsChangedValuesMixin``, so the row's History page lists what each save
        changed, before and after (``change_values``, #5599).

        The imports are deferred for the same reason as ``login``'s: this module loads
        from settings, before the app registry is ready.
        """
        from django.db.models.base import ModelBase  # noqa: PLC0415

        from web.admin.add_another import AddAnotherKeepsFieldsMixin  # noqa: PLC0415
        from web.admin.authoring.identity_map import with_refused_save_restore  # noqa: PLC0415
        from web.admin.automatic_credit import with_automatic_credit  # noqa: PLC0415
        from web.admin.change_values import RecordsChangedValuesMixin  # noqa: PLC0415

        admin_class = admin_class or admin.ModelAdmin
        models = (
            [model_or_iterable] if isinstance(model_or_iterable, ModelBase) else model_or_iterable
        )
        for model in models:
            admin_class_for_model = admin_class
            if model._meta.app_label == self._COLLAPSED_APP_LABEL:  # noqa: SLF001
                for mixin in (AddAnotherKeepsFieldsMixin, RecordsChangedValuesMixin):
                    admin_class_for_model = with_mixin_first(mixin, admin_class_for_model)
            admin_class_for_model = with_automatic_credit(model, admin_class_for_model)
            super().register(
                model, with_refused_save_restore(model, admin_class_for_model), **options
            )

    # The single Django app_label the #2906 collapse merged every first-party
    # model onto (see ``world/apps.py``'s ``ArxiiConfig.label``). This is the
    # only app_label ``_split_by_domain``/``_domain_key`` ever need to treat
    # specially -- every other app_dict entry is still a genuinely separate
    # installed Django app, unaffected by the collapse.
    _COLLAPSED_APP_LABEL = "arxii"

    # The front page's groups. Each lists the blocks it holds by block key: a
    # first-party sub-package's domain (``core.app_domains.domain_of``), or a separate
    # installed app's label. A block listed nowhere is drawn in "Other" at the end, and
    # ``tests/test_admin_site.py`` fails for it, so a new sub-package with an admin page
    # has to be given a group here or folded into a neighbour's block through
    # ``BLOCK_MERGES`` below.
    APP_GROUPS = {
        "characters": [
            "character_creation",
            "character_sheets",
            "classes",
            "species",
            "traits",
            "skills",
            "distinctions",
            "quirks",
            "forms",
            "progression",
            "roster",
            "goals",
            "achievements",
            "relationships",
        ],
        "magic": [
            "magic",
            "worship",
            "covenants",
            "ceremonies",
            "dreams",
        ],
        "rules": [
            "combat",
            "battles",
            "companions",
            "standoffs",
            "conditions",
            "checks",
            "mechanics",
            "actions",
            "vitals",
            "captivity",
        ],
        "society": [
            "societies",
            "justice",
            "currency",
            "agriculture",
            "items",
            "buildings",
            "tasking",
            "tavern_games",
            "npc_services",
        ],
        "grid": [
            "areas",
            "locations",
            "apartments",
            "room_features",
            "travel",
            "weather",
            "game_clock",
        ],
        "stories": [
            "stories",
            "scenes",
            "gm",
            "missions",
            "events",
            "narrative",
            "clues",
            "secrets",
            "codex",
            "journals",
        ],
        "players": [
            "accounts",
            "evennia_extensions",
            "consent",
            "boundaries",
            "player_submissions",
            "channels",
        ],
        "system": [
            "server",
            "behaviors",
            "core_management",
            "flows",
            "contributors",
            "help",
            "admin",
            "contenttypes",
            "sessions",
        ],
    }

    # Each group's heading. The page draws the groups in this order.
    GROUP_NAMES = {
        "recent": "Pinned",
        "characters": "Characters",
        "magic": "Magic and faith",
        "rules": "Combat and rules",
        "society": "Society and economy",
        "grid": "Grid",
        "stories": "Stories and play",
        "players": "Players and safety",
        "system": "System",
        "other": "Other",
    }

    # Small blocks drawn inside a neighbour's block: the block's key -> the key of the
    # block that holds its models on the page. Display only. Each model keeps its own
    # domain (``model["domain"]``), which is what a pin, an export tick and the content
    # repo's folders are keyed on, so none of those move.
    BLOCK_MERGES = {
        "messengers": "channels",
        "boards": "channels",
        "account": "accounts",
        "socialaccount": "accounts",
        "mfa": "accounts",
        "registration": "accounts",
        "auth": "accounts",
        # Evennia's own comms tables sit with its other tables, not in Communication:
        # its ChannelDB is also titled "Channels", and two rows with one name in one
        # block cannot be told apart.
        "comms": "server",
        "objects": "server",
        "scripts": "server",
        "typeclasses": "server",
        "sites": "server",
        "flatpages": "server",
        "downtime": "server",
        "action_points": "vitals",
        "fatigue": "vitals",
        "military": "battles",
        "ships": "battles",
        "predators": "combat",
        "instances": "locations",
        "realms": "societies",
        "tarot": "character_creation",
        "pacts": "worship",
        "estates": "currency",
        "assets": "npc_services",
        "projects": "buildings",
    }

    # A block's heading where the titled key would misread, or where the block holds
    # more than its key names.
    BLOCK_NAMES = {
        "channels": "Communication",
        "accounts": "Accounts",
        "server": "Server",
        "vitals": "Vitals, Fatigue and Action Points",
        "battles": "Battles, Armies and Ships",
        "currency": "Currency and Estates",
        "npc_services": "NPC Services and Assets",
        "buildings": "Buildings and Projects",
        "gm": "GM",
    }

    def _index_sort_key(self, entry: dict) -> str:
        """A model's place in its admin home module: its name, unless its admin names a key.

        ``index_sort_key`` on a ModelAdmin keeps related pages together, as the item
        template family pages sit beside Item templates (#5041).
        """
        model_admin = self._registry.get(entry.get("model"))
        # Optional on any admin, Evennia's and third-party ones included, so no attribute access.
        key = getattr(model_admin, "index_sort_key", None)  # noqa: GETATTR_LITERAL
        return key or entry["name"]

    def _build_recent_models(self, app_dict, excluded):
        """Build list of pinned models with export exclusion status.

        ``pin.app_label`` holds a *domain* value (``core.app_domains.domain_of``,
        written by ``web.admin.views.toggle_pin_model`` — #2906). ``app_dict``
        here is the ALREADY-``_split_by_domain``-split dict ``get_app_list``
        builds, so its first-party entries are keyed by that same domain
        value and this still keys straight in.
        """
        from web.admin.models import AdminPinnedModel  # noqa: PLC0415
        from web.admin.pages_in_use import IN_USE  # noqa: PLC0415

        recent_models = []
        for pin in AdminPinnedModel.objects.all():
            app_key = pin.app_label
            if app_key not in app_dict:
                continue
            for model in app_dict[app_key]["models"]:
                if model["object_name"].lower() == pin.model_name.lower():
                    recent_models.append(
                        {
                            **model,
                            "pinned": True,
                            IN_USE: True,
                            "export_excluded": (app_key, model["object_name"].lower()) in excluded,
                        }
                    )
                    break
        return recent_models

    @classmethod
    def _domain_key(cls, app):
        """Return the domain bucketing key for an ``app_dict`` entry.

        For every entry EXCEPT the collapsed ``arxii`` one, ``app["app_label"]``
        already *is* the right key — these are genuinely separate installed
        Django apps (``auth``, ``sites``, ``socialaccount``, ...) that #2906
        never touched, so their real app_label is exactly what pre-collapse
        bucketing used. Calling ``domain_of()`` on them is wrong: it recovers
        a domain from the *module* path (``django.contrib.auth.models`` ->
        ``"django"``), which doesn't match their app_label and would silently
        drop them into the "Other" group.

        The one entry that DOES need ``domain_of()`` is ``arxii`` itself,
        since #2906 merged every first-party model onto that single label —
        any model's ``domain_of()`` value stands in for the whole entry.
        In practice ``get_app_list`` splits that entry via
        ``_split_by_domain`` before this is ever called, so this branch is
        defensive (keeps ``_domain_key`` correct if ever called on a
        pre-split ``app_dict``, e.g. directly from a test).
        """
        if app["app_label"] != cls._COLLAPSED_APP_LABEL:
            return app["app_label"]
        models = app.get("models") or []
        if not models:
            return app["app_label"]
        return domain_of(models[0]["model"])

    @classmethod
    def _domain_display_name(cls, domain):
        """Turn a block key (e.g. ``"character_creation"``) into its heading."""
        return cls.BLOCK_NAMES.get(domain) or domain.replace("_", " ").title()

    @classmethod
    def _split_by_domain(cls, app_dict):
        """Split the collapsed ``arxii`` app_dict entry into per-domain pseudo-apps.

        Pre-#2906, one Django app == one domain == one ``app_dict`` entry, so
        the admin index naturally grouped and displayed each domain as its
        own app block. The single-app collapse merged every first-party
        model onto one Django app_label (``arxii``), so ``_build_app_dict``
        now returns exactly one entry holding every first-party model (539
        as of #2906). Splitting that entry back out by ``domain_of()`` here
        restores the pre-collapse entry-per-domain shape for grouping and
        display purposes.

        This never touches ``model["admin_url"]``/``model["add_url"]`` — those
        were already built by Django's own ``_build_app_dict`` from the real
        (collapsed) app_label, so the change-list/add links keep resolving.
        The pseudo-entries' own ``app_url`` is set to ``""`` (like the
        existing "Pinned" pseudo-app) rather than a per-domain change-list
        page, since ``admin:app_list`` only accepts real, installed
        app_labels — a domain isn't one.

        Every other (non-collapsed) app_dict entry passes through unchanged:
        those are still genuinely separate installed Django apps (allauth,
        Evennia's own apps, ...) that #2906 never touched.
        """
        split = {}
        for app in app_dict.values():
            if app["app_label"] != cls._COLLAPSED_APP_LABEL:
                split[app["app_label"]] = app
                continue
            domain_groups: dict[str, list] = {}
            for model in app["models"]:
                domain_groups.setdefault(domain_of(model["model"]), []).append(model)
            for domain, models in domain_groups.items():
                split[domain] = {
                    "name": cls._domain_display_name(domain),
                    "app_label": domain,
                    "app_url": "",
                    "has_module_perms": app["has_module_perms"],
                    "models": models,
                }
        return split

    def _mark_export_exclusion(self, app, excluded, app_label_key):
        """Mark each model in a block with its domain and its export exclusion status."""
        for model in app["models"]:
            model["domain"] = app_label_key
            model["export_excluded"] = (
                app_label_key,
                model["object_name"].lower(),
            ) in excluded

    @classmethod
    def _merge_blocks(cls, app_dict):
        """Fold each ``BLOCK_MERGES`` block into the block that holds it on the page.

        The holding block takes the folded block's models. It is made here when the
        viewer can see none of the holding block's own models, so the folded ones are
        never dropped. A block that holds another's models takes its ``BLOCK_NAMES``
        heading and has no ``app_url``: Django's own app page would list only the one
        real app.
        """
        merged = {key: app for key, app in app_dict.items() if key not in cls.BLOCK_MERGES}
        for key, app in app_dict.items():
            host_key = cls.BLOCK_MERGES.get(key)
            if host_key is None:
                continue
            host = merged.get(host_key)
            if host is None:
                host = {
                    "app_label": host_key,
                    "has_module_perms": app["has_module_perms"],
                    "models": [],
                }
                merged[host_key] = host
            host["models"] = [*host["models"], *app["models"]]
            host["name"] = cls._domain_display_name(host_key)
            host["app_url"] = ""
        return merged

    def get_app_list(self, request, app_label=None):
        """Return the app list, the Pinned block first, each page marked in use or not."""
        from web.admin.models import AdminExcludedModel  # noqa: PLC0415
        from web.admin.pages_in_use import mark_pages_in_use  # noqa: PLC0415

        app_dict = self._build_app_dict(request, app_label)
        # Restore the pre-collapse entry-per-domain shape (#2906 Task 5b):
        # otherwise every first-party model shares one merged "arxii" entry.
        app_dict = self._split_by_domain(app_dict)

        # Get excluded models for export
        excluded = {(e.app_label, e.model_name.lower()) for e in AdminExcludedModel.objects.all()}

        # Each model is marked with its own domain before any block is folded into
        # another, so an export tick still names the model's domain afterwards.
        for app in app_dict.values():
            self._mark_export_exclusion(app, excluded, self._domain_key(app))

        # Build the Pinned block from pinned models (keyed by domain, so before folding)
        recent_models = self._build_recent_models(app_dict, excluded)

        # The front page and the sidebar list the pages in use: pinned, or saved on
        # lately by this account (#5600). Every page is marked here, on the entries the
        # folded blocks below still share.
        mark_pages_in_use(
            request.user,
            [model for app in app_dict.values() for model in app["models"]],
            [model["model"] for model in recent_models],
        )

        app_dict = self._merge_blocks(app_dict)

        # Create app_to_group mapping
        app_to_group = {}
        for group_name, app_labels in self.APP_GROUPS.items():
            for label in app_labels:
                app_to_group[label] = group_name

        # Sort apps into groups, in the order the page draws them
        grouped_apps = {group: [] for group in self.GROUP_NAMES}

        # Add the Pinned block as a pseudo-app if there are pinned models
        if recent_models:
            grouped_apps["recent"].append(
                {
                    "name": "Pinned",
                    "app_label": "_recent",
                    "app_url": "",
                    "has_module_perms": True,
                    "models": recent_models,
                    "app_group": "recent",
                    "app_group_name": "Pinned",
                }
            )

        for key, app in app_dict.items():
            group = app_to_group.get(key, "other")
            app["models"].sort(key=self._index_sort_key)
            app["app_group"] = group
            app["app_group_name"] = self.GROUP_NAMES[group]
            grouped_apps[group].append(app)

        for group in grouped_apps.values():
            group.sort(key=lambda x: x["name"])

        return [app for group in grouped_apps.values() for app in group]


# Create the custom admin site instance
arx_admin_site = ArxAdminSite(name="arx_admin")
