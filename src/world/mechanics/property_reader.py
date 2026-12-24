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

Every read comes from a list kept on a row the identity map holds, so a repeat read costs no
query (#5350): the holder's stored rows (``cached_object_properties`` on the object), its
active persona's tags (``Persona.cached_properties``), its conditions (its own handler's rows)
and the properties each condition template and stage lists (``cached_properties`` on each). A
holder or a template read cold has its list filled in one query for all the cold rows at once.

Writers drop the lists. A stored row's own writers do it (``ObjectProperty`` is a
``PopsParentRowsMixin``), and an edit of a template's or a stage's properties does too
(``SharedRows``, #5789). A persona's tags are a plain many-to-many, so each writer of one calls
``forget_listed_properties`` after it writes.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from evennia_extensions.cached_property import fill_cold_lists, pop_cached_rows
from world.conditions.handlers import fill_condition_rows
from world.mechanics.models import ObjectProperty

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.conditions.models import ConditionInstance
    from world.mechanics.models import Property

#: The cached list each owner keeps of the properties it lists (a template, a stage, a persona).
LISTED = "cached_properties"
#: The cached list of the stored rows an object holds.
STORED = "cached_object_properties"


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


def forget_listed_properties(*owners: Any) -> None:
    """Drop the cached list of properties each owner lists, after a write to its ``properties``.

    Every writer of a persona's ``properties`` calls it with the rows it wrote, since a
    many-to-many write calls no ``save()`` of the owner. A condition template's and a stage's
    list is a ``SharedRows``, which an edit drops by itself. A write inside a transaction drops
    the list again on commit.
    """
    for owner in owners:
        pop_cached_rows(type(owner), owner.pk, LISTED)


def _read(
    holders: Sequence["ObjectDB"],  # noqa: OBJECTDB_PARAM - see read_properties
    *,
    only: int | None,
) -> dict[int, dict[int, PropertyReading]]:
    readings: dict[int, dict[int, PropertyReading]] = {holder.pk: {} for holder in holders}
    for holder_pk, property_id, value, shows in (
        *_stored(holders, only),
        *_persona_tags(holders, only),
        *_condition_grants(holders, only),
    ):
        held = readings[holder_pk]
        seen = held.get(property_id, NO_PROPERTY)
        held[property_id] = PropertyReading(value=max(seen.value, value), shows=seen.shows or shows)
    return readings


def _stored(
    holders: Sequence["ObjectDB"],  # noqa: OBJECTDB_PARAM - see read_properties
    only: int | None,
) -> list[tuple[int, int, int, bool]]:
    fill_cold_lists(
        holders,
        STORED,
        lambda ids: (
            (row.object_id, row) for row in ObjectProperty.objects.filter(object_id__in=ids)
        ),
    )
    return [
        (holder.pk, row.property_id, row.value, True)
        for holder in holders
        for row in holder.cached_object_properties
        if row.value > 0 and only in (None, row.property_id)
    ]


def _active_personas(
    holders: Sequence["ObjectDB"],  # noqa: OBJECTDB_PARAM - see read_properties
) -> dict[int, Any]:
    """The face each character holder presents as, by the holder's pk.

    A holder with no sheet, or none with a primary persona, has no face.
    """
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    faces: dict[int, Any] = {}
    for holder in holders:
        sheet = holder.character_sheet
        if sheet is None:
            continue
        try:
            faces[holder.pk] = active_persona_for_sheet(sheet)
        except Persona.DoesNotExist:
            continue
    return faces


def _persona_tags(
    holders: Sequence["ObjectDB"],  # noqa: OBJECTDB_PARAM - see read_properties
    only: int | None,
) -> list[tuple[int, int, int, bool]]:
    """Tags on each holder's active persona: the face it presents as, else its primary."""
    from world.scenes.models import Persona  # noqa: PLC0415

    faces = _active_personas(holders)
    through = Persona.properties.through
    fill_cold_lists(
        faces.values(),
        LISTED,
        lambda ids: (
            (row.persona_id, row.property)
            for row in through.objects.filter(persona_id__in=ids).select_related("property")
        ),
    )
    return [
        (holder_pk, prop.pk, GRANTED_VALUE, True)
        for holder_pk, persona in faces.items()
        for prop in persona.cached_properties
        if only in (None, prop.pk)
    ]


def conditions_listing(
    holders: Sequence["ObjectDB"],  # noqa: OBJECTDB_PARAM - see read_properties
    prop: "Property",
) -> list["ConditionInstance"]:
    """The active conditions on the holders whose template or current stage lists ``prop``."""
    return [
        instance
        for found in _active_conditions(holders).values()
        for instance in found
        if any(listed.pk == prop.pk for listed in _listed_by(instance))
    ]


def _listed_by(instance: "ConditionInstance") -> list["Property"]:
    """The properties a condition's template lists, then those its current stage does."""
    listed = list(instance.condition.cached_properties)
    if instance.current_stage_id:
        listed.extend(instance.current_stage.cached_properties)
    return listed


def _active_conditions(
    holders: Sequence["ObjectDB"],  # noqa: OBJECTDB_PARAM - see read_properties
) -> dict[int, list["ConditionInstance"]]:
    """The active conditions on each holder, with every property list they need filled."""
    from world.conditions.models import ConditionStage, ConditionTemplate  # noqa: PLC0415

    handlers = [holder.conditions for holder in holders]
    fill_condition_rows(handlers)
    instances: dict[int, list[ConditionInstance]] = {
        holder.pk: handler.current() for holder, handler in zip(holders, handlers, strict=True)
    }
    held = [i for found in instances.values() for i in found]
    for model, key, owners in (
        (ConditionTemplate, "conditiontemplate", {i.condition for i in held}),
        (ConditionStage, "conditionstage", {i.current_stage for i in held if i.current_stage_id}),
    ):
        through = model.properties.through
        fill_cold_lists(
            owners,
            LISTED,
            lambda ids, through=through, key=key: (
                (getattr(row, f"{key}_id"), row.property)
                for row in through.objects.filter(**{f"{key}_id__in": ids}).select_related(
                    "property"
                )
            ),
        )
    return instances


def _condition_grants(
    holders: Sequence["ObjectDB"],  # noqa: OBJECTDB_PARAM - see read_properties
    only: int | None,
) -> list[tuple[int, int, int, bool]]:
    """Properties the active conditions on each holder list, on the template or its stage."""
    return [
        (holder_pk, prop.pk, GRANTED_VALUE, instance.condition.is_visible_to_others)
        for holder_pk, found in _active_conditions(holders).items()
        for instance in found
        for prop in _listed_by(instance)
        if only in (None, prop.pk)
    ]
