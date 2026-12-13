"""Which ``TechniqueFunction`` values a technique counts as (#2443, #5403).

Staff tag a technique's functions. One is also read off its applied conditions: a technique
that applies a magical sight (a condition raising a sight capability, #5423) is a perception
technique, tagged or not, so casting it is a perception cast for everything that answers one.
Every reader of a technique's functions asks here.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from django.db.models import CharField, Q, Value

from world.conditions.sight import is_sight, sight_condition_q
from world.magic.constants import TechniqueFunction
from world.magic.models.techniques import TechniqueAppliedCondition, TechniqueFunctionTag

if TYPE_CHECKING:
    from world.magic.models import Technique


def functions_of(technique: Technique) -> frozenset[str]:
    """The functions ``technique`` counts as, from its cached tags and applied conditions."""
    functions = {tag.function for tag in technique.cached_function_tags}
    if any(is_sight(row.condition) for row in technique.cached_condition_applications):
        functions.add(TechniqueFunction.PERCEPTION)
    return frozenset(functions)


def carries_function_q(function: str) -> Q:
    """``functions_of`` as a filter on ``Technique``. Follow it with ``.distinct()``."""
    query = Q(function_tags__function=function)
    if function == TechniqueFunction.PERCEPTION:
        query |= sight_condition_q("condition_applications__condition__")
    return query


def function_tags_by_technique(techniques: Sequence[Technique]) -> dict[int, list[str]]:
    """Each technique's function values, ordered, keyed by technique pk: one query (#4918).

    The many-technique form of ``functions_of``, read fresh with ``values_list``, so a reader
    of many techniques needs no prefetch onto the identity-mapped rows. A technique with no
    function maps to ``[]``; no query when ``techniques`` is empty.
    """
    by_technique: dict[int, list[str]] = {t.pk: [] for t in techniques}
    if not by_technique:
        return by_technique
    tagged = (
        TechniqueFunctionTag.objects.filter(technique_id__in=by_technique)
        .order_by()
        .values_list("technique_id", "function")
    )
    sights = (
        TechniqueAppliedCondition.objects.filter(
            sight_condition_q("condition__"), technique_id__in=by_technique
        )
        .order_by()
        .annotate(function=Value(TechniqueFunction.PERCEPTION.value, output_field=CharField()))
        .values_list("technique_id", "function")
    )
    # A union keeps one row for a technique both tagged and putting up a sight.
    for technique_id, function in tagged.union(sights).order_by("function"):
        by_technique[technique_id].append(function)
    return by_technique
