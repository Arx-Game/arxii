"""Required-content sentinel: registry vocabulary and batching collector (#3444).

Some code paths hard-depend on a specific authored database row existing (a named
`ConditionTemplate`, a tuning config singleton, ...) rather than on the shape of a
table. Nothing enforces that dependency at the database layer, so when the row is
missing the failure surfaces far from its cause - a `DoesNotExist` deep in a check
resolver, or a silent no-op. This module is the registry of those dependencies and
the collector that probes each one, so an admin dashboard (a later task) can report
the gap directly instead of a staff member reconstructing it from a stack trace.

Add a row to `_declarations()` when you add a code path that hard-depends on a
specific authored row. Each row names its consumer (`file:line function()`) and
the consequence a player or staff member experiences when the row is absent.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum

from django.apps import apps


class DependencyTier(StrEnum):
    """How severely a missing row degrades the game.

    `REQUIRED` rows are load-bearing for a code path a player or staff member
    can hit today; `TUNING` rows are config the game runs without, just with
    worse numbers (a fallback constant, an unconfigured knob).
    """

    REQUIRED = "required"
    TUNING = "tuning"


@dataclass(frozen=True, slots=True)
class FlaggedRow:
    """One row a probe names as a gap, with the page that fixes that row (#4906).

    `url` is None when no single page fixes the row; the panel then shows the
    text alone.
    """

    text: str
    url: str | None = None


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """The outcome of resolving one `ContentProbe`.

    `admin_url` lets a probe that knows the exact page to author its gap on
    (the Soulfray Stage Builder at the first empty stage, #4089) name it; the
    panel prefers it over the model changelist.

    `flagged` lets a probe that names rows link each one to its own fix page
    (a vow's builder, a condition's combo map, #4906). Such a probe fills both:
    `missing` keeps the texts, so every reader of `missing` is unchanged, and
    `flagged` carries the same texts with their links, in the same order.
    """

    present: bool
    missing: tuple[str, ...] = ()
    detail: str = ""
    admin_url: str | None = None
    flagged: tuple[FlaggedRow, ...] = ()


class ContentProbe:
    """Base class for a single row-presence check.

    A subclass declares what it checks (which rows, which model); `resolve()`
    performs the check and reports the result. `model_label()` is the seam
    that names which `arxii` model a probe checks, so the collector can tell
    which probes share a model without an `isinstance` check. Today the
    collector is `model_label()`'s only reader (no panel calls it - the panel
    renders `dependency.label` instead), and only under
    `participates_in_name_batch()`, the narrower seam that actually drives
    batching: only a `NamedRowsProbe` shares a single `values_list` query
    across declarations naming the same model - `AnyRowProbe` also overrides
    `model_label()` (it genuinely has a model, resolved via `apps.get_model`
    in its own `resolve()`) but must keep resolving its own `.exists()` query
    per declaration, so it must not be folded into that batch.
    """

    def model_label(self) -> str | None:
        """The `arxii` app model label this probe checks, or `None` if it isn't
        one the collector can batch (e.g. a `CustomProbe`)."""
        return None

    def participates_in_name_batch(self) -> bool:
        """Whether the collector should pool this probe's `model_label()` into
        the shared known-names query rather than let the probe resolve itself."""
        return False

    def resolve(self, known_names: frozenset[str] | None) -> ProbeResult:
        """Resolve this probe against `known_names` (pre-fetched, exact-case row
        names for this probe's model - a `case_insensitive` probe casefolds both
        sides itself inside its own `resolve()`), or `None` when the probe
        fetches its own data (an `AnyRowProbe`'s `.exists()`, a
        `FilteredRowProbe`'s filtered `.exists()`, a `CustomProbe`'s callable)."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class NamedRowsProbe(ContentProbe):
    """Checks that every one of `names` exists as a row on `label`.

    Matching is case-sensitive by default, matching the dominant consumer
    pattern in this registry: `CheckType`, `ChallengeTemplate`, `Property`,
    `RoomFeatureKind`, `Ritual`, `KudosSourceCategory`, `CapabilityType`, and
    `ModifierTarget` are all resolved by plain `.objects.get(name=...)`, which
    is case-sensitive - a probe that matched case-insensitively there could
    report present for a row the game's own lookup still can't find (#3444
    final review item 3).

    Set `case_insensitive=True` only for a declaration whose consumer resolves
    through a case-insensitive lookup - in this registry, that is exactly the
    `ConditionTemplate` declarations, whose consumers go through
    `ConditionTemplate.get_by_name` (`world/conditions/models.py`), which
    casefolds. A condition code finds through a config designation (Soulfray,
    Audere, Berserk, the acute-peril conditions, #4739) is checked by a
    `CustomProbe` on that field instead, never by name.
    """

    label: str
    names: tuple[str, ...]
    case_insensitive: bool = False

    def model_label(self) -> str | None:
        return self.label

    def participates_in_name_batch(self) -> bool:
        return True

    def resolve(self, known_names: frozenset[str] | None) -> ProbeResult:
        known = known_names or frozenset()
        if self.case_insensitive:
            folded = frozenset(name.casefold() for name in known)
            missing = tuple(name for name in self.names if name.casefold() not in folded)
        else:
            missing = tuple(name for name in self.names if name not in known)
        if missing:
            detail = f"Missing {self.label} row(s): {', '.join(missing)}."
        else:
            detail = ""
        return ProbeResult(present=not missing, missing=missing, detail=detail)


@dataclass(frozen=True, slots=True)
class AnyRowProbe(ContentProbe):
    """Checks that `label` has at least one row - a singleton/config table that
    must be seeded at all, with no specific name to check."""

    label: str

    def model_label(self) -> str | None:
        return self.label

    def resolve(self, known_names: frozenset[str] | None) -> ProbeResult:
        del known_names  # This probe fetches its own existence check.
        model = apps.get_model("arxii", self.label)
        exists = model.objects.exists()
        detail = "" if exists else f"No {self.label} rows exist."
        return ProbeResult(present=exists, detail=detail)


@dataclass(frozen=True, slots=True)
class CustomProbe(ContentProbe):
    """Delegates to an arbitrary callable for checks a name/existence probe
    can't express (a composite condition, a cross-model invariant)."""

    fn: Callable[[], ProbeResult]

    def resolve(self, known_names: frozenset[str] | None) -> ProbeResult:
        del known_names  # This probe delegates entirely to `fn`.
        return self.fn()


@dataclass(frozen=True, slots=True)
class FilteredRowProbe(ContentProbe):
    """Checks that a row matching an exact compound filter exists on `label`.

    The generalized shape behind what used to be five near-identical
    `CustomProbe` callables (#3444 final review item 9): each checked one
    row's presence under a compound filter a name-only `NamedRowsProbe`
    can't express - a name filed under the wrong parent category, the wrong
    trait_type, the wrong key column. `filters` is a tuple of `(lookup,
    value)` pairs rather than a `dict` so the dataclass stays a plain,
    order-stable value object; it is passed straight through to
    `Model.objects.filter(**dict(filters))`, so any Django field lookup
    (`key__iexact`, `category__name`, ...) works.

    Model resolution goes through `apps.get_model("arxii", label)`, the same
    seam `AnyRowProbe` uses - this probe needs no `world.*` import at all,
    not even a function-level one, since it never touches a model attribute
    by name at declaration time.
    """

    label: str
    filters: tuple[tuple[str, object], ...]
    absent_detail: str

    def model_label(self) -> str | None:
        return self.label

    def resolve(self, known_names: frozenset[str] | None) -> ProbeResult:
        del known_names  # This probe fetches its own existence check.
        model = apps.get_model("arxii", self.label)
        exists = model.objects.filter(**dict(self.filters)).exists()
        detail = "" if exists else self.absent_detail
        return ProbeResult(present=exists, detail=detail)


@dataclass(frozen=True, slots=True)
class ContentDependency:
    """One registry row: a code path's hard dependency on authored content.

    `admin_model` names the model whose admin page authors this dependency's rows,
    for a probe that cannot say so itself (a `CustomProbe`). Left `None`, the
    probe's own `model_label()` is used.
    """

    key: str
    label: str
    tier: DependencyTier
    consumer: str
    consequence: str
    probe: ContentProbe
    admin_model: str | None = None


@dataclass(frozen=True, slots=True)
class DependencyRow:
    """A `ContentDependency` paired with its resolved `ProbeResult`."""

    dependency: ContentDependency
    result: ProbeResult

    @property
    def admin_url(self) -> str | None:
        """Where staff author this dependency's rows (#3831), or None.

        The probe's own `admin_url` when it named one (#4089), else the model's
        admin changelist.
        """
        if self.result.admin_url:
            return self.result.admin_url
        from web.admin.authoring.links import admin_changelist_url  # noqa: PLC0415

        model_label = self.dependency.admin_model or self.dependency.probe.model_label()
        return admin_changelist_url(model_label) if model_label else None


@dataclass(frozen=True, slots=True)
class RequiredContentSnapshot:
    """The collector's output: every dependency, sorted by tier and presence."""

    missing_required: list[DependencyRow]
    present_required: list[DependencyRow]
    missing_tuning: list[DependencyRow]
    present_tuning: list[DependencyRow]


#: What a missing row of each ``FavorAwardKind`` means in play: (label, consumer, consequence).
#: One entry per kind; a test fails when a kind is added without one.
_FAVOR_AWARD_MEANING: dict[str, tuple[str, str, str]] = {
    "invocation": (
        "invocation bonuses",
        "world/worship/invocation_services.py invocation_bonus_for()",
        "An invocation that succeeds adds no bonus to the check it was made for.",
    ),
    "closing": (
        "closing awards",
        "world/worship/pledge_services.py resolve_pledge_project()",
        "A pledge closed by its closing rite, or one that lapses at half its target "
        "or more, pays no closing award.",
    ),
    "sacrifice": (
        "sacrifice awards",
        "world/ceremonies/services.py sacrifice_items()",
        "A sacrifice whose check lands on that tier earns no favor.",
    ),
    "officiant": (
        "officiant awards",
        "world/ceremonies/services.py _pay_officiant_favor()",
        "An officiant whose Rites result has no row earns no favor with the being, "
        "however well the ceremony went.",
    ),
    "chosen_anima": (
        "Chosen anima",
        "world/magic/services/anima.py apply_anima_ritual_outcome()",
        "A Chosen's patron adds no anima to an anima ritual that lands on that tier.",
    ),
    "intervention_spend": (
        "intervention spend",
        "world/worship/intervention_services.py _charge()",
        "A rescue or bigger miracle costs no favor: the rescue is free.",
    ),
    "intervention_debt": (
        "intervention debt",
        "world/worship/intervention_services.py _charge()",
        "A weaker answer leaves no favor owed, so the being never ignores the character "
        "afterward: the answer is debt-free.",
    ),
    "intervention_wait": (
        "intervention wait",
        "world/worship/intervention_services.py _charge()",
        "A result with no wait row uses the Divine Intervention Config cooldown hours "
        "instead of its own minimum wait.",
    ),
}


def _favor_award_dependencies() -> list[ContentDependency]:
    """One tuning probe per ``FavorAwardKind``, each naming what a missing row means."""
    from world.worship.constants import FavorAwardKind  # noqa: PLC0415

    return [
        ContentDependency(
            key=f"favor-{kind.value.replace('_', '-')}-awards",
            label=f"Favor outcome awards: {_FAVOR_AWARD_MEANING[kind.value][0]}",
            tier=DependencyTier.TUNING,
            consumer=_FAVOR_AWARD_MEANING[kind.value][1],
            consequence=_FAVOR_AWARD_MEANING[kind.value][2],
            probe=FilteredRowProbe(
                label="FavorOutcomeAward",
                filters=(("kind", kind.value),),
                absent_detail=(
                    f"No {_FAVOR_AWARD_MEANING[kind.value][0]} row is authored for any "
                    "outcome tier."
                ),
            ),
            admin_model="DevotionConfig",
        )
        for kind in FavorAwardKind
    ]


def build_registry(dependencies: Iterable[ContentDependency]) -> tuple[ContentDependency, ...]:
    """Freeze `dependencies` into a tuple, rejecting a duplicate `key`.

    A duplicate key would silently merge two distinct dependencies under one
    report row, so this raises rather than dedupe or last-write-wins.
    """
    registry: list[ContentDependency] = []
    seen_keys: set[str] = set()
    for dependency in dependencies:
        if dependency.key in seen_keys:
            message = f"Duplicate content dependency key: {dependency.key!r}"
            raise ValueError(message)
        seen_keys.add(dependency.key)
        registry.append(dependency)
    return tuple(registry)


def _probe_typeclassed_accounts() -> ProbeResult:
    """No account row skipped Evennia's first-save setup (#3596, #3812).

    Two symptoms, both disqualifying: ``db_typeclass_path`` names the base
    ``AccountDB`` model (the row loads without the ``Account`` typeclass and
    every persona-aware view 500s - Sentry ARX2-8), or ``db_cmdset_storage``
    is empty (the row logs in and can run no command, not even ``help``). The
    second is what the old hand repair left behind: repointing the path with
    ``.update()`` runs no hook, so this probe used to pass a row that was still
    unusable. ``ArxAccountAdapter.new_user`` stops signup making such rows and
    the ``createsuperuser`` override heals the one it makes; the server heals
    every remaining row on start (``at_server_start``), so a hit here after a
    deploy is a row created bare since.
    """
    from evennia_extensions.account_setup import bare_account_rows  # noqa: PLC0415

    rows = tuple(bare_account_rows().values_list("username", flat=True))
    detail = (
        f"Account(s) that skipped first-save setup (typeclass path on the base "
        f"AccountDB model, or empty cmdset storage - the row can log in and run no "
        f"command): {', '.join(rows)}. The server heals these on start; to fix one "
        "now, run heal_account_setup(AccountDB.objects.get(username=...)) from "
        "evennia_extensions.account_setup in `arx manage shell`."
        if rows
        else ""
    )
    return ProbeResult(present=not rows, missing=rows, detail=detail)


def _probe_mfa_secrets_key() -> ProbeResult:
    """``MFA_SECRETS_KEY`` parses and still decrypts the oldest stored 2FA secret.

    Consumer: every 2FA sign-in and every recovery-code read
    (``ArxMFAAdapter.decrypt``, ADR-0267). A key rotated without re-encrypting,
    or a wrong key deployed, locks every enrolled player out at once; nothing
    else on the site notices until the first player fails to log in.
    """
    from allauth.mfa.models import Authenticator  # noqa: PLC0415
    from django.conf import settings  # noqa: PLC0415

    from evennia_extensions.mfa_adapter import ArxMFAAdapter, fernet_from_setting  # noqa: PLC0415

    try:
        fernet_from_setting(settings.MFA_SECRETS_KEY)
    except ValueError as exc:
        return ProbeResult(present=False, missing=("MFA_SECRETS_KEY",), detail=str(exc))
    oldest = (
        Authenticator.objects.filter(type=Authenticator.Type.TOTP).order_by("created_at").first()
    )
    if oldest is None:
        return ProbeResult(present=True)
    try:
        ArxMFAAdapter().decrypt(oldest.data["secret"])
    except ValueError as exc:
        return ProbeResult(present=False, missing=("MFA_SECRETS_KEY",), detail=str(exc))
    return ProbeResult(present=True)


def _highest_capability_level_needing_a_row() -> int:
    """The highest CHECK row a capability's level can need: 0 when no capability is authored.

    A capability reads as a level on the CHECK curve, and a level between two whole levels
    walks to the row above it (``baseline_at_level``). The highest level one can reach is its
    innate level plus the largest effect any condition gives it, so the row above that is the
    one a roll or a requirement can be refused for. Reading at the top of that level in
    tenths, the whole levels are rounded up.
    """
    from django.db.models import Max  # noqa: PLC0415

    from world.conditions.models import CapabilityType, ConditionCapabilityEffect  # noqa: PLC0415

    best_effect = dict(
        ConditionCapabilityEffect.objects.filter(level_tenths__gt=0)
        .values("capability_id")
        .annotate(best=Max("level_tenths"))
        .values_list("capability_id", "best")
    )
    highest_tenths = max(
        (
            innate + best_effect.get(pk, 0)
            for pk, innate in CapabilityType.objects.values_list("pk", "innate_level_tenths")
        ),
        default=0,
    )
    return -(-highest_tenths // 10)


def _highest_held_level_needing_a_row() -> int:
    """The highest CHECK row a held character level can need: 0 when nobody holds a level.

    An attack is rated in points (the character's level term plus her stat and skill points) and
    turned into a level once, walking the baselines from her own level up (``attacker_base_level``
    through ``points_to_rank``, #5350). A level-``n`` holder reading any progress past her own
    baseline needs the row above it for the step's width, so the highest level held needs the
    next level's row too. Without it every attack she makes raises.
    """
    from django.db.models import Max  # noqa: PLC0415

    from world.classes.models import CharacterClassLevel  # noqa: PLC0415

    highest = CharacterClassLevel.objects.aggregate(top=Max("level"))["top"] or 0
    return highest + 1 if highest else 0


def _probe_check_level_baselines() -> ProbeResult:
    """The CHECK lane has a baseline row for every level the ladder reads (#5093, #5350).

    The ladder and every bonus read ``ModifierLevelBaseline`` (``level_baseline``,
    ``level_width``) at exactly the level asked for, and a level with no row of its own
    raises: nothing reads the level below it in its place. Levels 1 up to the highest
    authored row, or the highest ``CheckRank`` when that is higher, or the row above the
    highest level a character holds (an attack's rating is turned into a level, #5350), must
    each have a row.

    A GM's difficulty word reads the rank its gap above or below the measuring level, so the
    words that reach furthest need rows past the levels players hold. Each word with no rank
    at the highest authored level is listed as ``"<word> above level <n>"``, where ``n`` is
    the highest authored level the word still resolves at. Staff author rows past the highest
    reachable level, and no setting names that level.
    """
    from world.checks.constants import ModifierLane  # noqa: PLC0415
    from world.checks.exceptions import ModifierConfigError  # noqa: PLC0415
    from world.checks.gm_words import gm_word_difficulty  # noqa: PLC0415
    from world.checks.modifier_models import ModifierLevelBaseline  # noqa: PLC0415
    from world.checks.services import load_difficulty_tables  # noqa: PLC0415
    from world.scenes.action_constants import DifficultyChoice  # noqa: PLC0415
    from world.traits.models import CheckRank  # noqa: PLC0415

    present = set(
        ModifierLevelBaseline.objects.filter(lane=ModifierLane.CHECK).values_list(
            "level", flat=True
        )
    )
    top_rank = max(CheckRank.objects.values_list("rank", flat=True), default=0)
    top = max(
        [
            *present,
            top_rank,
            _highest_capability_level_needing_a_row(),
            _highest_held_level_needing_a_row(),
        ]
    )
    if top == 0:
        return ProbeResult(present=False, detail="No check-lane ModifierLevelBaseline rows exist.")
    gaps = tuple(f"level {level}" for level in range(1, top + 1) if level not in present)
    tables = load_difficulty_tables()
    levels_high_to_low = sorted(present, reverse=True)

    def _resolves(word: str, level: int) -> bool:
        try:
            gm_word_difficulty(word, level, tables)
        except ModifierConfigError:
            return False
        return True

    words = tuple(
        f"{choice.label} above level "
        f"{next((lv for lv in levels_high_to_low if _resolves(choice, lv)), 0)}"
        for choice in DifficultyChoice
        if levels_high_to_low and not _resolves(choice, levels_high_to_low[0])
    )
    resistances = _resistances_past_the_ladder()
    missing = (*gaps, *words, *resistances)
    parts = []
    if gaps:
        parts.append(f"No check-lane ModifierLevelBaseline row for: {', '.join(gaps)}.")
    if words:
        parts.append(
            f"GM difficulty words with no rank past the authored levels: {', '.join(words)}."
        )
    if resistances:
        parts.append(
            "Flat toughness the ladder cannot place for a level 1 holder: "
            f"{', '.join(resistances)}. Staff author rows past the highest level."
        )
    return ProbeResult(present=not missing, missing=missing, detail=" ".join(parts))


def _resistances_past_the_ladder() -> tuple[str, ...]:
    """The largest flat points a toughness is built from, when the ladder ends before them.

    Flat points become a share of a level at the holder's own level (``points_to_level_share``),
    and a total past the top authored baseline raises rather than reading 0 (#5350). The lowest
    holder (level 1) reaches the farthest, so each of these must still land on the ladder from
    level 1: the largest magnitude any ``ConditionResistanceModifier`` carries (listed as
    ``"<n> points"``), the largest opponent or boss phase ``soak_value`` (``"soak <n> points"``)
    and the largest condition modifier on the toughness check type (``"toughness <n> points"``).
    Empty when none is authored or the ladder places them. Gift thread resistance is a sum of
    thread levels and has no authored row to read here.
    """
    from django.db.models import Max, Min  # noqa: PLC0415

    from world.checks.exceptions import ModifierConfigError  # noqa: PLC0415
    from world.checks.levels import points_to_level_share  # noqa: PLC0415
    from world.combat.models import (  # noqa: PLC0415
        BossPhase,
        CombatOpponent,
        CreaturePhaseTemplate,
    )
    from world.combat.services.damage_level import TOUGHNESS_CHECK_TYPE_NAME  # noqa: PLC0415
    from world.conditions.models import (  # noqa: PLC0415
        ConditionCheckModifier,
        ConditionResistanceModifier,
    )

    extremes = ConditionResistanceModifier.objects.aggregate(
        most=Max("modifier_value"), least=Min("modifier_value")
    )
    toughness_extremes = ConditionCheckModifier.objects.filter(
        check_type__name=TOUGHNESS_CHECK_TYPE_NAME
    ).aggregate(most=Max("modifier_value"), least=Min("modifier_value"))
    strongest_soak = max(
        (
            model.objects.aggregate(most=Max("soak_value"))["most"] or 0
            for model in (CombatOpponent, BossPhase, CreaturePhaseTemplate)
        ),
        default=0,
    )
    candidates = (
        ("", max(abs(extremes["most"] or 0), abs(extremes["least"] or 0))),
        ("soak ", strongest_soak),
        (
            "toughness ",
            max(abs(toughness_extremes["most"] or 0), abs(toughness_extremes["least"] or 0)),
        ),
    )
    unplaced = []
    for label, points in candidates:
        if not points:
            continue
        try:
            points_to_level_share(points, holder_level=1)
        except ModifierConfigError:
            unplaced.append(f"{label}{points} points")
    return tuple(unplaced)


def _probe_rows_for_every_key(label: str, field: str, keys: Iterable[str]) -> ProbeResult:
    """Every key in ``keys`` has a row on ``label`` (a table read once per key, #5350)."""
    present = set(apps.get_model("arxii", label).objects.values_list(field, flat=True))
    missing = tuple(key for key in keys if key not in present)
    detail = f"No {label} row for: {', '.join(missing)}." if missing else ""
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_tier_toughness_rows() -> ProbeResult:
    """Each opponent tier has an ``OpponentTierTemplate`` row, which holds its toughness offset."""
    from world.combat.constants import OpponentTier  # noqa: PLC0415

    return _probe_rows_for_every_key("OpponentTierTemplate", "tier", OpponentTier.values)


def _probe_effort_modifier_rows() -> ProbeResult:
    """Each effort level has an ``EffortCheckModifier`` row, which holds its check modifier."""
    from world.fatigue.constants import EffortLevel  # noqa: PLC0415

    return _probe_rows_for_every_key("EffortCheckModifier", "effort_level", EffortLevel.values)


def _probe_stat_bound_rows() -> ProbeResult:
    """Each location stat has a ``LocationStatBound`` row, which holds its range."""
    from world.locations.constants import StatKey  # noqa: PLC0415

    return _probe_rows_for_every_key("LocationStatBound", "stat_key", StatKey.values)


def _probe_pool_lane_baselines() -> ProbeResult:
    """Each pool and cap lane has a baseline row for every level up to its highest (#5093).

    The anima pool, the soul tether scene cap, the Hollow maximum, the outfit trickle, techniques
    per gift, the six rung lanes (rescue budget, moon tuning, facet effect bonus and the three
    vow effect lanes) and the seven level-shape lanes (the damage and healing minimum and
    maximum, toughness, the barrier pool and health; #5424) read one ``ModifierLevelBaseline``
    row per level of their own lane (``level_baseline``), and a level with no row of its own raises
    (#5350). A lane with no row at all, or a gap below its highest row, is reported. The
    fatigue level bonus is not checked: with no rows it adds nothing.
    """
    from world.checks.constants import ModifierLane  # noqa: PLC0415
    from world.checks.modifier_models import ModifierLevelBaseline  # noqa: PLC0415

    lanes = (
        ModifierLane.ANIMA_POOL,
        ModifierLane.SOUL_TETHER_SCENE_CAP,
        ModifierLane.HOLLOW_MAX,
        ModifierLane.OUTFIT_TRICKLE,
        ModifierLane.TECHNIQUES_PER_GIFT,
        ModifierLane.RESCUE_BUDGET_THREAD,
        ModifierLane.MOON_TUNING,
        ModifierLane.FACET_EFFECT_BONUS,
        ModifierLane.VOW_EFFECT_SEVERITY,
        ModifierLane.VOW_EFFECT_DURATION,
        ModifierLane.VOW_EFFECT_DAMAGE,
        ModifierLane.DAMAGE_MIN,
        ModifierLane.DAMAGE_MAX,
        ModifierLane.HEALING_MIN,
        ModifierLane.HEALING_MAX,
        ModifierLane.TOUGHNESS,
        ModifierLane.BARRIER_POOL,
        ModifierLane.HEALTH,
    )
    levels_by_lane: dict[str, set[int]] = {lane: set() for lane in lanes}
    for lane, level in ModifierLevelBaseline.objects.filter(lane__in=lanes).values_list(
        "lane", "level"
    ):
        levels_by_lane[lane].add(level)
    missing: list[str] = []
    for lane in lanes:
        present = levels_by_lane[lane]
        if not present:
            missing.append(f"{ModifierLane(lane).label}: no rows")
            continue
        gaps = [str(level) for level in range(1, max(present) + 1) if level not in present]
        if gaps:
            missing.append(f"{ModifierLane(lane).label}: level {', '.join(gaps)}")
    detail = f"Pool and cap lane ModifierLevelBaseline rows missing: {'; '.join(missing)}."
    return ProbeResult(
        present=not missing, missing=tuple(missing), detail=detail if missing else ""
    )


def _probe_perk_points_lane() -> ProbeResult:
    """Some row of the thread perk points lane gives a thread points (#4458).

    Consumer: ``world/magic/services/perks.py`` ``_earned()``. A thread earns the
    ``baseline`` of the highest row at or below its level and nothing below the lowest row,
    so a lane with no row, or only rows of 0, gives no thread any point and no player can
    buy a perk. Counts exactly the rows ``_earned`` can turn into points: the lane's rows
    with a baseline above 0.
    """
    from web.admin.authoring.links import admin_changelist_url  # noqa: PLC0415
    from world.checks.constants import ModifierLane  # noqa: PLC0415
    from world.checks.modifier_models import ModifierLevelBaseline  # noqa: PLC0415

    if ModifierLevelBaseline.objects.filter(
        lane=ModifierLane.THREAD_PERK_POINTS, baseline__gt=0
    ).exists():
        return ProbeResult(present=True)
    base = admin_changelist_url("ModifierLevelBaseline")
    link = f"{base}?lane__exact={ModifierLane.THREAD_PERK_POINTS}" if base else None
    return ProbeResult(
        present=False,
        missing=("Thread perk points",),
        detail="No row of the thread perk points lane gives a thread any points.",
        admin_url=link,
    )


def _probe_perks_that_do_nothing() -> ProbeResult:
    """A thread perk nothing in play reads: each one is listed with its edit page (#4458).

    A perk does something when any of these holds, and each is counted only where the game
    reads it:

    * a vow row names it (``VowAddedEffect``, ``VowStatScaling`` or ``VowSituationalPerk``,
      by ``focus_pick``; ``holder_has_pick`` applies them to any holder of the perk);
    * its condition has a mechanic ``inspect_condition_template`` recognises (a modifier,
      capability, resistance, damage, check or resonance effect, a stage, a trigger and so
      on), which ``sync_thread_perks`` puts on the holder while the perk is active;
    * it carries a cast payload (a non-zero intensity change, a sight text a magical sight
      reads off the cast, a damage profile or an applied condition), counted only for a perk
      that can sit on a technique thread (a perk with no thread kind, or the technique kind),
      since a cast payload is read for technique threads alone
      (``perk_casts._active_holdings``).

    A condition with no recognised mechanic does not count. The prefetches and the vow
    checks are a fixed number of queries however many perks there are.
    """
    from django.db.models import Exists, OuterRef, Q  # noqa: PLC0415
    from django.urls import reverse  # noqa: PLC0415

    from world.conditions.inspection import (  # noqa: PLC0415
        condition_template_prefetches,
        inspect_condition_template,
    )
    from world.covenants.models import (  # noqa: PLC0415
        VowAddedEffect,
        VowSituationalPerk,
        VowStatScaling,
    )
    from world.magic.constants import TargetKind  # noqa: PLC0415
    from world.magic.models.perks import (  # noqa: PLC0415
        ThreadPerk,
        ThreadPerkAppliedCondition,
        ThreadPerkDamageProfile,
    )

    def names_it(model: type) -> Exists:
        return Exists(model.objects.filter(focus_pick=OuterRef("pk")))

    def on_perk(model: type) -> Exists:
        return Exists(model.objects.filter(perk=OuterRef("pk")))

    reaches_a_cast = Q(target_kind__isnull=True) | Q(target_kind=TargetKind.TECHNIQUE)
    has_cast_payload = (
        ~Q(flat_intensity_delta=0)
        | ~Q(sight_text="")
        | Q(on_perk(ThreadPerkDamageProfile))
        | Q(on_perk(ThreadPerkAppliedCondition))
    )
    candidates = (
        ThreadPerk.objects.filter(
            ~names_it(VowAddedEffect), ~names_it(VowStatScaling), ~names_it(VowSituationalPerk)
        )
        .exclude(reaches_a_cast & has_cast_payload)
        .select_related("condition_template")
        .prefetch_related(*condition_template_prefetches(prefix="condition_template__"))
        .order_by("name")
    )
    rows = tuple(
        FlaggedRow(text=perk.name, url=reverse("admin:arxii_threadperk_change", args=[perk.pk]))
        for perk in candidates
        if perk.condition_template is None
        or not inspect_condition_template(perk.condition_template).channels
    )
    if not rows:
        return ProbeResult(present=True)
    detail = f"{len(rows)} thread perk(s) do nothing: a player who buys one gains nothing."
    return ProbeResult(
        present=False, missing=tuple(row.text for row in rows), detail=detail, flagged=rows
    )


def _technique_gap_link(gap: str) -> str | None:
    """The Technique changelist filtered to one authoring gap (#4545).

    ``gap`` is a ``TechniqueAuthoringGapFilter`` value (``world/magic/admin.py``),
    so a dashboard row lands staff on the techniques that need the fix.
    """
    from web.admin.authoring.links import admin_changelist_url  # noqa: PLC0415
    from world.magic.admin import TechniqueAuthoringGapFilter  # noqa: PLC0415

    base = admin_changelist_url("Technique")
    return f"{base}?{TechniqueAuthoringGapFilter.parameter_name}={gap}" if base else None


def _probe_path_gift_starter_pools() -> ProbeResult:
    """Every (path, gift) a tradition offers has a path starter technique a player can take.

    Consumer: `world/magic/services/cg_catalog.py` `get_technique_options()`.
    A tradition offers a gift by authoring special techniques for it on its
    `TraditionGiftGrant`. Ruled on #3682: there will never be a gift a path
    offers nothing for, so a path pool with nothing in it is missing authored
    content rather than a case to branch on. This reports it instead of the
    code hiding it.

    "Something in it" means a technique character creation would show, by
    `cg_catalog.cg_takeable_techniques()`, the picker's own rule (#4545). A pool
    of techniques with no cast template is as empty to a player as no pool, and
    counting it as stocked let this row read complete while every gift was
    hidden. The tradition side stays the authored offer, ready or not, so an
    offer whose techniques are all unready still has its path pools checked.

    Deliberately NOT reported: a `TraditionGiftGrant` carrying no specials. That
    is a legitimate authored state meaning "this tradition favors this gift and
    adds no unique extras of its own" (#4659); the gift reaches the player through
    the path pool either way, and `_probe_cg_gift_pools_takeable` covers every
    Major Gift's path pools.
    """
    from world.classes.models import Path  # noqa: PLC0415
    from world.magic.admin import GAP_NOT_CASTABLE  # noqa: PLC0415
    from world.magic.models import PathGiftGrant, TraditionGiftGrant  # noqa: PLC0415
    from world.magic.services.cg_catalog import cg_takeable_techniques  # noqa: PLC0415

    link = _technique_gap_link(GAP_NOT_CASTABLE)
    offered_gifts = set(
        TraditionGiftGrant.objects.filter(special_techniques__isnull=False)
        .values_list("gift_id", "gift__name")
        .distinct()
    )
    if not offered_gifts:
        return ProbeResult(present=True, admin_url=link)

    authored = set(
        PathGiftGrant.objects.filter(starter_techniques__isnull=False)
        .values_list("path_id", "gift_id")
        .distinct()
    )
    stocked = set(
        PathGiftGrant.objects.filter(starter_techniques__in=cg_takeable_techniques())
        .values_list("path_id", "gift_id")
        .distinct()
    )
    paths = list(Path.objects.values_list("id", "name"))

    gaps = [
        (path_id, gift_id, f"{path_name} / {gift_name}")
        for path_id, path_name in paths
        for gift_id, gift_name in sorted(offered_gifts, key=lambda row: row[1])
        if (path_id, gift_id) not in stocked
    ]
    if not gaps:
        return ProbeResult(present=True, admin_url=link)
    missing = tuple(label for _path_id, _gift_id, label in gaps)
    unready = sum(1 for path_id, gift_id, _label in gaps if (path_id, gift_id) in authored)
    if not unready:
        # Every gap is a pool with nothing authored: the fix is the grant's own
        # page, not the Technique list.
        from web.admin.authoring.links import admin_changelist_url  # noqa: PLC0415

        link = admin_changelist_url("PathGiftGrant")
    detail = (
        f"{len(missing)} (path, gift) pair(s) a tradition offers have no path starter "
        "technique a player can take at character creation. "
        f"{unready} of them have starter techniques authored that are not ready "
        "(no cast template, or a requirement a new character cannot meet); the "
        "rest have none authored."
    )
    return ProbeResult(present=False, missing=missing, detail=detail, admin_url=link)


def _probe_cg_gift_pools_takeable() -> ProbeResult:
    """Every Major Gift has a technique a player can take on every path.

    Consumer: `world/magic/services/cg_catalog.py` `get_gift_options()` (#4545).
    Any tradition may teach any Major Gift (#4659), so the gift catalog offers a
    Major Gift on a path when the path's list for it holds a technique offered to
    the draft's tradition (listed by no tradition grant, or by this one's,
    `cg_catalog.offered_to_tradition`, #4555) that
    `cg_catalog.cg_takeable_techniques()` lets through. A path and Major Gift
    reported here is hidden from every active tradition: the path's list holds
    nothing takeable, or only techniques an inactive tradition keeps. A path with
    no `PathGiftGrant` for the gift is reported too. A gift one tradition keeps to
    itself is not a gap for the others; it is how a tradition's own techniques
    work. A tradition and path pairing with no gift offered at all leaves a new
    character nothing to pick at the Gift stage, so the detail counts those.

    A fixed query count whatever the catalog size: one per requirement type for
    the gated-technique ids, then the path lists, the tradition listings, the
    paths, the Major Gifts and the active traditions.
    """
    from world.magic.admin import GAP_NOT_CASTABLE  # noqa: PLC0415
    from world.magic.services.cg_catalog import cg_gift_offerings  # noqa: PLC0415

    link = _technique_gap_link(GAP_NOT_CASTABLE)
    # One read, shared with character creation's "Not Yet Implemented" marks (#5197), so the
    # page and this row report the same gaps.
    offerings = cg_gift_offerings()
    path_names = dict(offerings.paths)
    gift_names = dict(offerings.gifts)
    hidden = [(path_names[path_id], gift_names[gift_id]) for path_id, gift_id in offerings.hidden]
    offering = offerings.pairs
    paths = offerings.paths
    tradition_ids = offerings.tradition_ids
    empty = len(tradition_ids) * len(paths) - len(offering)
    if not hidden and not empty:
        return ProbeResult(present=True, admin_url=link)

    missing = tuple(f"{p} / {g}" for p, g in sorted(hidden))
    detail = (
        f"{len(missing)} path / Major Gift combination(s) hold no technique a player "
        "under any active tradition can take at character creation: none on the path's "
        "list for the gift that is open to the tradition, has a cast template, is not an "
        "ultimate and has no requirement. "
    )
    if not offering:
        detail += (
            "No tradition and path offers any gift, which blocks every new character "
            "at the Gift stage."
        )
    else:
        detail += (
            f"{empty} tradition and path pairing(s) offer no gift at all, which blocks "
            "a new character who picks one at the Gift stage."
        )
    return ProbeResult(present=False, missing=missing, detail=detail, admin_url=link)


def _probe_beginnings_have_a_route() -> ProbeResult:
    """Every active Beginnings has an active route (#5197).

    Consumer: `world/character_creation/validators.py` `get_lineage_errors()`. The route
    (`OriginTemplate`, "Upbringing" to staff) gives the family path, so a Beginnings with
    none cannot pass the Lineage stage: the player reads "The family paths for this
    beginning are not set up yet". Character creation still lists the Beginnings, marked
    "Not Yet Implemented" (`BeginningsSerializer.not_yet_implemented`, the same test as
    here); this row is the list of the ones to finish. Two queries.
    """
    from world.character_creation.models import Beginnings, OriginTemplate  # noqa: PLC0415

    routed = set(
        OriginTemplate.objects.filter(is_active=True).values_list("beginning_id", flat=True)
    )
    missing = tuple(
        f"{area} / {name}"
        for pk, name, area in Beginnings.objects.filter(is_active=True)
        .order_by("starting_area__name", "name")
        .values_list("pk", "name", "starting_area__name")
        if pk not in routed
    )
    if not missing:
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        missing=missing,
        detail=(
            "Each of these is listed in character creation marked Not Yet Implemented, and "
            "a draft that picks one cannot finish the Lineage stage."
        ),
    )


def _probe_tradition_techniques_on_a_path() -> ProbeResult:
    """Every technique a tradition grant lists sits on some Path's list (#4555).

    Consumer: `world/magic/services/cg_catalog.py` `get_technique_options()`. A
    tradition grant's list restricts who may be offered a technique; the Path
    lists (`PathGiftGrant.starter_techniques`) decide where it is offered at all.
    A technique a tradition lists that no Path's list holds is offered nowhere: not
    at character creation, not in Academy training, not on a crossing.
    """
    from web.admin.authoring.links import admin_changelist_url  # noqa: PLC0415
    from world.magic.models import PathGiftGrant, TraditionGiftGrant  # noqa: PLC0415

    link = admin_changelist_url("PathGiftGrant")
    on_a_path = set(
        PathGiftGrant.starter_techniques.through.objects.values_list("technique_id", flat=True)
    )
    stranded: dict[str, set[str]] = {}
    for (
        technique_id,
        technique_name,
        gift_name,
        tradition_name,
    ) in TraditionGiftGrant.special_techniques.through.objects.values_list(
        "technique_id",
        "technique__name",
        "technique__gift__name",
        "traditiongiftgrant__tradition__name",
    ):
        if technique_id not in on_a_path:
            stranded.setdefault(f"{gift_name} / {technique_name}", set()).add(tradition_name)
    if not stranded:
        return ProbeResult(present=True, admin_url=link)
    missing = tuple(
        f"{label} (listed by {', '.join(sorted(traditions))})"
        for label, traditions in sorted(stranded.items())
    )
    detail = (
        f"{len(missing)} technique(s) a tradition grant lists are on no Path's list for "
        "their gift, so no character is ever offered them. Add each to the Path Gift "
        "Grant of the Path(s) it belongs to."
    )
    return ProbeResult(present=False, missing=missing, detail=detail, admin_url=link)


def _probe_cg_techniques_have_cast_effect() -> ProbeResult:
    """Techniques whose cast does nothing derivable: no effect rows authored (#4545).

    Uses `technique_is_underspecified` (`world/magic/services/technique_effects.py`),
    the same test the Technique admin's "No effects authored" filter applies: no
    condition applied or removed, no damage profile, no treatment. Such a
    technique casts and changes nothing. The count of those sitting in a
    character creation pool says how many a new character can take today.
    """
    from world.magic.admin import GAP_UNDERSPECIFIED  # noqa: PLC0415
    from world.magic.models import PathGiftGrant, Technique  # noqa: PLC0415
    from world.magic.services.technique_effects import (  # noqa: PLC0415
        technique_is_underspecified,
        technique_payload_prefetches,
    )

    link = _technique_gap_link(GAP_UNDERSPECIFIED)
    techniques = Technique.objects.prefetch_related(*technique_payload_prefetches()).order_by(
        "name"
    )
    effectless = [technique for technique in techniques if technique_is_underspecified(technique)]
    if not effectless:
        return ProbeResult(present=True, admin_url=link)

    # A technique is offered only on the Paths whose list holds it (#4555), so the
    # Path lists are the whole of the character creation pools.
    in_pools = set(
        PathGiftGrant.starter_techniques.through.objects.values_list("technique_id", flat=True)
    )
    pooled = tuple(technique.name for technique in effectless if technique.pk in in_pools)
    detail = (
        f"{len(effectless)} technique(s) have no cast effect authored (no condition "
        f"applied or removed, no damage, no treatment). {len(pooled)} of them sit in a "
        "character creation pool; those are listed."
    )
    return ProbeResult(present=False, missing=pooled, detail=detail, admin_url=link)


def _probe_audere_majora_thresholds() -> ProbeResult:
    """`AudereMajoraThreshold` rows exist for every tier-crossing boundary level.

    Consumer: `world/magic/audere_majora.py:679` (the tier-crossing offer). A
    missing boundary level means a character who reaches that level never gets
    the Audere Majora crossing offer at all - the corruption path silently stops
    advancing for them.
    """
    from world.magic.audere_majora import AudereMajoraThreshold  # noqa: PLC0415

    expected_levels = (5, 10, 15, 20)
    existing_levels = set(
        AudereMajoraThreshold.objects.filter(boundary_level__in=expected_levels).values_list(
            "boundary_level", flat=True
        )
    )
    missing = tuple(str(level) for level in expected_levels if level not in existing_levels)
    if missing:
        detail = (
            f"Missing AudereMajoraThreshold row(s) for boundary level(s): {', '.join(missing)}."
        )
    else:
        detail = ""
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _natural_weapon_template_faults(
    template: object, layers: list[str], gift_names: list[str]
) -> list[str]:
    """What is wrong with one gift's natural weapon template, if anything (#4898).

    ``layers`` is the equipment layer of each of the template's slots; ``gift_names`` the
    gifts naming it.
    """
    from world.items.constants import EquipmentLayer, GearArchetype  # noqa: PLC0415

    faults: list[str] = []
    if template.gear_archetype != GearArchetype.UNARMED:
        faults.append(f"gear kind is {template.get_gear_archetype_display()}, not Unarmed")
    if not layers:
        faults.append("it has no slots, so it is never equipped")
    elif any(layer != EquipmentLayer.SKIN for layer in layers):
        faults.append("a slot is off the skin layer, so it collides with worn gear")
    if template.max_durability:
        faults.append("durability is tracked, so it can break")
    if len(gift_names) > 1:
        faults.append(
            f"named by more than one gift ({', '.join(gift_names)}), so a holder of both "
            "gets a second pair that cannot be worn"
        )
    return faults


def _probe_natural_weapon_templates() -> ProbeResult:
    """Every gift's natural weapon template is one the Strike and the body can carry.

    Consumer: `world/items/services/natural_weapons.py provision_natural_weapon()` and
    `world/combat/services/declarations/strike.py strike_weapon_for_item()`. A template
    that is not Unarmed is struck on another weapon's skill (or not offered at all); one
    with no slots is never equipped; one off the skin layer is skipped where worn gear
    already sits; one with tracked durability breaks, and nobody can replace it. One
    named by two gifts makes a second marked pair for a holder of both, which the first
    pair keeps out of its slots. Present when no gift names a natural weapon.
    """
    from world.items.models import ItemTemplate, TemplateSlot  # noqa: PLC0415
    from world.magic.models import Gift  # noqa: PLC0415

    templates = list(
        ItemTemplate.objects.filter(natural_weapon_gifts__isnull=False).distinct().order_by("name")
    )
    layers: dict[int, list[str]] = {template.pk: [] for template in templates}
    for template_id, layer in TemplateSlot.objects.filter(template_id__in=layers).values_list(
        "template_id", "equipment_layer"
    ):
        layers[template_id].append(layer)
    gift_names: dict[int, list[str]] = {template.pk: [] for template in templates}
    for template_id, name in (
        Gift.objects.filter(natural_weapon_template_id__in=layers)
        .order_by("name")
        .values_list("natural_weapon_template_id", "name")
    ):
        gift_names[template_id].append(name)
    missing = tuple(
        f"{template.name}: {'; '.join(faults)}"
        for template in templates
        if (
            faults := _natural_weapon_template_faults(
                template, layers[template.pk], gift_names[template.pk]
            )
        )
    )
    detail = f"Natural weapon template(s) to fix: {' | '.join(missing)}." if missing else ""
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_spectacle_reaction_lines() -> ProbeResult:
    """A generic witness line exists for every reaction a display can draw (#4147).

    Consumer: `world/combat/spectacle.py` `_flavour_line`. With no GM running the scene,
    a display's room line is the authored reaction line; a reaction with no generic row
    (creature and kind both blank) and no more specific match posts no flavour at all.
    A generic row with blank text counts as missing.
    """
    from world.combat.constants import SpectacleReaction  # noqa: PLC0415
    from world.combat.models import SpectacleReactionLine  # noqa: PLC0415

    covered = set(
        SpectacleReactionLine.objects.filter(creature_template__isnull=True, kind="")
        .exclude(text__regex=r"^\s*$")
        .values_list("reaction", flat=True)
    )
    missing = tuple(label for value, label in SpectacleReaction.choices if value not in covered)
    if not missing:
        return ProbeResult(present=True)
    detail = (
        "No generic spectacle reaction line for: "
        f"{', '.join(missing)}. Displays in GM-less scenes post no flavour for them."
    )
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_reputation_reason_lines() -> ProbeResult:
    """Every live cause of an organization reputation change has authored reason text (#4448).

    Consumer: `world/societies/reputation_reasons.py` `reason_line`. A cause with no row, or
    a row with blank text, shows the player the tier and a bracketed placeholder.
    """
    from world.societies.constants import (  # noqa: PLC0415
        LIVE_REASON_LINE_CAUSES,
        OrganizationReputationCause,
    )
    from world.societies.models import OrganizationReputationReasonLine  # noqa: PLC0415

    covered = set(
        OrganizationReputationReasonLine.objects.exclude(text__regex=r"^\s*$").values_list(
            "cause", flat=True
        )
    )
    missing = tuple(
        OrganizationReputationCause(cause).label
        for cause in LIVE_REASON_LINE_CAUSES
        if cause not in covered
    )
    if not missing:
        return ProbeResult(present=True)
    detail = (
        f"No reason line text for: {', '.join(missing)}. The Organizations card and the "
        "tier-change message show a bracketed placeholder for them."
    )
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_path_major_gift_ultimates() -> ProbeResult:
    """Every Path x MAJOR-gift grant carries at least one ultimate (#4098 decision 15).

    Consumer: `world/magic/services/ultimates.py` `_owned_pools`. A grant with none is
    an unfinished Path: Audere still surges, but its character sees no reveal.
    """
    from world.magic.constants import GiftKind  # noqa: PLC0415
    from world.magic.models import PathGiftGrant  # noqa: PLC0415

    missing = tuple(
        f"{path_name} / {gift_name}"
        for path_name, gift_name in PathGiftGrant.objects.filter(
            gift__kind=GiftKind.MAJOR, ultimate_techniques__isnull=True
        )
        .order_by("path__name", "gift__name")
        .values_list("path__name", "gift__name")
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} Path / major-gift grant(s) have no ultimate: unfinished Paths."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_manifest_beings_have_avatars() -> ProbeResult:
    """Every being a technique can manifest has an avatar sheet (#4118).

    Consumer: `world/magic/services/effect_handlers.py` `manifest_bound_entity`. A being
    with no avatar sheet has nobody to arrive: the cast silently manifests nothing.
    """
    from world.magic.models import TechniqueManifestOption  # noqa: PLC0415

    missing = tuple(
        f"{technique_name} / {being_name}"
        for technique_name, being_name in TechniqueManifestOption.objects.filter(
            being__isnull=False, being__avatar_sheet__isnull=True
        )
        .order_by("technique__name", "being__name")
        .values_list("technique__name", "being__name")
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} manifest option(s) name a being with no avatar sheet."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_resonances_have_a_colour() -> ProbeResult:
    """Every resonance has a colour staff picked, not the default grey (#5231).

    Consumer: the aura swirl and the creation page draw each resonance in its
    ``color_hex``. A resonance still on the field's default draws grey.
    """
    from world.magic.models import Resonance  # noqa: PLC0415

    default = Resonance._meta.get_field("color_hex").default  # noqa: SLF001
    missing = tuple(
        Resonance.objects.filter(color_hex__iexact=default)
        .order_by("name")
        .values_list("name", flat=True)
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} resonance(s) are still on the default grey {default}."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_glimpse_memory_cards() -> ProbeResult:
    """Each memory state a card marks has a line that gives one (#5292).

    Consumer: ``world.character_creation.offers._opener_satisfied``. A draft that
    blacked out, or has no memory of its Glimpse, is given the card of the Glimpse
    line opened by that state. With no such line the character is made with nothing
    marking the mystery, and a GM cannot find them by the card.
    """
    from world.character_creation.constants import OfferChapter  # noqa: PLC0415
    from world.character_creation.models import DistinctionOffer  # noqa: PLC0415
    from world.magic.constants import GLIMPSE_MEMORY_MARKED  # noqa: PLC0415

    marked = set(
        DistinctionOffer.objects.filter(is_active=True, chapter=OfferChapter.GLIMPSE)
        .exclude(glimpse_memory="")
        .values_list("glimpse_memory", flat=True)
    )
    missing = tuple(state.label for state in GLIMPSE_MEMORY_MARKED if state.value not in marked)
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} memory state(s) have no card to mark them."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_manifest_archetypes_have_abilities() -> ProbeResult:
    """Every companion archetype a technique can manifest has abilities (#4118).

    Consumer: `world/magic/services/effect_handlers.py` `manifest_bound_entity`. An
    archetype with no `CompanionAbility` rows arrives and never acts.
    """
    from world.magic.models import TechniqueManifestOption  # noqa: PLC0415

    missing = tuple(
        f"{technique_name} / {archetype_name}"
        for technique_name, archetype_name in TechniqueManifestOption.objects.filter(
            archetype__isnull=False, archetype__abilities__isnull=True
        )
        .order_by("technique__name", "archetype__name")
        .values_list("technique__name", "archetype__name")
    )
    if not missing:
        return ProbeResult(present=True)
    detail = (
        f"{len(missing)} manifest option(s) name a companion archetype with no abilities: "
        "it would arrive and never act."
    )
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_manifest_beings_have_threat_pools() -> ProbeResult:
    """Every being a technique can manifest has a threat pool to act from (#4076).

    Consumer: `world/magic/services/effect_handlers.py` `manifest_bound_entity`. A being
    option with no `threat_pool` arrives as an ally opponent and never acts: nothing
    else drives a being's avatar, and no GM action does.
    """
    from world.magic.models import TechniqueManifestOption  # noqa: PLC0415

    missing = tuple(
        f"{technique_name} / {being_name}"
        for technique_name, being_name in TechniqueManifestOption.objects.filter(
            being__isnull=False, threat_pool__isnull=True
        )
        .order_by("technique__name", "being__name")
        .values_list("technique__name", "being__name")
    )
    if not missing:
        return ProbeResult(present=True)
    detail = (
        f"{len(missing)} manifest option(s) name a being with no threat pool: "
        "it would arrive and never act."
    )
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_manifest_tiers_have_templates() -> ProbeResult:
    """Every tier a being manifest option uses has an `OpponentTierTemplate` (#4118).

    Consumer: `world/magic/services/effect_handlers.py` `manifest_bound_entity`, whose
    `add_opponent` auto-scaling reads the tier's template through
    `compute_opponent_stat_block` and raises when the row is absent: the cast errors
    mid-combat instead of manifesting. `missing` lists the tiers; `detail` names the
    techniques that use them.
    """
    from world.combat.models import OpponentTierTemplate  # noqa: PLC0415
    from world.magic.models import TechniqueManifestOption  # noqa: PLC0415

    rows = (
        TechniqueManifestOption.objects.filter(being__isnull=False)
        .exclude(tier__in=OpponentTierTemplate.objects.values("tier"))
        .order_by("tier", "technique__name")
        .values_list("tier", "technique__name")
    )
    tiers: dict[str, list[str]] = {}
    for tier, technique_name in rows:
        tiers.setdefault(tier, []).append(technique_name)
    if not tiers:
        return ProbeResult(present=True)
    names = "; ".join(f"{tier}: {', '.join(sorted(set(t)))}" for tier, t in tiers.items())
    detail = f"Manifest options use tier(s) with no OpponentTierTemplate row ({names})."
    return ProbeResult(present=False, missing=tuple(tiers), detail=detail)


def _probe_price_components_active() -> ProbeResult:
    """Every item a PRICE consumes must come from an active item template (#4099).

    ``ItemTemplate.is_active=False`` means no new items of it can be made, so once the
    last carried one is spent the price can never be paid again: every cast of every
    technique holding that price silently loses its power, narration and condition.
    One ``values_list`` query.
    """
    from world.magic.models import PriceComponentRequirement  # noqa: PLC0415

    stale = tuple(
        f"{price_name}: {template_name}"
        for price_name, template_name in PriceComponentRequirement.objects.filter(
            item_template__is_active=False
        )
        .order_by("restriction__name", "item_template__name")
        .values_list("restriction__name", "item_template__name")
    )
    if not stale:
        return ProbeResult(present=True)
    detail = f"{len(stale)} price component(s) name an inactive item template."
    return ProbeResult(present=False, missing=stale, detail=detail)


def _probe_strain_burn_reach_tiers() -> ProbeResult:
    """Every canonical CheckOutcome tier must have a StrainBurnReach row (#4736).

    A tier without a row reaches nothing when the strain check lands on it, so a
    player's burn is debited for zero and she is told nothing was reached.
    """
    from world.combat.models import StrainBurnReach  # noqa: PLC0415
    from world.traits.constants import CANONICAL_OUTCOME_LEVELS  # noqa: PLC0415

    covered = set(
        StrainBurnReach.objects.filter(outcome_tier__name__in=CANONICAL_OUTCOME_LEVELS).values_list(
            "outcome_tier__name", flat=True
        )
    )
    missing = tuple(name for name in CANONICAL_OUTCOME_LEVELS if name not in covered)
    if not missing:
        return ProbeResult(present=True)
    detail = f"No StrainBurnReach row for outcome tier(s): {', '.join(missing)}."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_lifted_outcome_tiers() -> ProbeResult:
    """The two tiers above Critical Success exist at their levels (#5381).

    Consumer: `world/checks/outcome_tiers.py lifted_outcome()`. A reverie lifts a roll's
    result one tier. With no `CheckOutcome` row above Critical Success there is nowhere to
    lift a Critical Success to, and a row at the wrong level puts the tiers out of order.
    Names are matched without regard to case; the level is matched exactly.
    """
    from world.traits.constants import LIFTED_OUTCOME_LEVELS  # noqa: PLC0415
    from world.traits.models import CheckOutcome  # noqa: PLC0415

    held = {
        name.casefold(): level
        for name, level in CheckOutcome.objects.values_list("name", "success_level")
    }
    missing = tuple(
        f"{name} (success level {level})"
        for name, level in LIFTED_OUTCOME_LEVELS.items()
        if held.get(name.casefold()) != level
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"No check outcome at its level for: {', '.join(missing)}."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_dismay_condition_set() -> ProbeResult:
    """The quirk configuration names the Dismay condition (#5381).

    Consumer: `world/quirks/check_context.py run_crashout()`. A crashout adds its Dismay
    points to the condition `QuirkConfig.dismay_condition` links, never to one found by
    name. With no row, or a row whose field is empty, a crashout adds its fatigue and
    the conditions the roller's cards name, and no Dismay.
    """
    from world.quirks.models import QuirkConfig  # noqa: PLC0415

    if QuirkConfig.get_singleton().dismay_condition_id is None:
        return ProbeResult(
            present=False,
            detail="The quirk configuration's Dismay condition field is empty.",
        )
    return ProbeResult(present=True)


def _probe_dismay_slows_mental_regain() -> ProbeResult:
    """The Dismay condition carries a percent on the mental pool's regain target (#5381).

    Consumer: `world/fatigue/services.py fatigue_regain_percent()`. Ruling 66: while Dismay
    is on a character she regains 25, 50 or 100 percent less mental fatigue, at the regain
    every 8 in-character hours and at a wipe by Sleep or Rest. The code names no condition:
    it reads every `ConditionModifierEffect` on the target `fatigue_regain` / `mental`. So
    this is present once that target exists and the condition `QuirkConfig.dismay_condition`
    links, or one of its levels, has a row on it.
    """
    from django.db.models import Q  # noqa: PLC0415

    from actions.constants import ActionCategory  # noqa: PLC0415
    from world.conditions.models import ConditionModifierEffect  # noqa: PLC0415
    from world.mechanics.constants import FATIGUE_REGAIN_CATEGORY_NAME  # noqa: PLC0415
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415
    from world.quirks.models import QuirkConfig  # noqa: PLC0415

    dismay_id = QuirkConfig.get_singleton().dismay_condition_id
    if dismay_id is None:
        return ProbeResult(
            present=False,
            detail="The quirk configuration's Dismay condition field is empty.",
        )
    target = ModifierTarget.objects.filter(
        category__name=FATIGUE_REGAIN_CATEGORY_NAME, name=ActionCategory.MENTAL
    ).first()
    if target is None:
        return ProbeResult(
            present=False,
            detail='No modifier target "mental" exists in the category "fatigue_regain".',
        )
    if not ConditionModifierEffect.objects.filter(
        Q(condition_id=dismay_id) | Q(stage__condition_id=dismay_id), modifier_target=target
    ).exists():
        return ProbeResult(
            present=False,
            detail=(
                "Neither the Dismay condition nor any of its levels has a modifier effect "
                'on the target "fatigue_regain" / "mental".'
            ),
        )
    return ProbeResult(present=True)


def _probe_condition_percent_targets_linked() -> ProbeResult:
    """Every condition percent target names its condition (#5381).

    Consumer: `world/conditions/services.py _get_condition_percent_modifier()`. A target
    in the condition build rate, control, fade or penalty category is found by its
    `target_condition` link, never by its name. A target with no link reaches no
    condition, so the card that grants a percent on it changes nothing.
    """
    from django.urls import reverse  # noqa: PLC0415

    from world.mechanics.constants import CONDITION_PERCENT_CATEGORY_NAMES  # noqa: PLC0415
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415

    unlinked = ModifierTarget.objects.filter(
        category__name__in=CONDITION_PERCENT_CATEGORY_NAMES, target_condition__isnull=True
    ).select_related("category")
    rows = tuple(
        FlaggedRow(
            text=f"{target.name} ({target.category.name})",
            url=reverse("admin:arxii_modifiertarget_change", args=[target.pk]),
        )
        for target in unlinked.order_by("category__name", "name")
    )
    if not rows:
        return ProbeResult(present=True)
    detail = (
        f"{len(rows)} condition percent target(s) name no condition: a card that grants "
        "a percent on one changes nothing."
    )
    return ProbeResult(
        present=False, missing=tuple(row.text for row in rows), detail=detail, flagged=rows
    )


def _probe_lever_rows() -> ProbeResult:
    """Every lever the code finds by name has its row (#5581).

    Consumer: `world/mechanics/levers.py lever_target()` and the readers that call it. A
    lever is a `ModifierTarget` found by its category's name and its own name
    (`LEVER_TARGETS`). A missing one reads as 0: a card that gives a number on it cannot
    be authored, and nothing else breaks. The page this links to creates the missing rows.
    """
    from django.urls import reverse  # noqa: PLC0415

    from world.mechanics.lever_rows import missing_lever_rows  # noqa: PLC0415

    missing = tuple(f"{row.category_name} / {row.target_name}" for row in missing_lever_rows())
    if not missing:
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        missing=missing,
        detail=f"{len(missing)} lever row(s) are missing; each lever reads as 0.",
        admin_url=reverse("admin:arxii_modifiertarget_create_lever_rows"),
    )


def _probe_default_rows() -> ProbeResult:
    """Every default row the code reads has its row (#5607, #5609).

    Consumer: each reader of the rows in `world/seeds/default_rows/ DEFAULT_ROWS`, a row
    found by a name, key or tier the code names. A missing one makes its reader fall back,
    read 0 or refuse. The page this links to does the groups staff tick: it creates missing
    rows, fills blank columns, adds missing links and changes a listed old value once. A
    write that waits on content staff have not written (a Path not authored yet) is not
    listed: the page names it, and the next press does it once the row exists.
    """
    from django.urls import reverse  # noqa: PLC0415

    from world.seeds.default_rows import missing_default_rows  # noqa: PLC0415

    groups = Counter(row.spec.group for row in missing_default_rows() if not row.blocked_by)
    if not groups:
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        missing=tuple(f"{group}: {count}" for group, count in groups.items()),
        detail=f"{groups.total()} default row(s) are missing.",
        admin_url=reverse("admin_default_rows"),
    )


#: The mark every row of migrations 0227 and 0233 carries (#5747). No other placeholder uses it.
_STUB_MARK = "[PLACEHOLDER]"


def _probe_first_steps_placeholders() -> ProbeResult:
    """No marked placeholder is left where a new player walks (#5747).

    Consumer: a player's page, which shows these names and texts as they are stored. Each
    mission, room, exit and placed NPC that still holds the mark is listed with the page that
    edits it, until staff write over the last marked text in it.
    """
    from django.db.models import Q  # noqa: PLC0415
    from django.urls import reverse  # noqa: PLC0415
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    from world.missions.models import MissionTemplate  # noqa: PLC0415
    from world.npc_services.models import NPCRole, NPCServiceOffer  # noqa: PLC0415

    marked_in_mission = Q()
    for path in (
        "name",
        "summary",
        "epilogue",
        "nodes__flavor_text",
        "nodes__options__authored_ic_framing",
        "nodes__options__routes__outcome_text",
    ):
        marked_in_mission |= Q(**{f"{path}__contains": _STUB_MARK})
    # Each kind: its rows, the column its name is in, and the admin page that edits it.
    found = (
        (
            "Mission",
            MissionTemplate.objects.filter(marked_in_mission),
            "name",
            "arxii_missiontemplate",
        ),
        (
            "Room or exit",
            ObjectDB.objects.filter(
                Q(db_key__contains=_STUB_MARK)
                | Q(display_data__permanent_description__contains=_STUB_MARK),
                Q(room_profile__isnull=False) | Q(db_destination__isnull=False),
            ),
            "db_key",
            "objects_objectdb",
        ),
        (
            "NPC role placed as",
            NPCRole.objects.filter(functionaries__name_override__contains=_STUB_MARK),
            "functionaries__name_override",
            "arxii_npcrole",
        ),
        (
            "NPC offer",
            NPCServiceOffer.objects.filter(label__contains=_STUB_MARK),
            "label",
            "arxii_npcserviceoffer",
        ),
    )
    flagged = tuple(
        FlaggedRow(text=f"{kind} #{pk}: {name}", url=reverse(f"admin:{page}_change", args=[pk]))
        for kind, rows, column, page in found
        for pk, name in rows.order_by("pk").distinct().values_list("pk", column)
    )
    return ProbeResult(
        present=not flagged,
        missing=tuple(row.text for row in flagged),
        detail=f"{len(flagged)} row(s) a new player sees still say {_STUB_MARK}."
        if flagged
        else "",
        flagged=flagged,
    )


def _probe_fury_degree_shares() -> ProbeResult:
    """Every CheckOutcome tier that needs one must have a FuryDegreeShare row (#4738).

    A Fury control roll that lands on a tier without a row buys no intensity: the
    character still surrenders the tier's control and gets nothing for it. Tiers are
    matched by FK (the drift correction probe's shape), never by name; names only label
    what is missing. A tier above Critical Success needs no row (#5381): with none of its
    own it reads the nearest lower success tier's.
    """
    from world.checks.outcome_tiers import tiers_needing_a_row  # noqa: PLC0415
    from world.magic.models import FuryDegreeShare  # noqa: PLC0415

    missing = tuple(
        tiers_needing_a_row()
        .exclude(pk__in=FuryDegreeShare.objects.values("outcome_tier_id"))
        .order_by("success_level", "name")
        .values_list("name", flat=True)
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"No FuryDegreeShare row for outcome tier(s): {', '.join(missing)}."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_audere_condition_shape() -> ProbeResult:
    """Audere and Audere Majora must outlast their own round countdown and defer death.

    Sibling to the `audere-condition` / `audere-majora-condition` designation rows
    (#4739; before that a name check, #4098 final review item 2) - this checks *shape*
    on the two templates `AudereThreshold` designates, which the Audere ultimates
    ceremony hard-depends on (Soulfray is covered by the `soulfray-condition` check
    alone; it carries neither of these requirements). An unset designation is those
    rows' gap and is not reported twice here.

    - `default_duration_type == ROUNDS` (the model's own default,
      `world/conditions/factories.py`'s `ConditionTemplateFactory`) lets the condition
      expire off its own round-tick countdown before `cleanup_completed_encounter`
      ever runs - bypassing `end_audere`'s engagement-revert/ultimate-clear logic
      (Task 12 finding, #4098 ledger). The condition must last until the encounter
      itself ends instead, not for a fixed number of rounds.
    - It must carry the `death_deferred` Property (`has_death_deferred`,
      `world/conditions/services.py`, reads `condition__properties__name=
      "death_deferred"`) - Soulfray's `character_loss` consequence depends on this to
      defer certain death to encounter cleanup rather than killing immediately.

    Reads plain `values_list` tuples rather than model instances on purpose:
    `ConditionTemplate` is a `SharedMemoryModel` (ADR-0008), and a `prefetch_related`
    onto an identity-mapped instance can silently replay an earlier, now-stale
    `properties` snapshot cached on that same pk's shared Python object instead of
    re-querying (ADR-0263) - exactly the failure mode this probe exists to avoid
    reproducing. Two queries total, neither inside a loop.
    """
    from world.conditions.constants import DurationType  # noqa: PLC0415
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415
    from world.magic.audere import (  # noqa: PLC0415
        audere_condition_id,
        audere_majora_condition_id,
    )

    designated = {
        pk: label
        for pk, label in (
            (audere_condition_id(), "Audere"),
            (audere_majora_condition_id(), "Audere Majora"),
        )
        if pk is not None
    }
    if not designated:
        return ProbeResult(present=True)
    rows = {
        pk: (name, duration)
        for pk, name, duration in ConditionTemplate.objects.filter(pk__in=designated).values_list(
            "pk", "name", "default_duration_type"
        )
    }
    death_deferred_ids = frozenset(
        ConditionTemplate.objects.filter(
            pk__in=designated, properties__name="death_deferred"
        ).values_list("pk", flat=True)
    )
    problems: list[str] = []
    for pk, label in designated.items():
        name, duration = rows[pk]
        if duration == DurationType.ROUNDS:
            problems.append(f"{label} ({name}): duration is round-limited, not until encounter end")
        if pk not in death_deferred_ids:
            problems.append(f"{label} ({name}): missing the death_deferred property")
    if not problems:
        return ProbeResult(present=True)
    detail = "Audere/Audere Majora condition problem(s): " + "; ".join(problems) + "."
    return ProbeResult(present=False, missing=tuple(problems), detail=detail)


def _probe_allegiance_break_checks() -> ProbeResult:
    """Every allegiance condition names the check a striker rolls (#4091). One query."""
    model = apps.get_model("arxii", "ConditionTemplate")
    missing = tuple(
        model.objects.exclude(sets_allegiance="")
        .filter(allegiance_break_check_type__isnull=True)
        .order_by("name")
        .values_list("name", flat=True)
    )
    if missing:
        return ProbeResult(
            present=False, missing=missing, detail="Allegiance conditions with no break check."
        )
    return ProbeResult(present=True)


def _probe_breath_hold_check() -> ProbeResult:
    """Held-breath conditions have a breath check and its rounds (#4741). Three queries."""
    template = apps.get_model("arxii", "ConditionTemplate")
    if not template.objects.filter(holds_breath=True).exists():
        return ProbeResult(present=True)
    config = apps.get_model("arxii", "BreathHoldConfig").objects.filter(pk=1).first()
    missing: list[str] = []
    if config is None or config.check_type_id is None:
        missing.append("Breath hold config: check type")
    if not apps.get_model("arxii", "BreathHoldDurationAward").objects.exists():
        missing.append("Breath hold duration awards")
    if missing:
        return ProbeResult(
            present=False,
            missing=tuple(missing),
            detail="Held-breath conditions fall back to their own default rounds.",
        )
    return ProbeResult(present=True)


def _probe_npc_resist_checks() -> ProbeResult:
    """Every single-target social template names a resist check and a consent category (#4418).

    An NPC's action on a player character rolls the flipped check against the player's
    resist check, and a template with no consent category cannot be told apart from
    romance, so it is blocked from NPC actors too. One query.
    """
    from django.db.models import Q  # noqa: PLC0415

    from actions.constants import ActionCategory, ActionTargetType  # noqa: PLC0415

    model = apps.get_model("arxii", "ActionTemplate")
    missing = tuple(
        model.objects.filter(category=ActionCategory.SOCIAL, target_type=ActionTargetType.SINGLE)
        .filter(Q(resist_check_type__isnull=True) | Q(consent_category__isnull=True))
        .order_by("name")
        .values_list("name", flat=True)
    )
    if missing:
        return ProbeResult(
            present=False,
            missing=missing,
            detail="Social templates with no resist check or no consent category.",
        )
    return ProbeResult(present=True)


def _probe_ultimates_have_action_template() -> ProbeResult:
    """Every `is_ultimate=True` Technique carries an `action_template` (#4098 final
    review item 4).

    `Technique.action_template` is nullable at the model layer (staff admin, unlike
    the budget builder's `create_technique`, does not default it to the shared
    "Technique Cast" template), so an ultimate authored directly in admin with the
    field left blank can be revealed and readied through the whole Audere ceremony
    and then has nothing to resolve a cast against - `use_technique`'s ordinary
    pipeline has no template to dispatch. A sentinel, not a runtime guard: the
    ceremony itself has no reason to assume every authored ultimate is cast-ready.
    """
    from world.magic.models import Technique  # noqa: PLC0415

    missing = tuple(
        Technique.objects.filter(is_ultimate=True, action_template__isnull=True)
        .order_by("name")
        .values_list("name", flat=True)
    )
    if not missing:
        return ProbeResult(present=True)
    detail = (
        f"{len(missing)} ultimate technique(s) have no action_template: revealed and "
        "pickable, but never castable."
    )
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_magic_activity_skills() -> ProbeResult:
    """Every `MagicActivity` has at least one `MagicActivitySkill` row (#4450).

    Consumer: `world/magic/services/magic_skills.py:32` `activity_skill_terms()`.
    An unmapped activity adds no skill to its roll, so the roll behaves as it did
    before magical skills existed. That is a legal state, not a failure: staff may
    leave an activity unmapped on purpose, and it stays listed here until they map
    one. The list shows which rolls still have no skill. A row whose skill is inactive
    adds nothing to the roll, so it does not count as a mapping.
    """
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.models import MagicActivitySkill  # noqa: PLC0415

    mapped = set(
        MagicActivitySkill.objects.filter(skill__is_active=True)
        .values_list("activity", flat=True)
        .distinct()
    )
    missing = tuple(activity.label for activity in MagicActivity if activity.value not in mapped)
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} magical activit(ies) have no skill mapped: the roll adds none."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_casting_style_skills() -> ProbeResult:
    """Every casting style a cast can be worked in names the skill it adds (#5002).

    Consumer: `world/magic/services/magic_skills.py` `_skill_for_path()` and
    `technique_skill_term()`. A technique without its own skill takes the skill of the
    style it is cast in: its Gift's style, else the caster's Path style. A style used by
    an active Path or by a Gift with no skill, or an inactive one, leaves those casts at
    their check type alone. Each row links the style's edit page.
    """
    from django.db.models import Q  # noqa: PLC0415
    from django.urls import reverse  # noqa: PLC0415

    from world.magic.models import TechniqueStyle  # noqa: PLC0415

    styles = (
        TechniqueStyle.objects.filter(Q(paths__is_active=True) | Q(gifts__isnull=False))
        .filter(Q(skill__isnull=True) | Q(skill__is_active=False))
        .distinct()
        .order_by("name")
    )
    rows = tuple(
        FlaggedRow(
            text=style.name,
            url=reverse("admin:arxii_techniquestyle_change", args=[style.pk]),
        )
        for style in styles
    )
    if not rows:
        return ProbeResult(present=True)
    detail = f"{len(rows)} casting style(s) in use have no skill: casts in them add none."
    return ProbeResult(
        present=False, missing=tuple(row.text for row in rows), detail=detail, flagged=rows
    )


def _path_stat_count_text(name: str, stage: int, count: int) -> str:
    """What staff do about one Path whose stat count is not its stage number (#5394)."""
    if count == 0:
        return f"{name} has no stat: choose {stage}"
    held = f"{name} has {count} {'stat' if count == 1 else 'stats'}"
    if count < stage:
        return f"{held}: choose {stage - count} more"
    return f"{held}: remove {count - stage}"


def _probe_path_stat_counts() -> ProbeResult:
    """Every active Path holds as many stats as its stage number (#5394).

    Consumer: `world/magic/services/magic_skills.py` `path_stat_terms()`. A magic check
    adds every stat of the roller's Path in full, and the ruled count is the Path's
    stage number: "Level 1-2 paths have 1 stat ... Level 21 paths gain one, so 6", and
    `PathStage` runs 1 to 6. The list is saved after its row, so no database constraint
    holds the count; the Path admin refuses more stats than the stage number and allows
    fewer, and a fixture load checks neither. A Path with no stat rolls its magic check
    without one, which is a legal state while staff decide the stat, so the Path stays
    listed here until its count matches. Each row links the Path's edit page.
    """
    from django.db.models import Count, F  # noqa: PLC0415
    from django.urls import reverse  # noqa: PLC0415

    from world.classes.models import Path  # noqa: PLC0415

    paths = (
        Path.objects.filter(is_active=True)
        .annotate(stat_count=Count("stats"))
        .exclude(stat_count=F("stage"))
        .order_by("name")
        .values_list("pk", "name", "stage", "stat_count")
    )
    rows = tuple(
        FlaggedRow(
            text=_path_stat_count_text(name, stage, count),
            url=reverse("admin:arxii_path_change", args=[pk]),
        )
        for pk, name, stage, count in paths
    )
    if not rows:
        return ProbeResult(present=True)
    detail = (
        f"{len(rows)} active Path(s) hold a number of stats other than their stage number. "
        "A Path holds one stat for each stage: 1 for a Prospect Path, up to 6 for a "
        "Transcendent one. A Path with no stat rolls its magic check without one. "
        "Set the stats under Casting on the Path's page."
    )
    return ProbeResult(
        present=False, missing=tuple(row.text for row in rows), detail=detail, flagged=rows
    )


def _probe_combat_style_skills() -> ProbeResult:
    """Every `CombatStyle` names its own skill (#4884).

    Consumer: `world/covenants/style_fit.py` `style_fit_for_attack()` and
    `style_fit_for_defense()`. A style with no skill, or an inactive one, adds nothing
    to a Strike, a technique's hit roll or the defense roll.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.covenants.models import CombatStyle  # noqa: PLC0415

    missing = tuple(
        CombatStyle.objects.filter(Q(skill__isnull=True) | Q(skill__is_active=False))
        .order_by("name")
        .values_list("name", flat=True)
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} combat style(s) have no skill: their rolls add none."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_combat_style_hit_stats() -> ProbeResult:
    """Every `CombatStyle` that lists a weapon kind names the stat a Strike hits with (#4884).

    Consumer: `world/combat/services/strike.py` `_roll_hit()`. A style with no hit stat
    leaves its Strikes on the weapon's own stat. A style that lists no weapon kind fights
    with magic alone, so it needs none (#5961).
    """
    from world.covenants.models import CombatStyle  # noqa: PLC0415
    from world.items.constants import WEAPON_ARCHETYPES  # noqa: PLC0415

    missing = tuple(
        CombatStyle.objects.filter(
            hit_stat__isnull=True, gear__gear_archetype__in=WEAPON_ARCHETYPES
        )
        .order_by("name")
        .values_list("name", flat=True)
        .distinct()
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} combat style(s) have no hit stat: a Strike uses the weapon's."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_combat_style_gear_kinds() -> ProbeResult:
    """Every `CombatStyle` lists at least one gear kind (#4884).

    Consumer: `world/covenants/style_fit.py`. A style with no gear kind lapses with any weapon
    in hand and any armor worn. A style that lists armor and no weapon is complete: it fights
    with magic, and a technique cast with nothing in hand keeps its skill (#5961).
    """
    from world.covenants.models import CombatStyle  # noqa: PLC0415

    missing = tuple(
        CombatStyle.objects.filter(gear__isnull=True)
        .order_by("name")
        .values_list("name", flat=True)
    )
    if not missing:
        return ProbeResult(present=True)
    detail = (
        f"{len(missing)} combat style(s) list no gear kind: any weapon or armor turns their "
        "skill off."
    )
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_traditions_teach_a_style() -> ProbeResult:
    """Every active `Tradition` teaches at least one `CombatStyle` (#4884).

    Consumer: `CombatStyle.taught_by`, read by weekly training (#5326).
    A Tradition that teaches no style has no mentor who can train a style's skill.
    """
    from world.magic.models import Tradition  # noqa: PLC0415

    missing = tuple(
        Tradition.objects.filter(is_active=True, combat_styles__isnull=True)
        .order_by("name")
        .values_list("name", flat=True)
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} active Tradition(s) teach no combat style."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _card_trait_effect_text(name: str, value: int | None, target: str, max_rank: int) -> str:
    """One card effect on a statistic or a skill, as the dashboard lists it.

    ``value`` is None for an effect with no flat value a rank (a sized effect, or one
    with a value for each rank), which is listed by its target alone.
    """
    if value is None:
        return f"{name}: {target}"
    per_rank = " a rank" if max_rank > 1 else ""
    return f"{name}: {value:+d} {target}{per_rank}"


def _probe_cards_on_a_statistic_or_skill() -> ProbeResult:
    """No active card changes a statistic or a skill (#5317).

    Consumer: `world/mechanics/services.py` `trait_modifiers_for_sheet()`, which adds a
    card's effect to every roll on that statistic or skill and to the number the sheet
    shows for it. The owner ruled on 2026-11-26 that a card gives its bonus on an aspect
    or on a kind of check, so each effect listed here is one to move on the card's page.
    A card that is meant to change a statistic (a lifelong flaw, owner ruling 2026-12-09)
    stays listed, as the exception it is. Such an effect no longer adds statistics points
    to place in character creation; the `attribute_free_points` target does that and is
    tied to no statistic or skill, so it is not listed. One query.
    """
    from django.urls import reverse  # noqa: PLC0415

    from world.distinctions.models import DistinctionEffect  # noqa: PLC0415

    effects = (
        DistinctionEffect.objects.filter(
            distinction__is_active=True, target__target_trait__isnull=False
        )
        .order_by("distinction__name", "target__name")
        .values_list(
            "distinction_id",
            "distinction__name",
            "value_per_rank",
            "target__name",
            "distinction__max_rank",
        )
    )
    rows = tuple(
        FlaggedRow(
            text=_card_trait_effect_text(name, value, target, max_rank),
            url=reverse("admin_distinction_builder", args=[pk]),
        )
        for pk, name, value, target, max_rank in effects
    )
    if not rows:
        return ProbeResult(present=True)
    detail = (
        f"{len(rows)} card effect(s) change a statistic or a skill. Each one adds to every "
        "roll on it. A card's bonus belongs on an aspect or on a kind of check."
    )
    return ProbeResult(
        present=False, missing=tuple(row.text for row in rows), detail=detail, flagged=rows
    )


def _probe_schooling_training_points() -> ProbeResult:
    """Each rank 1+ schooling stance gives Magic-skill training points (slice 2 of #4659).

    Consumer: `world/character_creation/models.py` `CharacterDraft.magic_training_pool`,
    which sums the `magic_training_points` effects of the distinctions a draft holds. A
    stance counts when its `grants` distinction has such an effect (in the
    `character_creation` modifier category); a stance that grants nothing, or a
    distinction without one, gives a schooled character no points to spend on Magic
    skills. So does an effect worth 0 or less at the stance's rank. That is a legal
    state, not a failure, and it stays listed until staff add the effect on the
    Distinction Builder. A rank with no `SchoolingLine` row at all is skipped here:
    `character_creation.tradition_schooling_lines` already reports it as REQUIRED. Rank 0
    grants nothing, so it gives no points. Points are read through
    `world.character_creation.offers.schooling_training_points`, the reader the
    tradition serializer and the slate page use, so the probe and the stance rows agree.
    """
    from world.character_creation.models import SchoolingLine  # noqa: PLC0415
    from world.character_creation.offers import schooling_training_points  # noqa: PLC0415

    lines = list(SchoolingLine.objects.filter(rank__gte=1).order_by("rank"))
    points = schooling_training_points(lines)
    unset = [line for line in lines if points[line.rank] <= 0]
    missing = tuple(f"Rank {line.rank}" for line in unset)
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} schooling stance(s) give no magical training points."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_magic_skill_courses() -> ProbeResult:
    """Every active Magic skill has an Academy course offer (#4457).

    Consumer: `world/npc_services/effects.py:846` `run_skill_course_offer()`. A course
    counts when it is a `SKILL_COURSE` offer with a `SkillCourseOfferDetails` row on an
    active `NPCRole` that has a `faction_affiliation`: the coin is credited to that house,
    so a role without one cannot take it, and `available_offers` never shows an inactive
    role's offers (an offer has no active flag of its own). The Magic skill set is
    `magic_category_skills()`.
    """
    from world.magic.services.magic_skills import magic_category_skills  # noqa: PLC0415
    from world.npc_services.constants import OfferKind  # noqa: PLC0415
    from world.npc_services.models import SkillCourseOfferDetails  # noqa: PLC0415

    covered = SkillCourseOfferDetails.objects.filter(
        offer__kind=OfferKind.SKILL_COURSE,
        offer__role__is_active=True,
        offer__role__faction_affiliation__isnull=False,
    ).values("skill_id")
    missing = tuple(
        magic_category_skills()
        .exclude(pk__in=covered)
        .order_by("name")
        .values_list("name", flat=True)
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} Magic skill(s) have no Academy course."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_anima_ritual_teacher() -> ProbeResult:
    """An NPC a character can reach teaches the first anima ritual, on staff's rules (#5603).

    Consumer: `world/npc_services/anima_ritual_teaching.py teacher_for()`, which the sheet and
    the define endpoint ask. `anima_ritual_teaching_gaps()` sits beside it and reads the same
    offers and placements. It also re-checks each offer and its pool, because an outcome added
    to the pool later never runs the offer details' own validation.
    """
    from world.npc_services.anima_ritual_teaching import (  # noqa: PLC0415
        anima_ritual_teaching_gaps,
    )

    missing = tuple(anima_ritual_teaching_gaps())
    if not missing:
        return ProbeResult(present=True)
    return ProbeResult(present=False, missing=missing, detail=f"{len(missing)} to fix.")


def _probe_affinity_skills_are_taught() -> ProbeResult:
    """Heroism and Villainy are each taught by a Tradition a new character can pick (#5326).

    Consumer: `world/magic/services/tradition_teaching.py tradition_teaches()`, read by
    character creation's `training_skills()`, weekly training's `training_verdict()` and the
    Academy course handler. Heroism and Villainy are the skills linked to the Celestial and
    Abyssal affinities; a Tradition teaches one only when staff ticked it on
    `Tradition.taught_skills`. A tick counts only when creation can reach it: the Tradition is
    active and some Beginning lists it (`traditions_offered_in_creation()`, the set the
    Tradition endpoint serves), and the skill is active. Otherwise creation offers the skill
    to nobody. Reflection (the Primal affinity's skill) is taught by every Tradition with no
    tick and is not checked. An affinity with no skill linked is `_probe_affinity_skills`' to
    report, so it is not listed here.
    """
    from world.magic.constants import AFFINITY_ABYSSAL, AFFINITY_CELESTIAL  # noqa: PLC0415
    from world.magic.models import Affinity, Tradition  # noqa: PLC0415
    from world.magic.services.tradition_teaching import (  # noqa: PLC0415
        traditions_offered_in_creation,
    )

    ticked = Tradition.taught_skills.through.objects.filter(
        tradition_id__in=traditions_offered_in_creation().values("pk"),
        skill__is_active=True,
    ).values("skill_id")
    missing = tuple(
        Affinity.objects.filter(
            name__in=(AFFINITY_CELESTIAL, AFFINITY_ABYSSAL), skill__isnull=False
        )
        .exclude(skill_id__in=ticked)
        .order_by("skill__name")
        .values_list("skill__name", flat=True)
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"No Tradition a new character can pick teaches {', '.join(missing)}."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_governed_skills_are_taught() -> ProbeResult:
    """Every skill a Tradition's list governs is taught by at least one active Tradition (#5326).

    Consumer: `world/magic/services/tradition_teaching.py TeachingContext.teaches()`, read by
    weekly training, Academy courses and character creation. A governed skill is an affinity's
    skill (Reflection, Heroism, Villainy) or a fighting style's skill. A fighting style whose
    `taught_by` names no active Tradition, and an affinity skill whose affinity is not one of
    the three canonical names (so the Tradition form cannot offer it to tick), is taught by
    nobody: no mentor can train it and no course can be authored for it. Reflection is taught
    by every Tradition, so it counts while any Tradition is active. Only active skills are
    judged. Rows are the skill names.
    """
    from world.magic.models import Tradition  # noqa: PLC0415
    from world.magic.services.tradition_teaching import (  # noqa: PLC0415
        build_outsider_context,
    )
    from world.skills.models import Skill  # noqa: PLC0415

    context = build_outsider_context([])
    active = tuple(Tradition.objects.filter(is_active=True).values_list("pk", flat=True))
    governed = Skill.objects.filter(pk__in=context.governed_skill_ids, is_active=True)
    missing = tuple(
        name
        for pk, name in governed.order_by("name").values_list("pk", "name")
        if not any(context.teaches(tradition_id, pk) for tradition_id in active)
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"No active Tradition teaches {', '.join(missing)}."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_courses_taught_by_their_tradition() -> ProbeResult:
    """No Academy course sits on a trainer role whose Tradition does not teach its skill (#5326).

    Consumer: `world/npc_services/effects.py _refuse_closed_course()`, which closes enrolling
    in such a course, and `SkillCourseOfferDetails.clean()`, which refuses to author one. A
    course counts when it is a `SKILL_COURSE` offer on an active `NPCRole`, the same rows
    `_probe_magic_skill_courses` counts (an inactive role's offers are never shown). The
    skill is judged by the rule module's own context: a skill no list governs is taught by
    every Tradition, and a governed skill (Reflection, Heroism, Villainy, a fighting style's
    skill) needs a role whose Tradition teaches it. This also finds a course that was fine
    when authored and whose Tradition's ticks staff later removed. Each row is
    `offer: role, skill`.
    """
    from world.magic.services.tradition_teaching import (  # noqa: PLC0415
        build_outsider_context,
    )
    from world.npc_services.constants import OfferKind  # noqa: PLC0415
    from world.npc_services.models import SkillCourseOfferDetails  # noqa: PLC0415

    context = build_outsider_context([])
    courses = SkillCourseOfferDetails.objects.filter(
        offer__kind=OfferKind.SKILL_COURSE, offer__role__is_active=True
    ).select_related("offer", "offer__role", "skill")
    missing = tuple(
        f"{course.offer.label}: {course.offer.role.name}, {course.skill.name}"
        for course in courses.order_by("offer__label", "pk")
        if course.skill_id in context.governed_skill_ids
        and not context.teaches(course.offer.role.teaches_tradition_id, course.skill_id)
    )
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} course(s) sit on a role whose Tradition does not teach the skill."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_path_suggestions_name_magic_skills() -> ProbeResult:
    """No `PathSkillSuggestion` names a Magic skill (#4457).

    Consumer: `world/skills/views.py:119` `PathSkillSuggestionViewSet`. Character
    creation spends no points on a Magic skill (Tradition training sets them), so a
    suggestion naming one cannot be taken. Each row listed is one to remove or retarget.
    """
    from world.magic.services.magic_skills import magic_category_skills  # noqa: PLC0415
    from world.skills.models import PathSkillSuggestion  # noqa: PLC0415

    named = (
        PathSkillSuggestion.objects.filter(skill__in=magic_category_skills())
        .order_by("character_path__name", "skill__name")
        .values_list("character_path__name", "skill__name")
    )
    missing = tuple(f"{path}: {skill}" for path, skill in named)
    if not missing:
        return ProbeResult(present=True)
    detail = f"{len(missing)} Path skill suggestion(s) name a Magic skill."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_check_types_weight_no_magic_skill() -> ProbeResult:
    """No `CheckType` weights a Magic-category skill directly (#4547).

    Consumer: `world/checks/services.py` `perform_check()`, which sums a check type's
    own trait rows and the call-time `extra_traits` from
    `world/magic/services/magic_skills.py`. A Magic skill reaches a magical roll through
    the magic skill settings (activity skills, the Path, Gift and technique skill), so a
    check type that also weights one counts it twice when the two meet, and keeps a
    magic skill out of those settings otherwise. Each row is `check type: skills`; the
    link opens the admin list filtered to exactly those check types, to repoint.

    Matches every SKILL trait in the Magic category (a `Skill` is one, #5008), an
    inactive one too. Production rows are left as they are; staff repoint them.
    """
    from urllib.parse import urlencode  # noqa: PLC0415

    from web.admin.authoring.links import admin_changelist_url  # noqa: PLC0415
    from world.checks.models import CheckTypeTrait  # noqa: PLC0415
    from world.traits.models import TraitCategory, TraitType  # noqa: PLC0415

    rows = (
        CheckTypeTrait.objects.filter(
            trait__trait_type=TraitType.SKILL, trait__category=TraitCategory.MAGIC
        )
        .order_by("check_type__name", "check_type_id", "trait__name")
        .values_list("check_type_id", "check_type__name", "trait__name")
    )
    skills_by_type: dict[int, tuple[str, list[str]]] = {}
    for type_id, type_name, skill_name in rows:
        skills_by_type.setdefault(type_id, (type_name, []))[1].append(skill_name)
    if not skills_by_type:
        return ProbeResult(present=True)
    missing = tuple(f"{name}: {', '.join(skills)}" for name, skills in skills_by_type.values())
    changelist = admin_changelist_url("CheckType")
    link = None
    if changelist:
        link = f"{changelist}?{urlencode({'id__in': ','.join(map(str, skills_by_type))})}"
    detail = (
        f"{len(missing)} check type(s) weight a Magic skill directly; set it through the "
        "magic skill settings instead."
    )
    return ProbeResult(present=False, missing=missing, detail=detail, admin_url=link)


def _probe_intensity_tiers_never_lower_control() -> ProbeResult:
    """No intensity tier lowers control (#4740, #4727 decision 5).

    Consumer: `world/magic/services/techniques.py` `_get_intensity_tier_control_modifier`,
    which adds the tier's `control_modifier` to every cast's runtime control. Control is
    never a penalty for casting harder, so a negative value is an authoring error. The
    field refuses one in admin; this lists rows written before that rule or past the form.
    Each row is `tier: value`; the link opens the admin list filtered to those tiers.
    """
    from urllib.parse import urlencode  # noqa: PLC0415

    from web.admin.authoring.links import admin_changelist_url  # noqa: PLC0415
    from world.magic.models import IntensityTier  # noqa: PLC0415

    rows = list(
        IntensityTier.objects.filter(control_modifier__lt=0)
        .order_by("threshold")
        .values_list("pk", "name", "control_modifier")
    )
    if not rows:
        return ProbeResult(present=True)
    missing = tuple(f"{name}: {value}" for _pk, name, value in rows)
    changelist = admin_changelist_url("IntensityTier")
    link = None
    if changelist:
        link = f"{changelist}?{urlencode({'id__in': ','.join(str(pk) for pk, _n, _v in rows)})}"
    detail = (
        f"{len(missing)} intensity tier(s) lower control; set each control modifier to 0 or more."
    )
    return ProbeResult(present=False, missing=missing, detail=detail, admin_url=link)


_ULTIMATE_COPY_FIELDS = (
    "reveal_framing_text",
    "deferred_death_text",
    "sword_reveal_label",
    "shield_reveal_label",
    "crown_reveal_label",
)

# Mirrors upbringing_builder/live.py's `_PLACEHOLDER_MARK` - the seed text every
# field in `_ULTIMATE_COPY_FIELDS` ships with until staff overwrites it.
_PLACEHOLDER_MARK = "PLACEHOLDER"


def _probe_audere_ultimate_copy() -> ProbeResult:
    """The Audere reveal copy has been authored over its PLACEHOLDER seed (#4098 d.17).

    A missing singleton reports `present=True` here: that absence is already the
    REQUIRED `audere-threshold` row's failure state (ADR-free, fix round 1 - the
    two rows share one root cause, and reporting it under both buries it behind
    the wrong consequence text for this TUNING row).
    """
    from world.magic.audere import AudereThreshold  # noqa: PLC0415

    threshold = AudereThreshold.objects.cached_singleton()
    if threshold is None:
        return ProbeResult(
            present=True,
            detail="No AudereThreshold row exists - see the 'audere-threshold' REQUIRED row.",
        )
    missing = tuple(
        field for field in _ULTIMATE_COPY_FIELDS if _PLACEHOLDER_MARK in getattr(threshold, field)
    )
    if not missing:
        return ProbeResult(present=True)
    return ProbeResult(
        present=False, missing=missing, detail=f"Still placeholder: {', '.join(missing)}."
    )


_AUDERE_OFFER_COPY_FIELDS = ("offer_title", "offer_strip_label", "offer_body_text")

# Mirrors _AUDERE_OFFER_COPY_FIELDS above, but for the per-row AudereMajoraThreshold
# fields (#4101 fold-in: the crossing gate strip joined the crossing dialog title).
_AUDERE_MAJORA_OFFER_COPY_FIELDS = ("offer_title", "offer_strip_label")


def _probe_audere_offer_copy() -> ProbeResult:
    """The Audere and crossing offer dialog copy is authored over PLACEHOLDER (#4101).

    A missing `AudereThreshold` singleton contributes nothing to `missing` here (same
    rationale as `_probe_audere_ultimate_copy` above): that absence is already the
    REQUIRED `audere-threshold` row's failure state, and `AudereMajoraThreshold` is a
    separate per-boundary-level table with no row-existence dependency on it, so its
    rows are still probed even when the singleton doesn't exist.
    """
    from world.magic.audere import AudereThreshold  # noqa: PLC0415
    from world.magic.audere_majora import AudereMajoraThreshold  # noqa: PLC0415

    missing: list[str] = []
    threshold = AudereThreshold.objects.cached_singleton()
    if threshold is not None:
        missing.extend(
            f for f in _AUDERE_OFFER_COPY_FIELDS if _PLACEHOLDER_MARK in getattr(threshold, f)
        )
    missing.extend(
        f"crossing level {row.boundary_level} {field}"
        for row in AudereMajoraThreshold.objects.all()
        for field in _AUDERE_MAJORA_OFFER_COPY_FIELDS
        if _PLACEHOLDER_MARK in getattr(row, field)
    )
    if not missing:
        return ProbeResult(present=True)
    return ProbeResult(
        present=False, missing=tuple(missing), detail=f"Still placeholder: {', '.join(missing)}."
    )


def _probe_personalization_copy() -> ProbeResult:
    """Every make-it-yours panel key exists and has authored text (#4099).

    Mirrors `_probe_audere_ultimate_copy` above - same `_PLACEHOLDER_MARK`, different
    source of the marker. There is no seed-data migration for `PERSONALIZATION_COPY_KEYS`
    (controller ruling: `check_migration_seed_data` forbids one, and authored content
    lives in the database only) - `CGExplanationsSerializer.to_dict()` fills a missing or
    blank key with a stock label or nothing at read time instead, so this probe reads the raw
    `CGExplanation` rows directly rather than that filled dict: a key with no row at all
    is "missing" here exactly like a key whose row still carries the marker text, and
    both report the same panel-line-unwritten consequence to staff.
    """
    from world.character_creation.constants import PERSONALIZATION_COPY_KEYS  # noqa: PLC0415
    from world.character_creation.models import CGExplanation  # noqa: PLC0415

    texts = dict(
        CGExplanation.objects.filter(key__in=PERSONALIZATION_COPY_KEYS).values_list("key", "text")
    )
    missing = tuple(
        key
        for key in PERSONALIZATION_COPY_KEYS
        if key not in texts or _PLACEHOLDER_MARK in texts[key] or not texts[key].strip()
    )
    if not missing:
        return ProbeResult(present=True)
    return ProbeResult(
        present=False, missing=missing, detail=f"{len(missing)} panel line(s) unwritten."
    )


def _soulfray_builder_link(stage_pk: int | None) -> str:
    """The Soulfray Stage Builder at one stage, or its index (which opens the first)."""
    from django.urls import reverse  # noqa: PLC0415

    if stage_pk is None:
        return reverse("admin_soulfray_builder_index")
    return reverse("admin_soulfray_builder", args=[stage_pk])


def _probe_soulfray_condition_set() -> ProbeResult:
    """`SoulfrayConfig.condition` names the Soulfray condition template (#4122).

    Every Soulfray rule finds the template through that field instead of matching
    a name, so a config row with the field unset leaves all of them without a
    Soulfray to act on.
    """
    from world.magic.models import SoulfrayConfig  # noqa: PLC0415

    config = SoulfrayConfig.objects.cached_singleton()
    if config is None:
        return ProbeResult(present=False, detail="No Soulfray configuration row exists.")
    if config.condition_id is None:
        return ProbeResult(
            present=False,
            detail="The Soulfray configuration's Condition field is empty.",
        )
    return ProbeResult(present=True)


# The check a defender resists with and Poise is scoped to (``compute_resist_increment``).
_COMPOSURE_CHECK_NAME = "Composure"


def _probe_poise_target() -> ProbeResult:
    """An active modifier target is scoped to the Composure check: Poise (#4720).

    Found by its scope, never by name: the check seam reads a check's own scoped target
    (the reverse of ``ModifierTarget.target_check_type``), so that is what makes a card's
    poise count on a Composure roll and on a defender's resist. Staff author the row and
    name it as they like ("Poise" on production). With no target scoped to Composure, or
    an inactive one, nothing a card grants reaches either.
    """
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415

    target = ModifierTarget.objects.filter(target_check_type__name=_COMPOSURE_CHECK_NAME).first()
    if target is None:
        return ProbeResult(
            present=False,
            detail="No modifier target is scoped to the Composure check.",
        )
    if not target.is_active:
        return ProbeResult(
            present=False,
            detail=(
                f"The modifier target scoped to the Composure check ({target.name}) is inactive."
            ),
        )
    return ProbeResult(present=True)


def _drift_config():
    """The drift configuration row, or None when none exists (never creates one)."""
    from world.magic.models import DriftConfig  # noqa: PLC0415

    return DriftConfig.objects.cached_singleton()


def _probe_drift_focus_check_type() -> ProbeResult:
    """`DriftConfig.focus_check_type` names the check a character rolls to keep focus (#4732)."""
    config = _drift_config()
    if config is None:
        return ProbeResult(present=False, detail="No drift configuration row exists.")
    if config.focus_check_type_id is None:
        return ProbeResult(
            present=False,
            detail="The drift configuration's Focus check type field is empty.",
        )
    return ProbeResult(present=True)


def _probe_drift_conflict_condition() -> ProbeResult:
    """`DriftConfig.conflict_condition` names the condition a failed focus roll applies (#4732)."""
    config = _drift_config()
    if config is None:
        return ProbeResult(present=False, detail="No drift configuration row exists.")
    if config.conflict_condition_id is None:
        return ProbeResult(
            present=False,
            detail="The drift configuration's Conflict condition field is empty.",
        )
    return ProbeResult(present=True)


def _probe_drift_conflict_condition_self_shakeable() -> ProbeResult:
    """The conflict condition can be shaken off by the character herself (#4732).

    Its category must be `self_shakeable` and its `break_free_mode` must not be
    NONE (the field's default): breakfree, rally and the tick roll all skip a
    NONE condition. Missing either, a failed focus roll would leave her stuck
    until staff step in.

    A missing config or unset condition is the other probes' gap, so it is not
    reported twice here.
    """
    from world.conditions.constants import BreakFreeMode  # noqa: PLC0415

    config = _drift_config()
    if config is None or config.conflict_condition_id is None:
        return ProbeResult(present=True)
    condition = config.conflict_condition
    gaps = []
    if not condition.category.self_shakeable:
        gaps.append(
            f"The conflict condition's category ({condition.category.name}) "
            "is not marked self-shakeable."
        )
    if condition.break_free_mode == BreakFreeMode.NONE:
        gaps.append(
            f"The conflict condition ({condition.name}) has its Break free mode field "
            "set to none, so breakfree, rally and ticks never lift it."
        )
    if not gaps:
        return ProbeResult(present=True)
    return ProbeResult(present=False, detail=" ".join(gaps))


def _probe_drift_conflict_condition_check_modifier() -> ProbeResult:
    """The conflict condition carries at least one check modifier (#4732).

    The penalty a failed focus roll costs is the condition's authored
    `ConditionCheckModifier`, on the condition itself or on one of its stages.
    With none, the condition lands and changes no roll.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.conditions.models import ConditionCheckModifier  # noqa: PLC0415

    config = _drift_config()
    if config is None or config.conflict_condition_id is None:
        return ProbeResult(present=True)
    condition_id = config.conflict_condition_id
    if ConditionCheckModifier.objects.filter(
        Q(condition_id=condition_id) | Q(stage__condition_id=condition_id)
    ).exists():
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        detail=(
            f"The conflict condition ({config.conflict_condition.name}) has no check "
            "modifier, on itself or on any stage."
        ),
    )


def _corruption_config():
    """The corruption configuration row, or None when none exists (never creates one)."""
    from world.magic.models import CorruptionConfig  # noqa: PLC0415

    return CorruptionConfig.objects.cached_singleton()


def _probe_compulsion_condition() -> ProbeResult:
    """`CorruptionConfig.compulsion_condition` names the condition a Compulsion lays (#5177)."""
    config = _corruption_config()
    if config is None:
        return ProbeResult(present=False, detail="No corruption configuration row exists.")
    if config.compulsion_condition_id is None:
        return ProbeResult(
            present=False,
            detail="The corruption configuration's Compulsion condition field is empty.",
        )
    return ProbeResult(present=True)


def _probe_compulsion_condition_scene_duration() -> ProbeResult:
    """The Compulsion condition lasts the scene (#5177).

    A character at the Compulsion stage has it laid on them while something their resonance
    cares about is present, and it ends when the scene does (`finish_scene_full`). Any other
    duration would outlast the scene or end before it. A missing config or unset condition is
    the other probe's gap, so it is not reported twice here.
    """
    from world.conditions.constants import DurationType  # noqa: PLC0415

    config = _corruption_config()
    if config is None or config.compulsion_condition_id is None:
        return ProbeResult(present=True)
    condition = config.compulsion_condition
    if condition.default_duration_type == DurationType.SCENE:
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        detail=(
            f"The Compulsion condition ({condition.name}) does not have a scene duration, "
            "so it does not end when the scene does."
        ),
    )


def _probe_compulsion_condition_check_modifier() -> ProbeResult:
    """The Compulsion condition carries at least one check modifier (#5177).

    Its penalty is the authored `ConditionCheckModifier`, on the condition or one of its
    stages. With none, it lands and changes no roll.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.conditions.models import ConditionCheckModifier  # noqa: PLC0415

    config = _corruption_config()
    if config is None or config.compulsion_condition_id is None:
        return ProbeResult(present=True)
    condition_id = config.compulsion_condition_id
    if ConditionCheckModifier.objects.filter(
        Q(condition_id=condition_id) | Q(stage__condition_id=condition_id)
    ).exists():
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        detail=(
            f"The Compulsion condition ({config.compulsion_condition.name}) has no check "
            "modifier, on itself or on any stage."
        ),
    )


def _designation_result(
    config_exists: bool,
    designated_id: int | None,
    *,
    config_label: str,
    field_label: str,
    inactive: bool = False,
) -> ProbeResult:
    """A designation probe's result: no config row, an unset field, or present (#4739).

    ``inactive`` is True when the designated row is a check type staff switched off; the
    verbs treat that as unset, so the probe reports it as a problem too.
    """
    if not config_exists:
        return ProbeResult(present=False, detail=f"No {config_label} row exists.")
    if designated_id is None:
        return ProbeResult(
            present=False, detail=f"The {config_label}'s {field_label} field is empty."
        )
    if inactive:
        return ProbeResult(
            present=False,
            detail=f"The {config_label}'s {field_label} is inactive, so it is treated as unset.",
        )
    return ProbeResult(present=True)


def _social_maneuver_config():
    """The social maneuver configuration row, or None (never creates one)."""
    from world.combat.models import SocialManeuverConfig  # noqa: PLC0415

    return SocialManeuverConfig.objects.cached_singleton()


_SOCIAL_CONFIG_LABEL = "social maneuver configuration"


def _probe_social_taunt_check() -> ProbeResult:
    """`SocialManeuverConfig.taunt_check_type` names the taunter's check (#4739)."""
    config = _social_maneuver_config()
    return _designation_result(
        config is not None,
        None if config is None else config.taunt_check_type_id,
        config_label=_SOCIAL_CONFIG_LABEL,
        field_label="Taunt check type",
        inactive=config is not None
        and config.taunt_check_type is not None
        and not config.taunt_check_type.is_active,
    )


def _probe_social_demoralize_check() -> ProbeResult:
    """`SocialManeuverConfig.demoralize_check_type` names the Demoralize check (#4739)."""
    config = _social_maneuver_config()
    return _designation_result(
        config is not None,
        None if config is None else config.demoralize_check_type_id,
        config_label=_SOCIAL_CONFIG_LABEL,
        field_label="Demoralize check type",
        inactive=config is not None
        and config.demoralize_check_type is not None
        and not config.demoralize_check_type.is_active,
    )


def _probe_social_parley_check() -> ProbeResult:
    """`SocialManeuverConfig.parley_check_type` names the Parley check (#4739)."""
    config = _social_maneuver_config()
    return _designation_result(
        config is not None,
        None if config is None else config.parley_check_type_id,
        config_label=_SOCIAL_CONFIG_LABEL,
        field_label="Parley check type",
        inactive=config is not None
        and config.parley_check_type is not None
        and not config.parley_check_type.is_active,
    )


def _probe_social_rally_success_condition() -> ProbeResult:
    """`SocialManeuverConfig.rally_success_condition` names Inspired (#4739)."""
    config = _social_maneuver_config()
    return _designation_result(
        config is not None,
        None if config is None else config.rally_success_condition_id,
        config_label=_SOCIAL_CONFIG_LABEL,
        field_label="Rally success condition",
    )


def _probe_social_taunt_success_condition() -> ProbeResult:
    """`SocialManeuverConfig.taunt_success_condition` names Taunted (#5328)."""
    config = _social_maneuver_config()
    return _designation_result(
        config is not None,
        None if config is None else config.taunt_success_condition_id,
        config_label=_SOCIAL_CONFIG_LABEL,
        field_label="Taunt success condition",
    )


def _probe_taunt_action_check() -> ProbeResult:
    """The Taunt action row exists and rolls the check the fight designates (#5328).

    A scene taunt and a fight's taunt are one action, so a scene taunt must roll the check
    set on the social maneuver configuration. With the designation unset there is nothing to
    compare it to, and that gap is the designation probe's to list.
    """
    from actions.models import ActionTemplate  # noqa: PLC0415

    template = ActionTemplate.objects.for_action(key="taunt", name="Taunt")
    if template is None:
        return ProbeResult(present=False, detail="No Taunt action row exists.")
    config = _social_maneuver_config()
    designated_id = None if config is None else config.taunt_check_type_id
    if designated_id is not None and template.check_type_id != designated_id:
        return ProbeResult(
            present=False,
            detail=(
                "The Taunt action rolls a different check from the one the social maneuver "
                "configuration sets for a fight's taunt."
            ),
        )
    return ProbeResult(present=True)


def _probe_rallied_tuning_check() -> ProbeResult:
    """Rally rolls the Rallied surge tuning's check type (#4739, Ruling 7).

    `SurgeTuning.check_type` is required, so a Rallied row always names one; the gaps are
    a missing row and an inactive check type, and with either Rally rolls nothing.
    """
    from world.combat.constants import SurgeTriggerKind  # noqa: PLC0415
    from world.combat.models import SurgeTuning  # noqa: PLC0415

    if SurgeTuning.objects.filter(
        trigger_kind=SurgeTriggerKind.RALLIED, check_type__is_active=True
    ).exists():
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        detail=(
            "No Rallied surge tuning with an active check type exists, so Rally has no "
            "check to roll."
        ),
    )


def _audere_threshold():
    """The Audere threshold row, or None (never creates one)."""
    from world.magic.audere import AudereThreshold  # noqa: PLC0415

    return AudereThreshold.objects.cached_singleton()


def _probe_audere_condition() -> ProbeResult:
    """`AudereThreshold.audere_condition` names the Audere template (#4739)."""
    threshold = _audere_threshold()
    return _designation_result(
        threshold is not None,
        None if threshold is None else threshold.audere_condition_id,
        config_label="Audere threshold",
        field_label="Audere condition",
    )


def _probe_audere_majora_condition() -> ProbeResult:
    """`AudereThreshold.audere_majora_condition` names the Audere Majora template (#4739)."""
    threshold = _audere_threshold()
    return _designation_result(
        threshold is not None,
        None if threshold is None else threshold.audere_majora_condition_id,
        config_label="Audere threshold",
        field_label="Audere Majora condition",
    )


def _probe_berserk_condition() -> ProbeResult:
    """`FuryConfig.berserk_condition` names the Berserk template (#4739)."""
    from world.magic.models import FuryConfig  # noqa: PLC0415

    config = FuryConfig.objects.cached_singleton()
    return _designation_result(
        config is not None,
        None if config is None else config.berserk_condition_id,
        config_label="Fury configuration",
        field_label="Berserk condition",
    )


def _probe_berserk_compulsion() -> ProbeResult:
    """The designated Berserk template carries a Compulsion (#4802)."""
    from world.conditions.models import Compulsion  # noqa: PLC0415
    from world.magic.services.fury import get_berserk_template  # noqa: PLC0415

    berserk = get_berserk_template()
    if berserk is None:
        return ProbeResult(
            present=False,
            detail="Berserk cannot be found, so it cannot carry a compulsion.",
        )
    return ProbeResult(present=Compulsion.objects.filter(condition=berserk).exists())


def _probe_moon_control_loss_trigger() -> ProbeResult:
    """A control-loss trigger fires on the moon's pull, and every lycan carries it (#4802).

    The trigger hangs on a vulnerability condition. A species grant that carries both
    that condition (``drawback_condition``) and a drawback distinction stamps both at CG,
    so a character holding the distinction without an instance of the condition is a
    lycan the moon never takes (a character made before the condition existed, or an
    authored condition the content migration put no instances on). Those characters are
    listed; the probe reports, it changes nothing. A suppressed or resolved instance does
    not count as carrying the condition.
    """
    from django.db.models import Exists, OuterRef, Q  # noqa: PLC0415

    from world.conditions.constants import ControlLossFiresOn  # noqa: PLC0415
    from world.conditions.models import ConditionInstance, ControlLossTrigger  # noqa: PLC0415
    from world.conditions.services import in_force_q  # noqa: PLC0415
    from world.distinctions.models import CharacterDistinction  # noqa: PLC0415
    from world.species.models import SpeciesGiftGrant  # noqa: PLC0415

    vulnerabilities = set(
        ControlLossTrigger.objects.filter(fires_on=ControlLossFiresOn.MOON_PULL).values_list(
            "vulnerability_id", flat=True
        )
    )
    if not vulnerabilities:
        return ProbeResult(present=False)
    grants = SpeciesGiftGrant.objects.filter(
        drawback_condition_id__in=vulnerabilities, drawback_distinction__isnull=False
    ).values_list("drawback_distinction_id", "drawback_condition_id")
    uncarried = Q(pk__in=[])
    for distinction_id, condition_id in grants:
        # Only a live carrier counts: not suppressed (the active-condition filter the
        # trigger engine reads) and not resolved. ``CharacterDistinction.character`` is a
        # CharacterSheet, and a sheet's pk IS its character's ObjectDB pk (the sheet is a
        # primary-key one-to-one onto ObjectDB), so the sheet id matches the instance's
        # ``target_id`` with no join.
        carries = ConditionInstance.objects.filter(
            in_force_q(),
            condition_id=condition_id,
            target_id=OuterRef("character_id"),
            resolved_at__isnull=True,
        )
        uncarried |= Q(distinction_id=distinction_id) & ~Exists(carries)
    missing = set(
        CharacterDistinction.objects.filter(uncarried).values_list(
            "character__character__db_key", flat=True
        )
    )
    if not missing:
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        missing=tuple(sorted(missing)),
        detail=(
            "These characters hold the moon drawback distinction but not the condition the "
            "moon trigger hangs on, so the moon never takes them. Give each the condition."
        ),
    )


def _probe_berserk_disengage_penalty() -> ProbeResult:
    """Berserk carries a penalty against both flee and parley (#4738).

    A Berserk character may flee and parley and rolls them with whatever
    ConditionCheckModifier staff authored on the Berserk template, at template level or
    on any of its stages. A modifier counts when its value is negative and it reaches the
    roll: authored against the check type itself or against that check type's category
    (`collect_check_modifiers` applies both). The two check types are read through their
    config FKs (`FleeConfig.check_type`, `SocialManeuverConfig.parley_check_type`).
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.combat.models import FleeConfig  # noqa: PLC0415
    from world.conditions.models import ConditionCheckModifier  # noqa: PLC0415
    from world.magic.services.fury import get_berserk_template  # noqa: PLC0415

    berserk = get_berserk_template()
    if berserk is None:
        return ProbeResult(
            present=False,
            detail="Berserk cannot be found, so it cannot carry a flee or parley penalty.",
        )
    flee = FleeConfig.objects.cached_singleton()
    social = _social_maneuver_config()
    wanted = {
        "flee": None if flee is None else flee.check_type,
        "parley": None if social is None else social.parley_check_type,
    }
    check_types = [ct for ct in wanted.values() if ct is not None]
    penalties = list(
        ConditionCheckModifier.objects.filter(
            Q(condition=berserk) | Q(stage__condition=berserk),
            Q(check_type__in=check_types)
            | Q(check_category_id__in=[ct.category_id for ct in check_types]),
            modifier_value__lt=0,
        ).values_list("check_type_id", "check_category_id")
    )

    def penalised(check_type) -> bool:
        return any(
            type_id == check_type.pk or (type_id is None and category_id == check_type.category_id)
            for type_id, category_id in penalties
        )

    missing = [verb for verb, ct in wanted.items() if ct is None or not penalised(ct)]
    if not missing:
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        detail=(
            "The Berserk condition has no penalty (a negative check modifier) against the "
            f"{' or '.join(missing)} check, so a raging character rolls it unpenalised."
        ),
    )


def _vitals_config():
    """The vitals consequence configuration row, or None (never creates one)."""
    from world.vitals.models import VitalsConsequenceConfig  # noqa: PLC0415

    return VitalsConsequenceConfig.objects.cached_singleton()


def _probe_bleed_out_condition() -> ProbeResult:
    """`VitalsConsequenceConfig.bleed_out_condition` names Bleeding Out (#4739)."""
    config = _vitals_config()
    return _designation_result(
        config is not None,
        None if config is None else config.bleed_out_condition_id,
        config_label="vitals consequence configuration",
        field_label="Bleed out condition",
    )


def _probe_plummeting_condition() -> ProbeResult:
    """`VitalsConsequenceConfig.plummeting_condition` names Plummeting (#4739)."""
    config = _vitals_config()
    return _designation_result(
        config is not None,
        None if config is None else config.plummeting_condition_id,
        config_label="vitals consequence configuration",
        field_label="Plummeting condition",
    )


def _probe_control_loss_band_trade() -> ProbeResult:
    """No control-loss band makes calm cost power (#4887, ruled 2026-11-01).

    A successful band may not lower Control, and a failed band may not add more Intensity
    than the Control it takes away. ``validate_control_loss_bands`` refuses both at save
    time; this lists any stored band that predates the rule or got past it (a fixture
    load, a shell edit), so staff fix it before the trigger's next save is refused. One
    query.
    """
    from django.db.models import F, Q  # noqa: PLC0415

    from world.conditions.models import ControlLossBand  # noqa: PLC0415

    rows = (
        ControlLossBand.objects.filter(
            Q(outcome__success_level__gt=0, control_change__lt=0)
            | Q(outcome__success_level__lt=0, intensity__gt=-F("control_change"))
        )
        .select_related("trigger__vulnerability", "outcome")
        .order_by("trigger_id", "outcome__success_level")
    )
    missing = tuple(
        f"{band.trigger.vulnerability.name} ({band.trigger.get_fires_on_display()}) / "
        f"{band.outcome.name}: Intensity +{band.intensity}, Control {band.control_change:+d}"
        for band in rows
    )
    if not missing:
        return ProbeResult(present=True)
    detail = "Control-loss band(s) where calm costs power: " + "; ".join(missing) + "."
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_emotional_condition_on_failure_band() -> ProbeResult:
    """No surge band hands out a feeding condition on a failed roll (#4739, Ruling 6).

    An emotional condition (one with a stage whose `intensity_per_round` is above 0)
    comes only from a success or a choice. `ConditionStage.clean()` and the band
    validation refuse the pair at save time; this lists any stored pair that got
    past them (a fixture load, a shell edit). One query.
    """
    from world.combat.constants import SurgeTriggerKind  # noqa: PLC0415
    from world.combat.models import SurgeDegreeBand  # noqa: PLC0415

    rows = (
        SurgeDegreeBand.objects.filter(
            outcome__success_level__lt=1, condition__stages__intensity_per_round__gt=0
        )
        .order_by("tuning__trigger_kind", "outcome__success_level", "condition__name")
        .values_list("tuning__trigger_kind", "outcome__name", "condition__name")
        .distinct()
    )
    missing = tuple(
        f"{SurgeTriggerKind(kind).label} / {outcome}: {condition}"
        for kind, outcome, condition in rows
    )
    if not missing:
        return ProbeResult(present=True)
    detail = (
        "Surge band(s) applying an intensity-feeding condition on a failed roll: "
        + "; ".join(missing)
        + "."
    )
    return ProbeResult(present=False, missing=missing, detail=detail)


def _probe_soulfray_stage_pools() -> ProbeResult:
    """Every Soulfray stage has a pool that draws at least one consequence (#4089).

    Consumer: `world/magic/services/soulfray.py` `_fire_stage_consequence_pool()`.
    A stage with no pool, or a pool whose effective consequences are empty (no
    rows, or a child pool that excludes every row it inherits), means a caster
    who reaches it gains severity and the resilience roll has nothing to draw.
    Reads `soulfray_ladder_summary()`, the same helper the Soulfray Stage
    Builder's ladder reads, so the two never disagree.
    """
    from world.magic.services.soulfray import soulfray_ladder_summary  # noqa: PLC0415

    summaries = soulfray_ladder_summary()
    if not summaries:
        detail = "No ConditionStage rows exist for the condition the Soulfray config names."
        return ProbeResult(present=False, detail=detail)
    target = next((s for s in summaries if not s.consequence_count), summaries[0])
    link = _soulfray_builder_link(target.stage.pk)
    empty = tuple(summary.stage.name for summary in summaries if not summary.consequence_count)
    if not empty:
        return ProbeResult(present=True, admin_url=link)
    detail = f"{len(empty)} stage(s) with no pool, or a pool with no consequences in it."
    return ProbeResult(present=False, missing=empty, detail=detail, admin_url=link)


def _probe_soulfray_death_risk() -> ProbeResult:
    """Some Soulfray stage can kill, by its damage each round (#6136) or its pool (#4089).

    Consumers: `world/magic/services/soulfray.py` `nonlethal_severity_ceiling()`
    and `get_soulfray_warning()`. With no such stage the safety checkpoint never
    warns of death, and Soulfray gives an Audere no death to defer.
    """
    from world.magic.services.soulfray import (  # noqa: PLC0415
        soulfray_ladder_summary,
        wounds_each_round,
    )

    summaries = soulfray_ladder_summary()
    link = _soulfray_builder_link(None) if summaries else None
    if any(summary.can_kill or wounds_each_round(summary.stage) for summary in summaries):
        return ProbeResult(present=True, admin_url=link)
    return ProbeResult(
        present=False,
        detail="No Soulfray stage deals damage each round or holds a consequence marked Can kill.",
        admin_url=link,
    )


def _probe_place_harm_condition() -> ProbeResult:
    """No pairing that tests a cast and harms is left without a harm condition (#3771).

    Consumer: `world/magic/services/place_conditions.py harm_from_place()`. A pairing tests
    a cast when it names a place condition and harms when its kind is not Corrupt; with no
    harm condition it deals nothing. With no such pairing there is nothing to name.
    """
    from world.magic.constants import AffinityInteractionKind  # noqa: PLC0415
    from world.magic.models import AffinityInteraction  # noqa: PLC0415

    unnamed = (
        AffinityInteraction.objects.filter(
            place_condition__isnull=False, harm_condition__isnull=True
        )
        .exclude(kind=AffinityInteractionKind.CORRUPT)
        .select_related("source_affinity", "environment_affinity")
        .order_by("pk")
    )
    names = tuple(
        f"{row.source_affinity.name} casters in {row.environment_affinity.name} places"
        for row in unnamed
    )
    if not names:
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        missing=names,
        detail=f"No harm condition on the pairing for {', '.join(names)}.",
    )


def _probe_primal_moment_rows() -> ProbeResult:
    """Every clear moment has an active kindling row (#5618).

    Consumer: `world/magic/services/kindling_moments.py kindle_situation()`, which kindles
    only what an active row names. `ROLL_AT_LONG_ODDS` is not one of these: it is not
    among the rows #5618 added.
    """
    from world.covenants.perks.constants import MOMENT_SITUATIONS, Situation  # noqa: PLC0415
    from world.magic.models import KindlingSituation  # noqa: PLC0415

    moments = MOMENT_SITUATIONS - {Situation.ROLL_AT_LONG_ODDS}
    active = set(
        KindlingSituation.objects.filter(situation__in=moments, is_active=True).values_list(
            "situation", flat=True
        )
    )
    # In the order the choices are declared, so the list reads the same every time.
    missing = tuple(
        str(situation.label)
        for situation in Situation
        if situation in moments and situation not in active
    )
    if not missing:
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        missing=missing,
        detail=f"No active kindling situation for: {', '.join(missing)}.",
    )


def _probe_drift_correction_config() -> ProbeResult:
    """The drift correction rite has a rite, a check type, and a share for every tier (#4733).

    Consumer: `world/magic/services/drift_correction.py perform_settling_rite()`.
    It refuses with "not set up yet" unless `rite_is_ready()`: `DriftCorrectionConfig.rite`
    and `.check_type` set and a `DriftCorrectionOutcomeShare` row for every `CheckOutcome`
    (`outcome_tiers_without_a_share()` empty), since the roll can land on any of them. The
    probe reads the same conditions, through the same tier query.
    """
    from world.magic.models import DriftCorrectionConfig  # noqa: PLC0415
    from world.magic.services.drift_correction import (  # noqa: PLC0415
        outcome_tiers_without_a_share,
    )

    config = DriftCorrectionConfig.objects.cached_singleton()
    # (the label the panel lists as missing, the bare noun the detail sentence uses)
    gaps: list[tuple[str, str]] = []
    if config is None or config.rite_id is None:
        gaps.append(("the rite", "rite"))
    if config is None or config.check_type_id is None:
        gaps.append(("the check type", "check type"))
    if gaps:
        nouns = " and no ".join(noun for _label, noun in gaps)
        return ProbeResult(
            present=False,
            missing=tuple(label for label, _noun in gaps),
            detail=f"The drift correction configuration has no {nouns}.",
        )
    missing = tuple(
        outcome_tiers_without_a_share().order_by("success_level").values_list("name", flat=True)
    )
    if missing:
        return ProbeResult(
            present=False,
            missing=missing,
            detail=f"No drift correction share for outcome(s): {', '.join(missing)}.",
        )
    return ProbeResult(present=True)


def _probe_sineating_config() -> ProbeResult:
    """Sineating has a check type and an award for every outcome tier (#5177).

    Consumer: `world/magic/services/sineating.py perform_sineating()`. It refuses with
    "Sineating has not been set up yet." unless `sineating_is_ready()`:
    `SoulTetherConfig.sineating_check_type` set and a `SineatingOutcomeAward` row for every
    `CheckOutcome` (`outcome_tiers_without_a_sineating_award()` empty), since the roll can land
    on any of them. The probe reads the same conditions, through the same tier query.
    """
    from world.magic.services.sineating import (  # noqa: PLC0415
        outcome_tiers_without_a_sineating_award,
    )
    from world.magic.services.soul_tether import get_soul_tether_config  # noqa: PLC0415

    if get_soul_tether_config().sineating_check_type_id is None:
        return ProbeResult(
            present=False,
            missing=("the check type",),
            detail="The Soul Tether configuration has no Sineating check type.",
        )
    missing = tuple(
        outcome_tiers_without_a_sineating_award()
        .order_by("success_level")
        .values_list("name", flat=True)
    )
    if missing:
        return ProbeResult(
            present=False,
            missing=missing,
            detail=f"No Sineating award for outcome(s): {', '.join(missing)}.",
        )
    return ProbeResult(present=True)


def _probe_resonance_bonus_check() -> ProbeResult:
    """The resonance gain config names a bonus check type (#5308).

    Consumer: `world/magic/services/resonance_checks.py _roll_bonus_check()`, read by every
    earned gain, pull, kindled cast and Rite of Imbuing. With `ResonanceGainConfig.bonus_check_type`
    unset it rolls nothing: every gain pays its plain amount, every pull is worth 100 percent
    and every imbue gives exactly one thread point for each resonance point.
    """
    from world.magic.services.gain import get_resonance_gain_config  # noqa: PLC0415

    if get_resonance_gain_config().bonus_check_type_id is None:
        return ProbeResult(
            present=False,
            missing=("the bonus check type",),
            detail="The resonance gain configuration has no bonus check type.",
        )
    return ProbeResult(present=True)


def _probe_resonance_check_awards() -> ProbeResult:
    """Every outcome tier has a resonance check award (#5308).

    Consumer: `world/magic/services/resonance_checks.py _award_for()`. A roll that lands on a
    tier with no `ResonanceCheckAward` row adds nothing to a gain or an imbue and leaves a pull
    worth 100 percent, so the probe lists each `CheckOutcome` with no row, the same tier query the
    Sineating probe uses. A tier above Critical Success needs no row (#5381): with none of
    its own it reads the nearest lower success tier's.
    """
    from world.checks.outcome_tiers import tiers_needing_a_row  # noqa: PLC0415
    from world.magic.models import ResonanceCheckAward  # noqa: PLC0415

    missing = tuple(
        tiers_needing_a_row()
        .exclude(pk__in=ResonanceCheckAward.objects.values("outcome_tier_id"))
        .order_by("success_level")
        .values_list("name", flat=True)
    )
    if missing:
        return ProbeResult(
            present=False,
            missing=missing,
            detail=f"No resonance check award for outcome(s): {', '.join(missing)}.",
        )
    return ProbeResult(present=True)


def _probe_lesson_outcome_awards() -> ProbeResult:
    """Every outcome tier has a lesson outcome award (#4456).

    Consumer: `world/magic/services/lesson_bonus.py award_lesson_bonus()`. A lesson roll that
    lands on a tier with no `LessonOutcomeAward` row awards no development points, so the probe
    lists each `CheckOutcome` with no row, the same tier query the resonance award probe uses.
    A tier above Critical Success needs no row: with none of its own it reads the nearest lower
    success tier's.
    """
    from world.checks.outcome_tiers import tiers_needing_a_row  # noqa: PLC0415
    from world.magic.models import LessonOutcomeAward  # noqa: PLC0415

    missing = tuple(
        tiers_needing_a_row()
        .exclude(pk__in=LessonOutcomeAward.objects.values("outcome_tier_id"))
        .order_by("success_level")
        .values_list("name", flat=True)
    )
    if missing:
        return ProbeResult(
            present=False,
            missing=missing,
            detail=f"No lesson outcome award for outcome(s): {', '.join(missing)}.",
        )
    return ProbeResult(present=True)


def _probe_affinity_skills() -> ProbeResult:
    """Every affinity has an active skill linked to it (#5308).

    Consumer: `world/magic/services/resonance_checks.py affinity_skill_terms()`, which reads
    `Affinity.skill` through `active_affinity_skill()`: a skill that is missing or switched off
    adds no term to that affinity's bonus check.
    """
    from world.magic.models import Affinity  # noqa: PLC0415
    from world.magic.services.resonance_checks import active_affinity_skill  # noqa: PLC0415

    missing = tuple(
        affinity.name
        for affinity in Affinity.objects.select_related("skill").order_by("name")
        if active_affinity_skill(affinity) is None
    )
    if missing:
        return ProbeResult(
            present=False,
            missing=missing,
            detail=f"No active skill is linked to affinity(ies): {', '.join(missing)}.",
        )
    return ProbeResult(present=True)


def _probe_resonance_gain_source_stats() -> ProbeResult:
    """Every kind of gain whose act rolls no stat of its own has a source stat (#5308).

    Consumer: `world/magic/services/resonance_checks.py _source_stat()`, read when
    `roll_gain_bonus` is given no act stat. Those are the sources in
    `GAIN_BONUS_ROLLED_SOURCES`, whose acts may roll no stat, and the kindled deed, the one
    caller-rolled source whose deeds can have no check. A source with no
    `ResonanceGainSourceStat` row rolls the bonus check type's own stat instead.
    """
    from world.magic.constants import (  # noqa: PLC0415
        GAIN_BONUS_ROLLED_SOURCES,
        GainSource,
    )
    from world.magic.models import ResonanceGainSourceStat  # noqa: PLC0415

    needed = GAIN_BONUS_ROLLED_SOURCES | {GainSource.KINDLED_DEED}
    have = set(ResonanceGainSourceStat.objects.values_list("source", flat=True))
    missing = tuple(
        GainSource(source).label for source in GainSource.values if source in needed - have
    )
    if missing:
        return ProbeResult(
            present=False,
            missing=missing,
            detail=f"No bonus check stat is set for: {', '.join(missing)}.",
        )
    return ProbeResult(present=True)


def _probe_affinity_gain_fatigue() -> ProbeResult:
    """Every affinity charges something for a gain (#5327).

    Consumer: `world/magic/services/gain_fatigue.py charge_gain_fatigue()`, which prices one
    gain in an affinity's resonance at `Affinity.gain_fatigue`. At 0 it charges nobody, so a
    mark, an endorsement or a tag in that affinity tires no one. With no affinity rows at all
    the probe reports the affinities themselves missing rather than passing on nothing.
    """
    from world.magic.models import Affinity  # noqa: PLC0415

    affinities = list(Affinity.objects.order_by("name"))
    if not affinities:
        return ProbeResult(
            present=False,
            missing=("the affinities",),
            detail="No affinity rows exist, so no gain fatigue is set anywhere.",
        )
    missing = tuple(affinity.name for affinity in affinities if affinity.gain_fatigue <= 0)
    if missing:
        return ProbeResult(
            present=False,
            missing=missing,
            detail=f"Gain fatigue is 0 for affinity(ies): {', '.join(missing)}.",
        )
    return ProbeResult(present=True)


def _probe_affinity_claim_verbs() -> ProbeResult:
    """Every affinity has a claim verb (#5327).

    Consumer: `world/magic/services/marking.py _paid_line()`, which opens a mark's private
    line with `Affinity.claim_verb` ("You gloat."). A blank (or all-space) verb leaves that
    sentence out and the line starts at "Your <resonance> grows". With no affinity rows at
    all the probe reports the affinities themselves missing rather than passing on nothing.
    """
    from world.magic.models import Affinity  # noqa: PLC0415

    affinities = list(Affinity.objects.order_by("name"))
    if not affinities:
        return ProbeResult(
            present=False,
            missing=("the affinities",),
            detail="No affinity rows exist, so no claim verb is set anywhere.",
        )
    missing = tuple(affinity.name for affinity in affinities if not affinity.claim_verb.strip())
    if missing:
        return ProbeResult(
            present=False,
            missing=missing,
            detail=f"No claim verb is set for affinity(ies): {', '.join(missing)}.",
        )
    return ProbeResult(present=True)


def _probe_kindled_deed_awards() -> ProbeResult:
    """Every success tier of a roll has a kindled deed award worth something (#5327).

    Consumer: `world/magic/services/kindling.py award_kindled_deeds()`, the one seam every
    kind of act passes. It looks up `KindledDeedAward` for the act's result tier and records
    nothing when there is no row, and a row of 0 is worth nothing to mark. A success tier is a
    `CheckOutcome` with a success level above 0. With no success tier at all the probe reports
    the tiers themselves missing rather than passing on nothing. A tier above Critical Success
    needs no row (#5381): with none of its own it reads the nearest lower success tier's.
    """
    from world.checks.outcome_tiers import tiers_needing_a_row  # noqa: PLC0415
    from world.magic.models import KindledDeedAward  # noqa: PLC0415

    success_tiers = tiers_needing_a_row().filter(success_level__gt=0)
    if not success_tiers.exists():
        return ProbeResult(
            present=False,
            missing=("the success tiers",),
            detail="No check outcome has a success level above 0, so no act can earn a mark.",
        )
    missing = tuple(
        success_tiers.exclude(
            pk__in=KindledDeedAward.objects.filter(amount__gt=0).values("outcome_tier_id")
        )
        .order_by("success_level")
        .values_list("name", flat=True)
    )
    if missing:
        return ProbeResult(
            present=False,
            missing=missing,
            detail=f"No kindled deed award worth more than 0 for outcome(s): {', '.join(missing)}.",
        )
    return ProbeResult(present=True)


def _probe_affinity_conversion_pairs() -> ProbeResult:
    """Every ordered pair of distinct affinities has an authored conversion (#4751).

    Consumer: `world/magic/services/conversion.py conversion_pair()`, read by the settling
    rite when a deed is disowned (turning a stray affinity back toward the main one) and when a
    deed is embraced (the direction rate). A pair is usable when its `AffinityInteraction`
    row exists with both a `conversion_multiplier` and a `conversion_type`. The probe reads
    the same function and lists each pair that raises.
    """
    from world.magic.exceptions import ConversionMappingError  # noqa: PLC0415
    from world.magic.models import Affinity  # noqa: PLC0415
    from world.magic.services.conversion import conversion_pair  # noqa: PLC0415

    affinities = list(Affinity.objects.order_by("name"))
    missing = []
    for source in affinities:
        for target in affinities:
            if source.pk == target.pk:
                continue
            try:
                conversion_pair(source, target)
            except ConversionMappingError:
                missing.append(f"{source.name} to {target.name}")
    if missing:
        return ProbeResult(
            present=False,
            missing=tuple(missing),
            detail=f"No usable conversion is set for: {', '.join(missing)}.",
        )
    return ProbeResult(present=True)


def _probe_rite_of_honors() -> ProbeResult:
    """A ritual honors a deed (#5662). The probe reads the function the deed page reads."""
    from world.societies.honors import HONORS_SERVICE_PATH, rite_of_honors  # noqa: PLC0415

    if rite_of_honors() is None:
        return ProbeResult(
            present=False,
            missing=("the Rite of Honors",),
            detail=f"No ritual has the service path {HONORS_SERVICE_PATH}.",
        )
    return ProbeResult(present=True)


def _probe_thread_resonance_ritual() -> ProbeResult:
    """A SERVICE ritual moves a thread to another resonance (slice 6 of #4672).

    Consumer: `world/magic/services/thread_resonance.py thread_resonance_ritual()`, which
    finds the rite by its `service_function_path` (`THREAD_RESONANCE_SERVICE_PATH`). The
    probe reads the same function.
    """
    from world.magic.services.thread_resonance import (  # noqa: PLC0415
        THREAD_RESONANCE_SERVICE_PATH,
        thread_resonance_ritual,
    )

    if thread_resonance_ritual() is None:
        return ProbeResult(
            present=False,
            missing=("the thread retune ritual",),
            detail=(
                "No ritual changes a thread's resonance: no SERVICE ritual has the service "
                f"path {THREAD_RESONANCE_SERVICE_PATH}."
            ),
        )
    return ProbeResult(present=True)


def _probe_single_thread_resonance_ritual() -> ProbeResult:
    """At most one SERVICE ritual carries the retune service path (slice 6 of #4672).

    Consumer: `thread_resonance_ritual()` hands the Spellbook the lowest-pk one, while
    `PerformRitualAction` performs whichever a player names, so a second row is a rite the
    web never offers, with its own offering requirements. Missing: the names of every row
    past the first.
    """
    from world.magic.constants import RitualExecutionKind  # noqa: PLC0415
    from world.magic.models import Ritual  # noqa: PLC0415
    from world.magic.services.thread_resonance import (  # noqa: PLC0415
        THREAD_RESONANCE_SERVICE_PATH,
    )

    names = list(
        Ritual.objects.filter(
            execution_kind=RitualExecutionKind.SERVICE,
            service_function_path=THREAD_RESONANCE_SERVICE_PATH,
        )
        .order_by("pk")
        .values_list("name", flat=True)
    )
    if len(names) > 1:
        extra = tuple(names[1:])
        return ProbeResult(
            present=False,
            missing=extra,
            detail=(
                f"{len(names)} rituals change a thread's resonance; the Spellbook offers only "
                f"{names[0]}. Remove or repoint: {', '.join(extra)}."
            ),
        )
    return ProbeResult(present=True)


def _probe_thread_resonance_ritual_web_payable() -> ProbeResult:
    """The Spellbook's retune rite asks only for offerings the web can pay (slice 6 of #4672).

    Consumer: `ThreadViewSet.resonance_options` and the Spellbook's ThreadResonanceDialog,
    which pay a target-resonance requirement only (the options carry `offering_count`). An
    item-template or touchstone requirement on `thread_resonance_ritual()` has no picker on
    the web, so every web retune is refused; telnet, which offers everything carried, can
    still pay it. Missing: the rite's name.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.magic.services.thread_resonance import thread_resonance_ritual  # noqa: PLC0415

    ritual = thread_resonance_ritual()
    if ritual is None:
        return ProbeResult(present=True)
    unpayable = ritual.requirements.filter(
        Q(item_template__isnull=False) | Q(min_touchstone_tier__isnull=False)
    ).exists()
    if unpayable:
        return ProbeResult(
            present=False,
            missing=(ritual.name,),
            detail=(
                f"{ritual.name} asks for an item-template or touchstone component; the "
                "Spellbook pays only target-resonance offerings, so it cannot perform it."
            ),
        )
    return ProbeResult(present=True)


def _probe_standoff_cause_glosses() -> ProbeResult:
    """Every cause other than None has an authored gloss (#4354)."""
    from world.combat.constants import CauseKind  # noqa: PLC0415
    from world.standoffs.models import StandoffCauseGloss  # noqa: PLC0415

    authored = set(StandoffCauseGloss.objects.exclude(text="").values_list("cause", flat=True))
    missing = tuple(
        CauseKind(kind).label
        for kind in CauseKind.values
        if kind != CauseKind.NONE and kind not in authored
    )
    detail = f"No gloss for: {', '.join(missing)}." if missing else ""
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_standoff_creature_languages() -> ProbeResult:
    """Every creature with a standoff profile understands a language, once any approach is
    verbal (#4373). Until an approach is marked verbal the gate does nothing, so nothing is
    missing."""
    from django.db.models import Q  # noqa: PLC0415

    from world.combat.constants import CauseKind  # noqa: PLC0415
    from world.combat.models import CreatureTemplate  # noqa: PLC0415
    from world.standoffs.models import StandoffApproach  # noqa: PLC0415

    if not StandoffApproach.objects.filter(is_verbal=True).exists():
        return ProbeResult(present=True)
    missing = tuple(
        CreatureTemplate.objects.filter(language__isnull=True)
        .filter(~Q(cause=CauseKind.NONE) | Q(drives__isnull=False))
        .distinct()
        .order_by("name")
        .values_list("name", flat=True)
    )
    detail = f"No language: {', '.join(missing)}." if missing else ""
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_surrounded_condition_bundle() -> ProbeResult:
    """All three rows `_apply_surrounded_isolation` needs, not just the template.

    Consumer: `world/battles/resolution.py` (isolation entry). The guard there is
    `if pool is None or template is None or entry_stage is None: return False`, so a
    check on the template alone is a false green when either of the other two rows
    is absent - the template alone is not enough for isolation tagging to fire. This
    checks all three:

    - the Surrounded `ConditionTemplate`, designated on
      `VitalsConsequenceConfig.surrounded_condition` (#4739) - never found by name;
    - a `ConsequencePool` whose `name` is exactly `POOL_SURROUNDED_ENTRY`
      (`world/vitals/constants.py`) - the call site compares `p.name ==
      POOL_SURROUNDED_ENTRY` in Python, case-sensitive, so this probe is too;
    - a `ConditionStage` with `stage_order=1` on that designated template.
    """
    from actions.models import ConsequencePool  # noqa: PLC0415
    from world.conditions.models import ConditionStage  # noqa: PLC0415
    from world.vitals.constants import POOL_SURROUNDED_ENTRY  # noqa: PLC0415
    from world.vitals.peril_designations import surrounded_condition_id  # noqa: PLC0415

    missing: list[str] = []

    template_id = surrounded_condition_id()
    if template_id is None:
        missing.append("VitalsConsequenceConfig surrounded condition (unset)")

    if not ConsequencePool.objects.filter(name=POOL_SURROUNDED_ENTRY).exists():
        missing.append(f"ConsequencePool {POOL_SURROUNDED_ENTRY!r}")

    if (
        template_id is None
        or not ConditionStage.objects.filter(condition_id=template_id, stage_order=1).exists()
    ):
        missing.append("ConditionStage stage_order=1 for the Surrounded condition")

    if missing:
        detail = f"Missing row(s) for Surrounded isolation tagging: {', '.join(missing)}."
    else:
        detail = ""
    return ProbeResult(present=not missing, missing=tuple(missing), detail=detail)


def _probe_escalation_curves() -> ProbeResult:
    """Every `StakesLevel` has a `StakesEscalationModifier` row with a `default_curve`.

    Consumer: `world/combat/escalation.py` (`suggested_curve`, `_stakes_intensity_step_bonus`).
    The `default_curve` is what a fight climbs by when no GM picked a curve and none is
    suggested for its kind (`EscalationCurve.suggested_for`, which may stay empty). Without
    one the fight never climbs, so this checks ALL levels, not "at least one."
    """
    from world.combat.constants import StakesLevel  # noqa: PLC0415
    from world.combat.models import StakesEscalationModifier  # noqa: PLC0415

    total_levels = len(StakesLevel.values)
    covered_levels = set(
        StakesEscalationModifier.objects.filter(default_curve__isnull=False).values_list(
            "stakes_level", flat=True
        )
    )
    missing = tuple(level for level in StakesLevel.values if level not in covered_levels)
    with_curve = len(covered_levels)
    detail = f"{with_curve} of {total_levels} stakes levels have a default escalation curve."
    if missing:
        detail += f" Missing: {', '.join(missing)}."
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_capability_bridges() -> ProbeResult:
    """Every evaluated capability lands in the Capabilities panel's zero bucket for a reason.

    Reuses `web.admin.tuning.capability_power_analytics`'s existing 24h-cached
    panel builder rather than re-running the DE evaluator - see that module's
    docstring for the caching contract this must not duplicate. Because it reads
    that cache, a bridge authored in the last 24h can still show red here until
    the cache refreshes - a false RED, not a false green, so the fix is this
    wording, not a second cache or a fresh evaluator run.

    `panel.zero_bucket` is not "no authored bridge" alone: a capability lands
    there when it either has no authored bridge at all OR is bridged but prices
    to zero DE (`_is_zero_value(report) or NO_AUTHORED_BRIDGE_FLAG in
    report.flags` in that module). The count below is honest about that - it
    says "prices to zero," which covers both causes, rather than claiming every
    one of them is missing a bridge.
    """
    from web.admin.tuning.capability_power_analytics import (  # noqa: PLC0415
        CapabilityPowerAnalyticsParams,
        build_capability_power_panel,
    )

    panel = build_capability_power_panel(CapabilityPowerAnalyticsParams())
    unbridged = len(panel.zero_bucket)
    detail = (
        f"{unbridged} capabilities price to zero combat-power (no authored bridge, or a "
        "bridge that evaluates to zero DE) - see the Capabilities tuning panel."
    )
    return ProbeResult(present=unbridged == 0, detail=detail)


def _probe_encounter_outcome_mappings() -> ProbeResult:
    """`EncounterOutcomeMapping` rows exist for every `EncounterOutcome` x `RiskLevel` pair.

    Consumer: `world/combat/beat_wiring.py classify_battle_outcome()`. VICTORY/DEFEAT
    grade a story beat; FLED/ABANDONED grade a scenario ENCOUNTER option's route
    instead (#3565) - either way a missing pair means the outcome never resolves
    (a fight linked to a story beat, or a scenario run's ENCOUNTER pick); the error
    log names the pair (#3559, #3565).
    """
    from world.combat.constants import EncounterOutcome, RiskLevel  # noqa: PLC0415
    from world.combat.models import EncounterOutcomeMapping  # noqa: PLC0415

    expected = {(outcome, risk) for outcome in EncounterOutcome.values for risk in RiskLevel.values}
    existing = set(EncounterOutcomeMapping.objects.values_list("outcome", "risk_level"))
    missing = tuple(f"{o}/{r}" for (o, r) in sorted(expected - existing))
    detail = f"Missing EncounterOutcomeMapping row(s): {', '.join(missing)}." if missing else ""
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_battle_outcome_mappings() -> ProbeResult:
    """`BattleOutcomeMapping` rows exist for every `BattleOutcome` except UNRESOLVED.

    Consumer: `world/battles/beat_wiring.py classify_battle_conclusion_outcome()`. A
    missing outcome means a battle linked to a story beat concludes and the beat
    never resolves; the error log names the outcome (#3559). UNRESOLVED is not a
    graded conclusion (`resolve_battle_beats` is only reached once a battle has
    concluded to one of the other four), so it is excluded from the expected set.
    """
    from world.battles.constants import BattleOutcome  # noqa: PLC0415
    from world.battles.models import BattleOutcomeMapping  # noqa: PLC0415

    expected = {outcome for outcome in BattleOutcome.values if outcome != BattleOutcome.UNRESOLVED}
    existing = set(BattleOutcomeMapping.objects.values_list("outcome", flat=True))
    missing = tuple(sorted(expected - existing))
    detail = f"Missing BattleOutcomeMapping row(s): {', '.join(missing)}." if missing else ""
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_companion_defeat_pool() -> ProbeResult:
    """The pool AND its entries - an empty pool draws nothing.

    Consumer: `world/companions/services.py:335 resolve_companion_defeat()`, whose
    guard is `if not consequences: return False`, so a bare pool row with no
    ConsequencePoolEntry is a silent no-op, not a working pool.
    """
    from actions.models import ConsequencePool  # noqa: PLC0415
    from world.companions.factories_combat import (  # noqa: PLC0415
        COMPANION_DEFEAT_POOL_NAME,
    )

    pool = ConsequencePool.objects.filter(name=COMPANION_DEFEAT_POOL_NAME).first()
    if pool is None:
        return ProbeResult(
            present=False,
            missing=(f"ConsequencePool {COMPANION_DEFEAT_POOL_NAME!r}",),
            detail=f"No {COMPANION_DEFEAT_POOL_NAME!r} ConsequencePool row.",
        )
    if not pool.entries.filter(is_excluded=False).exists():
        return ProbeResult(
            present=False,
            missing=(f"ConsequencePoolEntry rows for {COMPANION_DEFEAT_POOL_NAME!r}",),
            detail="The pool exists but has no entries, so every draw is a no-op.",
        )
    return ProbeResult(present=True)


def _beginnings_without_upbringing() -> ProbeResult:
    """Every active `Beginnings` row has at least one active `OriginTemplate`.

    Consumer: the Lineage stage / `get_lineage_errors` (#3617). A beginning with
    no Upbringing offers a player no options at all in Lineage and they cannot
    finish CG for that beginning.
    """
    from world.character_creation.models import Beginnings  # noqa: PLC0415

    missing = tuple(
        Beginnings.objects.filter(is_active=True)
        .exclude(origin_templates__is_active=True)
        .order_by("name")
        .values_list("name", flat=True)
        .distinct()
    )
    detail = "" if not missing else f"{len(missing)} active beginning(s) have no active Upbringing."
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _beginnings_without_species() -> ProbeResult:
    """Every active `Beginnings` row allows at least one species (#4104).

    Consumer: the Heritage stage lists only `Beginnings.get_available_species()`.
    A beginning that allows none offers an empty species list and the stage never
    completes; the first Umbral stock-take found both of Tenebrum's this way.
    """
    from world.character_creation.models import Beginnings  # noqa: PLC0415

    missing = tuple(
        Beginnings.objects.filter(is_active=True)
        .filter(allowed_species__isnull=True)
        .order_by("name")
        .values_list("name", flat=True)
        .distinct()
    )
    detail = "" if not missing else f"{len(missing)} active beginning(s) allow no species."
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _beginnings_without_traditions() -> ProbeResult:
    """Every active `Beginnings` row carries at least one `BeginningTradition` (#4104).

    Consumer: `compute_magic_errors` requires `selected_tradition` on any draft that
    reaches submission, and the Gift stage offers only the beginning's slate, so a
    beginning with no slate rows can never be finished.
    """
    from world.character_creation.models import Beginnings  # noqa: PLC0415

    missing = tuple(
        Beginnings.objects.filter(is_active=True)
        .filter(beginning_traditions__isnull=True)
        .order_by("name")
        .values_list("name", flat=True)
        .distinct()
    )
    detail = "" if not missing else f"{len(missing)} active beginning(s) offer no tradition."
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _realms_without_nobiliary_particles() -> ProbeResult:
    """Every realm the canon says has nobility carries its `NobiliaryParticle` rows (#4104).

    Consumer: `full_display_name` (#3261) renders `first + particle + house` from the
    realm's rows; a realm with none renders every house member's name bare, as if it
    had no nobility. The realms that do are the keys of the ratified canon table
    (`CANON_NOBILIARY_PARTICLES`, by theme), so Arx, which has none on purpose, never
    lists here, and a realm lists even before its first house exists.
    """
    from world.realms.models import Realm  # noqa: PLC0415
    from world.seeds.houses import CANON_NOBILIARY_PARTICLES  # noqa: PLC0415

    missing = tuple(
        Realm.objects.filter(theme__in=CANON_NOBILIARY_PARTICLES)
        .filter(nobiliary_particles__isnull=True)
        .order_by("name")
        .values_list("name", flat=True)
        .distinct()
    )
    detail = "" if not missing else f"{len(missing)} realm(s) with nobility have no particle rows."
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_enemy_reasons() -> ProbeResult:
    """Reasons exist for the enemy a card starts a character with (#3709, #5255).

    Consumer: the enemy section of Final Touches, which shows only to a draft holding a
    card that asks for an enemy (``FinalTouchesPrompt.ENEMY``). While no active card asks,
    nobody sees the section and an empty reason list is no gap. Once a card does, the
    section's "Why they want it" list is empty without an active ``EnemyReason``, and the
    cards a reason opens can never be offered.
    """
    from world.character_creation.constants import FinalTouchesPrompt  # noqa: PLC0415
    from world.character_creation.models import EnemyReason  # noqa: PLC0415
    from world.distinctions.models import Distinction  # noqa: PLC0415

    asking = list(
        Distinction.objects.filter(is_active=True, final_touches_prompt=FinalTouchesPrompt.ENEMY)
        .order_by("name")
        .values_list("name", flat=True)
    )
    if not asking:
        return ProbeResult(present=True, detail="No card starts a character with an enemy.")
    if EnemyReason.objects.filter(is_active=True).exists():
        return ProbeResult(present=True)
    return ProbeResult(
        present=False,
        missing=("EnemyReason",),
        detail="Asked by: " + ", ".join(asking),
    )


def _probe_striking_quality_targets() -> ProbeResult:
    """Each striking quality has its modifier target (#5283).

    Consumer: ``world.forms.services.striking.quality_targets``. A striking feature is
    stored as a modifier on ``allure``, ``menace`` or ``majesty``, found by name without
    regard to case among the active targets. A quality whose target is missing is not
    offered on the Appearance stage. The probe asks the consumer's own lookup, so it
    cannot report present for a row the game would not find.
    """
    from world.forms.constants import StrikingQuality  # noqa: PLC0415
    from world.forms.services.striking import quality_targets  # noqa: PLC0415

    found = quality_targets()
    missing = tuple(quality.value for quality in StrikingQuality if quality not in found)
    detail = "" if not missing else f"No active ModifierTarget is named: {', '.join(missing)}."
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_tradition_state_lines() -> ProbeResult:
    """Every `TraditionState` value has a `TraditionStateLine` row with a non-blank `entry_line`.

    Consumer: `web/admin/tradition_slate/live.py` (`state_line_display`,
    `preview_line`) and `world/character_creation/serializers.py`
    (`TraditionSerializer.get_state_line`). The three rows are shared by every
    Beginning (#3675), so a missing or blank one means the tradition step prints
    nothing at that state for every Beginning's slate line at once, not just one -
    this is why the tradition slate page's own GET no longer writes placeholder
    rows just to have three to show (#3675 demo-fidelity ruling): this sentinel is
    the dashboard's job, not a silent database write.
    """
    from world.character_creation.constants import TraditionState  # noqa: PLC0415
    from world.character_creation.models import TraditionStateLine  # noqa: PLC0415

    rows = {
        line.state: line
        for line in TraditionStateLine.objects.filter(state__in=TraditionState.values)
    }
    missing = tuple(
        state for state in TraditionState.values if state not in rows or not rows[state].entry_line
    )
    detail = (
        f"Missing or blank TraditionStateLine row(s) for state(s): {', '.join(missing)}."
        if missing
        else ""
    )
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_schooling_lines() -> ProbeResult:
    """Every rank 0-2 has a `SchoolingLine` row with a non-blank `name`.

    Consumer: `web/admin/tradition_slate/live.py` (`schooling_line_display`) and
    `world/character_creation/serializers.py` (`schooling_rows`). Like the state
    lines, these three rows are shared by every Beginning - a missing or blank one
    means the living-masters schooling set is incomplete everywhere at once.
    """
    from world.character_creation.models import SchoolingLine  # noqa: PLC0415

    expected_ranks = (0, 1, 2)
    rows = {line.rank: line for line in SchoolingLine.objects.filter(rank__in=expected_ranks)}
    missing = tuple(str(rank) for rank in expected_ranks if rank not in rows or not rows[rank].name)
    detail = (
        f"Missing or blank SchoolingLine row(s) for rank(s): {', '.join(missing)}."
        if missing
        else ""
    )
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_risk_calibrations() -> ProbeResult:
    """Every `RenownRisk` above `NONE` has a `RiskCalibration` row.

    Consumer: `world/stories/services/stakes.py:398` (`validate_stakes_readiness`).
    `risk` is a unique field on `RiskCalibration`, so "at least one row" is not
    enough - a story beat risked at any uncovered level can never be marked
    ready, regardless of how many other levels are covered.
    """
    from world.societies.constants import RenownRisk  # noqa: PLC0415
    from world.stories.models import RiskCalibration  # noqa: PLC0415

    expected_levels = tuple(level for level in RenownRisk.values if level != RenownRisk.NONE)
    covered_levels = set(
        RiskCalibration.objects.filter(risk__in=expected_levels).values_list("risk", flat=True)
    )
    missing = tuple(level for level in expected_levels if level not in covered_levels)
    detail = (
        f"Missing RiskCalibration row(s) for risk level(s): {', '.join(missing)}."
        if missing
        else ""
    )
    return ProbeResult(present=not missing, missing=missing, detail=detail)


def _probe_surge_tuning() -> ProbeResult:
    """Every rolled surge kind has a `SurgeTuning` row, and every stored band set is sane (#4737).

    Consumer: `world/combat/surge_rolls.py` (`surge_tuning_for`, `apply_rolled_surge`). A kind
    with no row never surges, so a taunt, a rally or a hurt ally does nothing to engagement
    intensity; a band set where a better outcome gives less than a worse one (`SurgeDegreeBand`
    stored through a path that skipped the admin form's check) is reported by line. A tuning
    with no bands never surges (`band_for_outcome` finds nothing), so it is reported too. A
    Dug deep tuning with no `potency_base` rolls against nothing (#4738), so it is reported as
    having no difficulty.
    """
    from world.combat.constants import ROLLED_SURGE_TRIGGER_KINDS, SurgeTriggerKind  # noqa: PLC0415
    from world.combat.models import SurgeTuning  # noqa: PLC0415
    from world.combat.surge_bands import check_stored_surge_bands  # noqa: PLC0415

    authored = set(SurgeTuning.objects.values_list("trigger_kind", flat=True))
    missing = [
        f"SurgeTuning for {SurgeTriggerKind(kind).label}"
        for kind in ROLLED_SURGE_TRIGGER_KINDS
        if kind not in authored
    ]
    bandless = set(
        SurgeTuning.objects.filter(bands__isnull=True).values_list("trigger_kind", flat=True)
    )
    missing.extend(
        f"SurgeTuning for {SurgeTriggerKind(kind).label} has no bands"
        for kind in ROLLED_SURGE_TRIGGER_KINDS
        if kind in bandless
    )
    if SurgeTuning.objects.filter(trigger_kind=SurgeTriggerKind.DUG_DEEP, potency_base=0).exists():
        missing.append(f"SurgeTuning for {SurgeTriggerKind.DUG_DEEP.label} has no difficulty")
    missing.extend(check_stored_surge_bands())
    detail = f"Rolled surge content to fix: {'; '.join(missing)}." if missing else ""
    return ProbeResult(present=not missing, missing=tuple(missing), detail=detail)


def _declarations() -> tuple[ContentDependency, ...]:
    """Every hard-coded row dependency the sentinel tracks.

    Every game-code name constant (`world.*`, `evennia_extensions.*`) is imported
    here, at function level, rather than at module import time - so this admin
    module never imports game code just by being imported itself, and a rename
    of one of these constants shows up as an import error the next time this
    function runs rather than as a silently stale string literal.
    """
    from evennia_extensions.seeds import DEFAULT_ROOM_SIZE_NAME  # noqa: PLC0415
    from web.admin.tuning.combat_role_flags import combat_role_declarations  # noqa: PLC0415
    from world.areas.positioning.barrier_content import (  # noqa: PLC0415
        BARRIER_DURABILITY_PROPERTY_NAME,
    )
    from world.areas.positioning.constants import (  # noqa: PLC0415
        AERIAL_PROPERTY_NAME,
        CATCH_THE_FALLER_NAME,
        CONJURED_BARRIER_CHALLENGE_NAME,
    )
    from world.checks.constants import (  # noqa: PLC0415
        CRITICAL_SUCCESS_TIER_MIN_LEVEL,
        SUCCESS_TIER_MIN_LEVEL,
    )
    from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME  # noqa: PLC0415
    from world.clues.constants import SEARCH_CHECK_TYPE_NAME  # noqa: PLC0415
    from world.combat.constants import (  # noqa: PLC0415
        CONCENTRATION_CHECK_TYPE_NAME,
        STRIKE_CHECK_TYPE_NAMES,
    )
    from world.combat.defend_content import SHIELDED_CONDITION_NAME  # noqa: PLC0415
    from world.combat.interpose_content import INTERPOSE_CHALLENGE_NAME  # noqa: PLC0415
    from world.combat.sent_flying_content import SENT_FLYING_CONDITION_NAME  # noqa: PLC0415
    from world.companions.content import BIND_ATTEMPT_CHECK_NAME  # noqa: PLC0415
    from world.companions.defeat_content import SAVAGED_CONDITION_NAME  # noqa: PLC0415
    from world.companions.mount_content import (  # noqa: PLC0415
        MOUNTED_CONDITION_NAME,
        UNHORSED_CONDITION_NAME,
    )
    from world.conditions.constants import (  # noqa: PLC0415
        SIGHT_CAPABILITY_NAMES,
        UNCONSCIOUS_CONDITION_NAME,
        FoundationalCapability,
    )
    from world.covenants.perks.constants import Situation  # noqa: PLC0415
    from world.items.constants import (  # noqa: PLC0415
        ARMOR_SOAK_TARGET_NAME,
        FASHION_PRESENTATION_CHECK_TYPE_NAME,
        FASHION_PRESENTATION_MODIFIER_TARGET_NAME,
        FASHION_REVIEW_CHECK_TYPE_NAME,
    )
    from world.justice.constants import (  # noqa: PLC0415
        FORGE_EVIDENCE_CHECK_NAME,
        GATHER_EVIDENCE_CHECK_NAME,
        SCRUTINIZE_EVIDENCE_CHECK_NAME,
    )
    from world.magic.constants import ENDURE_HALLOWED_GROUND_CHECK_TYPE_NAME  # noqa: PLC0415
    from world.magic.seeds_checks import MAGICAL_ENDURANCE_CHECK_TYPE_NAME  # noqa: PLC0415
    from world.magic.services.technique_training import (  # noqa: PLC0415
        TECHNIQUE_TRAINING_CHECK_TYPE_NAME,
    )
    from world.mechanics.constants import DEFAULT_DURABILITY_PROPERTY_NAME  # noqa: PLC0415
    from world.mechanics.succor_shared import SUCCOR_CHALLENGE_NAME  # noqa: PLC0415
    from world.room_features.seeds import SANCTUM_KIND_NAME  # noqa: PLC0415
    from world.secrets.constants import (  # noqa: PLC0415
        GOAL_ENTRY_NAMES,
        GOSSIP_CHECK_TYPE_NAME,
        LIKE_ENTRY_NAMES,
        STRUGGLE_ENTRY_NAMES,
        one_of_entries,
    )
    from world.traits.models import TraitType  # noqa: PLC0415
    from world.vitals.constants import OPENS_DREAMSIDE_PROPERTY_NAME  # noqa: PLC0415

    return (
        # --- ConditionTemplate: single-feature conditions --------------------------------
        ContentDependency(
            key="audere-condition",
            label="Audere condition set on the Audere threshold",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/audere.py audere_condition_id(), offer_audere()",
            consequence=(
                "Audere cannot be found: accepting the Audere offer has no condition to "
                "apply, and nothing can tell a character is in Audere."
            ),
            probe=CustomProbe(fn=_probe_audere_condition),
            admin_model="AudereThreshold",
        ),
        ContentDependency(
            key="audere-majora-condition",
            label="Audere Majora condition set on the Audere threshold",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/audere.py audere_majora_condition_id(); "
                "world/magic/audere_majora.py (majora crossing)"
            ),
            consequence=(
                "Audere Majora cannot be found: accepting a crossing offer has no "
                "condition to apply, and nothing can tell a character is in Audere Majora."
            ),
            probe=CustomProbe(fn=_probe_audere_majora_condition),
            admin_model="AudereThreshold",
        ),
        ContentDependency(
            key="audere-condition-shape",
            label="Audere and Audere Majora condition duration + death deferral",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/audere.py (end_audere, encounter cleanup backstop); "
                "world/conditions/services.py:2849 has_death_deferred()"
            ),
            consequence=(
                "A round-limited duration lets the condition expire off its own "
                "countdown before encounter cleanup runs, bypassing end_audere's "
                "engagement-revert/ultimate-clear logic; missing the death_deferred "
                "property means Soulfray's certain-death consequence kills "
                "immediately instead of deferring to encounter cleanup."
            ),
            probe=CustomProbe(fn=_probe_audere_condition_shape),
            admin_model="ConditionTemplate",
        ),
        ContentDependency(
            key="mount-combat-conditions",
            label="Mounted and Unhorsed condition templates",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/combat/services.py:3774 (mounted charge); "
                "world/combat/services.py:7901 (joust unhorsing)"
            ),
            consequence=(
                "Charging while mounted, or losing a joust badly enough to be "
                "unhorsed, raises ConditionTemplate.DoesNotExist and crashes the "
                "combat action for both participants."
            ),
            probe=NamedRowsProbe(
                label="ConditionTemplate",
                names=(MOUNTED_CONDITION_NAME, UNHORSED_CONDITION_NAME),
                case_insensitive=True,
            ),
        ),
        ContentDependency(
            key="sent-flying-condition",
            label="Sent Flying condition template",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services.py:5443 _apply_sent_flying_marker()",
            consequence=(
                "A knockback attack that should send its target flying silently "
                "applies no marker - the target never gets a mid-air catch window "
                "and the fall never resolves at end of round."
            ),
            probe=NamedRowsProbe(
                label="ConditionTemplate",
                names=(SENT_FLYING_CONDITION_NAME,),
                case_insensitive=True,
            ),
        ),
        ContentDependency(
            key="shielded-condition",
            label="Shielded condition template",
            tier=DependencyTier.REQUIRED,
            consumer="world/covenants/perks/evaluators.py:1180",
            consequence=(
                "A covenant perk gated on an ally being Shielded silently never "
                "triggers, even when the ally is actually defending."
            ),
            probe=NamedRowsProbe(
                label="ConditionTemplate",
                names=(SHIELDED_CONDITION_NAME,),
                case_insensitive=True,
            ),
        ),
        ContentDependency(
            key="surrounded-condition",
            label="Surrounded isolation tagging (template, pool, entry stage)",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/battles/resolution.py _apply_surrounded_isolation() - needs the "
                "Surrounded condition set on the vitals consequence configuration, the "
                "surrounded_entry ConsequencePool, and its stage_order=1 ConditionStage, "
                "not the template alone"
            ),
            consequence=(
                "A battle participant cut off from their allies never gets tagged "
                "Surrounded - the acute-peril stacking from being isolated silently "
                "never applies."
            ),
            probe=CustomProbe(fn=_probe_surrounded_condition_bundle),
            admin_model="VitalsConsequenceConfig",
        ),
        ContentDependency(
            key="bleed-out-condition",
            label="Bleeding Out condition set on the vitals configuration",
            tier=DependencyTier.REQUIRED,
            consumer="world/vitals/peril_designations.py bleed_out_condition_id()",
            consequence=(
                "Bleeding Out cannot be found: a downed character never starts bleeding "
                "out, and the hold and rescue rules see no one in peril."
            ),
            probe=CustomProbe(fn=_probe_bleed_out_condition),
            admin_model="VitalsConsequenceConfig",
        ),
        ContentDependency(
            key="unconscious-condition",
            label="Unconscious condition template",
            tier=DependencyTier.REQUIRED,
            consumer="world/vitals/services.py:1407 unconscious_instance()",
            consequence=(
                "Every unconsciousness check (dream access, intoxication blackout) "
                "silently reports the character as awake even when they should be "
                "out cold."
            ),
            probe=NamedRowsProbe(
                label="ConditionTemplate",
                names=(UNCONSCIOUS_CONDITION_NAME,),
                case_insensitive=True,
            ),
        ),
        ContentDependency(
            key="allegiance-charm-condition",
            label="A condition that charms (sets_allegiance = Fights for the charmer)",
            tier=DependencyTier.REQUIRED,
            consumer="world/companions/services.py promote_summon_to_companion(); "
            "world/assets/services.py charm_into_asset()",
            consequence=(
                "No condition charms anyone: binding a charmed enemy and taking a "
                "charmed NPC into service can never succeed."
            ),
            probe=FilteredRowProbe(
                label="ConditionTemplate",
                filters=(("sets_allegiance", "ally"),),
                absent_detail="No ConditionTemplate has sets_allegiance = ally.",
            ),
        ),
        ContentDependency(
            key="allegiance-calm-condition",
            label="A condition that calms (sets_allegiance = Will not attack)",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services.py _resolve_parley()",
            consequence=(
                "No condition calms anyone: a decisive parley never talks a foe out of the fight."
            ),
            probe=FilteredRowProbe(
                label="ConditionTemplate",
                filters=(("sets_allegiance", "neutral"),),
                absent_detail="No ConditionTemplate has sets_allegiance = neutral.",
            ),
        ),
        ContentDependency(
            key="allegiance-break-check",
            label="Break check on every allegiance condition",
            tier=DependencyTier.REQUIRED,
            consumer="world/npc_services/allegiance_outcomes.py attempt_allegiance_break()",
            consequence=(
                "A player character striking an NPC under this hold has no check to "
                "roll: the blow never tests the hold, which simply persists (a "
                "warning is logged naming the condition)."
            ),
            probe=CustomProbe(fn=_probe_allegiance_break_checks),
            admin_model="ConditionTemplate",
        ),
        ContentDependency(
            key="breath-hold-check",
            label="The breath check and its rounds per outcome",
            tier=DependencyTier.REQUIRED,
            consumer="world/conditions/services.py breath_hold_rounds()",
            consequence=(
                "Held-breath conditions (a smoke form, being underwater) last their "
                "authored default rounds for everyone instead of as long as the "
                "character can hold her breath."
            ),
            probe=CustomProbe(fn=_probe_breath_hold_check),
            admin_model="BreathHoldConfig",
        ),
        ContentDependency(
            key="settle-action-template",
            label="The Settle action template (settles_allegiance)",
            tier=DependencyTier.REQUIRED,
            consumer="actions/definitions/social.py SettleAction",
            consequence="No one can settle a charm: the Settle action never appears.",
            probe=FilteredRowProbe(
                label="ActionTemplate",
                filters=(("settles_allegiance", True),),
                absent_detail="No ActionTemplate has settles_allegiance set.",
            ),
        ),
        ContentDependency(
            key="favor-invocation-check-type",
            label="Devotion config: default invocation check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/worship/invocation_services.py invocation_refusal()",
            consequence=(
                "No one can call on a being's favor unless that being has its own "
                "invocation check type: every Call on favor is refused as not set up, and "
                "divine intervention (a prayer, a prayer for another, a being stepping in) "
                "stops without it too."
            ),
            probe=FilteredRowProbe(
                label="DevotionConfig",
                filters=(("invocation_check_type__isnull", False),),
                absent_detail="Devotion config has no default invocation check type.",
            ),
        ),
        *_favor_award_dependencies(),
        ContentDependency(
            key="savaged-condition",
            label="Savaged condition template",
            tier=DependencyTier.REQUIRED,
            consumer="world/companions/services.py:398 _apply_savaged()",
            consequence=(
                "A companion drawn the stay_incapacitated outcome walks away "
                "unmarked, so that draw is indistinguishable from recovering "
                "and the pool's three tiers collapse to two."
            ),
            probe=NamedRowsProbe(
                label="ConditionTemplate",
                names=(SAVAGED_CONDITION_NAME,),
                case_insensitive=True,
            ),
        ),
        ContentDependency(
            key="plummeting-condition",
            label="Plummeting condition set on the vitals configuration",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/vitals/peril_designations.py plummeting_condition_id(); "
                "world/areas/positioning/plummet.py begin_plummet()"
            ),
            consequence=(
                "Plummeting cannot be found: a character who starts falling has no "
                "condition to carry the fall, so it never begins."
            ),
            probe=CustomProbe(fn=_probe_plummeting_condition),
            admin_model="VitalsConsequenceConfig",
        ),
        ContentDependency(
            key="berserk-condition",
            label="Berserk condition set on the Fury configuration",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/fury.py get_berserk_template(); "
                "world/species/moon_sensitivity.py; world/combat/compulsion.py"
            ),
            consequence=(
                "Berserk cannot be found: choosing a Berserk Fury tier or losing control to "
                "moon-sensitivity applies no Berserk condition, so the forced rampage never "
                "fires."
            ),
            probe=CustomProbe(fn=_probe_berserk_condition),
            admin_model="FuryConfig",
        ),
        ContentDependency(
            key="berserk-compulsion",
            label="Berserk has a compulsion",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/compulsion.py; world/conditions/models.py Compulsion",
            consequence=(
                "A raging character is not compelled to attack: Berserk takes no action "
                "from them and refuses nothing."
            ),
            probe=CustomProbe(fn=_probe_berserk_compulsion),
            admin_model="Compulsion",
        ),
        ContentDependency(
            key="moon-control-loss-trigger",
            label="A moon's-pull control-loss trigger exists and every lycan carries it",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/species/moon_sensitivity.py; world/conditions/models.py ControlLossTrigger"
            ),
            consequence=(
                "The moon never takes anyone (no trigger), or never takes the lycans listed "
                "(they hold the drawback distinction but not the condition the trigger "
                "hangs on): under a full moon they roll no control check and are never "
                "forced into the battle form."
            ),
            probe=CustomProbe(fn=_probe_moon_control_loss_trigger),
            admin_model="ControlLossTrigger",
        ),
        ContentDependency(
            key="berserk-disengage-penalty",
            label="Berserk carries a check modifier against fleeing and against parley",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/combat/services/declarations/flee.py _resolve_flee(); "
                "world/combat/services/declarations/social_check.py roll_social_check()"
            ),
            consequence=(
                "A raging character flees and parleys at full strength: Berserk refuses "
                "neither, so only an authored penalty on the Berserk condition makes the "
                "rage cost them."
            ),
            probe=CustomProbe(fn=_probe_berserk_disengage_penalty),
            admin_model="ConditionTemplate",
        ),
        ContentDependency(
            key="social-maneuver-taunt-check",
            label="Taunt check type set on the social maneuver configuration",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services/declarations/taunt.py (the taunter's roll)",
            consequence="A taunt has no check for the taunter to roll, so it cannot land.",
            probe=CustomProbe(fn=_probe_social_taunt_check),
            admin_model="SocialManeuverConfig",
        ),
        ContentDependency(
            key="social-maneuver-demoralize-check",
            label="Demoralize check type set on the social maneuver configuration",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services/declarations/demoralize.py",
            consequence="Demoralize has no check to roll, so it cannot land.",
            probe=CustomProbe(fn=_probe_social_demoralize_check),
            admin_model="SocialManeuverConfig",
        ),
        ContentDependency(
            key="social-maneuver-parley-check",
            label="Parley check type set on the social maneuver configuration",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services/declarations/parley.py",
            consequence="Parley has no check to roll, so it cannot land.",
            probe=CustomProbe(fn=_probe_social_parley_check),
            admin_model="SocialManeuverConfig",
        ),
        ContentDependency(
            key="social-maneuver-rally-success-condition",
            label="Rally success condition set on the social maneuver configuration",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services/declarations/rally.py",
            consequence=(
                "A successful Rally has no condition (Inspired) to give the rallied ally."
            ),
            probe=CustomProbe(fn=_probe_social_rally_success_condition),
            admin_model="SocialManeuverConfig",
        ),
        ContentDependency(
            key="social-maneuver-taunt-success-condition",
            label="Taunt success condition set on the social maneuver configuration",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/combat/services/declarations/taunt.py apply_taunted(), read by the "
                "scene Taunt (world/scenes/taunt_resolver.py) and by a fight's Taunt"
            ),
            consequence=(
                "A successful Taunt leaves nothing on its target: there is no Taunted "
                "condition to give, in a scene or in a fight."
            ),
            probe=CustomProbe(fn=_probe_social_taunt_success_condition),
            admin_model="SocialManeuverConfig",
        ),
        ContentDependency(
            key="taunt-action-check",
            label="Taunt action rolls the check a fight's taunt rolls",
            tier=DependencyTier.REQUIRED,
            consumer="actions/definitions/social.py TauntAction (the scene Taunt's template)",
            consequence=(
                "A scene taunt cannot be asked of anyone, or rolls a different check from a "
                "fight's taunt, so one action behaves as two."
            ),
            probe=CustomProbe(fn=_probe_taunt_action_check),
            admin_model="ActionTemplate",
        ),
        ContentDependency(
            key="rallied-tuning-check",
            label="Rally's check (the Rallied surge tuning)",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services/declarations/rally.py surge_tuning_for(RALLIED)",
            consequence="Rally has no check to roll, so rallying an ally does nothing.",
            probe=CustomProbe(fn=_probe_rallied_tuning_check),
            admin_model="SurgeTuning",
        ),
        ContentDependency(
            key="control-loss-band-trade",
            label="No control-loss band where calm costs power",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/conditions/control_loss_bands.py validate_control_loss_bands(), "
                "ControlLossBand.clean() and the trigger admin's band inline"
            ),
            consequence=(
                "A success that lowers Control, or a failure that gains more Intensity than "
                "the Control it costs, pays a character for losing control; the trigger's "
                "next save in the admin is refused until the band is fixed."
            ),
            probe=CustomProbe(fn=_probe_control_loss_band_trade),
            admin_model="ControlLossTrigger",
        ),
        ContentDependency(
            key="emotional-condition-on-failure-band",
            label="No intensity-feeding condition on a failed surge roll",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/models.py SurgeDegreeBand, ConditionStage.clean()",
            consequence=(
                "A failed surge roll hands out an emotional condition that feeds the "
                "character intensity every round, so failing pays off."
            ),
            probe=CustomProbe(fn=_probe_emotional_condition_on_failure_band),
            admin_model="SurgeTuning",
        ),
        ContentDependency(
            key="soul-tether-status-conditions",
            label="Soul Tether Active and Tether Strain condition templates",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/soul_tether.py:273 accept_soul_tether(); "
                "world/magic/services/soul_tether.py:1623 "
                "_get_or_create_tether_strain_instance() - literals, no constant"
            ),
            consequence=(
                "Forming a Soul Tether raises ConditionTemplate.DoesNotExist mid-"
                "transaction, so the bond never completes and the Sineater never "
                "accrues Tether Strain."
            ),
            probe=NamedRowsProbe(
                label="ConditionTemplate",
                names=("Soul Tether Active", "Tether Strain"),
                case_insensitive=True,
            ),
        ),
        # --- CheckType: single-feature checks ---------------------------------------------
        ContentDependency(
            key="strike-check-types",
            label="Strike skill check types",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services/declarations/strike.py strike_check_type()",
            consequence=(
                "A Strike with a weapon of that kind (or bare hands, for Unarmed Attack) "
                "is refused: the strike skill it rolls has no check type."
            ),
            probe=NamedRowsProbe(label="CheckType", names=STRIKE_CHECK_TYPE_NAMES),
        ),
        ContentDependency(
            key="natural-weapon-templates",
            label="Natural weapon templates: Unarmed, skin-layer slots, no durability, one gift",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/items/services/natural_weapons.py provision_natural_weapon(); "
                "world/combat/services/declarations/strike.py strike_weapon_for_item()"
            ),
            consequence=(
                "A gift's claws are struck on the wrong skill or not offered to the Strike, "
                "never equipped, pushed aside by worn gear, break for good, or come twice."
            ),
            probe=CustomProbe(fn=_probe_natural_weapon_templates),
            admin_model="ItemTemplate",
        ),
        ContentDependency(
            key="concentration-check-type",
            label="Concentration check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services.py:357 get_concentration_check_type()",
            consequence=(
                "Declaring a sustained action crashes with CheckType.DoesNotExist "
                "instead of rolling the Concentration check."
            ),
            probe=NamedRowsProbe(label="CheckType", names=(CONCENTRATION_CHECK_TYPE_NAME,)),
        ),
        ContentDependency(
            key="fashion-presentation-check-type",
            label="Fashion Presentation check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/items/services/fashion_presentation.py:119",
            consequence=(
                "Presenting an outfit for a fashion check crashes with "
                "CheckType.DoesNotExist instead of rolling the presentation check."
            ),
            probe=NamedRowsProbe(label="CheckType", names=(FASHION_PRESENTATION_CHECK_TYPE_NAME,)),
        ),
        ContentDependency(
            key="fashion-review-check-type",
            label="Fashion Review check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/items/services/fashion_review.py cast_vote()",
            consequence=(
                "Voting in the yearly Fashion Review crashes with CheckType.DoesNotExist "
                "instead of rolling for the vote."
            ),
            probe=NamedRowsProbe(label="CheckType", names=(FASHION_REVIEW_CHECK_TYPE_NAME,)),
        ),
        ContentDependency(
            key="fashion-review-room",
            label="Fashion Review room",
            tier=DependencyTier.REQUIRED,
            consumer="world/items/services/fashion_review.py is_at_review()",
            consequence=(
                "The Fashion Review page says that nominations are open, and every nomination "
                "and vote is refused, because no room is chosen for the Whisper House."
            ),
            probe=FilteredRowProbe(
                label="FashionReviewSettings",
                filters=(("room__isnull", False),),
                absent_detail="No room is chosen in the Fashion Review settings.",
            ),
            admin_model="FashionReviewSettings",
        ),
        ContentDependency(
            key="gather-evidence-check-type",
            label="Gather Evidence check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/justice/evidence.py:68 _gather_check_type()",
            consequence=(
                "Generating crime evidence from a legend entry crashes with "
                "CheckType.DoesNotExist instead of producing evidence for the deed."
            ),
            probe=NamedRowsProbe(label="CheckType", names=(GATHER_EVIDENCE_CHECK_NAME,)),
        ),
        ContentDependency(
            key="forge-evidence-check-type",
            label="Forge Evidence check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/justice/pipeline.py submit_exculpatory()",
            consequence=(
                "Evidence manufactured for somebody held for trial rolls nothing. "
                "Every forgery counts 4, however good its forger is."
            ),
            probe=NamedRowsProbe(label="CheckType", names=(FORGE_EVIDENCE_CHECK_NAME,)),
        ),
        ContentDependency(
            key="scrutinize-evidence-check-type",
            label="Scrutinize Evidence check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/justice/case_file.py:111 examine_evidence()",
            consequence=(
                "Examining a piece of evidence crashes with CheckType.DoesNotExist "
                "instead of rolling the Scrutinize Evidence check."
            ),
            probe=NamedRowsProbe(label="CheckType", names=(SCRUTINIZE_EVIDENCE_CHECK_NAME,)),
        ),
        ContentDependency(
            key="bind-attempt-check-type",
            label="Bind Attempt check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/companions/services.py:496 promote_summon_to_companion()",
            consequence=(
                "Attempting to bind a summon or charmed enemy into a permanent "
                "companion crashes with CheckType.DoesNotExist instead of rolling "
                "the bind check."
            ),
            probe=NamedRowsProbe(label="CheckType", names=(BIND_ATTEMPT_CHECK_NAME,)),
        ),
        ContentDependency(
            key="perception-check-type",
            label="Perception check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/forms/services/looks.py roll_once()",
            consequence=(
                "A look or a study never sees through anything: nobody gets a roll against "
                "what a character or a thing hides."
            ),
            probe=FilteredRowProbe(
                label="CheckType",
                filters=(("name", PERCEPTION_CHECK_TYPE_NAME), ("is_active", True)),
                absent_detail="No active Perception check type exists.",
            ),
        ),
        ContentDependency(
            key="look-outcome-awards",
            label="Look outcome awards",
            tier=DependencyTier.REQUIRED,
            consumer="world/forms/services/looks.py chance_for_success_level()",
            consequence=(
                "A look that does not fail shows no hidden detail, because no partial success "
                "or success has a chance above 0."
            ),
            probe=FilteredRowProbe(
                label="LookOutcomeAward",
                filters=(
                    ("outcome_tier__success_level__gte", 0),
                    ("detail_chance_percent__gt", 0),
                ),
                absent_detail="No partial success or success has a chance above 0.",
            ),
        ),
        ContentDependency(
            key="magical-endurance-check-type",
            label="Magical Endurance check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/soul_tether.py:1403",
            consequence=(
                "The Soul Tether system crashes with CheckType.DoesNotExist instead "
                "of rolling the Magical Endurance check it depends on."
            ),
            probe=NamedRowsProbe(label="CheckType", names=(MAGICAL_ENDURANCE_CHECK_TYPE_NAME,)),
        ),
        ContentDependency(
            key="technique-training-check-type",
            label="Technique Training check type",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/technique_training.py resolve_training_check(), "
                "world/magic/services/lesson_bonus.py award_lesson_bonus()"
            ),
            consequence=(
                "Training a technique crashes with CheckType.DoesNotExist instead "
                "of rolling the Technique Training check, and a weaving lesson or a "
                "taught Gift unlock rolls nothing and awards no development points."
            ),
            probe=NamedRowsProbe(label="CheckType", names=(TECHNIQUE_TRAINING_CHECK_TYPE_NAME,)),
        ),
        ContentDependency(
            key="endure-hallowed-ground-check-type",
            label="Endure Hallowed Ground check type",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/resonance_environment.py:583 "
                "_get_endure_hallowed_ground_check_type()"
            ),
            consequence=(
                "A character resisting hallowed ground's resonance pressure crashes "
                "with CheckType.DoesNotExist instead of rolling to endure it."
            ),
            probe=NamedRowsProbe(
                label="CheckType", names=(ENDURE_HALLOWED_GROUND_CHECK_TYPE_NAME,)
            ),
        ),
        ContentDependency(
            key="search-check-type",
            label="Search check type",
            tier=DependencyTier.REQUIRED,
            consumer="actions/definitions/investigation.py:69 SearchAction",
            consequence=(
                "Every player who searches a room gets the placeholder failure "
                '"You can\'t search right now." - the core search action never '
                "produces a result."
            ),
            probe=NamedRowsProbe(label="CheckType", names=(SEARCH_CHECK_TYPE_NAME,)),
        ),
        ContentDependency(
            key="tax-collection-check-type",
            label="Tax Collection check type",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/assets/content.py:95 ensure_asset_promotion_content() - literal, no constant"
            ),
            consequence=(
                "Seeding the Collect Income NPC service offer crashes with "
                "CheckType.DoesNotExist, so the asset-collection tax check is never "
                "wired up for players."
            ),
            probe=NamedRowsProbe(label="CheckType", names=("Tax Collection",)),
        ),
        # --- ChallengeTemplate ---------------------------------------------------------
        ContentDependency(
            key="interpose-challenge",
            label="Interpose challenge template",
            tier=DependencyTier.REQUIRED,
            consumer="world/scenes/sudden_harm.py:58 _bind_interpose_challenge()",
            consequence=(
                "Sudden harm that should offer allies a chance to interpose instead "
                "resolves immediately, with no window for anyone to step in."
            ),
            probe=NamedRowsProbe(label="ChallengeTemplate", names=(INTERPOSE_CHALLENGE_NAME,)),
        ),
        ContentDependency(
            key="succor-challenge",
            label="Succor challenge template",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services.py:10512 _ensure_succor_challenges()",
            consequence=(
                "A declared Succor action (helping a struggling ally) never gets a "
                "challenge bound to it, so the assist silently produces no roll."
            ),
            probe=NamedRowsProbe(label="ChallengeTemplate", names=(SUCCOR_CHALLENGE_NAME,)),
        ),
        ContentDependency(
            key="catch-the-faller-challenge",
            label="Catch the Faller challenge template",
            tier=DependencyTier.REQUIRED,
            consumer="world/areas/positioning/plummet.py:70 _create_catch_challenge_for()",
            consequence=(
                "A falling character with a would-be catcher present crashes with "
                "ChallengeTemplate.DoesNotExist instead of opening the catch window."
            ),
            probe=NamedRowsProbe(label="ChallengeTemplate", names=(CATCH_THE_FALLER_NAME,)),
        ),
        ContentDependency(
            key="conjured-barrier-challenge",
            label="Conjured Barrier challenge template",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/effect_handlers.py:46 create_obstacle()",
            consequence=(
                "Casting a Barricade crashes with ChallengeTemplate.DoesNotExist, so no "
                "spell wall can be raised and none can be climbed or smashed."
            ),
            probe=NamedRowsProbe(
                label="ChallengeTemplate", names=(CONJURED_BARRIER_CHALLENGE_NAME,)
            ),
        ),
        ContentDependency(
            key="conjured-barrier-durability",
            label="Conjured Barrier durability property",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/effect_handlers.py _barrier_prop()",
            consequence=(
                "A conjured wall's prop holds no durability row of its own, so a strike at it "
                "meets the Unreinforced Thing row's toughness instead of a wall's."
            ),
            probe=FilteredRowProbe(
                label="PropertyDurability",
                filters=(("property__name", BARRIER_DURABILITY_PROPERTY_NAME),),
                absent_detail=(
                    f"No durability row for the {BARRIER_DURABILITY_PROPERTY_NAME} property."
                ),
            ),
        ),
        ContentDependency(
            key="default-durability",
            label="Default durability for a thing with none of its own",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services/thing_damage.py default_durability()",
            consequence=(
                "A strike at a door, a vase or any other thing that holds no durable property "
                "raises a configuration error, because nothing says how tough it is: nothing "
                "is unbreakable, so the thing takes the default row's level."
            ),
            probe=FilteredRowProbe(
                label="PropertyDurability",
                filters=(
                    ("property__name", DEFAULT_DURABILITY_PROPERTY_NAME),
                    ("default_level__isnull", False),
                ),
                absent_detail=(
                    f"No {DEFAULT_DURABILITY_PROPERTY_NAME} property with a durability row "
                    "and a default level."
                ),
            ),
        ),
        ContentDependency(
            key="critical-outcome-tier",
            label="A Critical Success outcome tier",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services/defenselessness.py landed_as_critical()",
            consequence=(
                "A blow that needs no attack roll at a target who cannot defend herself "
                "raises a configuration error, because no outcome tier at the critical level "
                "exists to land it as."
            ),
            probe=FilteredRowProbe(
                label="CheckOutcome",
                filters=(("success_level__gte", CRITICAL_SUCCESS_TIER_MIN_LEVEL),),
                absent_detail="No check outcome at the critical success level or above.",
            ),
        ),
        ContentDependency(
            key="success-outcome-tier",
            label="A Success outcome tier",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services/defenselessness.py landed_as_hit()",
            consequence=(
                "A missile at point blank, or an NPC's missile at point blank, at a target who "
                "can still defend raises a configuration error, because no outcome tier at the "
                "success level exists to land it as an ordinary hit."
            ),
            probe=FilteredRowProbe(
                label="CheckOutcome",
                filters=(("success_level__gte", SUCCESS_TIER_MIN_LEVEL),),
                absent_detail="No check outcome at the success level or above.",
            ),
        ),
        # --- RoomFeatureKind, Property, KudosSourceCategory, Ritual ---------------------
        ContentDependency(
            key="sanctum-room-feature-kind",
            label="Sanctum room feature kind",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/sanctum_install.py:301 perform_sanctification()",
            consequence=(
                "Performing a sanctification ceremony crashes with "
                "RoomFeatureKind.DoesNotExist instead of installing the Sanctum room "
                "feature."
            ),
            probe=NamedRowsProbe(label="RoomFeatureKind", names=(SANCTUM_KIND_NAME,)),
        ),
        ContentDependency(
            key="aerial-property",
            label="Aerial property",
            tier=DependencyTier.REQUIRED,
            consumer="world/areas/positioning/services.py:919 _aerial_property()",
            consequence=(
                "Marking or clearing a flying character's aerial state crashes with "
                "Property.DoesNotExist instead of updating their position."
            ),
            probe=NamedRowsProbe(label="Property", names=(AERIAL_PROPERTY_NAME,)),
        ),
        ContentDependency(
            key="social-engagement-kudos-category",
            label="Social Engagement kudos category",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/scenes/action_services.py:193 _get_social_engagement_category(); "
                "world/progression/services/engagement.py:75 "
                "grant_social_engagement_kudos() - literal, no constant"
            ),
            consequence=(
                "Recording engagement kudos during a scene raises "
                "KudosSourceCategory.DoesNotExist and crashes the action; the weekly "
                "social-engagement kudos grant job logs a warning and silently "
                "grants nothing to anyone."
            ),
            probe=NamedRowsProbe(label="KudosSourceCategory", names=("social_engagement",)),
        ),
        ContentDependency(
            key="accept-soul-tether-ritual",
            label="Accept Soul Tether ritual",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/soul_tether.py:218 accept_soul_tether() - "
                "literal, no constant"
            ),
            consequence=(
                "Forming a Soul Tether raises Ritual.DoesNotExist mid-transaction "
                "and the bond formation crashes."
            ),
            probe=NamedRowsProbe(label="Ritual", names=("accept_soul_tether",)),
        ),
        # --- CapabilityType --------------------------------------------------------------
        ContentDependency(
            key="movement-capability-type",
            label="Movement, limb use, speech, sight and hearing capability types",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/areas/positioning/services.py _can_move() and baseline_flight_level(); "
                "actions/definitions/communication.py, movement.py, currency.py, "
                "perception.py needs=(HasCapability(...),)"
            ),
            consequence=(
                "Checking whether a character can move raises "
                "CapabilityType.DoesNotExist and crashes movement resolution - "
                "documented in the call site itself as a fatal configuration error "
                "by design. A flier with no flying source of her own (an NPC flier, or "
                "a character who took flight by an effect) flies at this row's innate "
                "level, so without it a flier's crossing of any aerial edge raises the "
                "same error. Without the speech, limb use, sight and hearing rows no "
                "condition can lower them, so a gag, a bound hand, blindness and "
                "deafness have no effect."
            ),
            probe=NamedRowsProbe(
                label="CapabilityType",
                names=(
                    FoundationalCapability.MOVEMENT,
                    FoundationalCapability.LIMB_USE,
                    FoundationalCapability.SPEECH,
                    FoundationalCapability.SIGHT,
                    FoundationalCapability.HEARING,
                ),
            ),
        ),
        ContentDependency(
            key="sight-capability-types",
            label="Sight capability types",
            tier=DependencyTier.REQUIRED,
            consumer="world/conditions/sight.py sight_values()",
            consequence=(
                "Every magical sight reads as 0: a sight technique casts and its condition "
                "lands, but no look or study reads an aura, a scar, a perk, a disguise or a "
                "hidden condition with it, and an aura veil hides nothing."
            ),
            probe=NamedRowsProbe(label="CapabilityType", names=tuple(SIGHT_CAPABILITY_NAMES)),
        ),
        # --- ModifierTarget: required (no numeric fallback) ------------------------------
        ContentDependency(
            key="fashion-presentation-modifier-target",
            label="Fashion Presentation modifier target",
            tier=DependencyTier.REQUIRED,
            consumer="world/items/constants.py:301 get_fashion_modifier_target()",
            consequence=(
                "Computing a fashion presentation modifier crashes with "
                "ModifierTarget.DoesNotExist - documented in the call site itself "
                "as a loud configuration error, not a silent fallback."
            ),
            probe=NamedRowsProbe(
                label="ModifierTarget", names=(FASHION_PRESENTATION_MODIFIER_TARGET_NAME,)
            ),
        ),
        # --- ModifierTarget: required, but guarded - a shipped feature goes silently
        # inert rather than crashing. Each is a real bonus/penalty term a character
        # should feel; absent the row, that term silently reads as 0/random instead
        # of raising, so a staff member reading the panel needs the consequence
        # string (not the tier) to know "no traceback, just missing" from "crash."
        ContentDependency(
            key="armor-soak-modifier-target",
            label="Armor Soak modifier target",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services.py:11565 _resonant_armor_soak()",
            consequence=(
                "Armor soak from resonant/magical modifiers silently falls back to "
                "0 soak for every character - no traceback, the bonus just never "
                "applies."
            ),
            probe=NamedRowsProbe(label="ModifierTarget", names=(ARMOR_SOAK_TARGET_NAME,)),
        ),
        ContentDependency(
            key="consider-bias-direction-modifier-target",
            label="Consider bias-direction modifier target",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/consider.py:128 bias_direction()",
            consequence=(
                "The consider check's optimism/pessimism skew silently falls back "
                "to a random direction instead of the authored bias - no "
                "traceback, just a worse read every time."
            ),
            probe=NamedRowsProbe(label="ModifierTarget", names=("consider_bias_direction",)),
        ),
        # --- Compound-filter probes: name alone would be a false green -------------------
        ContentDependency(
            key="travel-speed-modifier-target",
            label="Travel Speed modifier target",
            tier=DependencyTier.REQUIRED,
            consumer="world/travel/services.py:138 compute_travel_time()",
            consequence=(
                "Per-character travel speed modifiers (weather, magic) silently "
                "fall back to 0 - no traceback, travel just never gets that "
                "adjustment."
            ),
            probe=FilteredRowProbe(
                label="ModifierTarget",
                filters=(("name", "travel_speed"), ("category__name", "travel")),
                absent_detail="No ModifierTarget 'travel_speed' row under category 'travel'.",
            ),
        ),
        ContentDependency(
            key="gossip-check-type",
            label="Gossip check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/secrets/gossip.py:88 _gossip_check_type()",
            consequence=(
                "Planting, seeking, or suppressing gossip crashes with "
                "CheckType.DoesNotExist instead of rolling the Gossip check."
            ),
            probe=FilteredRowProbe(
                label="CheckType",
                filters=(("name", GOSSIP_CHECK_TYPE_NAME), ("category__name", "Social")),
                absent_detail=(
                    f"No CheckType {GOSSIP_CHECK_TYPE_NAME!r} row under category 'Social'."
                ),
            ),
        ),
        ContentDependency(
            key="gossip-specialization",
            label="Gossip specialization",
            tier=DependencyTier.REQUIRED,
            consumer="world/secrets/gossip.py:94 _gossip_specialization()",
            consequence=(
                "Every Gossip skill-gate check (can this character even attempt "
                "gossip actions) crashes with Specialization.DoesNotExist."
            ),
            probe=FilteredRowProbe(
                label="Specialization",
                filters=(("name", "Gossip"), ("parent_skill__name", "Persuasion")),
                absent_detail=("No Specialization 'Gossip' row under skill trait 'Persuasion'."),
            ),
        ),
        ContentDependency(
            key="willpower-stat-trait",
            label="Willpower stat trait",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/anima.py provision_player_anima_ritual()",
            consequence=(
                "Provisioning a player's anima ritual logs a warning and skips "
                "ritual creation entirely for that character when no explicit stat "
                "was chosen at CG."
            ),
            probe=FilteredRowProbe(
                label="Trait",
                filters=(("name", "willpower"), ("trait_type", TraitType.STAT)),
                absent_detail="No Trait 'willpower' row with trait_type=STAT.",
            ),
        ),
        ContentDependency(
            key="antagonism-social-consent-category",
            label="All Antagonism social consent category",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/secrets/services.py accusation_permitted() and "
                "world/societies/standing_services.py _consent_blocks_disfavor() - both "
                "read ANTAGONISM_CATEGORY_KEY (world/consent/constants.py). Looked up by "
                "`key`, not `name` (NaturalKeyConfig.fields = ['key']), so a name-only "
                "probe would check the wrong column"
            ),
            consequence=(
                "The antagonism-consent gate silently allows every accusation, frame job "
                "and declared disfavor, even against a tenure that has not opened itself to "
                "antagonism - the safety gate never applies."
            ),
            probe=FilteredRowProbe(
                label="SocialConsentCategory",
                # key__iexact: natural-key text components match case-insensitively
                # (core/natural_keys.py) - an exact filter here would be a false RED
                # for a row the game's own get_by_natural_key() resolves fine.
                filters=(("key__iexact", "antagonism"),),
                absent_detail="No SocialConsentCategory row with key='antagonism'.",
            ),
        ),
        ContentDependency(
            key="makeover-social-consent-category",
            label="Makeovers & Styling consent category",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/items/services/usage.py makeover_outcome() - literal key, no "
                "constant. Looked up by `key`, not `name`."
            ),
            consequence=(
                "Every makeover of another player's character is refused and nobody can "
                "be asked or opt a stylist in: the row is the setting (#4187). Create it "
                "with key='makeover', default mode Ask me, and 'asks before acting' on; "
                "the seed makes the same row on an empty database."
            ),
            probe=FilteredRowProbe(
                label="SocialConsentCategory",
                filters=(("key__iexact", "makeover"),),
                absent_detail="No SocialConsentCategory row with key='makeover'.",
            ),
        ),
        ContentDependency(
            key="taunt-social-consent-category",
            label="Taunting consent category",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/seeds/consent.py _TEMPLATE_CATEGORY_MAP - the Taunt social action is "
                "tagged with it. Looked up by `key`, not `name`."
            ),
            consequence=(
                "A player cannot close Taunting, and the Taunt action is gated only by the "
                "master switch. Create it with key='taunt' under All Antagonism and tag the "
                "Taunt action with it; the seed makes the same row on an empty database."
            ),
            probe=FilteredRowProbe(
                label="SocialConsentCategory",
                filters=(("key__iexact", "taunt"),),
                absent_detail="No SocialConsentCategory row with key='taunt'.",
            ),
        ),
        # --- CustomProbe: composite invariants a name/existence probe can't express ------
        ContentDependency(
            key="path-gift-starter-pools",
            label="Path starter technique pools",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/cg_catalog.py get_technique_options()",
            consequence=(
                "The path offers nothing a new character can take for this gift, so no "
                "tradition can offer the gift on this path: a tradition's own techniques "
                "are offered only on the paths whose list holds them (see Gifts with "
                "nothing to take at character creation)."
            ),
            probe=CustomProbe(fn=_probe_path_gift_starter_pools),
        ),
        ContentDependency(
            key="tradition-techniques-on-a-path",
            label="Tradition techniques on no Path",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/cg_catalog.py get_technique_options()",
            consequence=(
                "The technique is offered nowhere: not at character creation, not in "
                "Academy training, not on a Path crossing. A tradition's list only says "
                "who may take a technique; a Path's list says where it is offered."
            ),
            probe=CustomProbe(fn=_probe_tradition_techniques_on_a_path),
        ),
        ContentDependency(
            key="cg-gift-pools-takeable",
            label="Gifts with nothing to take at character creation",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/cg_catalog.py get_gift_options()",
            consequence=(
                "The gift is never offered at character creation on that path, under "
                "any tradition. When a tradition and path offer no gift at all, it blocks "
                "every new character who picks them at the Gift stage."
            ),
            probe=CustomProbe(fn=_probe_cg_gift_pools_takeable),
        ),
        ContentDependency(
            key="beginnings-have-a-route",
            label="Beginnings with no Upbringing",
            tier=DependencyTier.REQUIRED,
            consumer="world/character_creation/validators.py get_lineage_errors()",
            consequence=(
                "The Beginnings is listed in character creation marked Not Yet "
                "Implemented, and a draft that picks it cannot finish the Lineage stage."
            ),
            probe=CustomProbe(fn=_probe_beginnings_have_a_route),
            admin_model="OriginTemplate",
        ),
        ContentDependency(
            key="cg-techniques-cast-effect",
            label="Techniques with no cast effect",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/technique_effects.py technique_is_underspecified()",
            consequence=(
                "The technique can be taken and cast, and the cast changes nothing: no "
                "condition, no damage, no treatment. The player's sheet calls its "
                "effects not yet catalogued."
            ),
            probe=CustomProbe(fn=_probe_cg_techniques_have_cast_effect),
        ),
        ContentDependency(
            key="audere-majora-thresholds",
            label="Audere Majora tier-crossing thresholds",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/audere_majora.py:679 (tier-crossing offer)",
            consequence=(
                "A character who reaches a boundary level (5, 10, 15, or 20) with "
                "no authored threshold row for it never receives the Audere Majora "
                "crossing offer - the corruption path silently stops advancing."
            ),
            probe=CustomProbe(fn=_probe_audere_majora_thresholds),
            admin_model="AudereMajoraThreshold",
        ),
        ContentDependency(
            key="spectacle-reaction-lines",
            label="Spectacle reaction lines",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/spectacle.py _flavour_line() (GM-less display narration)",
            consequence=(
                "An earned display in a scene with no GM shakes the witnesses and posts "
                "the credit line, but a reaction (shaken, faltering, broken, heartened) "
                "with no generic authored line gets no flavour."
            ),
            probe=CustomProbe(fn=_probe_spectacle_reaction_lines),
            admin_model="SpectacleReactionLine",
        ),
        ContentDependency(
            key="reputation-reason-lines",
            label="Organization reputation reason lines",
            tier=DependencyTier.REQUIRED,
            consumer="world/societies/reputation_reasons.py reason_line() (Organizations card)",
            consequence=(
                "A player whose standing with an organization moved sees the tier and a "
                "bracketed placeholder where the reason should read, and the tier-change "
                "message carries the same placeholder."
            ),
            probe=CustomProbe(fn=_probe_reputation_reason_lines),
            admin_model="OrganizationReputationReasonLine",
        ),
        ContentDependency(
            key="path-major-gift-ultimates",
            label="Ultimates for every Path and major gift",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/ultimates.py _owned_pools() (Audere reveal)",
            consequence=(
                "A character on that Path holding that major gift breaks through in Audere "
                "and is shown nothing: the surge applies with no reveal."
            ),
            probe=CustomProbe(fn=_probe_path_major_gift_ultimates),
            admin_model="PathGiftGrant",
        ),
        ContentDependency(
            key="ultimates-have-action-template",
            label="Ultimates with no action template",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/technique_builder.py (use_technique cast pipeline)",
            consequence=(
                "An ultimate with no action_template can be revealed through Audere and "
                "readied by the player, then has nothing to resolve a cast against - it "
                "is pickable and never castable."
            ),
            probe=CustomProbe(fn=_probe_ultimates_have_action_template),
            admin_model="Technique",
        ),
        ContentDependency(
            key="npc-resist-checks",
            label="Resist checks for NPC-started actions",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/scenes/action_services.py _resolve_action_against_persona (flipped roll)"
            ),
            consequence=(
                "An NPC cannot use this action on a player character; the action is not "
                "offered to whoever plays an NPC. A template with no consent category is "
                "blocked the same way, so romance cannot slip through as resist-only."
            ),
            probe=CustomProbe(fn=_probe_npc_resist_checks),
            admin_model="ActionTemplate",
        ),
        ContentDependency(
            key="soulfray-condition",
            label="Soulfray condition set on the Soulfray configuration",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/soulfray.py soulfray_condition_id(), "
                "_handle_soulfray_accumulation(), get_soulfray_warning(); "
                "world/magic/audere.py; world/magic/services/anima.py"
            ),
            consequence=(
                "Soulfray cannot be found: no cast accrues Soulfray (the first cast "
                "that takes her below 0 anima raises ConditionTemplate.DoesNotExist), "
                "the non-lethal cap and the safety checkpoint's death warning see no "
                "stages, Audere never sees a Soulfray stage, and the Soulfray Stage "
                "Builder lists nothing."
            ),
            probe=CustomProbe(fn=_probe_soulfray_condition_set),
            admin_model="SoulfrayConfig",
        ),
        ContentDependency(
            key="poise-target-scoped-to-composure",
            label="A modifier target scoped to the Composure check (Poise)",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/checks/services.py compute_resist_increment() and every Composure "
                "roll (collect_check_modifiers)"
            ),
            consequence=(
                "A card or item that grants poise has nothing to attach to, or attaches to "
                "a target no Composure roll reads: its holder is no harder to sway and no "
                "better at shaking off a condition."
            ),
            probe=CustomProbe(fn=_probe_poise_target),
            admin_model="ModifierTarget",
        ),
        ContentDependency(
            key="drift-focus-check-type",
            label="Focus check type set on the drift configuration",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/drift.py check_resonance_focus()",
            consequence=(
                "A character unsettled by an affinity other than her main one has no "
                "check to roll to keep her focus, so the contest cannot resolve."
            ),
            probe=CustomProbe(fn=_probe_drift_focus_check_type),
            admin_model="DriftConfig",
        ),
        ContentDependency(
            key="drift-conflict-condition",
            label="Conflict condition set on the drift configuration",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/drift.py check_resonance_focus()",
            consequence=(
                "A failed focus roll has no condition to apply, so being unsettled "
                "never costs the character anything."
            ),
            probe=CustomProbe(fn=_probe_drift_conflict_condition),
            admin_model="DriftConfig",
        ),
        ContentDependency(
            key="drift-conflict-condition-self-shakeable",
            label="Drift conflict condition can be shaken off by the character",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/drift.py check_resonance_focus()",
            consequence=(
                "A character who fails to keep her focus cannot shake the conflict "
                "off herself with breakfree; only staff can lift it."
            ),
            probe=CustomProbe(fn=_probe_drift_conflict_condition_self_shakeable),
            admin_model="DriftConfig",
        ),
        ContentDependency(
            key="drift-conflict-condition-check-modifier",
            label="Drift conflict condition carries a check modifier",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/drift.py check_resonance_focus()",
            consequence=(
                "A failed focus roll applies the conflict condition, and the condition "
                "changes no roll, so losing focus costs the character nothing."
            ),
            probe=CustomProbe(fn=_probe_drift_conflict_condition_check_modifier),
            admin_model="DriftConfig",
        ),
        ContentDependency(
            key="compulsion-condition",
            label="Compulsion condition set on the corruption configuration",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/impulses.py refresh_impulses()",
            consequence=(
                "A character at the Compulsion stage is shown the pull and nothing is laid "
                "on them, so carrying corruption never costs their rolls anything."
            ),
            probe=CustomProbe(fn=_probe_compulsion_condition),
            admin_model="CorruptionConfig",
        ),
        ContentDependency(
            key="compulsion-condition-scene-duration",
            label="Compulsion condition lasts the scene",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/impulses.py refresh_impulses()",
            consequence=(
                "The Compulsion does not end when the scene does: it outlasts it, or it "
                "runs out before the scene is over."
            ),
            probe=CustomProbe(fn=_probe_compulsion_condition_scene_duration),
            admin_model="CorruptionConfig",
        ),
        ContentDependency(
            key="compulsion-condition-check-modifier",
            label="Compulsion condition carries a check modifier",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/impulses.py refresh_impulses()",
            consequence=(
                "The Compulsion is laid on a character and changes no roll, so giving in "
                "to it never matters."
            ),
            probe=CustomProbe(fn=_probe_compulsion_condition_check_modifier),
            admin_model="CorruptionConfig",
        ),
        ContentDependency(
            key="soulfray-stage-pools",
            label="Soulfray stage consequence pools",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/soulfray.py _fire_stage_consequence_pool()",
            consequence=(
                "A caster who reaches the stage gains severity and nothing happens: there "
                "is nothing for the resilience roll to draw."
            ),
            probe=CustomProbe(fn=_probe_soulfray_stage_pools),
        ),
        ContentDependency(
            key="soulfray-death-risk",
            label="Some Soulfray stage can kill",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/soulfray.py nonlethal_severity_ceiling(), "
                "get_soulfray_warning()"
            ),
            consequence=(
                "Soulfray never kills. Non-lethal casts are never capped, the safety "
                "checkpoint never warns of death, and Audere's death deferral has nothing "
                "to defer."
            ),
            probe=CustomProbe(fn=_probe_soulfray_death_risk),
        ),
        ContentDependency(
            key="drift-correction-config",
            label="Drift correction rite, check and outcome shares",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/drift_correction.py rite_is_ready(), perform_settling_rite()"
            ),
            consequence=(
                "A deed still opens a chance to atone and tells the player, but telnet "
                "aura, the web dialog and the rite of settling say 'not set up yet' while "
                "the rite, the check type or any outcome tier's share is missing; nothing is "
                "consumed or settled until staff author them."
            ),
            probe=CustomProbe(fn=_probe_drift_correction_config),
            admin_model="DriftCorrectionConfig",
        ),
        ContentDependency(
            key="sineating-config",
            label="Sineating check and outcome awards",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/sineating.py sineating_is_ready(), perform_sineating()"
            ),
            consequence=(
                "A Sinner can still ask by pose, but a Sineater's ritual says 'Sineating has "
                "not been set up yet' while the check type or any outcome tier's award is "
                "missing; no corruption moves and nothing is earned until staff author them."
            ),
            probe=CustomProbe(fn=_probe_sineating_config),
            admin_model="SoulTetherConfig",
        ),
        ContentDependency(
            key="resonance-bonus-check",
            label="The resonance bonus check type",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/services/resonance_checks.py _roll_bonus_check(), "
                "ResonanceGainConfig.bonus_check_type"
            ),
            consequence=(
                "Players' earned resonance pays its plain amount, every thread pull is "
                "worth full strength and every imbue gives one thread point for each "
                "resonance point: a trained villain, hero or mirror gains, pulls and imbues "
                "no better than an untrained one, until staff set the check type."
            ),
            probe=CustomProbe(fn=_probe_resonance_bonus_check),
            admin_model="ResonanceGainConfig",
        ),
        ContentDependency(
            key="resonance-check-awards",
            label="A resonance check award for every outcome tier",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/resonance_checks.py _award_for()",
            consequence=(
                "A bonus check that lands on an outcome tier with no award adds nothing to "
                "the player's gain or imbue and leaves their pull at full strength, so a good "
                "or bad roll at that tier changes nothing."
            ),
            probe=CustomProbe(fn=_probe_resonance_check_awards),
            admin_model="ResonanceCheckAward",
        ),
        ContentDependency(
            key="lesson-outcome-awards",
            label="A lesson outcome award for every outcome tier",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/lesson_bonus.py award_lesson_bonus()",
            consequence=(
                "A weaving lesson or a taught Gift unlock whose roll lands on an outcome tier "
                "with no award gives no development points, so a good or bad roll at that tier "
                "changes nothing. The XP price is the same either way."
            ),
            probe=CustomProbe(fn=_probe_lesson_outcome_awards),
            admin_model="LessonOutcomeAward",
        ),
        ContentDependency(
            key="affinity-skills",
            label="An active skill linked to every affinity",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/resonance_checks.py affinity_skill_terms()",
            consequence=(
                "The skill linked to each affinity adds nothing to the bonus check for an "
                "affinity with no active skill linked, so training the skill does not make "
                "that affinity's gains or pulls any stronger."
            ),
            probe=CustomProbe(fn=_probe_affinity_skills),
            admin_model="Affinity",
        ),
        ContentDependency(
            key="resonance-gain-source-stats",
            label="A bonus check stat for each kind of gain with no roll of its own",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/resonance_checks.py _source_stat()",
            consequence=(
                "A gain that comes from no roll of the player's (an endorsement, a mission "
                "reward, a kindled deed with no check) rolls the bonus check type's own stat "
                "instead of the stat staff meant for that kind of gain."
            ),
            probe=CustomProbe(fn=_probe_resonance_gain_source_stats),
            admin_model="ResonanceGainSourceStat",
        ),
        ContentDependency(
            key="weekly-mark-returns",
            label="The weekly table of mark returns",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/marking.py weekly_percent_paid()",
            consequence=(
                "With no rows, a character's marks are never reduced within a week: the "
                "tenth mark of the week pays as much as the first, so marking every act "
                "is the best way to earn."
            ),
            probe=AnyRowProbe(label="WeeklyMarkReturn"),
        ),
        ContentDependency(
            key="affinity-gain-fatigue",
            label="A gain fatigue above 0 on every affinity",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/gain_fatigue.py charge_gain_fatigue()",
            consequence=(
                "A gain in an affinity with no fatigue set costs the person who pays for it "
                "nothing, so a character can be marked, endorsed or tagged in that "
                "affinity as often as anyone likes without ever growing weary."
            ),
            probe=CustomProbe(fn=_probe_affinity_gain_fatigue),
            admin_model="Affinity",
        ),
        ContentDependency(
            key="affinity-claim-verbs",
            label="A claim verb on every affinity",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/marking.py _paid_line()",
            consequence=(
                "The private line a player reads after marking an act in an affinity with no "
                "verb starts at 'Your resonance grows' and leaves out the opening sentence "
                "such as 'You gloat.'"
            ),
            probe=CustomProbe(fn=_probe_affinity_claim_verbs),
            admin_model="Affinity",
        ),
        ContentDependency(
            key="kindled-deed-awards",
            label="A kindled deed award for every success tier",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/kindling.py award_kindled_deeds()",
            consequence=(
                "An act that lands on a success tier with no award is never recorded, so "
                "the player's list of acts to mark stays empty for it and nothing it did "
                "can be marked."
            ),
            probe=CustomProbe(fn=_probe_kindled_deed_awards),
            admin_model="KindlingConfig",
        ),
        ContentDependency(
            key="kindled-strength-tier",
            label="A kindled strength that earns something",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/kindling.py award_kindled_deeds()",
            consequence=(
                "With no strength row that earns a share of the award, every mark pays "
                "only the 1 point minimum, so a mark cannot reward a good roll, and no "
                "situation can suggest a resonance for an act."
            ),
            probe=FilteredRowProbe(
                label="KindledStrengthTier",
                filters=(("earn_percent__gt", 0),),
                absent_detail="No kindled strength tier earns a share above 0 percent.",
            ),
            admin_model="KindlingConfig",
        ),
        ContentDependency(
            key="affinity-conversion-pairs",
            label="A conversion rate for every pair of affinities",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/conversion.py conversion_pair(), read by "
                "world/magic/services/drift_correction.py when a deed is disowned or embraced"
            ),
            consequence=(
                "Disowning a deed between a pair with no rate converts nothing, and the "
                "rite tells the player no conversion has been set. Embracing a deed across "
                "such a pair pays the deed's plain amount, with no rise or fall for the "
                "direction."
            ),
            probe=CustomProbe(fn=_probe_affinity_conversion_pairs),
            admin_model="AffinityInteraction",
        ),
        ContentDependency(
            key="thread-resonance-ritual",
            label="Thread retune ritual",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/thread_resonance.py thread_resonance_ritual(), "
                "change_thread_resonance()"
            ),
            consequence=(
                "No ritual changes a thread's resonance: the Spellbook's Retune thread "
                "button has no rite to perform and telnet has no rite to name, so no player "
                "can move a thread to another resonance until staff make the SERVICE "
                "ritual on the Ritual admin page, choosing the retune service, with its "
                "offering requirements."
            ),
            probe=CustomProbe(fn=_probe_thread_resonance_ritual),
            admin_model="Ritual",
        ),
        ContentDependency(
            key="thread-resonance-ritual-single",
            label="Only one thread retune ritual",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/services/thread_resonance.py thread_resonance_ritual() "
                "(lowest pk wins)"
            ),
            consequence=(
                "Telnet can perform any ritual with the retune service path, but the "
                "Spellbook's Retune thread button only ever offers the first one, with that "
                "one's offering; a second row is reachable by name only."
            ),
            probe=CustomProbe(fn=_probe_single_thread_resonance_ritual),
            admin_model="Ritual",
        ),
        ContentDependency(
            key="thread-resonance-ritual-web-payable",
            label="Thread retune ritual payable on the web",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/views.py ThreadViewSet.resonance_options, "
                "frontend ThreadResonanceDialog (target-resonance offerings only)"
            ),
            consequence=(
                "The Spellbook's Retune thread button pays only target-resonance offerings; "
                "a retune rite with an item-template or touchstone component is refused on "
                "every web retune and can be performed from telnet only."
            ),
            probe=CustomProbe(fn=_probe_thread_resonance_ritual_web_payable),
            admin_model="Ritual",
        ),
        ContentDependency(
            key="stakes-escalation-curves",
            label="Stakes escalation curves",
            tier=DependencyTier.REQUIRED,
            consumer=("world/combat/escalation.py (suggested_curve, _stakes_intensity_step_bonus)"),
            consequence=(
                "A high-stakes fight with no authored curve for its stakes level "
                "never climbs unless its GM picks a curve."
            ),
            probe=CustomProbe(fn=_probe_escalation_curves),
            admin_model="StakesEscalationModifier",
        ),
        ContentDependency(
            key="encounter-outcome-mappings",
            label="Encounter outcome-tier mappings",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/beat_wiring.py:69 classify_battle_outcome()",
            consequence=(
                "An EncounterOutcome x RiskLevel pair with no authored "
                "EncounterOutcomeMapping row means the fight's outcome never "
                "resolves what it's grading: VICTORY/DEFEAT grade a story "
                "beat (concludes with the beat never resolved), FLED/ABANDONED "
                "grade a scenario ENCOUNTER option's route instead (#3565, "
                "concludes with the run left paused) - the error log names "
                "the pair, but nothing grades until a GM authors the missing "
                "row."
            ),
            probe=CustomProbe(fn=_probe_encounter_outcome_mappings),
            admin_model="EncounterOutcomeMapping",
        ),
        ContentDependency(
            key="battle-outcome-mappings",
            label="Battle outcome-tier mappings",
            tier=DependencyTier.REQUIRED,
            consumer="world/battles/beat_wiring.py:31 classify_battle_conclusion_outcome()",
            consequence=(
                "A resolved BattleOutcome (any value except UNRESOLVED) with no "
                "authored BattleOutcomeMapping row means a battle linked to a "
                "story beat concludes and the beat never resolves - the error "
                "log names the outcome, but nothing grades the beat until a GM "
                "authors the missing row."
            ),
            probe=CustomProbe(fn=_probe_battle_outcome_mappings),
        ),
        ContentDependency(
            key="companion-defeat-pool",
            label="Companion defeat consequence pool",
            tier=DependencyTier.REQUIRED,
            consumer="world/companions/services.py:335 resolve_companion_defeat()",
            consequence=(
                "A companion defeated at EXTREME or LETHAL risk is silently "
                "unharmed: it never dies, never comes out savaged, and the "
                "stakes its owner acknowledged mean nothing."
            ),
            probe=CustomProbe(fn=_probe_companion_defeat_pool),
        ),
        ContentDependency(
            key="manifest-being-avatars",
            label="Manifestable beings have avatar sheets",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/effect_handlers.py manifest_bound_entity()",
            consequence=(
                "A technique that manifests a being with no avatar sheet has nobody "
                "to arrive: the cast silently manifests nothing."
            ),
            probe=CustomProbe(fn=_probe_manifest_beings_have_avatars),
        ),
        ContentDependency(
            key="resonance-colours",
            label="Resonances have a colour picked",
            tier=DependencyTier.TUNING,
            consumer="frontend/src/magic/components/AuraSwirl.tsx: creation, the sheet and a look",
            consequence=(
                "A resonance still on the default grey is drawn grey in the aura swirl "
                "and on its creation card, so it cannot be told from another grey one."
            ),
            probe=CustomProbe(fn=_probe_resonances_have_a_colour),
            admin_model="Resonance",
        ),
        ContentDependency(
            key="glimpse-memory-cards",
            label="A blackout and no memory of the Glimpse each have a card",
            tier=DependencyTier.REQUIRED,
            consumer="world/character_creation/offers.py _opener_satisfied()",
            consequence=(
                "A character who blacked out, or has no memory of their Glimpse, is made "
                "with no card marking it, so a GM cannot find them to run the story that "
                "settles it."
            ),
            probe=CustomProbe(fn=_probe_glimpse_memory_cards),
            # A line is added on its card's own page, the Distinction Builder.
            admin_model="Distinction",
        ),
        ContentDependency(
            key="manifest-archetype-abilities",
            label="Manifestable companion archetypes have abilities",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/effect_handlers.py manifest_bound_entity()",
            consequence=(
                "A technique that manifests an archetype with no abilities brings a "
                "companion that arrives and never acts."
            ),
            probe=CustomProbe(fn=_probe_manifest_archetypes_have_abilities),
        ),
        ContentDependency(
            key="manifest-being-threat-pools",
            label="Manifestable beings have a threat pool",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/effect_handlers.py manifest_bound_entity()",
            consequence=(
                "A technique that manifests a being with no threat pool brings an ally "
                "that arrives and never acts, so the arrival does not turn the fight."
            ),
            probe=CustomProbe(fn=_probe_manifest_beings_have_threat_pools),
        ),
        ContentDependency(
            key="manifest-tier-templates",
            label="Manifestable being tiers have opponent tier templates",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/effect_handlers.py manifest_bound_entity()",
            consequence=(
                "A being manifested at a tier with no OpponentTierTemplate row makes "
                "the opponent auto-scaling raise: the cast errors mid-combat and the "
                "whole round rolls back for every participant until the row exists."
            ),
            probe=CustomProbe(fn=_probe_manifest_tiers_have_templates),
        ),
        ContentDependency(
            key="capability-power-bridges",
            label="Capability combat-power bridges",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "web.admin.tuning.capability_power_analytics.build_capability_power_panel "
                "(Capabilities tuning panel)"
            ),
            consequence=(
                "Capabilities with no authored combat-power bridge silently fall "
                "into the zero bucket on the Capabilities tuning panel - they "
                "still function in play, but the shipped combat-power analytics "
                "feature reports nothing measurable for them, with no traceback."
            ),
            probe=CustomProbe(fn=_probe_capability_bridges),
        ),
        # --- TUNING tier: singleton config tables (dormant-by-design, not yet set) -------
        ContentDependency(
            key="surge-tuning",
            label="Rolled surge tuning",
            tier=DependencyTier.TUNING,
            consumer="world/combat/surge_rolls.py surge_tuning_for(), apply_rolled_surge()",
            consequence=(
                "A taunt, a rally or a hurt bonded ally with no tuning row raises nobody's "
                "intensity, and a band set where a better roll gives less than a worse one "
                "pays a better roll less."
            ),
            probe=CustomProbe(fn=_probe_surge_tuning),
            admin_model="SurgeTuning",
        ),
        ContentDependency(
            key="audere-ultimate-copy",
            label="Audere reveal labels and lines",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/ultimates.py, world/vitals/services.py",
            consequence=(
                "Players see PLACEHOLDER text for the reveal categories, the reveal "
                "framing line and the deferred-death line."
            ),
            probe=CustomProbe(fn=_probe_audere_ultimate_copy),
            admin_model="AudereThreshold",
        ),
        ContentDependency(
            key="audere-offer-copy",
            label="Audere and crossing offer dialog copy",
            tier=DependencyTier.TUNING,
            consumer=(
                "frontend/src/magic/components/AudereOfferDialog.tsx, "
                "AudereOfferGate.tsx, AudereMajoraOfferDialog.tsx"
            ),
            consequence="Players see PLACEHOLDER headings on the Audere and crossing offers.",
            probe=CustomProbe(fn=_probe_audere_offer_copy),
            admin_model="AudereThreshold",
        ),
        ContentDependency(
            key="magic-activity-skills",
            label="Skills mapped to magical activities",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/magic_skills.py:32 activity_skill_terms()",
            consequence=(
                "A magical roll for an activity with no mapped skill (anima ritual, "
                "dispelling, sensing magic, ...) rolls its check type alone, with no "
                "skill added and no skill developed by it."
            ),
            probe=CustomProbe(fn=_probe_magic_activity_skills),
            admin_model="MagicActivitySkill",
        ),
        ContentDependency(
            key="casting-style-skills",
            label="Skill on each casting style in use",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/magic_skills.py _skill_for_path()",
            consequence=(
                "A technique cast in that style, with no skill of its own, adds no skill "
                "to its roll and develops none."
            ),
            probe=CustomProbe(fn=_probe_casting_style_skills),
            admin_model="TechniqueStyle",
        ),
        ContentDependency(
            key="path-stat-counts",
            label="Stats on each active Path",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/magic_skills.py path_stat_terms()",
            consequence=(
                "A character on a Path with no stat rolls the magic check with the "
                "technique's skill alone. A Path with fewer stats than its stage number "
                "rolls fewer than it should, and a Path with more rolls more."
            ),
            probe=CustomProbe(fn=_probe_path_stat_counts),
            admin_model="Path",
        ),
        ContentDependency(
            key="cards-on-a-statistic-or-skill",
            label="Cards that change a statistic or a skill",
            tier=DependencyTier.TUNING,
            consumer="world/mechanics/services.py trait_modifiers_for_sheet()",
            consequence=(
                "The card adds to every roll on that statistic or skill, whatever the roll "
                "is for. A card's bonus belongs on an aspect or on a kind of check. A "
                "lifelong flaw that lowers a statistic is the exception."
            ),
            probe=CustomProbe(fn=_probe_cards_on_a_statistic_or_skill),
            admin_model="Distinction",
        ),
        ContentDependency(
            key="schooling-magic-skill-floors",
            label="Schooling stances give magical training points",
            tier=DependencyTier.TUNING,
            consumer="world/character_creation/models.py CharacterDraft.magic_training_pool",
            consequence="Schooled characters get no training points to spend on Magic skills.",
            probe=CustomProbe(fn=_probe_schooling_training_points),
            admin_model="Distinction",
        ),
        ContentDependency(
            key="magic-skill-courses",
            label="Every Magic skill has an Academy course",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/effects.py:846 run_skill_course_offer()",
            consequence=(
                "Without a course, characters raise those skills only through a mentor who "
                "belongs to a Tradition that teaches them and holds a rating in them, unless "
                "a distinction lets them teach themselves."
            ),
            probe=CustomProbe(fn=_probe_magic_skill_courses),
            admin_model="SkillCourseOfferDetails",
        ),
        ContentDependency(
            key="anima-ritual-teacher",
            label="An NPC teaches the first anima ritual",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/anima_ritual_teaching.py teacher_for()",
            consequence=(
                "With no NPC placed, a new character creates the ritual on the sheet and no "
                "roll follows. An offer or outcome listed here breaks a rule of the lesson: "
                "it is free, it is open to everyone the sheet sends, and nothing it can do "
                "lasts."
            ),
            probe=CustomProbe(fn=_probe_anima_ritual_teacher),
            admin_model="AnimaRitualOfferDetails",
        ),
        ContentDependency(
            key="affinity-skills-taught",
            label="Heroism and Villainy are each taught by a Tradition",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/tradition_teaching.py tradition_teaches()",
            consequence=(
                "A skill that no Tradition teaches is offered to nobody in character creation, "
                "and no mentor or Academy trainer can teach it."
            ),
            probe=CustomProbe(fn=_probe_affinity_skills_are_taught),
            admin_model="Tradition",
        ),
        ContentDependency(
            key="governed-skills-taught",
            label="Every governed skill is taught by an active Tradition",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/tradition_teaching.py TeachingContext.teaches()",
            consequence=(
                "Nobody can train that skill with a mentor or take a course in it: no active "
                "Tradition teaches it, so every mentor is refused and no course can be authored."
            ),
            probe=CustomProbe(fn=_probe_governed_skills_are_taught),
            admin_model="Tradition",
        ),
        ContentDependency(
            key="courses-taught-by-their-tradition",
            label="Every Academy course is on a role whose Tradition teaches its skill",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/effects.py _refuse_closed_course()",
            consequence=(
                "Nobody can enroll in that course: the trainer refuses with a line saying the "
                "course is closed, and nothing is charged."
            ),
            probe=CustomProbe(fn=_probe_courses_taught_by_their_tradition),
            admin_model="SkillCourseOfferDetails",
        ),
        ContentDependency(
            key="path-suggestions-name-magic-skills",
            label="Path skill suggestions name no Magic skill",
            tier=DependencyTier.TUNING,
            consumer="world/skills/views.py:119 PathSkillSuggestionViewSet",
            consequence=(
                "The suggestion is dropped at creation and the Path's suggested points "
                "come up short."
            ),
            probe=CustomProbe(fn=_probe_path_suggestions_name_magic_skills),
            admin_model="Path",
        ),
        ContentDependency(
            key="check-types-weight-no-magic-skill",
            label="Check types weight no Magic skill",
            tier=DependencyTier.TUNING,
            consumer="world/checks/services.py perform_check() with magic skill extra_traits",
            consequence=(
                "A magical roll on that check type counts the Magic skill twice when the "
                "magic skill settings add it too. The same holds for the bonus resonance "
                "check (it adds the affinity's skill, in an imbue as in a gain) and the "
                "settling rite's check. A weaving or Gift lesson counts such a skill once, "
                "at the larger of the two weights, so a lesson roll is safe either way."
            ),
            probe=CustomProbe(fn=_probe_check_types_weight_no_magic_skill),
            admin_model="CheckType",
        ),
        ContentDependency(
            key="standoff-reaction-lines",
            label="Standoff reaction lines",
            tier=DependencyTier.TUNING,
            consumer="world/standoffs/services/reactions.py reaction_line_for()",
            consequence=(
                "Standoff presses and terms show only the plain outcome line; a "
                "critical roll gets no bigger authored reaction."
            ),
            probe=AnyRowProbe(label="StandoffReactionLine"),
        ),
        ContentDependency(
            key="modifier-size-fraction",
            label="Modifier size fractions (check lane)",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/checks/modifier_values.py load_value_table() (size fraction x level "
                "width, with ModifierValue rows as per-level overrides), read by "
                "world/conditions/services.py _check_modifier_for_target() (technique buffs), "
                "world/checks/services.py _equipment_check_contributions() (worn items, "
                "#4628) and _scene_check_contributions() (scene surroundings, #4638), and "
                "world/mechanics/services.py get_modifier_breakdown(value_lane=) "
                "(distinctions, #4638)"
            ),
            consequence=(
                "A sized technique buff or debuff, worn item, distinction effect or scene "
                "surroundings modifier keeps its flat authored check modifier instead of "
                "the value its level and size are worth, and a vow's size step adds nothing."
            ),
            probe=FilteredRowProbe(
                label="ModifierSizeFraction",
                filters=(("lane", "check"),),
                absent_detail="No check-lane ModifierSizeFraction rows exist.",
            ),
        ),
        ContentDependency(
            key="modifier-level-baseline",
            label="Modifier level baselines (check lane)",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/checks/modifier_values.py level_baseline() and level_width(): the "
                "check rank ladder (world/checks/slide.py load_ranks()), the value table "
                "admin and the tuning dashboard's modifier pile"
            ),
            consequence=(
                "A check cannot place anyone on the rank ladder and raises a configuration "
                "error instead of rolling; a level with no row raises when a roll reaches it, "
                "and a GM difficulty word with no rank at a level raises the same way."
            ),
            probe=CustomProbe(fn=_probe_check_level_baselines),
            admin_model="ModifierLevelBaseline",
        ),
        ContentDependency(
            key="pool-lane-baselines",
            label="Modifier level baselines (pool and cap lanes)",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/anima.py recompute_max_anima(), soul_tether.py "
                "_compute_per_scene_sineating_cap() and _compute_hollow_max(), gain.py "
                "outfit_daily_trickle_for_character(), gift_acquisition.py "
                "get_technique_cap_for_gift(), _compute_rescue_budget(), "
                "world/species/moon_provisioning.py _thread_tuning(), "
                "world/mechanics/services.py _facet_effect_bonus_total() and "
                "world/covenants/added_effects.py vow_effect_bonuses(), "
                "world/checks/levels.py damage_range(), healing_range() and value_at_level()"
            ),
            consequence=(
                "A level advance, a Sineating offer or rescue, the daily outfit trickle, a "
                "technique learned from a gift, a moon-bound character's battle form, a "
                "worn facet's effect bonus, a vow's added effect on a cast, a blow's damage "
                "or a healing cast raises a configuration error where a lane has no row at "
                "or below the level."
            ),
            probe=CustomProbe(fn=_probe_pool_lane_baselines),
            admin_model="ModifierLevelBaseline",
        ),
        ContentDependency(
            key="opponent-tier-toughness",
            label="Opponent tier templates (toughness offsets)",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/combat/services/damage_level.py tier_toughness_levels(), read by an "
                "opponent's toughness, world/combat/clash.py tier_difficulty_points() and "
                "world/npc_services/allegiance_outcomes.py _tier_difficulty_points()"
            ),
            consequence=(
                "A blow against an opponent of a tier with no template row raises a "
                "configuration error instead of landing; so does a clash or an allegiance "
                "break against it."
            ),
            probe=CustomProbe(fn=_probe_tier_toughness_rows),
            admin_model="OpponentTierTemplate",
        ),
        ContentDependency(
            key="effort-check-modifiers",
            label="Effort check modifiers",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/fatigue/services.py effort_check_modifier(), read by "
                "world/checks/services.py perform_check and compute_resist_increment() and by "
                "world/fatigue/action_pipeline.py"
            ),
            consequence=(
                "A check made at an effort level with no row raises a configuration error "
                "instead of rolling."
            ),
            probe=CustomProbe(fn=_probe_effort_modifier_rows),
            admin_model="EffortCheckModifier",
        ),
        ContentDependency(
            key="location-stat-bounds",
            label="Location stat bounds",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/locations/services.py stat_bounds(), read by every cascade-resolved "
                "stat value, and by the substance and restriction forms' own checks"
            ),
            consequence=(
                "Reading a room's stat (crime, lighting, comfort and the rest) with no bounds "
                "row for that stat raises a configuration error instead of returning a value."
            ),
            probe=CustomProbe(fn=_probe_stat_bound_rows),
            admin_model="LocationStatBound",
        ),
        ContentDependency(
            key="speech-following-bands",
            label="Speech following bands",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/species/language_services.py speech_band_for(), read for every "
                "listener of a say (#5350)"
            ),
            consequence=(
                "Partial hearing garbles nothing: a listener with any hearing at all follows "
                "speech in full until staff author the bands. Complete deafness still reads "
                '"..." because that reading is a rule, not a row.'
            ),
            probe=AnyRowProbe(label="SpeechFollowingBand"),
            admin_model="SpeechFollowingBand",
        ),
        ContentDependency(
            key="development-cost-config",
            label="Development cost config singleton",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/progression/models/dev_cost_config.py DevelopmentCostConfig."
                "get_singleton(), read by dp_cost_for_level() for every skill, "
                "specialization and thread development step (#5093)"
            ),
            consequence=(
                "Development costs run on the shipped curve (100 points at level 1, growing "
                "150 percent a level) until staff tune the row; the row is created from its "
                "defaults on first read."
            ),
            probe=AnyRowProbe(label="DevelopmentCostConfig"),
        ),
        ContentDependency(
            key="check-scale-config",
            label="Check scale config singleton",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/checks/scale_config.py CheckScaleConfig.get_singleton(), read by "
                "world/checks/services.py level_points() (#5093)"
            ),
            consequence=(
                "A character's level adds the shipped share of its level's baseline to every "
                "roll until staff tune the row; the row is created from its default on first "
                "read."
            ),
            probe=AnyRowProbe(label="CheckScaleConfig"),
        ),
        ContentDependency(
            key="level-tier",
            label="Level tiers",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/checks/modifier_values.py load_tier_table() and tier_bonus(), added "
                "in full to a character's level term, an NPC's opposition and every authored "
                "difficulty level, and to where each rank starts (#5093, #6080)"
            ),
            consequence=(
                "No level has a tier jump: reaching level 6 gives a character no more points "
                "than reaching level 5 did, and rank 6 costs no more to reach."
            ),
            probe=AnyRowProbe(label="LevelTier"),
        ),
        ContentDependency(
            key="modifier-taper",
            label="Modifier taper rows (check lane)",
            tier=DependencyTier.TUNING,
            consumer="world/checks/services.py collect_check_modifiers() load_taper_rules()",
            consequence=(
                "Piles of check modifiers are a plain sum: ten buffs add ten times one "
                "buff, with no light taper."
            ),
            probe=FilteredRowProbe(
                label="ModifierTaper",
                filters=(("lane", "check"),),
                absent_detail="No check-lane ModifierTaper rows exist.",
            ),
        ),
        ContentDependency(
            key="quality-tier-modifier-level",
            label="Quality tier modifier levels (item level rows)",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/checks/services.py collect_check_modifiers() EQUIPMENT block, via "
                "QualityTier.modifier_level"
            ),
            consequence=(
                "A worn item whose check modifier has a size resolves no level, so it keeps "
                "its flat authored check modifier instead of the value table's number."
            ),
            probe=FilteredRowProbe(
                label="QualityTier",
                filters=(("modifier_level__isnull", False),),
                absent_detail="No QualityTier has a modifier level.",
            ),
        ),
        ContentDependency(
            key="cast-power-level",
            label="Cast power to modifier level",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/services/condition_application.py apply_technique_conditions() "
                "via world/magic/services/modifier_sizing.py load_cast_level_table()"
            ),
            consequence=(
                "A sized technique buff resolves no level, so it keeps its condition's flat "
                "authored check modifier."
            ),
            probe=AnyRowProbe(label="CastPowerLevel"),
        ),
        ContentDependency(
            key="cast-outcome-level-shift",
            label="Cast outcome level shifts",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/modifier_sizing.py CastLevelTable.level_for()",
            consequence=(
                "A Critical Success cast applies its buff at the same level as a plain "
                "Success: the outcome no longer moves the buff's level."
            ),
            probe=AnyRowProbe(label="CastOutcomeLevelShift"),
        ),
        ContentDependency(
            key="capability-power-config",
            label="Capability power config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/capability_curve.py:31 get_capability_power_config()",
            consequence=(
                "Capability magnitude contributes nothing to the power curve - "
                "every capability-driven power calculation returns its unscaled "
                "base value."
            ),
            probe=AnyRowProbe(label="CapabilityPowerConfig"),
        ),
        ContentDependency(
            key="level-power-config",
            label="Level power config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/power_terms.py:87 get_level_power_config()",
            consequence=(
                "Character and technique level contribute zero bonus to magical "
                "power output - the level-scaling term of the power formula is "
                "silently disabled."
            ),
            probe=AnyRowProbe(label="LevelPowerConfig"),
        ),
        ContentDependency(
            key="aura-power-config",
            label="Aura power config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/power_terms.py:94 get_aura_power_config()",
            consequence=(
                "A caster's aura contributes zero bonus to magical power output - "
                "the aura-scaling term of the power formula is silently disabled."
            ),
            probe=AnyRowProbe(label="AuraPowerConfig"),
        ),
        ContentDependency(
            key="language-training-config",
            label="Language training config singleton",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/species/language_progression.py get_language_training_config() "
                "via actions/definitions/language.py TrainLanguageAction"
            ),
            consequence=(
                "Language training runs at the shipped default rates (15 dp with a "
                "teacher, 8 dp self-study) until staff save the singleton; the first "
                "training session creates it at those defaults."
            ),
            probe=AnyRowProbe(label="LanguageTrainingConfig"),
        ),
        ContentDependency(
            key="soulfray-config",
            label="Soulfray config singleton",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/services/anima.py apply_anima_ritual_outcome(); "
                "world/magic/services/techniques.py _get_social_safety_bonus()"
            ),
            consequence=(
                "Anima ritual outcomes cannot compute Soulfray severity "
                "accumulation or resilience checks - the ritual outcome silently "
                "omits the Soulfray term. The out-of-combat social safety control "
                "bonus also falls back to its field default (10) instead of a "
                "staff-tuned value."
            ),
            probe=AnyRowProbe(label="SoulfrayConfig"),
        ),
        # --- REQUIRED singleton: no graceful fallback exists ------------------------------
        ContentDependency(
            key="audere-threshold",
            label="Audere offer threshold",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/audere.py:257 offer_audere()",
            consequence=(
                "Accepting an Audere offer silently declines every time regardless "
                "of eligibility - offer_audere() returns accepted=False with no "
                "error, so players believe the offer failed for no reason."
            ),
            probe=AnyRowProbe(label="AudereThreshold"),
        ),
        ContentDependency(
            key="intensity-tiers-never-lower-control",
            label="Intensity tiers never lower control",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/techniques.py _get_intensity_tier_control_modifier() "
                "(every cast's runtime control)"
            ),
            consequence=(
                "Casting at that intensity costs the caster control: more anima spent, more "
                "mishaps, and a later Audere offer, the opposite of what intensity should do."
            ),
            probe=CustomProbe(fn=_probe_intensity_tiers_never_lower_control),
            admin_model="IntensityTier",
        ),
        ContentDependency(
            key="typeclassed-accounts",
            label="Accounts load as the Account typeclass",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "web/api/mixins.py:63 get_available_characters (X-Character-ID auth); "
                "world/checks/views.py:135 played_character_sheet_ids; "
                "world/combat/views.py:1207 played_character_sheet_ids"
            ),
            consequence=(
                "An account whose typeclass path is the base AccountDB model has no typeclass "
                "attributes, so every persona-aware endpoint answers 500 for that "
                "player or staff member (Sentry ARX2-8: the first outside player's "
                "signup account); one with no cmdset storage logs in and can run no "
                "command at all (#3812: the staff account on production). Both heal "
                "on the next server start."
            ),
            probe=CustomProbe(fn=_probe_typeclassed_accounts),
        ),
        ContentDependency(
            key="mfa-secrets-key",
            label="2FA secrets key decrypts stored authenticators",
            tier=DependencyTier.REQUIRED,
            consumer="evennia_extensions/mfa_adapter.py ArxMFAAdapter.decrypt (every 2FA sign-in)",
            consequence=(
                "Every player with two-factor authentication on fails to sign in, and their "
                "recovery codes fail too, until MFA_SECRETS_KEY is restored or staff delete "
                "their authenticators in the admin (ADR-0267)."
            ),
            probe=CustomProbe(fn=_probe_mfa_secrets_key),
        ),
        ContentDependency(
            key="game-clock",
            label="Game clock (IC time anchor)",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/game_clock/views.py ClockViewSet.list(); "
                "world/events/services.py create_event(); "
                "world/conditions/services.py _compute_ingame_time_expires()"
            ),
            consequence=(
                "GET /api/clock/ answers 503 NOT_CONFIGURED, and the Hall's Time plate "
                "reads 'Time is currently frozen'. A new event stores its real-world date "
                "as its in-game date. A condition that lasts for in-game hours never "
                "expires. A journal entry is saved with no in-game date. "
                "Seed it once through Django admin (add is allowed only while "
                "no row exists) or POST /api/clock/adjust/ as staff."
            ),
            probe=AnyRowProbe(label="GameClock"),
        ),
        ContentDependency(
            key="legend-level-calibration",
            label="Legend level calibration (Rite of Honors)",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/societies/honors.py:343 honor_deed(); "
                "world/achievements/services.py:352 maybe_grant_deed_title()"
            ),
            consequence=(
                "honor_deed() and maybe_grant_deed_title() raise "
                "LegendLevelCalibration.DoesNotExist for the honorer's or the deed's "
                "level when it has no authored row - nobody can honor a deed and no "
                "deed can grant a title until the curve is filled in."
            ),
            probe=AnyRowProbe(label="LegendLevelCalibration"),
        ),
        ContentDependency(
            key="rite-of-honors",
            label="Rite of Honors ritual",
            tier=DependencyTier.REQUIRED,
            consumer="world/societies/honors.py rite_of_honors(), honor_deed()",
            consequence=(
                "Nobody can honor a deed: the deed page refuses everyone and telnet has no "
                "rite to name, until a ritual on the Ritual admin page runs the honors service."
            ),
            probe=CustomProbe(fn=_probe_rite_of_honors),
            admin_model="Ritual",
        ),
        ContentDependency(
            key="character_creation.beginnings_have_upbringing",
            label="Beginnings without an Upbringing",
            tier=DependencyTier.REQUIRED,
            consumer="LineageStage / get_lineage_errors (#3617)",
            consequence=(
                "A player who picks this beginning reaches Lineage with no "
                "options and cannot finish CG."
            ),
            probe=CustomProbe(fn=_beginnings_without_upbringing),
        ),
        ContentDependency(
            key="character_creation.beginnings_allow_species",
            label="Beginnings that allow no species",
            tier=DependencyTier.REQUIRED,
            consumer="HeritageStage / Beginnings.get_available_species()",
            consequence=(
                "A player who picks this beginning sees an empty species list and the "
                "Heritage stage never completes."
            ),
            probe=CustomProbe(fn=_beginnings_without_species),
            admin_model="Beginnings",
        ),
        ContentDependency(
            key="character_creation.beginnings_have_traditions",
            label="Beginnings with no tradition on their slate",
            tier=DependencyTier.REQUIRED,
            consumer="world/character_creation/validators.py compute_magic_errors()",
            consequence=(
                "The Gift stage offers nothing and submission is refused for want of a "
                "tradition, so no character from this beginning can be finished."
            ),
            probe=CustomProbe(fn=_beginnings_without_traditions),
            admin_model="BeginningTradition",
        ),
        ContentDependency(
            key="societies.realm_nobiliary_particles",
            label="Realms with nobility but no nobiliary particle rows",
            tier=DependencyTier.REQUIRED,
            consumer="world/societies/houses/services.py full_display_name() (#3261)",
            consequence=(
                "Every member of every house in the realm renders a bare name, as if "
                "the realm had no nobility."
            ),
            probe=CustomProbe(fn=_realms_without_nobiliary_particles),
            admin_model="NobiliaryParticle",
        ),
        ContentDependency(
            key="character_creation.personality_cards",
            label="Cards offered in the personality grid",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "FinalTouchesStage's personality grid (#5381): the personality chapter's offers"
            ),
            consequence=(
                "Final Touches shows no personality cards, so the cards meant to be "
                "picked there cannot be. Select the cards on the Distinction list and run "
                '"Offer in the personality grid".'
            ),
            probe=FilteredRowProbe(
                label="DistinctionOffer",
                # The same three things the page asks of a line it lists.
                filters=(
                    ("chapter", "personality"),
                    ("is_active", True),
                    ("arrives_as", "choice"),
                ),
                absent_detail="No active offer line is on the personality chapter.",
            ),
            admin_model="Distinction",
        ),
        ContentDependency(
            key="character_creation.appearance_sections",
            label="Appearance section headings",
            tier=DependencyTier.REQUIRED,
            consumer="AppearanceStage (#3709): one block per AppearanceSection",
            consequence=(
                "The Appearance chapter has no block to render an offer in, so nothing "
                "authored for it can be shown or bought."
            ),
            probe=AnyRowProbe(label="AppearanceSection"),
            admin_model="AppearanceSection",
        ),
        ContentDependency(
            key="forms.striking_quality_targets",
            label="Striking feature modifier targets",
            tier=DependencyTier.REQUIRED,
            consumer="world/forms/services/striking.py quality_targets() (#5283)",
            consequence=(
                "A quality whose modifier target is missing or inactive (allure for "
                "Alluring, menace for Menacing, majesty for Majestic) is not offered on "
                "the Appearance stage's Striking features block, and a draft that "
                "already holds it gets no bonus for it at approval. No traceback."
            ),
            probe=CustomProbe(fn=_probe_striking_quality_targets),
            admin_model="ModifierTarget",
        ),
        ContentDependency(
            key="character_sheets.enemy_reasons",
            label="Enemy reasons",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "Final Touches enemy section, shown to a draft holding a card that starts "
                "the character with an enemy (#3621, #3709, #5255)"
            ),
            consequence=(
                "A card asks for an enemy and the section's reason list is empty, so no "
                "reason can be picked and no card a reason opens is ever offered."
            ),
            probe=CustomProbe(fn=_probe_enemy_reasons),
            admin_model="EnemyReason",
        ),
        ContentDependency(
            key="character_creation.tradition_state_lines",
            label="Tradition state lines",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "web/admin/tradition_slate/live.py state_line_display(), preview_line(); "
                "world/character_creation/serializers.py TraditionSerializer.get_state_line()"
            ),
            consequence=(
                "The tradition step prints nothing for every Beginning's slate line at "
                "the missing or blank state - the row is shared, not authored per "
                "Beginning, so the gap is silent everywhere at once."
            ),
            probe=CustomProbe(fn=_probe_tradition_state_lines),
            admin_model="TraditionStateLine",
        ),
        ContentDependency(
            key="character_creation.tradition_schooling_lines",
            label="Tradition schooling lines",
            tier=DependencyTier.REQUIRED,
            consumer="web/admin/tradition_slate/live.py schooling_line_display()",
            consequence=(
                "The living-masters schooling set is incomplete for every Beginning at "
                "once at the missing or blank rank."
            ),
            probe=CustomProbe(fn=_probe_schooling_lines),
            admin_model="SchoolingLine",
        ),
        # --- #3831: config tables staff set - REQUIRED (empty breaks or silently
        # disables a shipped mechanic) -----------------------------------------
        ContentDependency(
            key="impact-grade-shares",
            label="Impact grade shares",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/combat/services/damage_level.py impact_share(); "
                "world/magic/services/healing.py heal_amount(); "
                "world/magic/services/de_valuation.py cached_impact_share()"
            ),
            consequence=(
                "Every impact roll adds nothing to the damage level, so a critical hit hits no "
                "harder than a plain one, a healing cast reads only the caster's own level, and "
                "every attack prices at the bare reference level on the Techniques tuning panel."
            ),
            probe=AnyRowProbe(label="ImpactGradeShare"),
        ),
        ContentDependency(
            key="mitigation-by-gap",
            label="Mitigation by gap",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services/damage_level.py mitigation_percent()",
            consequence=(
                "Toughness takes no share off any hit, so armor, resistance and a defender's "
                "toughness roll change nothing about the damage a blow deals."
            ),
            probe=AnyRowProbe(label="MitigationByGap"),
        ),
        ContentDependency(
            key="anima-cost-multipliers",
            label="Anima cost multipliers",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/techniques.py anima_cost_multiplier()",
            consequence=(
                "Every cast costs its base anima whatever the gap between its intensity level "
                "and its control level, so control never makes a cast cheaper and intensity "
                "never makes it dearer."
            ),
            probe=AnyRowProbe(label="AnimaCostMultiplier"),
        ),
        ContentDependency(
            key="point-conversion-ranges-stat",
            label="Stat point-conversion ranges",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/checks/services.py:916 _weighted_trait_points(); "
                "web/admin/tuning/technique_analytics.py starting_stats_roller_points()"
            ),
            consequence=(
                "PointConversionRange.calculate_points returns 0 for every stat, so every "
                "check that weights a STAT trait rolls with 0 points from it, and the "
                "Techniques tuning panel's starting-kit report prices every kit at the "
                "level-one floor alone, with no contribution from the character's stats."
            ),
            probe=AnyRowProbe(label="PointConversionRange"),
        ),
        ContentDependency(
            key="fury-tiers",
            label="Fury tiers",
            tier=DependencyTier.REQUIRED,
            consumer="actions/player_interface.py:565 _fury_tier_options()",
            consequence=(
                "The combat declaration offers no Fury tier, so no player can commit Fury or risk "
                "Berserk."
            ),
            probe=AnyRowProbe(label="FuryTier"),
        ),
        ContentDependency(
            key="flee-config",
            label="Flee rules",
            tier=DependencyTier.REQUIRED,
            consumer="world/combat/services.py:422 get_flee_config()",
            consequence=(
                "get_flee_config raises FleeConfig.DoesNotExist, so any attempt to flee combat "
                "errors."
            ),
            probe=AnyRowProbe(label="FleeConfig"),
        ),
        ContentDependency(
            key="settle-config",
            label="Settle rules",
            tier=DependencyTier.REQUIRED,
            consumer="world/conditions/services.py get_settle_config()",
            consequence=(
                "get_settle_config creates the row lazily with its defaults, so out-of-combat "
                "settling of round-based effects runs on untuned values until staff author it."
            ),
            probe=AnyRowProbe(label="SettleConfig"),
        ),
        ContentDependency(
            key="class-stage-health-rates",
            label="Class health growth per level",
            tier=DependencyTier.REQUIRED,
            consumer="world/vitals/services.py derive_base_max_health()",
            consequence=(
                "The class term of max health sums to 0, so a character's health never grows with "
                "level."
            ),
            probe=AnyRowProbe(label="ClassStageHealthRate"),
        ),
        ContentDependency(
            key="treatment-templates",
            label="Treatments",
            tier=DependencyTier.REQUIRED,
            consumer="world/conditions/services.py:4205 perform_treatment()",
            consequence="No treatment exists to perform, so no condition or wound can be treated.",
            probe=AnyRowProbe(label="TreatmentTemplate"),
        ),
        ContentDependency(
            key="building-kinds",
            label="Building kinds",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/buildings/services.py:139 issue_permit(); world/buildings/services.py:251 "
                "validate_permit_site()"
            ),
            consequence="No permit can name a building kind, so nothing can be built.",
            probe=AnyRowProbe(label="BuildingKind"),
        ),
        ContentDependency(
            key="rampart-element-profiles",
            label="Rampart elements",
            tier=DependencyTier.REQUIRED,
            consumer="world/areas/positioning/services.py:208 raise_rampart()",
            consequence="raise_rampart needs an element profile, so no rampart can be raised.",
            probe=AnyRowProbe(label="RampartElementProfile"),
        ),
        ContentDependency(
            key="mentor-bond-config",
            label="Mentor bond rules",
            tier=DependencyTier.REQUIRED,
            consumer="world/covenants/services.py:2226 get_mentor_bond_config()",
            consequence=(
                "get_mentor_bond_config raises MentorBondConfig.DoesNotExist, so Mentor's Vow "
                "bond scaling errors."
            ),
            probe=AnyRowProbe(label="MentorBondConfig"),
        ),
        ContentDependency(
            key="crafting-recipes",
            label="Crafting recipes",
            tier=DependencyTier.REQUIRED,
            consumer="world/items/crafting/services.py:196 _resolve_recipe_for_quote()",
            consequence=(
                "Every crafting quote raises CraftingNotConfigured, so no item can be crafted."
            ),
            probe=AnyRowProbe(label="CraftingRecipe"),
        ),
        ContentDependency(
            key="npc-roles",
            label="NPC roles",
            tier=DependencyTier.REQUIRED,
            consumer="world/npc_services/views.py:214 (starting an NPC interaction)",
            consequence="No functionary can be placed and no NPC interaction menu can open.",
            probe=AnyRowProbe(label="NPCRole"),
        ),
        ContentDependency(
            key="npc-service-offers",
            label="NPC service offers",
            tier=DependencyTier.REQUIRED,
            consumer="world/npc_services/services.py:453 available_offers()",
            consequence=(
                "Every NPC interaction opens to an empty menu, so permits, missions, loans, "
                "training, court grants and styling are unreachable."
            ),
            probe=AnyRowProbe(label="NPCServiceOffer"),
        ),
        ContentDependency(
            key="predator-kinds",
            label="Predator kinds",
            tier=DependencyTier.REQUIRED,
            consumer="world/predators/services.py:228 _maybe_spawn_band()",
            consequence=(
                "The weekly menace tick returns before spawning, so no predator band ever appears."
            ),
            probe=AnyRowProbe(label="PredatorKind"),
        ),
        ContentDependency(
            key="wedlock-union-kind",
            label="A union kind that confers wedlock",
            tier=DependencyTier.REQUIRED,
            consumer="world/societies/houses/pact_services.py:238 solemnize_wedding()",
            consequence=(
                'solemnize_wedding refuses every wedding with "No law of marriage exists to wed '
                'under."'
            ),
            probe=FilteredRowProbe(
                label="UnionKind",
                filters=(("confers_wedlock", True),),
                absent_detail="No UnionKind with confers_wedlock set exists.",
            ),
        ),
        ContentDependency(
            key="claimable-titles",
            label="Claimable titles for defining a house",
            tier=DependencyTier.REQUIRED,
            consumer="world/societies/houses/creator.py:51 claimable_titles()",
            consequence=(
                "Character creation's define-a-house step has no undefined house to take, so no "
                "new landed house can be defined."
            ),
            probe=FilteredRowProbe(
                label="Title",
                filters=(("is_claimable", True),),
                absent_detail="No claimable Title exists.",
            ),
        ),
        ContentDependency(
            key="mission-givers",
            label="Mission givers",
            tier=DependencyTier.REQUIRED,
            consumer="world/missions/services/boards.py:49 postings_for_giver()",
            consequence=(
                "No mission board exists, so players can never discover or take a mission."
            ),
            probe=AnyRowProbe(label="MissionGiver"),
        ),
        ContentDependency(
            key="mission-templates",
            label="Mission templates",
            tier=DependencyTier.REQUIRED,
            consumer="world/missions/services/boards.py:49 postings_for_giver()",
            consequence=(
                "Every mission board shows zero postings. Missions are authored in the Mission "
                "Studio; the admin page is a table view and fallback editor."
            ),
            probe=AnyRowProbe(label="MissionTemplate"),
        ),
        ContentDependency(
            key="default-room-size-tier",
            label="Default room size tier",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/buildings/room_services.py:170 dig_room(); world/buildings/services.py:530 "
                "create_entry_room()"
            ),
            consequence=(
                "A default-sized room resolves no size tier and costs 0 space-budget units, so "
                "the building space budget never limits construction."
            ),
            probe=NamedRowsProbe(label="RoomSizeTier", names=(DEFAULT_ROOM_SIZE_NAME,)),
        ),
        ContentDependency(
            key="risk-calibrations",
            label="Stakes risk calibrations",
            tier=DependencyTier.REQUIRED,
            consumer="world/stories/services/stakes.py:398 validate_stakes_readiness()",
            consequence=(
                "A risked story beat at a risk level with no calibration row can never be marked "
                "ready, so its stakes never settle."
            ),
            probe=CustomProbe(fn=_probe_risk_calibrations),
            admin_model="RiskCalibration",
        ),
        ContentDependency(
            key="covenant-level-thresholds",
            label="Covenant level thresholds",
            tier=DependencyTier.REQUIRED,
            consumer="world/covenants/services.py:1461 recompute_covenant_level()",
            consequence=(
                "recompute_covenant_level finds no threshold, so every covenant stays at level 1."
            ),
            probe=AnyRowProbe(label="CovenantLevelThreshold"),
        ),
        ContentDependency(
            key="gang-turf-reputation-awards",
            label="Gang turf reputation awards",
            tier=DependencyTier.REQUIRED,
            consumer="world/societies/gang_turf.py:72 _tier_to_reputation_delta()",
            consequence="A finished gang-turf project grants no reputation and moves no turf.",
            probe=AnyRowProbe(label="GangTurfReputationAward"),
        ),
        ContentDependency(
            key="war-funding-tier-bonuses",
            label="War funding tier bonuses",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/battles/war_funding_services.py:150 complete_war_funding(); "
                "world/battles/war_funding_services.py:200 get_war_funding_bonus()"
            ),
            consequence=(
                "A finished war-funding drive grants no training XP and no strength, morale or "
                "quality bonus."
            ),
            probe=AnyRowProbe(label="WarFundingTierBonus"),
        ),
        ContentDependency(
            key="readiness-thresholds",
            label="War readiness thresholds",
            tier=DependencyTier.REQUIRED,
            consumer="world/battles/war_funding_services.py:215 get_war_funding_bonus()",
            consequence="Readiness a covenant builds never converts into a unit quality step.",
            probe=AnyRowProbe(label="ReadinessThreshold"),
        ),
        ContentDependency(
            key="city-defense-integrity-bonuses",
            label="City defense integrity bonuses",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/battles/city_defense_services.py:134 get_city_defense_integrity_bonus()"
            ),
            consequence=(
                "A finished city-defense project gives the defending side no fortification bonus."
            ),
            probe=AnyRowProbe(label="CityDefenseIntegrityBonus"),
        ),
        # --- #3831: config tables staff set - TUNING (game runs on defaults or a
        # feature stays dormant) --------------------------------------------------
        ContentDependency(
            key="tier-thresholds",
            label="Building polish tier thresholds",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/buildings/room_services.py:526 _check_template_prerequisites() (commission "
                "gate)"
            ),
            consequence=(
                "A polish project's tier prerequisites are an empty many-to-many, so "
                "commissioning it never checks the building's polish tier at all."
            ),
            probe=AnyRowProbe(label="TierThreshold"),
        ),
        ContentDependency(
            key="captivity-config",
            label="Captivity config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/captivity/models.py:209 CaptivityConfig.load()",
            consequence=(
                "Captivity runs on the model's own field defaults rather than an authored row - "
                "staff have nothing to tune."
            ),
            probe=AnyRowProbe(label="CaptivityConfig"),
        ),
        ContentDependency(
            key="cg-point-budget",
            label="CG point budget",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/character_creation/models.py:1793 "
                "CharacterDraft.calculate_cg_points_remaining() "
                "(CGPointBudget.get_active_budget()); world/character_creation/services.py:1483 "
                "_convert_remaining_cg_points_to_xp() "
                "(CGPointBudget.get_active_conversion_rate())"
            ),
            consequence=(
                "Character creation falls back to a 100-point budget and converts unspent points "
                "to XP at a flat 2-to-1 rate, with no active row to tune either number."
            ),
            probe=AnyRowProbe(label="CGPointBudget"),
        ),
        ContentDependency(
            key="check-type-specializations",
            label="Check type specializations",
            tier=DependencyTier.TUNING,
            consumer="world/checks/services.py:989 _calculate_specialization_points()",
            consequence=(
                "No check ever adds a specialization bonus - the third leg of stat + skill + "
                "specialization is silently just stat + skill."
            ),
            probe=AnyRowProbe(label="CheckTypeSpecialization"),
        ),
        ContentDependency(
            key="character-classes",
            label="Character classes",
            tier=DependencyTier.TUNING,
            consumer="world/classes/services.py:26 ensure_default_character_class()",
            consequence=(
                "Only the placeholder Adventurer class exists - character creation offers no "
                "other class to pick."
            ),
            probe=AnyRowProbe(label="CharacterClass"),
        ),
        ContentDependency(
            key="property-grant-profiles",
            label="Property grant profiles",
            tier=DependencyTier.TUNING,
            consumer="world/buildings/property_grant_services.py:48 grant_property_house()",
            consequence=(
                "A Beginning configured to grant a starting house has no profile to grant it "
                "from, so the character receives nothing."
            ),
            probe=AnyRowProbe(label="PropertyGrantProfile"),
        ),
        ContentDependency(
            key="building-listings",
            label="Building listings for sale",
            tier=DependencyTier.TUNING,
            consumer="world/buildings/services.py:962 purchase_building()",
            consequence="No building is ever listed for sale, so no player can buy one for coin.",
            probe=AnyRowProbe(label="BuildingListing"),
        ),
        ContentDependency(
            key="polish-categories",
            label="Polish categories",
            tier=DependencyTier.TUNING,
            consumer="world/buildings/polish_services.py:52 derive_tier_label()",
            consequence=(
                "The polish system has no categories to track, so a building's polish never "
                "derives a tier label in any dimension."
            ),
            probe=AnyRowProbe(label="PolishCategory"),
        ),
        ContentDependency(
            key="project-templates",
            label="Interior design project templates",
            tier=DependencyTier.TUNING,
            consumer="world/buildings/views.py:325 DecorationTemplateViewSet.get_queryset()",
            consequence=(
                "The interior-design catalog a player browses to commission a polish project is "
                "empty, so no project can be commissioned."
            ),
            probe=AnyRowProbe(label="ProjectTemplate"),
        ),
        ContentDependency(
            key="project-template-polish-increments",
            label="Project template polish increments",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/buildings/polish_services.py:68 apply_project_completion(); "
                "world/buildings/room_services.py:622 complete_interior_design()"
            ),
            consequence=(
                "A commissioned project template with no increment rows applies zero polish to "
                "the building or room it targets - the project completes and grants nothing."
            ),
            probe=AnyRowProbe(label="ProjectTemplatePolishIncrement"),
        ),
        ContentDependency(
            key="decoration-kinds",
            label="Decoration kinds",
            tier=DependencyTier.TUNING,
            consumer="world/buildings/services.py:850 place_decoration()",
            consequence="No decoration kind exists to place, so no player can decorate a room.",
            probe=AnyRowProbe(label="DecorationKind"),
        ),
        ContentDependency(
            key="companion-ability-function-tags",
            label="Companion ability function tags",
            tier=DependencyTier.TUNING,
            consumer="world/covenants/sphinx.py:148 _companion_supply()",
            consequence=(
                "A companion's abilities never count toward the Sphinx's kit coverage check, "
                "regardless of what the companion actually brings."
            ),
            probe=AnyRowProbe(label="CompanionAbilityFunctionTag"),
        ),
        ContentDependency(
            key="condition-stage-on-entry",
            label="Condition stage on-entry associations",
            tier=DependencyTier.TUNING,
            consumer="world/conditions/services.py:3138 apply_stage_entry_aftermath()",
            consequence=(
                "Advancing a character into a condition stage never applies that stage's on-entry "
                "condition - the loop has nothing to iterate."
            ),
            probe=AnyRowProbe(label="ConditionStageOnEntry"),
        ),
        ContentDependency(
            key="flee-tier-modifiers",
            label="Flee tier modifiers",
            tier=DependencyTier.TUNING,
            consumer="world/combat/services.py:8192 _resolve_flee()",
            consequence=(
                "Flee difficulty ignores the opponent's tier entirely - fleeing is exactly as "
                "hard against a boss as against a minion."
            ),
            probe=AnyRowProbe(label="FleeTierModifier"),
        ),
        ContentDependency(
            key="encounter-aftermath-rules",
            label="Encounter aftermath rules",
            tier=DependencyTier.TUNING,
            consumer="world/combat/services.py:9479 _apply_aftermath_rules()",
            consequence=(
                "A finished encounter produces no aftermath for its outcome and risk level - the "
                "lookup finds nothing to apply."
            ),
            probe=AnyRowProbe(label="EncounterAftermathRule"),
        ),
        ContentDependency(
            key="position-blueprints",
            label="Position blueprints",
            tier=DependencyTier.TUNING,
            consumer="world/areas/positioning/services.py:354 instantiate_blueprint()",
            consequence=(
                "GMs have no tactical map template to clone onto an encounter - every battlefield "
                "has to be laid out by hand."
            ),
            probe=AnyRowProbe(label="PositionBlueprint"),
        ),
        ContentDependency(
            key="rampart-element-resistances",
            label="Rampart element resistances",
            tier=DependencyTier.TUNING,
            consumer="world/combat/services.py:12262 _rampart_resist()",
            consequence=(
                "A Rampart's element resists nothing against any damage type - every intercepted "
                "strike lands as if the Rampart were unaligned."
            ),
            probe=AnyRowProbe(label="RampartElementResistance"),
        ),
        ContentDependency(
            key="action-enhancements",
            label="Action enhancements",
            tier=DependencyTier.TUNING,
            consumer="actions/base.py:338 Action.run()",
            consequence=(
                "No enhancement adds an effect to any action - the enhancement pipeline runs on "
                "every action call with nothing authored to apply."
            ),
            probe=AnyRowProbe(label="ActionEnhancement"),
        ),
        ContentDependency(
            key="court-grant-config",
            label="Court grant config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/covenants/services.py:2239 get_court_grant_config()",
            consequence=(
                "Court grant negotiation runs entirely on the model's field defaults - staff have "
                "no authored row to tune it through."
            ),
            probe=AnyRowProbe(label="CourtGrantConfig"),
        ),
        ContentDependency(
            key="dream-peril-config",
            label="Dream peril config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/dreams/peril.py:38 resolve_dream_peril_collapse()",
            consequence=(
                "A dream collapse always resolves at the safest outcome - the peril curve staff "
                "would tune has no authored row behind it."
            ),
            probe=AnyRowProbe(label="DreamPerilConfig"),
        ),
        ContentDependency(
            key="combat-style-skills",
            label="Skill on each combat style",
            tier=DependencyTier.TUNING,
            consumer="world/covenants/style_fit.py style_fit_for_attack()",
            consequence=(
                "A character with that style adds no style skill to a Strike, a technique's "
                "hit roll or their defense roll."
            ),
            probe=CustomProbe(fn=_probe_combat_style_skills),
            admin_model="CombatStyle",
        ),
        ContentDependency(
            key="combat-style-hit-stats",
            label="Hit stat on each combat style",
            tier=DependencyTier.TUNING,
            consumer="world/combat/services/strike.py _roll_hit()",
            consequence="A Strike by a character with that style hits with the weapon's stat.",
            probe=CustomProbe(fn=_probe_combat_style_hit_stats),
            admin_model="CombatStyle",
        ),
        ContentDependency(
            key="combat-style-gear-kinds",
            label="Gear kinds on each combat style",
            tier=DependencyTier.TUNING,
            consumer="world/covenants/style_fit.py style_fit_for_attack()",
            consequence=(
                "A character with that style loses its skill as soon as they hold a weapon or "
                "wear armor."
            ),
            probe=CustomProbe(fn=_probe_combat_style_gear_kinds),
            admin_model="CombatStyle",
        ),
        ContentDependency(
            key="traditions-teach-a-combat-style",
            label="Each Tradition teaches a combat style",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/tradition_teaching.py build_teaching_context()",
            consequence="A mentor of that Tradition can train no combat style's skill.",
            probe=CustomProbe(fn=_probe_traditions_teach_a_style),
            admin_model="Tradition",
        ),
        ContentDependency(
            key="covenant-rite-role-packages",
            label="Covenant rite role packages",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/covenants/services.py:2200 perform_covenant_rite() "
                "(CovenantRite.package_for())"
            ),
            consequence=(
                "A rite participant's role and the covenant's level never change which condition "
                "package they receive - every participant falls back to the rite's single "
                "granted_condition."
            ),
            probe=AnyRowProbe(label="CovenantRiteRolePackage"),
        ),
        ContentDependency(
            key="covenant-role-gift-grants",
            label="Covenant role gift grants",
            tier=DependencyTier.TUNING,
            consumer="world/covenants/services.py:854 _grant_role_gifts_and_techniques()",
            consequence=(
                "Engaging a covenant role grants no gifts or techniques - the role carries no "
                "authored gift package to hand out."
            ),
            probe=AnyRowProbe(label="CovenantRoleGiftGrant"),
        ),
        ContentDependency(
            key="insight-table-entries",
            label="Insight table entries",
            tier=DependencyTier.TUNING,
            consumer="world/covenants/insight.py:31 maybe_produce_insight()",
            consequence=(
                "The Insight rider never fires - there is no authored entry for it to draw."
            ),
            probe=AnyRowProbe(label="InsightTableEntry"),
        ),
        ContentDependency(
            key="vow-stat-scaling",
            label="Vow stat scaling",
            tier=DependencyTier.TUNING,
            consumer="world/mechanics/services.py:1128 vow_stat_scaling_bonus()",
            consequence=(
                "A vow's thread level grants zero stat scaling bonus and never scales a "
                "maneuver effect - the scaling term of the formula is silently disabled."
            ),
            probe=AnyRowProbe(label="VowStatScaling"),
        ),
        ContentDependency(
            key="professions",
            label="Professions",
            tier=DependencyTier.TUNING,
            consumer="world/currency/services.py:1533 run_weekly_employment()",
            consequence=(
                "No profession exists for a character to take, so the weekly employment tick has "
                "nothing to pay anyone for."
            ),
            probe=AnyRowProbe(label="Profession"),
        ),
        ContentDependency(
            key="crafting-material-requirements",
            label="Crafting material requirements",
            tier=DependencyTier.TUNING,
            consumer="world/items/crafting/services.py:202 build_crafting_quote()",
            consequence=(
                "A crafting recipe requires no materials at all - a quote for it lists an empty "
                "ingredient list regardless of what the recipe is supposed to consume."
            ),
            probe=AnyRowProbe(label="CraftingMaterialRequirement"),
        ),
        ContentDependency(
            key="crafting-skill-caps",
            label="Crafting skill caps",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/items/crafting/services.py:202 build_crafting_quote() "
                "(CraftingSkillCap.for_skill())"
            ),
            consequence=(
                "Crafted quality is never capped by the crafter's skill - the skill ceiling on a "
                "recipe's output silently does not apply."
            ),
            probe=AnyRowProbe(label="CraftingSkillCap"),
        ),
        ContentDependency(
            key="crafting-recipe-consequences",
            label="Crafting recipe consequences",
            tier=DependencyTier.TUNING,
            consumer="world/items/crafting/services.py:849 run_crafting_recipe()",
            consequence=(
                "A crafting attempt has no authored risk outcomes to draw from - the weighted- "
                "consequence pool for the roll's tier is empty."
            ),
            probe=AnyRowProbe(label="CraftingRecipeConsequence"),
        ),
        ContentDependency(
            key="crafting-recipe-modifiers",
            label="Crafting recipe modifiers",
            tier=DependencyTier.TUNING,
            consumer="world/items/handlers.py:70 CharacterEquipmentHandler._equipped()",
            consequence=(
                "A crafted item grants no stat modifiers from its recipe, regardless of what the "
                "recipe is meant to confer."
            ),
            probe=AnyRowProbe(label="CraftingRecipeModifier"),
        ),
        ContentDependency(
            key="mantle-level-definitions",
            label="Mantle level definitions",
            tier=DependencyTier.TUNING,
            consumer="world/items/services/mantle.py:57 record_mantle_clearances()",
            consequence=(
                "A mantle's attunement ladder never advances - there is no authored level for a "
                "character's clearance to walk up to."
            ),
            probe=AnyRowProbe(label="MantleLevelDefinition"),
        ),
        ContentDependency(
            key="sentence-ladder-rungs",
            label="Sentence ladder rungs",
            tier=DependencyTier.TUNING,
            consumer="world/justice/pipeline.py:537 _ladder_kind()",
            consequence=(
                "Sentencing falls back to the default band with no per-society escalation - a "
                "society's own sentencing culture never applies."
            ),
            probe=AnyRowProbe(label="SentenceLadderRung"),
        ),
        ContentDependency(
            key="fury-config",
            label="Fury config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/fury.py:34 _config() (get_fury_config())",
            consequence=(
                "Fury runs entirely on the model's field defaults - staff have no authored row to "
                "tune its check trait or thresholds through."
            ),
            probe=AnyRowProbe(label="FuryConfig"),
        ),
        ContentDependency(
            key="aura-affinity-thresholds",
            label="Aura affinity thresholds",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/aura.py:106 fire_aura_threshold_crossings()",
            consequence=(
                "No aura-crossing achievement ever fires, no matter how far a character's "
                "affinity drifts - there is no authored threshold to cross."
            ),
            probe=AnyRowProbe(label="AuraAffinityThreshold"),
        ),
        ContentDependency(
            key="technique-budget-config",
            label="Technique budget config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/technique_builder.py:42 get_technique_budget_config()",
            consequence=(
                "The technique builder prices every technique against the model's field defaults "
                "rather than an authored budget."
            ),
            probe=AnyRowProbe(label="TechniqueBudgetConfig"),
        ),
        ContentDependency(
            key="technique-tier-budget",
            label="Technique tier budget",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/technique_builder.py:51 get_technique_tier_budget()",
            consequence=(
                "A technique tier's own budget is lazily created at its field defaults on first "
                "use - staff have not tuned any tier's budget."
            ),
            probe=AnyRowProbe(label="TechniqueTierBudget"),
        ),
        ContentDependency(
            key="lethal-damage-anima-awards",
            label="What anima blocks of lethal damage",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/anima_block.py",
            consequence=(
                "With no row, anima blocks no lethal damage: nobody rolls, and damage that "
                "takes health below 0 goes straight to the death check."
            ),
            probe=AnyRowProbe(label="LethalDamageAnimaAward"),
            admin_model="LethalDamageAnimaAward",
        ),
        ContentDependency(
            key="anima-config",
            label="Anima config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/anima.py:59 recompute_max_anima()",
            consequence=(
                "Max anima is computed entirely from the model's field defaults - staff have no "
                "authored row to tune the formula through."
            ),
            probe=AnyRowProbe(label="AnimaConfig"),
        ),
        ContentDependency(
            key="strain-check-type",
            label="Strain check type",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/burn.py resolve_burn()",
            consequence=(
                "A character who asks to burn resonance when she strains is refused with a "
                "message: no check is designated for pushing hard."
            ),
            probe=FilteredRowProbe(
                label="StrainConfig",
                filters=(("strain_check_type__isnull", False),),
                absent_detail="StrainConfig has no strain check type set.",
            ),
        ),
        ContentDependency(
            key="strain-burn-reach",
            label="Strain burn reach per outcome tier",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/burn.py resolve_burn()",
            consequence=(
                "A strain check that lands on a tier with no StrainBurnReach row reaches "
                "none of the resonance the player asked to burn."
            ),
            probe=CustomProbe(fn=_probe_strain_burn_reach_tiers),
            admin_model="StrainBurnReach",
        ),
        ContentDependency(
            key="lifted-outcome-tiers",
            label="Outcome tiers above Critical Success",
            tier=DependencyTier.REQUIRED,
            consumer="world/checks/outcome_tiers.py lifted_outcome()",
            consequence=(
                "A reverie spent on a roll that lands on Critical Success lifts it nowhere: "
                "the result stays Critical Success and the reverie is still spent."
            ),
            probe=CustomProbe(fn=_probe_lifted_outcome_tiers),
            admin_model="CheckOutcome",
        ),
        ContentDependency(
            key="condition-percent-targets-linked",
            label="Condition percent targets that name their condition",
            tier=DependencyTier.REQUIRED,
            consumer="world/conditions/services.py _get_condition_percent_modifier()",
            consequence=(
                "A card's build rate, control, fade or penalty percent on a condition changes "
                "nothing: its target names no condition, so no rule finds it."
            ),
            probe=CustomProbe(fn=_probe_condition_percent_targets_linked),
            admin_model="ModifierTarget",
        ),
        ContentDependency(
            key="lever-rows",
            label="Lever rows the code reads",
            tier=DependencyTier.TUNING,
            consumer="world/mechanics/levers.py lever_target()",
            consequence=(
                "A lever with no row reads as 0, and no card can be given a number on it. "
                "The linked page creates the missing rows."
            ),
            probe=CustomProbe(fn=_probe_lever_rows),
            admin_model="ModifierTarget",
        ),
        ContentDependency(
            key="default-rows",
            label="Default rows the code reads",
            tier=DependencyTier.TUNING,
            consumer="world/seeds/default_rows/ DEFAULT_ROWS",
            consequence=(
                "A row the code finds by name, key or tier is absent, so its reader falls back, "
                "reads 0 or refuses. The linked page makes the groups you tick, and does each "
                "listed write once."
            ),
            probe=CustomProbe(fn=_probe_default_rows),
            admin_model="CheckOutcome",
        ),
        ContentDependency(
            key="first-steps-placeholders",
            label="Placeholders on a new player's road",
            tier=DependencyTier.REQUIRED,
            consumer="world/migrations/0227 and 0233 (placeholder missions, rooms and exits)",
            consequence=(
                f"New players read {_STUB_MARK} in their first missions, in the rooms they lead "
                "to and on the anima ritual teacher."
            ),
            probe=CustomProbe(fn=_probe_first_steps_placeholders),
            admin_model="MissionTemplate",
        ),
        ContentDependency(
            key="dismay-condition",
            label="Dismay condition set on the quirk configuration",
            tier=DependencyTier.REQUIRED,
            consumer="world/quirks/check_context.py run_crashout()",
            consequence=(
                "A failed roll about "
                f"{one_of_entries(GOAL_ENTRY_NAMES, LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)} "
                "adds no Dismay: the "
                "crashout still adds its fatigue and the conditions a card names."
            ),
            probe=CustomProbe(fn=_probe_dismay_condition_set),
            admin_model="QuirkConfig",
        ),
        ContentDependency(
            key="dismay-slows-mental-regain",
            label="Dismay's cut to mental fatigue regained",
            tier=DependencyTier.REQUIRED,
            consumer="world/fatigue/services.py fatigue_regain_percent()",
            consequence=(
                "Dismay does not slow recovery: a character with it regains mental "
                "fatigue in full every 8 in-character hours, and Sleep and Rest wipe it all."
            ),
            probe=CustomProbe(fn=_probe_dismay_slows_mental_regain),
            admin_model="ConditionTemplate",
        ),
        ContentDependency(
            key="opens-dreamside-property",
            label="Opens the dream side property",
            tier=DependencyTier.REQUIRED,
            consumer="world/vitals/services.py perceives_dreamside()",
            consequence=(
                "No sleeping character ever perceives the dream side: no condition can be "
                "marked as opening it. An unconscious character still does."
            ),
            probe=NamedRowsProbe(label="Property", names=(OPENS_DREAMSIDE_PROPERTY_NAME,)),
        ),
        ContentDependency(
            key="fury-degree-shares",
            label="Fury degree share per outcome tier",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/fury.py fury_intensity_for()",
            consequence=(
                "A Fury control roll that lands on a tier with no FuryDegreeShare row buys "
                "no intensity: the character surrenders control for nothing."
            ),
            probe=CustomProbe(fn=_probe_fury_degree_shares),
            admin_model="FuryDegreeShare",
        ),
        ContentDependency(
            key="fury-intensity-per-control",
            label="Intensity per control surrendered to Fury",
            tier=DependencyTier.REQUIRED,
            consumer="world/magic/services/fury.py fury_intensity_for()",
            consequence=(
                "Surrendering control to Fury buys no intensity at any roll: the trade is all cost."
            ),
            probe=FilteredRowProbe(
                label="StrainConfig",
                filters=(("intensity_per_control_surrendered__gt", 0),),
                absent_detail=(
                    "StrainConfig's intensity per control surrendered is 0 (or there is no "
                    "StrainConfig row)."
                ),
            ),
        ),
        ContentDependency(
            key="corruption-config",
            label="Corruption config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/corruption.py:60 get_corruption_config()",
            consequence=(
                "Corruption accrual runs on the model's field defaults rather than an authored "
                "row - staff have nothing to tune."
            ),
            probe=AnyRowProbe(label="CorruptionConfig"),
        ),
        ContentDependency(
            key="resonance-tiers",
            label="Resonance tiers",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/touchstone.py:19 touchstone_cast_bonus()",
            consequence=(
                "An equipped touchstone's tier contributes zero cast bonus - the tier-scaled term "
                "of the formula multiplies by nothing."
            ),
            probe=AnyRowProbe(label="ResonanceTier"),
        ),
        ContentDependency(
            key="resonance-alignment-boon-tiers",
            label="Resonance alignment boon tiers",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/services/resonance_environment.py:556 clear_resonance_alignment()"
            ),
            consequence=(
                "An aligned resonance environment grants no boon at any tier - there is no "
                "authored row for a character's alignment to qualify against."
            ),
            probe=AnyRowProbe(label="ResonanceAlignmentBoonTier"),
        ),
        ContentDependency(
            key="resonance-charge-steps",
            label="Resonance charge steps",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/resonance_charge.py charge_rows_for()",
            consequence="A room's charge reads as no band to a character who senses it.",
            probe=AnyRowProbe(label="ResonanceChargeStep"),
            admin_model="ResonanceEnvironmentConfig",
        ),
        ContentDependency(
            key="place-resist-check",
            label="A check rolled to resist a place",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/services/place_conditions.py, "
                "ResonanceEnvironmentConfig.resist_check_type"
            ),
            consequence=(
                "No place tests a player's cast: she can cast in the most charged place and "
                "rolls nothing to resist it."
            ),
            probe=FilteredRowProbe(
                label="ResonanceEnvironmentConfig",
                filters=(("resist_check_type__isnull", False),),
                absent_detail="The resonance environment config has no resist check.",
            ),
        ),
        ContentDependency(
            key="place-pairings",
            label="An affinity pairing with a place condition",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/models/resonance_environment.py "
                "AffinityInteractionManager.place_pairings()"
            ),
            consequence=(
                "No place puts a condition on a visitor: a player who walks into a charged "
                "place gets no warning, and her casts there are not tested."
            ),
            probe=FilteredRowProbe(
                label="AffinityInteraction",
                filters=(("place_condition__isnull", False),),
                absent_detail="No affinity pairing names a place condition.",
            ),
        ),
        ContentDependency(
            key="place-kindling-row",
            label="A kindling situation for a charged place",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/services/kindling.py KINDLING_EVIDENCE_FINDERS, "
                "Situation.PLACE_CHARGED"
            ),
            consequence=(
                "A charged place kindles nothing: a player's resonance is no stronger there "
                "than anywhere else."
            ),
            probe=FilteredRowProbe(
                label="KindlingSituation",
                filters=(("situation", Situation.PLACE_CHARGED), ("is_active", True)),
                absent_detail=("No active kindling situation is set to 'A place charged with it'."),
            ),
            admin_model="Affinity",
        ),
        ContentDependency(
            key="place-harm-condition",
            label="A harm condition on each place pairing that harms",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/services/place_conditions.py, AffinityInteraction.harm_condition"
            ),
            consequence=(
                "A place of that pairing harms nobody: a player who fails to resist it at "
                "the second stage loses no health."
            ),
            probe=CustomProbe(fn=_probe_place_harm_condition),
            admin_model="AffinityInteraction",
        ),
        ContentDependency(
            key="primal-moment-rows",
            label="A kindling situation for each clear moment",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/kindling_moments.py kindle_situation()",
            consequence=(
                "The moments listed kindle nothing: a player whose character lives for that "
                "feeling gets no kindling from them."
            ),
            probe=CustomProbe(fn=_probe_primal_moment_rows),
            admin_model="Resonance",
        ),
        ContentDependency(
            key="beginnings-ritual-grants",
            label="Beginnings ritual grants",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/ritual_knowledge.py:33 reconcile_ritual_knowledge()",
            consequence=(
                "A character's Beginning grants no ritual knowledge - that source of the "
                "reconciliation contributes nothing."
            ),
            probe=AnyRowProbe(label="BeginningsRitualGrant"),
        ),
        ContentDependency(
            key="path-ritual-grants",
            label="Path ritual grants",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/ritual_knowledge.py:33 reconcile_ritual_knowledge()",
            consequence=(
                "A character's Path grants no ritual knowledge - that source of the "
                "reconciliation contributes nothing."
            ),
            probe=AnyRowProbe(label="PathRitualGrant"),
        ),
        ContentDependency(
            key="distinction-ritual-grants",
            label="Distinction ritual grants",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/ritual_knowledge.py:33 reconcile_ritual_knowledge()",
            consequence=(
                "A character's Distinctions grant no ritual knowledge - that source of the "
                "reconciliation contributes nothing."
            ),
            probe=AnyRowProbe(label="DistinctionRitualGrant"),
        ),
        ContentDependency(
            key="tradition-ritual-grants",
            label="Tradition ritual grants",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/ritual_knowledge.py:33 reconcile_ritual_knowledge()",
            consequence=(
                "A character's Tradition grants no ritual knowledge - that source of the "
                "reconciliation contributes nothing."
            ),
            probe=AnyRowProbe(label="TraditionRitualGrant"),
        ),
        ContentDependency(
            key="codex-entry-ritual-grants",
            label="Codex entry ritual grants",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/ritual_knowledge.py:33 reconcile_ritual_knowledge()",
            consequence=(
                "A character's researched Codex entries grant no ritual knowledge - that source "
                "of the reconciliation contributes nothing."
            ),
            probe=AnyRowProbe(label="CodexEntryRitualGrant"),
        ),
        ContentDependency(
            key="distinction-resonance-grants",
            label="Distinction resonance grants",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/services/distinction_resonance.py:66 "
                "reconcile_distinction_resonance_grants()"
            ),
            consequence=(
                "A Distinction seeds no resonance for its holder - the character never gets "
                "claimed into the resonance the distinction is meant to open."
            ),
            probe=AnyRowProbe(label="DistinctionResonanceGrant"),
        ),
        ContentDependency(
            key="technique-variants",
            label="Technique variants",
            tier=DependencyTier.TUNING,
            consumer="world/magic/specialization/services.py:341 resolve_specialized_variant()",
            consequence=(
                "No resonance-specialized variant exists for any technique - specialization never "
                "changes which version of a technique a character casts."
            ),
            probe=AnyRowProbe(label="TechniqueVariant"),
        ),
        ContentDependency(
            key="aesthetic-axis-config",
            label="Aesthetic axis config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/mechanics/services.py:103 get_aesthetic_config()",
            consequence=(
                "Aesthetic axes run entirely on the model's field defaults - staff have no "
                "authored row to tune them through."
            ),
            probe=AnyRowProbe(label="AestheticAxisConfig"),
        ),
        ContentDependency(
            key="mission-categories",
            label="Mission categories",
            tier=DependencyTier.TUNING,
            consumer="world/missions/views.py:500 MissionCategoryViewSet",
            consequence="The mission category picker a player browses is empty.",
            probe=AnyRowProbe(label="MissionCategory"),
        ),
        ContentDependency(
            key="mission-assist-patterns",
            label="Mission assist patterns",
            tier=DependencyTier.TUNING,
            consumer="world/missions/services/support.py:130 _pattern_support_moves()",
            consequence=(
                "A group mission offers no generic assist moves - the pattern catalog a support "
                "character draws from is empty."
            ),
            probe=AnyRowProbe(label="MissionAssistPattern"),
        ),
        ContentDependency(
            key="mission-node-support-options",
            label="Mission node support options",
            tier=DependencyTier.TUNING,
            consumer="world/missions/services/support.py:102 _gem_support_moves()",
            consequence=(
                "No mission node offers an authored support move - a would-be helper has nothing "
                "gem-specific to contribute."
            ),
            probe=AnyRowProbe(label="MissionNodeSupportOption"),
        ),
        ContentDependency(
            key="mission-offer-details",
            label="Mission offer details",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/services.py:369 _mission_gates_pass()",
            consequence=(
                "No NPC ever offers a mission - a MISSION-kind offer with no details row fails "
                "closed before it can be shown."
            ),
            probe=AnyRowProbe(label="MissionOfferDetails"),
        ),
        ContentDependency(
            key="permit-offer-details",
            label="Permit offer details",
            tier=DependencyTier.TUNING,
            consumer="world/buildings/services.py:120 issue_permit()",
            consequence=(
                "No NPC issues a building permit - the offer has no permit details row to act on."
            ),
            probe=AnyRowProbe(label="PermitOfferDetails"),
        ),
        ContentDependency(
            key="loan-offer-details",
            label="Loan offer details",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/effects.py:263 grant_loan()",
            consequence="No NPC offers a loan - the offer has no loan details row to act on.",
            probe=AnyRowProbe(label="LoanOfferDetails"),
        ),
        ContentDependency(
            key="train-offer-details",
            label="Train offer details",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/effects.py:527 run_train_offer()",
            consequence=(
                "No NPC trains a technique - the offer has no training details row to act on."
            ),
            probe=AnyRowProbe(label="TrainOfferDetails"),
        ),
        ContentDependency(
            key="court-grant-offer-details",
            label="Court grant offer details",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/effects.py:309 raise_court_grant()",
            consequence=(
                "A court grant petition never resolves - the offer has no court grant details row "
                "to act on."
            ),
            probe=AnyRowProbe(label="CourtGrantOfferDetails"),
        ),
        ContentDependency(
            key="styling-offer-details",
            label="Styling offer details",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/effects.py:801 run_styling_offer()",
            consequence=(
                "No NPC restyles a character - the offer has no styling details row to act on."
            ),
            probe=AnyRowProbe(label="StylingOfferDetails"),
        ),
        ContentDependency(
            key="profile-recording-offer-details",
            label="Profile recording offer details",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/effects.py:891 run_profile_recording_offer()",
            consequence=(
                "The Archive sitting never runs - the offer has no profile-recording details row "
                "to act on."
            ),
            probe=AnyRowProbe(label="ProfileRecordingOfferDetails"),
        ),
        ContentDependency(
            key="name-cultures",
            label="Name cultures",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/instantiation.py:31 name_culture_for_room()",
            consequence=(
                "Every newly-instantiated NPC is named Sojourner, the hardcoded fallback, since "
                "no authored culture exists at any area or globally."
            ),
            probe=AnyRowProbe(label="NameCulture"),
        ),
        ContentDependency(
            key="name-culture-entries",
            label="Name culture entries",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/instantiation.py:60 _weighted_value()",
            consequence=(
                "An authored name culture yields no name parts to draw from - a culture with no "
                "entries produces an empty surname or given name."
            ),
            probe=AnyRowProbe(label="NameCultureEntry"),
        ),
        ContentDependency(
            key="personality-traits",
            label="Personality traits",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/personality.py:27 assign_random_personality()",
            consequence=(
                "A newly-instantiated NPC gets no likes or dislikes - there is no authored trait "
                "for the assignment to draw."
            ),
            probe=AnyRowProbe(label="PersonalityTrait"),
        ),
        ContentDependency(
            key="staffing-profiles",
            label="Staffing profiles",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/staffing.py:30 _profile_for()",
            consequence=(
                "A building never auto-staffs on activation - no building kind has an authored "
                "baseline crew."
            ),
            probe=AnyRowProbe(label="StaffingProfile"),
        ),
        ContentDependency(
            key="staffing-profile-lines",
            label="Staffing profile lines",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/staffing.py:37 ensure_staffing_for_building()",
            consequence=(
                "A building kind's staffing profile staffs nothing - the profile exists but names "
                "no role to place."
            ),
            probe=AnyRowProbe(label="StaffingProfileLine"),
        ),
        ContentDependency(
            key="regard-event-config",
            label="Regard event config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/npc_services/regard.py:41 get_regard_event_config()",
            consequence=(
                "NPC regard events run entirely on the model's field defaults - staff have no "
                "authored row to tune the story-vital threshold through."
            ),
            probe=AnyRowProbe(label="RegardEventConfig"),
        ),
        ContentDependency(
            key="durance-training-sites",
            label="Durance training sites",
            tier=DependencyTier.TUNING,
            consumer="world/progression/services/advancement.py:392 convene_durance_at_site()",
            consequence=(
                "No training site is active in the room, so a Durance rite can only be convened "
                "by an officiant directly - the site-based convene path finds nothing to "
                "officiate through."
            ),
            probe=AnyRowProbe(label="DuranceTrainingSite"),
        ),
        ContentDependency(
            key="legend-requirements",
            label="Legend requirements",
            tier=DependencyTier.TUNING,
            consumer="world/progression/services/spends.py:112 _check_requirements()",
            consequence=(
                "No class unlock is gated on Legend - the requirement type is wired into the "
                "check but no row uses it."
            ),
            probe=AnyRowProbe(label="LegendRequirement"),
        ),
        ContentDependency(
            key="edict-kinds",
            label="Edict kinds",
            tier=DependencyTier.TUNING,
            consumer="world/societies/proclamations.py:163 enact_edict()",
            consequence="No edict kind exists, so no edict can be enacted at all.",
            probe=AnyRowProbe(label="EdictKind"),
        ),
        ContentDependency(
            key="domain-crisis-types",
            label="Domain crisis types",
            tier=DependencyTier.TUNING,
            consumer="world/societies/houses/crisis_services.py:84 pick_crisis_type()",
            consequence=(
                "No domain crisis type exists, so a domain never spawns a crisis to resolve."
            ),
            probe=AnyRowProbe(label="DomainCrisisType"),
        ),
        ContentDependency(
            key="domain-crisis-type-options",
            label="Domain crisis type options",
            tier=DependencyTier.TUNING,
            consumer="world/societies/houses/crisis_services.py:184 pay_cost_for()",
            consequence=(
                "A spawned crisis offers no resolution path - the option list a player would pay "
                "a cost against is empty."
            ),
            probe=AnyRowProbe(label="DomainCrisisTypeOption"),
        ),
        ContentDependency(
            key="stature-bands",
            label="Stature bands",
            tier=DependencyTier.TUNING,
            consumer="world/societies/houses/stature_services.py:679 band_for_percentile()",
            consequence=(
                "Every house gets the same neutral predation odds and no stature headline - there "
                "is no authored band for its percentile to land in."
            ),
            probe=AnyRowProbe(label="StatureBand"),
        ),
        ContentDependency(
            key="prestige-rank-bands",
            label="Prestige rank bands",
            tier=DependencyTier.TUNING,
            consumer="world/societies/houses/stature_services.py:775 prestige_rank_band()",
            consequence=(
                "A house's prestige rank never drifts its prosperity - there is no authored band "
                "for its rank to land in."
            ),
            probe=AnyRowProbe(label="PrestigeRankBand"),
        ),
        ContentDependency(
            key="pact-kinds",
            label="Pact kinds",
            tier=DependencyTier.TUNING,
            consumer="world/societies/houses/pact_services.py:64 propose_org_pact()",
            consequence="No pact kind exists, so no organization pact can be proposed.",
            probe=AnyRowProbe(label="PactKind"),
        ),
        ContentDependency(
            key="philosophical-archetypes",
            label="Philosophical archetypes",
            tier=DependencyTier.TUNING,
            consumer="world/societies/scandal.py:67 scandalous_societies()",
            consequence=(
                "Scandal reactions ignore philosophy entirely - with no archetype authored, a "
                "deed's philosophical tags never read as scandal to any society."
            ),
            probe=AnyRowProbe(label="PhilosophicalArchetype"),
        ),
        ContentDependency(
            key="stance-archetypes",
            label="Stance archetypes",
            tier=DependencyTier.TUNING,
            consumer="world/societies/proclamations.py:63 apply_stance_reception()",
            consequence=(
                "No stance exists to proclaim - a persona has nothing to align a proclamation to."
            ),
            probe=AnyRowProbe(label="StanceArchetype"),
        ),
        ContentDependency(
            key="propaganda-campaign-tiers",
            label="Propaganda campaign tiers",
            tier=DependencyTier.TUNING,
            consumer="world/societies/propaganda.py:58 launch_propaganda_campaign()",
            consequence="No propaganda campaign can be launched at any tier.",
            probe=AnyRowProbe(label="PropagandaCampaignTier"),
        ),
        ContentDependency(
            key="ranking-displays",
            label="Ranking displays",
            tier=DependencyTier.TUNING,
            consumer="world/societies/ranking_services.py:280 render_ranking_display()",
            consequence=(
                "No leaderboard appears in the world - there is no authored display to render."
            ),
            probe=AnyRowProbe(label="RankingDisplay"),
        ),
        ContentDependency(
            key="legend-settlement-config",
            label="Legend settlement config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/societies/models.py:1927 LegendSettlementConfig.get_active_config()",
            consequence=(
                "Legend settlement runs entirely on the model's field defaults - staff have no "
                "authored row to tune it through."
            ),
            probe=AnyRowProbe(label="LegendSettlementConfig"),
        ),
        ContentDependency(
            key="renown-magnitude-awards",
            label="Renown magnitude awards",
            tier=DependencyTier.TUNING,
            consumer="world/societies/renown.py:413 _magnitude_awards()",
            consequence=(
                "Renown falls back to the built-in magnitude constants rather than a staff- "
                "editable row - the table exists precisely so staff can retune these without a "
                "deploy, and an empty one means they can't."
            ),
            probe=AnyRowProbe(label="RenownMagnitudeAward"),
        ),
        ContentDependency(
            key="scene-round-defaults-config",
            label="Scene round defaults config singleton",
            tier=DependencyTier.TUNING,
            consumer="world/scenes/models.py:1743 get_scene_round_defaults_config()",
            consequence=(
                "Scene rounds run entirely on the model's field defaults - staff have no authored "
                "row to tune them through."
            ),
            probe=AnyRowProbe(label="SceneRoundDefaultsConfig"),
        ),
        ContentDependency(
            key="weather-transitions",
            label="Weather transitions",
            tier=DependencyTier.TUNING,
            consumer="world/weather/services.py:240 _pick_next_weather()",
            consequence=(
                "Weather rolls draw from the flat global pool for every region - an authored "
                "transition table never narrows the roll to what makes sense for that region's "
                "climate."
            ),
            probe=AnyRowProbe(label="WeatherTransition"),
        ),
        ContentDependency(
            key="weather-type-shelters",
            label="Weather type shelters",
            tier=DependencyTier.TUNING,
            consumer="world/weather/services.py:202 apply_weather_exposure()",
            consequence=(
                "Weather gives no hazard shelter of any kind - a sheltered location is exposed "
                "exactly as much as an open one."
            ),
            probe=AnyRowProbe(label="WeatherTypeShelter"),
        ),
        ContentDependency(
            key="creation-prices",
            label="Prices offered in character creation",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/creation_personalization.py "
            "creation_personalization_options()",
            consequence="The Gift stage offers no price for any technique.",
            probe=FilteredRowProbe(
                label="Restriction",
                filters=(("kind", "price"), ("creation_point_cost__isnull", False)),
                absent_detail="No PRICE restriction carries a creation_point_cost.",
            ),
        ),
        ContentDependency(
            key="price-components-active",
            label="Price components from active item templates",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/technique_personalization.py price_paid_for_cast()",
            consequence=(
                "A price that consumes an item nobody can make any more stops being paid "
                "once the last one is spent: its casts lose the price's power, clause and "
                "condition without a word."
            ),
            probe=CustomProbe(fn=_probe_price_components_active),
            admin_model="Restriction",
        ),
        ContentDependency(
            key="creation-flourishes",
            label="Thread perks offered in character creation",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/creation_personalization.py "
            "creation_personalization_options()",
            consequence="The Gift stage offers no flourish.",
            probe=FilteredRowProbe(
                label="ThreadPerk",
                filters=(("creation_point_cost__isnull", False),),
                absent_detail="No thread perk carries a creation_point_cost.",
            ),
        ),
        ContentDependency(
            key="thread-perk-points",
            label="Thread perk points per level",
            tier=DependencyTier.REQUIRED,
            consumer=(
                "world/magic/services/perks.py _earned(), perk_points() and buy_thread_perk()"
            ),
            consequence=("No thread earns perk points, so a player cannot buy any thread perk."),
            probe=CustomProbe(fn=_probe_perk_points_lane),
            admin_model="ModifierLevelBaseline",
        ),
        ContentDependency(
            key="thread-perks-that-do-nothing",
            label="Thread perks that do nothing",
            tier=DependencyTier.TUNING,
            consumer=(
                "world/magic/services/perks.py sync_thread_perks(); "
                "world/magic/services/perk_casts.py; "
                "world/covenants/focus_picks.py holder_has_pick()"
            ),
            consequence=(
                "A player can buy this perk and gains nothing from it: no condition with an "
                "effect, vow row or cast payload reaches her."
            ),
            probe=CustomProbe(fn=_probe_perks_that_do_nothing),
            admin_model="ThreadPerk",
        ),
        ContentDependency(
            key="creation-forms",
            label="Specialized forms offered in character creation",
            tier=DependencyTier.TUNING,
            consumer="world/magic/services/creation_personalization.py "
            "creation_personalization_options()",
            consequence="The Gift stage offers no early specialized form.",
            probe=FilteredRowProbe(
                label="TechniqueVariant",
                filters=(("creation_point_cost__isnull", False),),
                absent_detail="No technique variant carries a creation_point_cost.",
            ),
        ),
        ContentDependency(
            key="personalization-copy",
            label="Make-it-yours panel lines",
            tier=DependencyTier.TUNING,
            consumer="frontend/src/character-creation/components/gift/PersonalizationPanel.tsx",
            consequence="Players see stock labels and no explanations on the Gift stage's "
            "make-it-yours panel.",
            probe=CustomProbe(fn=_probe_personalization_copy),
            admin_model="CGExplanation",
        ),
        ContentDependency(
            key="pick-a-family-paragraph",
            label="Pick a Family paragraph",
            tier=DependencyTier.TUNING,
            consumer="frontend/src/character-creation/components/lineage/HousesOverview.tsx",
            consequence="Players see the houses of their realm with no paragraph above them.",
            probe=FilteredRowProbe(
                label="CGExplanation",
                filters=(("key", "family_overview_intro"), ("text__regex", r"\S")),
                absent_detail="The family_overview_intro text is not written.",
            ),
        ),
        ContentDependency(
            key="standoff-cause-glosses",
            label="Standoff cause glosses",
            tier=DependencyTier.TUNING,
            consumer="world/standoffs/services/view.py _cause_gloss()",
            consequence=("A revealed cause shows its name with no one-line explanation under it."),
            probe=CustomProbe(fn=_probe_standoff_cause_glosses),
            admin_model="StandoffCauseGloss",
        ),
        ContentDependency(
            key="standoff-ending-awards",
            label="Standoff ending awards",
            tier=DependencyTier.TUNING,
            consumer="world/standoffs/services/ending.py ending_award()",
            consequence=(
                "The terms that end a standoff earn no resonance, renown or legend deed of "
                "their own; only the kindling path pays."
            ),
            probe=AnyRowProbe(label="StandoffEndingAward"),
            admin_model="StandoffEndingAward",
        ),
        ContentDependency(
            key="standoff-creature-languages",
            label="Standoff creature languages",
            tier=DependencyTier.TUNING,
            consumer="world/standoffs/services/language.py language_refusal()",
            consequence=(
                "Verbal approaches never work on these creatures, because they understand no "
                "language; terms and gestures still do."
            ),
            probe=CustomProbe(fn=_probe_standoff_creature_languages),
            admin_model="CreatureTemplate",
        ),
        ContentDependency(
            key="standoff-config",
            label="Standoff settings singleton",
            tier=DependencyTier.REQUIRED,
            consumer="world/standoffs/models.py StandoffConfig.load()",
            consequence=(
                "The standoff settings row is missing or incomplete (read check, terms "
                "check, pass condition and turn condition must all be set); players "
                "can only fight."
            ),
            probe=FilteredRowProbe(
                label="StandoffConfig",
                filters=(
                    ("read_check_type__isnull", False),
                    ("terms_check_type__isnull", False),
                    ("pass_condition__isnull", False),
                    ("turn_condition__isnull", False),
                ),
                absent_detail="No StandoffConfig row has all four of its links set.",
            ),
        ),
        ContentDependency(
            key="standoff-approaches",
            label="Standoff approaches",
            tier=DependencyTier.REQUIRED,
            consumer="world/standoffs/models.py StandoffApproach",
            consequence="Standoffs offer no approaches; players can only fight.",
            probe=AnyRowProbe(label="StandoffApproach"),
        ),
        ContentDependency(
            key="association-config",
            label="Association settings singleton",
            tier=DependencyTier.TUNING,
            consumer="world/societies/association.py AssociationConfig.load()",
            consequence=(
                "Faction rules that test association use the example thresholds: a former "
                "member for 2 in-game years, steady work at 3 missions in 90 in-game days."
            ),
            probe=AnyRowProbe(label="AssociationConfig"),
            admin_model="AssociationConfig",
        ),
        ContentDependency(
            key="standoff-terms",
            label="Standoff terms",
            tier=DependencyTier.REQUIRED,
            consumer="world/standoffs/models.py StandoffTerms",
            consequence="Standoffs offer no terms; players can only fight.",
            probe=AnyRowProbe(label="StandoffTerms"),
        ),
        # --- Missing combat content flags (#4906) ----------------------------------------
        *combat_role_declarations(),
    )


def _name_batch_label(probe: ContentProbe) -> str | None:
    """The model label whose row names this probe wants batch-fetched, or None.

    `AnyRowProbe`, `FilteredRowProbe` and `CustomProbe` all resolve themselves and
    never read `known_names`, so they return None here even when they do name a
    model label.
    """
    if not probe.participates_in_name_batch():
        return None
    return probe.model_label()


def _batch_known_names(dependencies: Sequence[ContentDependency]) -> dict[str, frozenset[str]]:
    """One `values_list("name", flat=True)` per distinct model label, never one per probe.

    The names are returned in their authored case. A shared model label can carry
    both case-sensitive and case-insensitive declarations, so casefolding is left
    to each probe's `resolve()`.
    """
    named_labels = {
        label for dep in dependencies if (label := _name_batch_label(dep.probe)) is not None
    }
    return {
        label: frozenset(apps.get_model("arxii", label).objects.values_list("name", flat=True))
        for label in named_labels
    }


def collect_required_content() -> RequiredContentSnapshot:
    """Resolve every declared `ContentDependency` into a `RequiredContentSnapshot`.

    `_batch_known_names` does the name batching (one query per distinct model
    label, never one per declaration) and passes the exact-case result to each
    such probe's `resolve()`, which casefolds on its own when
    `case_insensitive=True`. The names are not lowercased here: a shared model
    label can carry both case-sensitive and case-insensitive declarations (e.g.
    `ConditionTemplate` is all case-insensitive today, but nothing stops a future
    case-sensitive declaration on the same model), so the exact case must survive
    to `resolve()` for it to decide.
    """
    dependencies = build_registry(_declarations())
    known_names_by_label = _batch_known_names(dependencies)

    missing_required: list[DependencyRow] = []
    present_required: list[DependencyRow] = []
    missing_tuning: list[DependencyRow] = []
    present_tuning: list[DependencyRow] = []

    for dependency in dependencies:
        label = _name_batch_label(dependency.probe)
        known_names = known_names_by_label[label] if label is not None else None
        row = DependencyRow(dependency=dependency, result=dependency.probe.resolve(known_names))
        if dependency.tier == DependencyTier.REQUIRED:
            (present_required if row.result.present else missing_required).append(row)
        else:
            (present_tuning if row.result.present else missing_tuning).append(row)

    return RequiredContentSnapshot(
        missing_required=missing_required,
        present_required=present_required,
        missing_tuning=missing_tuning,
        present_tuning=present_tuning,
    )
