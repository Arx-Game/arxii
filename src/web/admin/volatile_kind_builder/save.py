"""Saving one volatile object kind (#4154): the property, its detonation, its applications.

Everything is written in one ``transaction.atomic()``. The forms are plain forms, so
nothing has touched an identity-mapped row by the time this runs; the view still keeps
every row this writes in a ``CacheGuard`` so a save that raises part way puts the cached
rows back. Rows that are credited content (the property and each application) are
stamped for the operator only when the save wrote them.
"""

from __future__ import annotations

from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.db import transaction

from core.identity_map import CacheGuard
from web.admin.authoring.credit import stamp_written
from web.admin.volatile_kind_builder.forms import (
    ApplicationRowForm,
    BaseApplicationFormSet,
    DetonationForm,
    PropertyForm,
)
from world.contributors.models import ContentContributor
from world.mechanics.models import (
    Application,
    ChallengeTemplate,
    ChallengeTemplateProperty,
    Property,
    PropertyDetonation,
)

#: The ``ChallengeTemplateProperty.value`` for "this challenge acts on this property":
#: the model default, and what the seeders and the barrier content write for a plain
#: link (``world/areas/positioning/barrier_content.py``). The value is not read as a
#: strength for a link like this one.
PLAIN_LINK_VALUE = 1


def kept_rows(prop: Property | None) -> list[object]:
    """Every saved row a save of this page can write, for the view's ``CacheGuard``."""
    if prop is None:
        return []
    rows: list[object] = [prop]
    detonation = PropertyDetonation.objects.filter(property=prop).first()
    if detonation is not None:
        rows.append(detonation)
    rows.extend(Application.objects.filter(target_property=prop))
    return rows


def watch_new_rows(guard: CacheGuard) -> None:
    """Note the cached rows now, so a rolled-back save's new ones are evicted."""
    guard.watch_created(Property, PropertyDetonation, Application, ChallengeTemplateProperty)


def _save_property(prop: Property | None, form: PropertyForm) -> tuple[Property, bool]:
    """Create or update the property; whether anything was written."""
    data = form.cleaned_data
    if prop is None:
        created = Property.objects.create(
            name=data["name"], category=data["category"], description=data["description"]
        )
        return created, True
    wanted = {
        "name": data["name"],
        "category": data["category"],
        "description": data["description"],
    }
    changed = [name for name, value in wanted.items() if getattr(prop, name) != value]
    for name in changed:
        setattr(prop, name, wanted[name])
    if changed:
        prop.save(update_fields=changed)
    return prop, bool(changed)


def _save_detonation(prop: Property, form: DetonationForm) -> None:
    data = form.cleaned_data
    detonation = PropertyDetonation.objects.filter(property=prop).first()
    if detonation is None:
        PropertyDetonation.objects.create(
            property=prop,
            consequence_pool=data["consequence_pool"],
            amplify_percent=data["amplify_percent"],
        )
        return
    changed = []
    for name in ("consequence_pool", "amplify_percent"):
        if getattr(detonation, name) != data[name]:
            setattr(detonation, name, data[name])
            changed.append(name)
    if changed:
        detonation.save(update_fields=changed)


def _link_template(template: ChallengeTemplate, prop: Property) -> None:
    """The template lists the property, so a set-off is offered and re-checked against it.

    The combat path only offers a non-technique set-off, and only re-validates a
    declared one, when the challenge template lists the property; without this row a
    declared set-off is silently skipped.
    """
    ChallengeTemplateProperty.objects.get_or_create(
        challenge_template=template, property=prop, defaults={"value": PLAIN_LINK_VALUE}
    )


def _save_application(prop: Property, form: ApplicationRowForm) -> Application | None:
    """Create or update one application; the row when it was written, else ``None``."""
    data = form.cleaned_data
    template = data["default_template"]
    pk = data.get("application")
    if pk is None:
        row = Application.objects.create(
            name=data["name"],
            capability=data["capability"],
            target_property=prop,
            default_template=template,
        )
        written: Application | None = row
    else:
        row = Application.objects.get(pk=pk, target_property=prop)
        wanted = {
            "name": data["name"],
            "capability": data["capability"],
            "default_template": template,
        }
        changed = [name for name, value in wanted.items() if getattr(row, name) != value]
        for name in changed:
            setattr(row, name, wanted[name])
        if changed:
            row.save(update_fields=changed)
        written = row if changed else None
    if template is not None:
        _link_template(template, prop)
    return written


def save_kind(  # noqa: PLR0913 - the page's three layers and who is saving
    prop: Property | None,
    property_form: PropertyForm,
    detonation_form: DetonationForm,
    applications: BaseApplicationFormSet,
    contributor: ContentContributor,
    user_pk: int,
) -> Property:
    """Write the whole page in one transaction and credit the credited rows it wrote."""
    with transaction.atomic():
        saved, property_written = _save_property(prop, property_form)
        _save_detonation(saved, detonation_form)
        credited: list[Property | Application] = [saved] if property_written else []
        for form in applications.changed_rows():
            row = _save_application(saved, form)
            if row is not None:
                credited.append(row)
        for row in credited:
            stamp_written(row, contributor)
        LogEntry.objects.log_actions(
            user_pk,
            [saved],
            ADDITION if prop is None else CHANGE,
            change_message="Saved on the Volatile object kind builder (#4154)",
        )
    return saved
