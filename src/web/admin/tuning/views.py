"""Game Tuning dashboard - superuser-only difficulty analytics + simulation (#1221).

The dashboard page (`tuning_dashboard`) renders a skeleton of five panels, each
an HTMX fragment loaded on page load. Task 2 replaced the checks-panel stub
with `tuning_checks_fragment` (real analytics, see `checks_analytics.py`). Task 3
replaced the consequences-panel stub with `tuning_consequences_fragment` (see
`consequence_analytics.py`). Task 4 replaced the conditions-panel stub with
`tuning_conditions_fragment` (see `condition_analytics.py`). Task 6 replaced the
simulation-panel stub with `tuning_simulation_fragment` (Monte Carlo party-vs-boss
batches over the real engine, see `world.combat.simulation`). #3279 Task 3 added a
fifth panel, `tuning_techniques_fragment` (technique combat-power league table,
see `technique_analytics.py`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import wraps
from typing import Any
from urllib.parse import urlencode

from django import forms
from django.contrib.admin.views.decorators import staff_member_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from actions.models.consequence_pools import ConsequencePool
from web.admin.tuning import (
    capability_power_analytics,
    condition_power_analytics,
    technique_analytics,
)
from web.admin.tuning.checks_analytics import (
    compute_chart_checks,
    compute_chart_distributions,
    compute_matchup,
    compute_modifier_pile,
    compute_slide_table,
    rank_ladder,
)
from web.admin.tuning.condition_analytics import compute_condition_danger
from web.admin.tuning.consequence_analytics import inspect_pool, list_pools
from web.admin.tuning.scaling_settings import build_scaling_settings_panel
from world.character_creation.constants import (
    REQUIRED_STATS,
    STAT_DEFAULT_VALUE,
    STAT_MAX_VALUE,
    STAT_MIN_VALUE,
)
from world.character_creation.models import Beginnings
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierSize
from world.classes.models import CharacterClassLevel, Path, PathStage
from world.combat import simulation
from world.combat.constants import OpponentTier, RiskLevel
from world.combat.services.declarations.strike import strike_check_type, strike_weapon_options
from world.combat.simulation import SimulationParams, SimulationReport
from world.covenants.models import CovenantRole
from world.magic.constants import PATH_LEVEL_CAP_MULTIPLIER, GiftKind
from world.magic.models.gifts import Gift, Tradition
from world.magic.models.techniques import Technique
from world.magic.services.technique_effects import technique_catalog_revision
from world.scenes.real_person import sheets_by_real_name
from world.species.models import Species

_DEFAULT_ROLLER_POINTS = 25
_DEFAULT_TARGET_DIFFICULTY = 25
# Modifier pile defaults (#4594): one Large buff cast at level 6 on a level-6 character.
_DEFAULT_PILE_LEVEL = 6
_DEFAULT_PILE_SIZE = ModifierSize.LARGE
_DEFAULT_PILE_COUNT = 1
_MAX_PILE_COUNT = 20
_MAX_PILE_LEVEL = 30
_DEFAULT_CONDITION_SEVERITY = 5

# 24h - a simulation batch is expensive (dozens of full combat rounds), so a
# cached report should outlive a single admin session by a wide margin.
_SIMULATION_CACHE_TIMEOUT = 60 * 60 * 24
# Fixed pointer key: GET renders "the most recently cached result" by looking
# up whichever exact-param key was last written here, rather than trying to
# guess which of many possible param tuples the admin last ran.
_SIMULATION_LAST_KEY = "tuning-sim:last"


# What a ticked HTML checkbox with no value attribute submits (#4386's "cannot botch").
_CHECKBOX_ON = "on"


def _int_query_param(request: HttpRequest, name: str, default: int) -> int:
    """Parse a query-string int param, falling back to `default` if absent/invalid."""
    raw = request.GET.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def superuser_required(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Admin views in the tuning surface are superuser-only (mirrors game_setup)."""

    @wraps(view)
    def wrapped(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        if not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return staff_member_required(wrapped)


@superuser_required
def tuning_dashboard(request: HttpRequest) -> HttpResponse:
    """Game Tuning dashboard skeleton: five HTMX-loaded panels.

    ``?technique=`` and ``?covenant_role=`` (the vow page's simulator link, #4930) are
    forwarded to the simulation panel's first load, so its form opens filled.
    """
    context = {
        "title": "Game Tuning",
        "simulation_query": urlencode(_simulation_picks(request)),
    }
    return render(request, "admin/tuning/dashboard.html", context)


@superuser_required
def tuning_checks_fragment(request: HttpRequest) -> HttpResponse:
    """Checks-analytics panel: per-chart probability tables + a matchup sub-form (#1221).

    Sliders (`roll_modifier`, `roller_points`, `target_difficulty`, and since #4601
    `modifier_points` and `target_modifier_points`) re-render this same fragment via
    `hx-get` query params so the panel form must live inside the fragment template (see
    `_checks_panel.html`). The matchup reads the engine's slide; the
    slide table shows every chart at 0% to 100% through its band.
    """
    roll_modifier = _int_query_param(request, "roll_modifier", 0)
    roller_points = _int_query_param(request, "roller_points", _DEFAULT_ROLLER_POINTS)
    target_difficulty = _int_query_param(request, "target_difficulty", _DEFAULT_TARGET_DIFFICULTY)
    modifier_points = _int_query_param(request, "modifier_points", 0)
    target_modifier_points = _int_query_param(request, "target_modifier_points", 0)
    # #4386: the matchup's odds for a character who cannot botch at the check.
    botch_immune = request.GET.get("botch_immune") == _CHECKBOX_ON

    pile_character_level = _clamp(
        _int_query_param(request, "pile_character_level", _DEFAULT_PILE_LEVEL), 1, _MAX_PILE_LEVEL
    )
    pile_modifier_level = _clamp(
        _int_query_param(request, "pile_modifier_level", _DEFAULT_PILE_LEVEL), 1, _MAX_PILE_LEVEL
    )
    pile_size = _clamp(
        _int_query_param(request, "pile_size", _DEFAULT_PILE_SIZE),
        ModifierSize.MINOR,
        ModifierSize.MASSIVE,
    )
    pile_count = _clamp(
        _int_query_param(request, "pile_count", _DEFAULT_PILE_COUNT), 1, _MAX_PILE_COUNT
    )

    context = {
        "pile": compute_modifier_pile(
            character_level=pile_character_level,
            modifier_level=pile_modifier_level,
            size=pile_size,
            count=pile_count,
        ),
        "pile_character_level": pile_character_level,
        "pile_modifier_level": pile_modifier_level,
        "pile_size": pile_size,
        "pile_count": pile_count,
        "pile_sizes": ModifierSize.choices,
        "distributions": compute_chart_distributions(roll_modifier=roll_modifier),
        "matchup": compute_matchup(
            roller_points=roller_points,
            target_difficulty=target_difficulty,
            roll_modifier=roll_modifier,
            modifier_points=modifier_points,
            target_modifier_points=target_modifier_points,
            botch_immune=botch_immune,
        ),
        "slide_table": compute_slide_table(roll_modifier=roll_modifier),
        "chart_checks": compute_chart_checks(),
        "rank_ladder": rank_ladder(),
        "roll_modifier": roll_modifier,
        "roller_points": roller_points,
        "target_difficulty": target_difficulty,
        "modifier_points": modifier_points,
        "target_modifier_points": target_modifier_points,
        "botch_immune": botch_immune,
    }
    return render(request, "admin/tuning/_checks_panel.html", context)


@superuser_required
def tuning_consequences_fragment(request: HttpRequest) -> HttpResponse:
    """Consequence-pool inspector panel: annotated entries for a selected pool (#1221).

    `pool` query param selects which pool to inspect via its `<select>`
    re-render (`hx-get` on change); defaults to the first pool by name. The
    selector form lives inside the fragment template so re-renders preserve it.
    """
    pools = list_pools()
    default_pool_id = pools[0][0] if pools else 0
    selected_pool_id = _int_query_param(request, "pool", default_pool_id)

    pool = ConsequencePool.objects.filter(pk=selected_pool_id).first()
    inspection = inspect_pool(pool) if pool is not None else None

    context = {
        "pools": pools,
        "selected_pool_id": selected_pool_id,
        "inspection": inspection,
    }
    return render(request, "admin/tuning/_consequences_panel.html", context)


_DEFAULT_CONDITION_DURATION_ROUNDS = 3


@superuser_required
def tuning_conditions_fragment(request: HttpRequest) -> HttpResponse:
    """Condition-danger panel: ranks conditions by severity/DoT danger score (#1221),
    now alongside a DE column (#3390, Decision 1).

    `severity` (existing) and `duration_rounds` (#3390, new) query params drive the
    slider re-renders (`hx-get` on input) so both fields live inside the fragment
    template (see `_conditions_panel.html`). The existing `compute_condition_danger`
    ranking is unchanged; the new DE panel (`condition_power_analytics`) is merged
    into the same template context by `ConditionTemplate.pk`, and its rows (sorted
    `total_de` desc) become the panel's default row order.
    """
    severity = _int_query_param(request, "severity", _DEFAULT_CONDITION_SEVERITY)
    duration_rounds = _int_query_param(
        request, "duration_rounds", _DEFAULT_CONDITION_DURATION_ROUNDS
    )

    danger_rows = compute_condition_danger(at_severity=severity)
    danger_by_name = {row.template_name: row for row in danger_rows}

    power_params = condition_power_analytics.ConditionPowerAnalyticsParams(
        at_severity=severity, duration_rounds=duration_rounds
    )
    power_panel = condition_power_analytics.build_condition_power_panel(power_params)
    merged_rows = [
        condition_power_analytics.ConditionPanelRow(
            power=report, danger=danger_by_name.get(report.name)
        )
        for report in power_panel.rows
    ]

    context = {
        "rows": danger_rows,
        "severity": severity,
        "duration_rounds": duration_rounds,
        "power_rows": merged_rows,
        "power_reference": power_panel.reference,
        "power_provenance_summary": power_panel.provenance_summary,
    }
    return render(request, "admin/tuning/_conditions_panel.html", context)


#: A thread's cap is its holder's path level times ``PATH_LEVEL_CAP_MULTIPLIER``, so the
#: highest a panel's thread level can mean is path level 30's cap: 300.
_THREAD_LEVEL_MAX = 30 * PATH_LEVEL_CAP_MULTIPLIER


def _clamp(value: int, minimum: int, maximum: int) -> int:
    """Coerce `value` into `[minimum, maximum]` rather than rejecting it."""
    return max(minimum, min(maximum, value))


class FighterField(forms.CharField):
    """A character with a class level, typed by name: a list would grow with the game."""

    def __init__(self) -> None:
        super().__init__(required=False)

    def clean(self, value: str) -> CharacterSheet | None:
        name = super().clean(value)
        if not name:
            return None
        found = sheets_by_real_name(name).filter(
            pk__in=CharacterClassLevel.objects.values("character")
        )[:2]
        if len(found) != 1:
            many = "More than one character is" if found else "No character with a class level is"
            msg = f"{many} named {name}."
            raise forms.ValidationError(msg)
        return found[0]


class SimulationRunForm(forms.Form):
    """Validates enum membership; clamps numeric ranges (#1221 Task 6).

    `tier`/`risk_level` are `ChoiceField`s - an unrecognized value is a real
    form error (there's no sane way to "clamp" a string into an enum member).
    The numeric fields are silently clamped into range instead of erroring, per
    the brief ("clamps iterations to 1..500 via the form") - a GM fat-fingering
    9999 iterations should get the capped run, not a rejected form.
    """

    party_size = forms.IntegerField()
    avg_level = forms.IntegerField()
    tier = forms.ChoiceField(choices=OpponentTier.choices)
    risk_level = forms.ChoiceField(choices=RiskLevel.choices)
    iterations = forms.IntegerField()
    #: The party's technique and vow (#4930); blank is the basic attack and no vow. Only a
    #: technique with an action template can be cast in combat: the round refuses any other
    #: (``pc_action``'s TECHNIQUE_NOT_COMBAT_READY), which aborted the whole run.
    technique = forms.ModelChoiceField(
        queryset=Technique.objects.filter(action_template__isnull=False).order_by("name"),
        required=False,
        label="Technique (blank = basic attack)",
    )
    covenant_role = forms.ModelChoiceField(
        queryset=CovenantRole.objects.order_by("name"),
        required=False,
        label="Vow (blank = no vow)",
    )
    opponents = forms.IntegerField(required=False)
    #: Copies of these fight; the characters themselves are only read.
    character = FighterField()
    rival = FighterField()

    def clean_party_size(self) -> int:
        return _clamp(self.cleaned_data["party_size"], 1, 8)

    def clean_avg_level(self) -> int:
        return _clamp(self.cleaned_data["avg_level"], 1, 30)

    def clean_iterations(self) -> int:
        return _clamp(self.cleaned_data["iterations"], 1, 500)

    def clean_opponents(self) -> int:
        return _clamp(self.cleaned_data["opponents"] or 1, 1, 8)

    def clean_rival(self) -> CharacterSheet | None:
        rival = self.cleaned_data["rival"]
        if rival is not None and self.cleaned_data.get("character") is None:
            msg = "Pick a character to fight as before a duel rival."
            raise forms.ValidationError(msg)
        if rival is not None and self.cleaned_data.get("risk_level") == RiskLevel.LETHAL:
            msg = "A duel between player characters cannot be lethal."
            raise forms.ValidationError(msg)
        return rival

    def clean(self) -> dict[str, Any]:
        """Refuse a fighter whose Strike has no check yet: the fight would stop on it."""
        cleaned = super().clean() or self.cleaned_data
        # The technique is the character's alone, so a rival always Strikes.
        strikers = ["rival"] if cleaned.get("technique") else ["character", "rival"]
        for name in strikers:
            sheet = cleaned.get(name)
            if sheet is None:
                continue
            weapon = strike_weapon_options(sheet.character)[0]
            if strike_check_type(weapon) is None:
                self.add_error(name, f"The {weapon.check_type_name} check is not set up yet.")
        return cleaned


#: The query params that pick the simulation's technique and vow (#4930).
_SIMULATION_PICKS = ("technique", "covenant_role")


def _simulation_picks(request: HttpRequest) -> dict[str, str]:
    """The request's ``technique`` / ``covenant_role`` query params that are ids."""
    return {
        name: request.GET[name] for name in _SIMULATION_PICKS if request.GET.get(name, "").isdigit()
    }


def _simulation_form_defaults(picks: dict[str, str] | None = None) -> dict[str, Any]:
    """Initial values for a fresh GET form, mirroring `SimulationParams` defaults.

    ``picks`` (from ``_simulation_picks``) prefills the technique and vow selects.
    """
    defaults = SimulationParams()
    return {
        "party_size": defaults.party_size,
        "avg_level": defaults.avg_level,
        "tier": defaults.tier,
        "risk_level": defaults.risk_level,
        "iterations": defaults.iterations,
        "opponents": defaults.opponents,
        **(picks or {}),
    }


def _simulation_cache_key(params: SimulationParams) -> str:
    """Exact-param cache key, per the brief's tuple format, plus technique and vow."""
    return (
        f"tuning-sim:{params.party_size}:{params.avg_level}:{params.tier}:"
        f"{params.risk_level}:{params.iterations}:{params.round_cap}:"
        f"{params.technique_id}:{params.covenant_role_id}:"
        f"{params.opponents}:{params.character_id}:{params.rival_id}"
    )


def _round_count_histogram(round_counts: list[int]) -> list[dict[str, int]]:
    """Bucket `round_counts` into labeled bars: how many iterations ended in N rounds."""
    if not round_counts:
        return []
    counts: dict[int, int] = {}
    for rounds_used in round_counts:
        counts[rounds_used] = counts.get(rounds_used, 0) + 1
    max_count = max(counts.values())
    return [
        {"rounds": rounds_used, "count": count, "pct": round(count / max_count * 100)}
        for rounds_used, count in sorted(counts.items())
    ]


def _pk_or_none(row: Technique | CovenantRole | CharacterSheet | None) -> int | None:
    return row.pk if row is not None else None


@superuser_required
def tuning_simulation_fragment(request: HttpRequest) -> HttpResponse:
    """Monte Carlo simulation panel: run + cache party-vs-boss batches (#1221 Task 6).

    GET renders the form (seeded with `SimulationParams` defaults) plus the most
    recently cached result, if any - tracked via the fixed `_SIMULATION_LAST_KEY`
    pointer so a plain page reload doesn't lose the last run. POST validates and
    clamps inputs through `SimulationRunForm`, runs the batch synchronously, and
    caches the report under both the exact-param key and the last-key pointer
    (24h timeout).

    Calls `simulation.run_party_vs_boss_simulation` via the module object (never
    `from world.combat.simulation import run_party_vs_boss_simulation` directly)
    so tests can patch the real function at its origin
    (`world.combat.simulation.run_party_vs_boss_simulation`) and still intercept
    this call - a bare `from ... import f` would bind a name here that patching
    the origin module wouldn't reach.
    """
    report: SimulationReport | None = None

    if request.method == "POST":
        form = SimulationRunForm(request.POST)
        if form.is_valid():
            params = SimulationParams(
                party_size=form.cleaned_data["party_size"],
                avg_level=form.cleaned_data["avg_level"],
                tier=form.cleaned_data["tier"],
                risk_level=form.cleaned_data["risk_level"],
                iterations=form.cleaned_data["iterations"],
                technique_id=_pk_or_none(form.cleaned_data["technique"]),
                covenant_role_id=_pk_or_none(form.cleaned_data["covenant_role"]),
                opponents=form.cleaned_data["opponents"],
                character_id=_pk_or_none(form.cleaned_data["character"]),
                rival_id=_pk_or_none(form.cleaned_data["rival"]),
            )
            report = simulation.run_party_vs_boss_simulation(params)
            cache_key = _simulation_cache_key(params)
            cache.set(cache_key, report, _SIMULATION_CACHE_TIMEOUT)
            cache.set(_SIMULATION_LAST_KEY, cache_key, _SIMULATION_CACHE_TIMEOUT)
    else:
        form = SimulationRunForm(initial=_simulation_form_defaults(_simulation_picks(request)))
        last_key = cache.get(_SIMULATION_LAST_KEY)
        if last_key:
            report = cache.get(last_key)

    context = {
        "form": form,
        "report": report,
        "histogram": _round_count_histogram(report.round_counts) if report else [],
        "knockouts_possible": simulation.knockouts_possible(),
    }
    return render(request, "admin/tuning/_simulation_panel.html", context)


# 24h - mirrors `_SIMULATION_CACHE_TIMEOUT`; a full technique-catalog evaluation
# run should outlive a single admin session by a wide margin.
_TECHNIQUE_CACHE_TIMEOUT = 60 * 60 * 24


# Pointer key, mirroring `_SIMULATION_LAST_KEY` - GET renders "the most recently
# cached result" via whichever exact-param key was last written here. Scoped by the
# technique catalog's revision (#3682): after an authoring write the pointer key
# changes, so the GET path finds nothing rather than re-rendering the pre-edit
# panel it would otherwise still be pointing at.
def _technique_last_key() -> str:
    return f"tuning-tech-power:last:{technique_catalog_revision()}"


#: Readable labels for `TechniqueAnalyticsForm.sort`, matching the league table's own
#: column headers (`_techniques_panel.html`) rather than the bare internal key (#3716).
_SORT_LABELS: dict[str, str] = {
    technique_analytics.SORT_NAME: "Technique",
    technique_analytics.SORT_LEVEL: "Lvl/Tier",
    technique_analytics.SORT_BASELINE_DE: "Base DE",
    technique_analytics.SORT_AMPLIFIED_DE: "Anchor DE",
    technique_analytics.SORT_DE_PER_ANIMA: "DE/Anima",
}


class TechniqueAnalyticsForm(forms.Form):
    """Validates `sort` enum membership; clamps `level`/`thread_level` (#3279 Task 3).

    Mirrors `SimulationRunForm`'s contract: `sort` is a `ChoiceField` (an
    unrecognized value is a real form error on submit - but the header-link GET
    re-render never goes through this form; it resolves `sort` via
    `technique_analytics.resolve_sort_key` instead, which silently falls back).
    `level`/`thread_level` are clamped rather than rejected, per the currency
    spec's stated ranges; `roller_points`/`target_difficulty`/`roll_modifier` are
    plain ints with no authored range to clamp to.
    """

    level = forms.IntegerField()
    thread_level = forms.IntegerField()
    roller_points = forms.IntegerField()
    target_difficulty = forms.IntegerField()
    roll_modifier = forms.IntegerField()
    # #4386: price every roll for a character who cannot botch at it.
    botch_immune = forms.BooleanField(required=False)
    sort = forms.ChoiceField(
        choices=[(key, _SORT_LABELS[key]) for key in sorted(technique_analytics.SORT_KEYS)]
    )

    def clean_level(self) -> int:
        return _clamp(self.cleaned_data["level"], 1, 30)

    def clean_thread_level(self) -> int:
        return _clamp(self.cleaned_data["thread_level"], 0, _THREAD_LEVEL_MAX)


INTENT_EVALUATE = "evaluate"
INTENT_REFRESH = "refresh"
INTENT_KIT = "kit"
_KIT_TRADITION_NOT_OFFERED = "This Beginning does not offer that tradition."
_KIT_SPECIES_NOT_OFFERED = "This Beginning does not offer that species."


class StartingKitForm(forms.Form):
    """One character-creation combination for the starting-kit report (#3716)."""

    beginning = forms.ModelChoiceField(
        queryset=Beginnings.objects.filter(is_active=True).order_by("name")
    )
    tradition = forms.ModelChoiceField(
        queryset=Tradition.objects.filter(is_active=True).order_by("name"),
        label="Tradition (this Beginning's)",
    )
    path = forms.ModelChoiceField(
        queryset=Path.objects.filter(stage=PathStage.PROSPECT, is_active=True).order_by("name")
    )
    gift = forms.ModelChoiceField(
        queryset=Gift.objects.filter(kind=GiftKind.MAJOR).order_by("name")
    )
    species = forms.ModelChoiceField(
        queryset=Species.objects.order_by("name"), required=False, label="Species (optional)"
    )
    extra_picks = forms.IntegerField(
        min_value=0,
        max_value=technique_analytics.MAX_EXTRA_PICKS,
        initial=0,
        label="Extra picks from distinctions",
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for stat_name in REQUIRED_STATS:
            self.fields[stat_name] = forms.IntegerField(
                min_value=STAT_MIN_VALUE, max_value=STAT_MAX_VALUE, initial=STAT_DEFAULT_VALUE
            )

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean()
        beginning = cleaned.get("beginning")
        tradition = cleaned.get("tradition")
        species = cleaned.get("species")
        if beginning is not None and tradition is not None:
            offered = {row.tradition_id for row in beginning.cached_beginning_traditions}
            if tradition.pk not in offered:
                self.add_error("tradition", _KIT_TRADITION_NOT_OFFERED)
        if beginning is not None and species is not None:
            offered_species = beginning.get_available_species().filter(pk=species.pk).exists()
            if not offered_species:
                self.add_error("species", _KIT_SPECIES_NOT_OFFERED)
        return cleaned

    def stat_fields(self) -> list[forms.BoundField]:
        return [self[name] for name in REQUIRED_STATS]

    def has_stat_errors(self) -> bool:
        """True when any stat field failed validation - the stats `<details>` opens (#3716)."""
        return any(self[name].errors for name in REQUIRED_STATS)

    def to_params(self) -> technique_analytics.StartingKitParams:
        data = self.cleaned_data
        return technique_analytics.StartingKitParams(
            beginning=data["beginning"],
            tradition=data["tradition"],
            path=data["path"],
            gift=data["gift"],
            species=data["species"],
            extra_picks=data["extra_picks"],
            stats={name: data[name] for name in REQUIRED_STATS},
        )


#: Display order + label for each `OptionSource`, named rather than compared as bare
#: literals in `_kit_option_summary` below (#3716 Task 4).
_KIT_SOURCE_LABELS: dict[technique_analytics.OptionSource, str] = {
    technique_analytics.OptionSource.PATH: "path",
    technique_analytics.OptionSource.TRADITION: "tradition",
    technique_analytics.OptionSource.SPECIES: "species",
}


def _kit_option_summary(rows: tuple[technique_analytics.KitOptionRow, ...]) -> str:
    """ "X path, Y tradition, Z species", omitting any source with zero options (#3716)."""
    counts: dict[technique_analytics.OptionSource, int] = {}
    for row in rows:
        counts[row.source] = counts.get(row.source, 0) + 1
    parts = [
        f"{counts[source]} {label}"
        for source, label in _KIT_SOURCE_LABELS.items()
        if counts.get(source)
    ]
    return ", ".join(parts)


def _technique_form_defaults() -> dict[str, Any]:
    """Initial values for a fresh GET form, mirroring `TechniqueAnalyticsParams` defaults."""
    defaults = technique_analytics.TechniqueAnalyticsParams()
    return {
        "level": defaults.level,
        "thread_level": defaults.thread_level,
        "roller_points": defaults.roller_points,
        "target_difficulty": defaults.target_difficulty,
        "roll_modifier": defaults.roll_modifier,
        "botch_immune": defaults.botch_immune,
        "sort": defaults.sort,
    }


def _technique_form_initial(
    cached_panel: technique_analytics.TechniquePanelData | None,
) -> dict[str, Any]:
    """Catalog form initial values: the cached panel's own knobs when one exists (#3716).

    A GET or a kit POST both re-render this form alongside whatever panel is already
    cached; falling back to the module defaults here meant clicking Refresh right
    after either silently reset every knob instead of recomputing the numbers already
    on screen. `None` (nothing cached yet) still falls back to the module defaults.
    """
    if cached_panel is None:
        return _technique_form_defaults()
    params = cached_panel.params
    return {
        "level": params.level,
        "thread_level": params.thread_level,
        "roller_points": params.roller_points,
        "target_difficulty": params.target_difficulty,
        "roll_modifier": params.roll_modifier,
        "botch_immune": params.botch_immune,
        "sort": params.sort,
    }


def _technique_cache_key(params: technique_analytics.TechniqueAnalyticsParams) -> str:
    """Exact-param cache key (every knob, including `sort`) for the built panel.

    Carries the catalog revision for the same reason the corpus key does (#3682):
    this is the second of the two cache layers, and leaving it keyed on parameters
    alone would serve a pre-edit panel even once the corpus underneath it rebuilt.
    """
    return (
        f"tuning-tech-power:{technique_catalog_revision()}:"
        f"{params.level}:{params.thread_level}:{params.roller_points}:"
        f"{params.target_difficulty}:{params.roll_modifier}:{params.botch_immune}:{params.sort}"
    )


def _cache_technique_panel(
    params: technique_analytics.TechniqueAnalyticsParams,
    panel: technique_analytics.TechniquePanelData,
) -> None:
    cache_key = _technique_cache_key(params)
    cache.set(cache_key, panel, _TECHNIQUE_CACHE_TIMEOUT)
    cache.set(_technique_last_key(), cache_key, _TECHNIQUE_CACHE_TIMEOUT)


def _technique_pool_scan_response(request: HttpRequest) -> HttpResponse | None:
    """Render the optional pool-scan fragment, if requested."""
    scan_value = request.GET.get("scan")
    if request.method != "GET" or scan_value is None:
        return None
    scan_filter = technique_analytics.resolve_pool_scan_filter(scan_value)
    rows = technique_analytics.build_pool_scan()
    return render(
        request,
        "admin/tuning/_techniques_pool_scan.html",
        {
            "scan_rows": technique_analytics.filter_pool_scan(rows, scan_filter),
            "scan_counts": technique_analytics.count_pool_scan(rows),
            "scan_filter": scan_filter,
        },
    )


def _technique_kit_post(
    request: HttpRequest,
    cached_panel: technique_analytics.TechniquePanelData | None,
) -> tuple[
    forms.Form,
    forms.Form,
    technique_analytics.TechniquePanelData | None,
    technique_analytics.StartingKitReport | None,
]:
    """Resolve the starting-kit POST while preserving the cached panel."""
    form = TechniqueAnalyticsForm(initial=_technique_form_initial(cached_panel))
    kit_form = StartingKitForm(request.POST)
    kit_report = None
    if kit_form.is_valid():
        kit_report = technique_analytics.build_starting_kit_report(
            kit_form.to_params(),
            anchor_params=cached_panel.params if cached_panel is not None else None,
        )
    return form, kit_form, cached_panel, kit_report


def _technique_evaluate_post(
    request: HttpRequest,
    intent: str,
) -> tuple[
    forms.Form,
    forms.Form,
    technique_analytics.TechniquePanelData | None,
    technique_analytics.StartingKitReport | None,
]:
    """Resolve an evaluate or refresh POST."""
    form = TechniqueAnalyticsForm(request.POST)
    kit_form = StartingKitForm()
    panel = None
    if form.is_valid():
        params = technique_analytics.TechniqueAnalyticsParams(
            **{
                field: form.cleaned_data[field]
                for field in (
                    "level",
                    "thread_level",
                    "roller_points",
                    "target_difficulty",
                    "roll_modifier",
                    "botch_immune",
                    "sort",
                )
            }
        )
        if intent == INTENT_REFRESH:
            technique_analytics.clear_corpus_cache(params)
            cache.delete(_technique_cache_key(params))
        panel = technique_analytics.build_technique_panel(params)
        _cache_technique_panel(params, panel)
    return form, kit_form, panel, None


def _technique_get_forms_and_panel(
    request: HttpRequest,
    cached_panel: technique_analytics.TechniquePanelData | None,
) -> tuple[
    forms.Form,
    forms.Form,
    technique_analytics.TechniquePanelData | None,
    technique_analytics.StartingKitReport | None,
]:
    """Resolve the GET forms and requested or cached panel."""
    form = TechniqueAnalyticsForm(initial=_technique_form_initial(cached_panel))
    kit_form = StartingKitForm(
        initial={"path": request.GET.get("kit_path"), "gift": request.GET.get("kit_gift")}
    )
    panel = cached_panel
    if cached_panel is not None:
        requested_sort = technique_analytics.resolve_sort_key(
            request.GET.get("sort", cached_panel.params.sort)
        )
        if requested_sort != cached_panel.params.sort:
            params = replace(cached_panel.params, sort=requested_sort)
            panel = technique_analytics.build_technique_panel(params)
            _cache_technique_panel(params, panel)
    return form, kit_form, panel, None


def _technique_forms_and_panel(
    request: HttpRequest,
    cached_panel: technique_analytics.TechniquePanelData | None,
) -> tuple[
    forms.Form,
    forms.Form,
    technique_analytics.TechniquePanelData | None,
    technique_analytics.StartingKitReport | None,
]:
    """Resolve forms, panel, and optional kit report for the fragment."""
    if request.method == "POST":
        intent = request.POST.get("intent", INTENT_EVALUATE)
        if intent == INTENT_KIT:
            return _technique_kit_post(request, cached_panel)
        return _technique_evaluate_post(request, intent)
    return _technique_get_forms_and_panel(request, cached_panel)


@superuser_required
@superuser_required
def tuning_techniques_fragment(request: HttpRequest) -> HttpResponse:
    """Render the techniques tuning fragment and its optional kit report."""
    scan_response = _technique_pool_scan_response(request)
    if scan_response is not None:
        return scan_response
    last_key = cache.get(_technique_last_key())
    cached_panel = cache.get(last_key) if last_key else None
    form, kit_form, panel, kit_report = _technique_forms_and_panel(request, cached_panel)
    return render(
        request,
        "admin/tuning/_techniques_panel.html",
        {
            "form": form,
            "panel": panel,
            "kit_form": kit_form,
            "kit_report": kit_report,
            "kit_option_summary": _kit_option_summary(kit_report.rows) if kit_report else "",
            "flag_not_castable": technique_analytics.FLAG_NOT_CASTABLE_STANDALONE,
        },
    )


# 24h - mirrors `_TECHNIQUE_CACHE_TIMEOUT`.
_CAPABILITY_CACHE_TIMEOUT = 60 * 60 * 24
# Fixed pointer key, mirroring the techniques panel's pointer.
_CAPABILITY_LAST_KEY = "tuning-capability-power:last"


class CapabilityAnalyticsForm(forms.Form):
    """Validates/clamps the Capabilities panel's `EvalContext` knobs (#3390).

    Mirrors `TechniqueAnalyticsForm`'s contract minus `sort` - capabilities have no
    header-link re-sort feature; the panel always renders `total_de` desc.
    """

    level = forms.IntegerField()
    thread_level = forms.IntegerField()
    roller_points = forms.IntegerField()
    target_difficulty = forms.IntegerField()
    roll_modifier = forms.IntegerField()

    def clean_level(self) -> int:
        return _clamp(self.cleaned_data["level"], 1, 30)

    def clean_thread_level(self) -> int:
        return _clamp(self.cleaned_data["thread_level"], 0, _THREAD_LEVEL_MAX)


def _capability_form_defaults() -> dict[str, Any]:
    """Initial values for a fresh GET form, mirroring `CapabilityPowerAnalyticsParams`."""
    defaults = capability_power_analytics.CapabilityPowerAnalyticsParams()
    return {
        "level": defaults.level,
        "thread_level": defaults.thread_level,
        "roller_points": defaults.roller_points,
        "target_difficulty": defaults.target_difficulty,
        "roll_modifier": defaults.roll_modifier,
    }


def _capability_cache_key(
    params: capability_power_analytics.CapabilityPowerAnalyticsParams,
) -> str:
    """Exact-param cache key for the built panel."""
    return (
        f"tuning-capability-power:{params.level}:{params.thread_level}:"
        f"{params.roller_points}:{params.target_difficulty}:{params.roll_modifier}"
    )


def _cache_capability_panel(
    params: capability_power_analytics.CapabilityPowerAnalyticsParams,
    panel: capability_power_analytics.CapabilityPowerPanelData,
) -> None:
    cache_key = _capability_cache_key(params)
    cache.set(cache_key, panel, _CAPABILITY_CACHE_TIMEOUT)
    cache.set(_CAPABILITY_LAST_KEY, cache_key, _CAPABILITY_CACHE_TIMEOUT)


@superuser_required
def tuning_capabilities_fragment(request: HttpRequest) -> HttpResponse:
    """Capabilities combat-power panel: DE-per-point league table (#3390).

    Mirrors `tuning_techniques_fragment`'s GET-shows-last-cached-result /
    POST-builds-and-caches contract. Read-only analytics tooling (ADR-0093's existing
    contract) - no new dispatch/action seam.
    """
    panel: capability_power_analytics.CapabilityPowerPanelData | None = None

    if request.method == "POST":
        form = CapabilityAnalyticsForm(request.POST)
        if form.is_valid():
            params = capability_power_analytics.CapabilityPowerAnalyticsParams(
                level=form.cleaned_data["level"],
                thread_level=form.cleaned_data["thread_level"],
                roller_points=form.cleaned_data["roller_points"],
                target_difficulty=form.cleaned_data["target_difficulty"],
                roll_modifier=form.cleaned_data["roll_modifier"],
            )
            panel = capability_power_analytics.build_capability_power_panel(params)
            _cache_capability_panel(params, panel)
    else:
        form = CapabilityAnalyticsForm(initial=_capability_form_defaults())
        last_key = cache.get(_CAPABILITY_LAST_KEY)
        if last_key:
            panel = cache.get(last_key)

    context = {"form": form, "panel": panel}
    return render(request, "admin/tuning/_capabilities_panel.html", context)


@superuser_required
def tuning_scaling_fragment(request: HttpRequest) -> HttpResponse:
    """Scaling settings panel: every number that sets how strong a level is (#5093).

    Read-only: it shows the baseline, tier, share, size, development cost, fatigue and pool
    rows together, each with a link to the admin page that edits it, and writes nothing.
    """
    return render(
        request,
        "admin/tuning/_scaling_panel.html",
        {"panel": build_scaling_settings_panel()},
    )
