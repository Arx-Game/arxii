"""Which magical sights are up on a character, and using them up (#5403).

A sight is an ordinary condition whose template grants at least one reading
(``world.conditions.types.sight_grants``). The cast that applied it stamps its success
level on the instance. A look reads ``active_sight`` and, when the player chose to look
at a character, calls ``consume_sight`` after it has rendered. ``consume_sight`` uses up
cast sights only.
"""

from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.conditions.services import active_condition_instances_by_sheet, remove_condition
from world.conditions.types import ActiveSight, SightGrant, SightReading, sight_grants

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.conditions.models import ConditionInstance


def active_sight(sheet: "CharacterSheet") -> ActiveSight:
    """The sights up on ``sheet`` now. A pure read: nothing is removed.

    Suppressed, resolved and expired instances are left out. An expired sight stays in
    the table until the scheduler removes it, so the expiry is checked here.
    """
    now = timezone.now()
    instances = []
    best: dict[SightGrant, int | None] = {}
    for instance in active_condition_instances_by_sheet([sheet.pk]):
        if instance.resolved_at is not None:
            continue
        if instance.expires_at is not None and instance.expires_at <= now:
            continue
        grants = sight_grants(instance.condition)
        if not grants:
            continue
        instances.append(instance)
        level = instance.cast_success_level
        for grant in grants:
            held = best.get(grant)
            if grant not in best or (level is not None and (held is None or level > held)):
                best[grant] = level
    return ActiveSight(
        readings=tuple(SightReading(grant, best[grant]) for grant in SightGrant if grant in best),
        instances=tuple(instances),
    )


def cast_sights(sight: ActiveSight) -> list["ConditionInstance"]:
    """The sights in ``sight`` that a cast applied: the ones a chosen look uses up."""
    return [instance for instance in sight.instances if instance.cast_success_level is not None]


@transaction.atomic
def consume_sight(sheet: "CharacterSheet") -> None:
    """Use up every cast sight that is up on ``sheet``.

    Only a look the player chose to take at a character calls this. The look on entering
    a room and a glance leave the sights up. A sight no cast applied (a worn or lasting
    one, ``cast_success_level`` None) is not used up.
    """
    for instance in active_sight(sheet).instances:
        if instance.cast_success_level is not None:
            remove_condition(instance.target, instance.condition)
