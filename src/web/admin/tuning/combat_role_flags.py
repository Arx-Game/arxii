"""Missing combat content flags (#4906, slice 4 of #4843): gaps in a vow's combat kit.

Six Required content probes, each naming the rows it flags and the page that fixes each
one (``FlaggedRow``). They are tuning flags: the game runs with every one of them open,
nothing is blocked, and no save refuses a row for them. The two condition flags read the
combo map's own lists (``web.admin.combo_map.live``), so the flags and the map cannot
disagree about what sets or reads a condition. The two share one read of the map
(``combat_role_declarations``).

Every probe runs a fixed number of queries however many vows, picks, holders or
conditions there are, and however many source fields the combo map lists (#5352).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache, partial
from typing import TYPE_CHECKING
from urllib.parse import urlencode

from django.db.models import Exists, OuterRef, Q
from django.urls import reverse

from web.admin.tuning.required_content import (
    ContentDependency,
    CustomProbe,
    DependencyRow,
    DependencyTier,
    FlaggedRow,
    ProbeResult,
)

if TYPE_CHECKING:
    from django.db.models import Model

    from world.conditions.models import ConditionTemplate
    from world.covenants.models import CharacterCovenantRole


def _flags(rows: list[FlaggedRow]) -> ProbeResult:
    """A probe result naming ``rows``: present when there are none."""
    if not rows:
        return ProbeResult(present=True)
    return ProbeResult(present=False, missing=tuple(row.text for row in rows), flagged=tuple(rows))


def _vow_page(role_id: int) -> str:
    return reverse("admin_vow_builder", args=[role_id])


def _condition_map(template_id: int) -> str:
    return reverse("admin_combo_map_condition", args=[template_id])


def _probe_vow_no_picks() -> ProbeResult:
    """A vow with no focus pick to choose: none of its own, and none on its anchor.

    A sub-role holder chooses from the anchor vow's catalog as well as the sub-role's
    own (``focus_picks.choosable_role_ids``), so a sub-role whose anchor has picks is
    not flagged. Two queries.
    """
    from world.covenants.models import CovenantRole, VowFocusPick  # noqa: PLC0415

    with_picks = set(VowFocusPick.objects.values_list("covenant_role_id", flat=True))
    rows = [
        FlaggedRow(text=role.name, url=_vow_page(role.pk))
        for role in CovenantRole.objects.order_by("name")
        if role.pk not in with_picks and role.parent_role_id not in with_picks
    ]
    return _flags(rows)


def _probe_holder_over_budget() -> ProbeResult:
    """A live primary membership whose chosen picks at one level cost more than the budget.

    The price is ``pick_price`` and the budget ``focus_pick_budget()``, the same numbers
    ``validate_character_focus_pick`` refuses a save with; a row gets past that check by
    a later price or budget change. A secondary vow gets no picks and a left membership
    counts for nothing, so neither is read. Two queries: the choices, and the limits of
    every pick they name, summed per level by ``spent_by_membership_level`` (the kit view's
    sum too, #4918).
    """
    from web.admin.vow_builder.live import focus_pick_budget  # noqa: PLC0415
    from world.covenants.focus_picks import spent_by_membership_level  # noqa: PLC0415
    from world.covenants.models import CharacterVowFocusPick  # noqa: PLC0415

    budget = focus_pick_budget()
    choices = list(
        CharacterVowFocusPick.objects.filter(
            character_role__left_at__isnull=True, character_role__is_secondary=False
        ).select_related(
            "character_role__character_sheet__character", "character_role__covenant_role", "pick"
        )
    )
    totals = spent_by_membership_level(choices)
    memberships: dict[int, CharacterCovenantRole] = {
        choice.character_role_id: choice.character_role for choice in choices
    }
    changelist = reverse("admin:arxii_charactervowfocuspick_changelist")
    over: list[tuple[str, int, FlaggedRow]] = []
    for (membership_id, level), total in totals.items():
        if total <= budget:
            continue
        membership = memberships[membership_id]
        holder = membership.character_sheet.character.db_key
        text = f"{holder}, {membership.covenant_role.name} level {level} ({total} of {budget})"
        url = f"{changelist}?{urlencode({'q': holder})}"
        over.append((holder, level, FlaggedRow(text=text, url=url)))
    over.sort(key=lambda item: (item[0], item[1], item[2].text))
    return _flags([row for _holder, _level, row in over])


@dataclass(frozen=True)
class _ConditionWiring:
    """What carries, sets, reads and names every condition that carries a property.

    ``carrying`` lists those templates by name; the maps are keyed by template pk
    (``setters`` holds every setter's label, in the combo map's order). ``named`` holds
    the pks of the carrying templates a reader names directly.
    """

    carrying: list[ConditionTemplate]
    read_properties: dict[int, list[str]]
    setters: dict[int, list[str]]
    named: set[int]


def _condition_wiring() -> _ConditionWiring:
    """The combo map's reads for every property-carrying condition, batched."""
    from web.admin.combo_map import live  # noqa: PLC0415
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415

    templates = list(ConditionTemplate.objects.order_by("name"))
    carried = live.properties_carried_by(templates)
    carrying = [t for t in templates if carried[t.pk]]
    if not carrying:
        return _ConditionWiring(carrying=[], read_properties={}, setters={}, named=set())
    readers = live.readers_for_properties({row.pk for t in carrying for row in carried[t.pk]})
    read_properties = {
        t.pk: [row.name for row in carried[t.pk] if readers[row.pk]] for t in carrying
    }
    setters: dict[int, list[str]] = defaultdict(list)
    for setter in live.setters_for_conditions(carrying):
        setters[setter.condition_pk].append(setter.source.label)
    named = {pk for pk, rows in live.readers_for_conditions(carrying).items() if rows}
    return _ConditionWiring(
        carrying=carrying, read_properties=read_properties, setters=setters, named=named
    )


#: Where a condition flag gets the wiring: its own read, or the one a list of
#: declarations shares between its two condition flags.
_WiringRead = Callable[[], _ConditionWiring]


def _probe_condition_never_read(read: _WiringRead = _condition_wiring) -> ProbeResult:
    """A condition something lands, carrying properties nothing reads, named by nothing.

    Its properties are what a perk situation, a vow effect or a modifier target reads
    on a carrier; with no reader of any of them and no row naming the condition itself,
    landing it changes nothing in play. A condition that carries no property is not
    flagged here. The same reads as the condition's combo map.
    """
    wiring = read()
    rows: list[FlaggedRow] = []
    for template in wiring.carrying:
        setters = wiring.setters.get(template.pk, [])
        if not setters or wiring.read_properties[template.pk] or template.pk in wiring.named:
            continue
        more = f" and {len(setters) - 1} more" if len(setters) > 1 else ""
        rows.append(
            FlaggedRow(
                text=f"{template.name} (set by {setters[0]}{more})",
                url=_condition_map(template.pk),
            )
        )
    return _flags(rows)


def _probe_condition_set_by_nothing(read: _WiringRead = _condition_wiring) -> ProbeResult:
    """A condition carrying a property something reads, that no authored row lands.

    The reader waits on a carrier that never appears. The same reads as the
    condition's combo map.
    """
    wiring = read()
    rows = [
        FlaggedRow(
            text=f"{template.name} ({', '.join(wiring.read_properties[template.pk])})",
            url=_condition_map(template.pk),
        )
        for template in wiring.carrying
        if wiring.read_properties[template.pk] and not wiring.setters.get(template.pk)
    ]
    return _flags(rows)


def _probe_pick_blank_payload() -> ProbeResult:
    """A focus pick with no stat scaling, situational perk or added effect of its own.

    A holder can choose it and spend budget on it, and it does nothing. One query.
    """
    from world.covenants.models import (  # noqa: PLC0415
        VowAddedEffect,
        VowFocusPick,
        VowSituationalPerk,
        VowStatScaling,
    )

    def payload(model: type[Model]) -> Exists:
        return Exists(model.objects.filter(focus_pick=OuterRef("pk")))

    picks = (
        VowFocusPick.objects.filter(
            ~payload(VowStatScaling), ~payload(VowSituationalPerk), ~payload(VowAddedEffect)
        )
        .select_related("covenant_role")
        .order_by("covenant_role__name", "pick_level", "name")
    )
    rows = [
        FlaggedRow(
            text=f"{pick.name} ({pick.covenant_role.name})", url=_vow_page(pick.covenant_role_id)
        )
        for pick in picks
    ]
    return _flags(rows)


def _probe_combat_style_unused() -> ProbeResult:
    """A combat style no Tradition teaches, or that works with no vow (#4932).

    A style nobody is taught never reaches a character (creation offers the styles a
    Tradition teaches); a style listing no vow lapses its skill under every vow a holder
    has (``style_fit``). A style with both gaps is one row naming both. One query.
    """
    from world.covenants.models import CombatStyle  # noqa: PLC0415

    through_taught = CombatStyle.taught_by.through
    through_vows = CombatStyle.compatible_roles.through
    styles = (
        CombatStyle.objects.annotate(
            taught=Exists(through_taught.objects.filter(combatstyle_id=OuterRef("pk"))),
            with_vow=Exists(through_vows.objects.filter(combatstyle_id=OuterRef("pk"))),
        )
        .filter(Q(taught=False) | Q(with_vow=False))
        .order_by("name")
    )
    rows: list[FlaggedRow] = []
    for style in styles:
        gaps = [
            gap
            for gap, missing in (
                ("taught by no Tradition", not style.taught),
                ("works with no vow", not style.with_vow),
            )
            if missing
        ]
        rows.append(
            FlaggedRow(
                text=f"{style.name} ({', '.join(gaps)})",
                url=reverse("admin:arxii_combatstyle_change", args=[style.pk]),
            )
        )
    return _flags(rows)


_CONSUMER_PICKS = "world/covenants/focus_picks.py validate_character_focus_pick(), pick_price()"
_CONSUMER_COMBO = (
    "web/admin/combo_map/sources.py SETTER_SOURCES, READER_SOURCES "
    "(read through web/admin/combo_map/live.py)"
)


def combat_role_declarations() -> tuple[ContentDependency, ...]:
    """The six missing combat content flags, in the order an author works through a vow.

    The two condition flags of one returned list share one read of the combo map: the
    first to resolve makes it and the other reuses it. A new list reads afresh.
    """
    wiring = cache(_condition_wiring)
    return (
        ContentDependency(
            key="combat_vow_no_picks",
            label="Vow with no picks",
            tier=DependencyTier.TUNING,
            consumer=_CONSUMER_PICKS,
            consequence=(
                "A holder of this vow has no focus pick to choose at any level, so the "
                "vow plays as its base kit only."
            ),
            probe=CustomProbe(fn=_probe_vow_no_picks),
            admin_model="CovenantRole",
        ),
        ContentDependency(
            key="combat_holder_over_budget",
            label="Holder over budget",
            tier=DependencyTier.TUNING,
            consumer=_CONSUMER_PICKS,
            consequence=(
                "The holder's picks at that level cost more than the budget, after a price "
                "or budget change; they keep every pick until staff trims one."
            ),
            probe=CustomProbe(fn=_probe_holder_over_budget),
            admin_model="CharacterVowFocusPick",
        ),
        ContentDependency(
            key="combat_condition_never_read",
            label="Condition set, never read",
            tier=DependencyTier.TUNING,
            consumer=_CONSUMER_COMBO,
            consequence=(
                "Something lands this condition, but nothing reads its properties or names "
                "it, so it changes nothing in play beyond its own effects."
            ),
            probe=CustomProbe(fn=partial(_probe_condition_never_read, wiring)),
            admin_model="ConditionTemplate",
        ),
        ContentDependency(
            key="combat_condition_set_by_nothing",
            label="Condition carrying a read property, set by nothing",
            tier=DependencyTier.TUNING,
            consumer=_CONSUMER_COMBO,
            consequence=(
                "A perk, effect or modifier reads a property this condition carries, but "
                "no technique, vow effect or other row lands the condition, so the reader "
                "never finds a carrier through it."
            ),
            probe=CustomProbe(fn=partial(_probe_condition_set_by_nothing, wiring)),
            admin_model="ConditionTemplate",
        ),
        ContentDependency(
            key="combat_pick_blank_payload",
            label="Pick with a blank payload",
            tier=DependencyTier.TUNING,
            consumer="world/covenants/focus_picks.py holder_has_pick()",
            consequence=(
                "A holder can choose this pick and spend budget on it, and it adds nothing: "
                "no stat scaling, situational perk or added effect names it."
            ),
            probe=CustomProbe(fn=_probe_pick_blank_payload),
            admin_model="VowFocusPick",
        ),
        ContentDependency(
            key="combat_style_unused",
            label="Style nothing uses",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/covenants/style_fit.py style_fit_for_attack(), style_fit_for_defense(); "
                "world/character_creation/magic_training.py taught_styles()"
            ),
            consequence=(
                "No Tradition teaches this style, so no character is offered it, or it works "
                "with no vow, so its skill never counts for a holder of any vow."
            ),
            probe=CustomProbe(fn=_probe_combat_style_unused),
            admin_model="CombatStyle",
        ),
    )


#: What the Fix it link of each flagged row says on the Missing combat content page,
#: by dependency key (demo screen 6: "vow page", "combo map").
FIX_LABELS: dict[str, str] = {
    "combat_vow_no_picks": "vow page",
    "combat_holder_over_budget": "their picks",
    "combat_condition_never_read": "combo map",
    "combat_condition_set_by_nothing": "combo map",
    "combat_pick_blank_payload": "vow page",
    "combat_style_unused": "style",
}


def collect_combat_role_flags() -> list[DependencyRow]:
    """The six flags resolved, in declaration order, for the Missing combat content page
    and the Combat roles panel. A clear flag is ``result.present``."""
    return [
        DependencyRow(dependency=dependency, result=dependency.probe.resolve(None))
        for dependency in combat_role_declarations()
    ]
