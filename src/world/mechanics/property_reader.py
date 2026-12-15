"""The one property reader (#5350).

A holder has a property by three routes, and every server-side read of "does this have that
property" asks here:

- a stored ``ObjectProperty`` row, whose ``value`` is its magnitude and which always shows;
- a tag on the holder's active persona (value 1, shows);
- an active condition whose template or current stage lists the property (value 1). It shows
  when the template says its conditions are visible to others
  (``ConditionTemplate.is_visible_to_others``), so gills show and magical water breathing
  does not.

A granted property carries no magnitude, so it meets a presence check (1) and nothing above
it. The reading's value is the highest among the sources; it shows when any source that
grants it shows. A holder with no source reads ``PropertyReading(0, False)``.

The reader leaves the aerial read alone (``world.areas.positioning.services``): a condition
may grant ``aerial`` as a property without giving flight.

Conditions come from the holder's own handler (``holder.conditions``), which keeps its rows
after the first read. The reads that remain are the stored rows, the persona's tags, and the
properties a template or stage lists.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db.models import F, Q

from world.conditions.handlers import fill_condition_rows
from world.mechanics.models import ObjectProperty

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.conditions.models import ConditionInstance
    from world.mechanics.models import Property


@dataclass(frozen=True)
class PropertyReading:
    """How a holder carries one property."""

    value: int  # 0 when the holder has no source of the property
    shows: bool  # True when a source that shows grants it


NO_PROPERTY = PropertyReading(value=0, shows=False)

#: A granted property (a persona tag, a condition) has no magnitude of its own.
GRANTED_VALUE = 1


def read_property(
    holder: "ObjectDB",  # noqa: OBJECTDB_PARAM - any object may carry a property (a prop, a room)
    prop: "Property",
) -> PropertyReading:
    """How ``holder`` carries ``prop``: its value and whether the holder shows it."""
    return _read([holder], only=prop.pk)[holder.pk].get(prop.pk, NO_PROPERTY)


def read_properties(
    holders: Sequence["ObjectDB"],  # noqa: OBJECTDB_PARAM - any object may carry a property
) -> dict[int, dict[int, PropertyReading]]:
    """Every property each holder carries, as ``{holder pk: {property pk: reading}}``.

    Every holder is a key, with an empty dict when it carries nothing. A property a holder
    does not carry is absent from its dict.
    """
    return _read(holders, only=None)


def _read(
    holders: Sequence["ObjectDB"],  # noqa: OBJECTDB_PARAM - see read_properties
    *,
    only: int | None,
) -> dict[int, dict[int, PropertyReading]]:
    readings: dict[int, dict[int, PropertyReading]] = {holder.pk: {} for holder in holders}
    for holder_pk, property_pk, value, shows in (
        *_stored(readings, only),
        *_persona_tags(holders, only),
        *_condition_grants(holders, only),
    ):
        held = readings[holder_pk]
        seen = held.get(property_pk, NO_PROPERTY)
        held[property_pk] = PropertyReading(value=max(seen.value, value), shows=seen.shows or shows)
    return readings


def _stored(
    readings: dict[int, dict[int, PropertyReading]], only: int | None
) -> list[tuple[int, int, int, bool]]:
    rows = ObjectProperty.objects.filter(object_id__in=list(readings))
    if only is not None:
        rows = rows.filter(property_id=only)
    return [
        (object_id, property_id, value, True)
        for object_id, property_id, value in rows.values_list("object_id", "property_id", "value")
        if value > 0
    ]


def _persona_tags(
    holders: Sequence["ObjectDB"],  # noqa: OBJECTDB_PARAM - see read_properties
    only: int | None,
) -> list[tuple[int, int, int, bool]]:
    """Tags on each holder's active persona: the face it presents as, else its primary.

    A character's sheet shares the object's pk, so one read reaches every holder's persona
    without fetching its sheet.
    """
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    holder_ids = [holder.pk for holder in holders]
    tags = Persona.properties.through.objects.filter(
        Q(persona__character_sheet__active_persona=F("persona"))
        | Q(
            persona__character_sheet__active_persona__isnull=True,
            persona__persona_type=PersonaType.PRIMARY,
        ),
        persona__character_sheet_id__in=holder_ids,
    )
    if only is not None:
        tags = tags.filter(property_id=only)
    return [
        (sheet_id, property_id, GRANTED_VALUE, True)
        for sheet_id, property_id in tags.values_list("persona__character_sheet_id", "property_id")
    ]


def _condition_grants(
    holders: Sequence["ObjectDB"],  # noqa: OBJECTDB_PARAM - see read_properties
    only: int | None,
) -> list[tuple[int, int, int, bool]]:
    """Properties the active conditions on each holder list, on the template or its stage."""
    from world.conditions.models import ConditionStage, ConditionTemplate  # noqa: PLC0415

    handlers = [holder.conditions for holder in holders]
    fill_condition_rows(handlers)
    instances: dict[int, list[ConditionInstance]] = {
        holder.pk: handler.current() for holder, handler in zip(holders, handlers, strict=True)
    }
    templates = {i.condition_id for held in instances.values() for i in held}
    stages = {i.current_stage_id for held in instances.values() for i in held if i.current_stage_id}
    if not templates:
        return []

    def listed(model: type, key: str, ids: set[int]) -> dict[int, list[int]]:
        rows = model.properties.through.objects.filter(**{f"{key}_id__in": list(ids)})
        if only is not None:
            rows = rows.filter(property_id=only)
        found: dict[int, list[int]] = {}
        for owner_id, property_id in rows.values_list(f"{key}_id", "property_id"):
            found.setdefault(owner_id, []).append(property_id)
        return found

    by_template = listed(ConditionTemplate, "conditiontemplate", templates)
    by_stage = listed(ConditionStage, "conditionstage", stages) if stages else {}
    grants: list[tuple[int, int, int, bool]] = []
    for holder_pk, held in instances.items():
        for instance in held:
            shows = instance.condition.is_visible_to_others
            property_ids = by_template.get(instance.condition_id, [])
            if instance.current_stage_id:
                property_ids = [*property_ids, *by_stage.get(instance.current_stage_id, [])]
            grants.extend((holder_pk, pid, GRANTED_VALUE, shows) for pid in property_ids)
    return grants
