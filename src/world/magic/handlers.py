"""Per-character handlers for the resonance/thread surface (Spec A §3.7).

These handlers wire onto the ``Character`` typeclass alongside the established
``character.traits`` etc. handlers. They cache per-character data via
``django.utils.functional.cached_property`` and rely on service functions to
call ``.invalidate()`` after mutation.
"""

from __future__ import annotations

from decimal import Decimal
import logging
from typing import TYPE_CHECKING

from django.utils.functional import cached_property

from evennia_extensions.cached_property import pop_cached_rows
from world.magic.constants import SHIP_VITAL_BONUS_TARGETS, EffectKind, TargetKind
from world.magic.models import CharacterResonance, Thread, ThreadPullEffect, ThreadResonance
from world.magic.models.techniques import Technique
from world.magic.services.pull_effects import get_pull_effects_for_thread
from world.magic.services.resonance import _anchor_ambiently_active, resolve_gift_ids_by_technique
from world.magic.services.threads import thread_level_multiplier

if TYPE_CHECKING:
    from collections.abc import Mapping

    from typeclasses.characters import Character
    from world.conditions.models import ConditionInstance, DamageType
    from world.magic.models import CapabilityPowerConfig, CharacterTechnique, Facet, Resonance
    from world.magic.types.pull import PullActionContext

logger = logging.getLogger(__name__)


class CharacterThreadHandler:
    """Handler for a character's owned threads (Spec A §3.7).

    Cached list of all threads owned by the character's CharacterSheet, with
    select_related on the resonance + each typed-FK target column so anchor
    walks don't fire follow-up queries.
    """

    def __init__(self, character: Character) -> None:
        self.character = character

    @cached_property
    def _all(self) -> list[Thread]:
        # CharacterSheet uses the ObjectDB pk as its own pk (primary_key=True
        # on CharacterSheet.character), so owner_id == character.pk.  Filtering
        # by the raw id avoids a round-trip SELECT on character_sheets_charactersheet
        # that the ``self.character.sheet_data`` reverse accessor would trigger
        # — the Django FK descriptor cache is not reliably populated across the
        # SharedMemoryModel identity-map boundary, so every ``character.sheet_data``
        # access without a prior cache warm-up issues a fresh query (#1581).
        return list(
            Thread.objects.filter(
                owner_id=self.character.pk, retired_at__isnull=True
            ).select_related(
                "resonance__affinity",
                "target_trait",
                "target_technique",
                "target_relationship",
                "target_capstone__relationship",
                "target_facet",
                "target_covenant_role",
                "target_gift",
                "target_mantle__item_instance",
                "target_sanctum_details__feature_instance__room_profile",
            )
        )

    @cached_property
    def _rows_by_thread(self) -> dict[int, list[tuple[Resonance, int]]]:
        """Each thread's ``(resonance, amount)`` rows, leading first (Meta ordering), one query.

        Held here and not as a ``prefetch_related`` on the threads: threads are idmapper
        instances, which keep a prefetch cache across reloads and would serve rows from
        before an imbue (#5123). Services that write rows call ``invalidate()``.
        """
        out: dict[int, list[tuple[Resonance, int]]] = {}
        rows = ThreadResonance.objects.filter(
            thread__owner_id=self.character.pk, thread__retired_at__isnull=True
        ).select_related("resonance__affinity")
        for row in rows:
            out.setdefault(row.thread_id, []).append((row.resonance, row.amount))
        return out

    def resonances_of(self, thread: Thread) -> list[Resonance]:
        """The resonances ``thread`` holds a row for (at any amount), leading first."""
        return [resonance for resonance, _amount in self._rows_by_thread.get(thread.pk, [])]

    def rows_of(self, thread: Thread) -> list[tuple[Resonance, int]]:
        """``thread``'s ``(resonance, amount)`` rows, leading first (empty when it has none)."""
        return self._rows_by_thread.get(thread.pk, [])

    def amount_of(self, thread: Thread, resonance: Resonance) -> int | None:
        """How much of ``resonance`` ``thread`` holds, or None when it holds no row for it."""
        for held, amount in self._rows_by_thread.get(thread.pk, []):
            if held.pk == resonance.pk:
                return amount
        return None

    def all(self) -> list[Thread]:
        """Return all threads owned by this character."""
        return self._all

    def by_resonance(self, resonance: Resonance) -> list[Thread]:
        """Return threads filtered to a single resonance."""
        return [t for t in self._all if t.resonance_id == resonance.pk]

    def thread_for_facet(self, facet: Facet) -> Thread | None:
        """Return the active FACET-kind thread anchored to ``facet``, if any."""
        for thread in self._all:
            if thread.target_kind == TargetKind.FACET and thread.target_facet_id == facet.pk:
                return thread
        return None

    def threads_of_kind(self, kind: str) -> list[Thread]:
        """Return all active threads with the given ``target_kind``."""
        return [t for t in self._all if t.target_kind == kind]

    def with_anchor_involved(self, action_context: object) -> list[Thread]:
        """Return threads whose anchor is in scope for the given action.

        Spec §3.7 lines 974–976. Implementation is deferred to a future phase
        that lands the action-context plumbing needed to decide "anchor in
        scope" outside the pull pipeline. Passive VITAL_BONUS routing (Phase
        13) does not need this because all Thread typed FKs use
        ``on_delete=PROTECT`` — see ``passive_vital_bonuses`` for details.
        """
        msg = "with_anchor_involved awaits action-context plumbing in a future phase."
        raise NotImplementedError(msg)

    def passive_vital_bonuses(self, vital_target: str) -> int:
        """Sum tier-0 VITAL_BONUS scaled values across the character's threads.

        Spec §3.7 lines 977–979, §5.5 lines 1533–1547, §5.8 lines 1640–1657.

        Aggregates passive (tier-0) VITAL_BONUS rows for every thread the
        character owns, filtered by ``vital_target``. Scaling uses the same
        formula as active pulls: ``level_multiplier = thread_level_multiplier(thread.level)``
        (#1718) times the authored ``vital_bonus_amount``. ``min_thread_level``
        filters rows that require a higher thread investment.

        Anchor-in-scope filter: §5.8 requires that only threads "whose anchor
        is currently in scope" contribute passively. All typed FKs on Thread
        use ``on_delete=PROTECT``, so any deletion of a referenced anchor
        object raises ProtectedError — the thread itself can never outlive its
        anchor. Therefore every existing Thread row always has its anchor in
        scope; no runtime filter is needed. (Do not replace this comment with a
        call to ``with_anchor_involved`` — that stub is for action-scoped
        queries, a different concept.)

        Query strategy: batch-fetch all matching ThreadPullEffect rows in a
        single query keyed by ``(target_kind, resonance_id)`` pairs, then
        apply per-thread level multipliers in Python to avoid N+1 queries.
        Pulled (tier 1+) contributions live on ``CharacterCombatPullHandler``.

        **Ship targets are not character vitals (#2736).** ``VitalBonusTarget`` also
        carries ``SHIP_HULL``/``SHIP_HANDLING``/``SHIP_ARMAMENT``, authored on
        ``TargetKind.SANCTUM`` rows and read by ``world/ships/sanctum_bonus.py``. A
        character who wove a Sanctum thread onto a ship owns that thread personally, so
        those rows are reachable from here — the early return is what keeps a ship's
        hull rating from being paid out as a personal vital. No caller passes a ship
        target today, so this is a forward guard rather than a live-defect fix; it is
        here because the leak is silent (a wrong number, not an error) if one ever does.
        """
        if vital_target in SHIP_VITAL_BONUS_TARGETS:
            return 0

        threads = self._all
        if not threads:
            return 0

        from django.db.models import Q  # noqa: PLC0415

        # GIFT threads require gift-specific preference logic and are handled
        # separately from the non-GIFT batch to avoid cross-gift row leakage.
        gift_threads = [t for t in threads if t.target_kind == TargetKind.GIFT]
        non_gift_threads = [t for t in threads if t.target_kind != TargetKind.GIFT]

        # --- Non-GIFT batch (unchanged behaviour) ---
        # Build lookup: (target_kind, resonance_id) → HIGHEST thread level for
        # that key, so we apply the right multiplier after the batched query.
        # Two threads of one kind on the same resonance (e.g. two COVENANT_ROLE
        # roles, or two TRAIT anchors) share a key; the bonus applies once,
        # scaled by the best qualifying thread (#1009). A plain dict
        # comprehension would let the last-iterated thread win
        # nondeterministically (Thread has no Meta.ordering).
        thread_level: dict[tuple[str, int], int] = {}
        for t in non_gift_threads:
            key = (t.target_kind, t.resonance_id)
            thread_level[key] = max(thread_level.get(key, 0), t.level)

        non_gift_effects: list[ThreadPullEffect] = []
        if thread_level:
            q = Q()
            for target_kind, resonance_id in thread_level:
                q |= Q(target_kind=target_kind, resonance_id=resonance_id)
            non_gift_effects = list(
                ThreadPullEffect.objects.filter(
                    q,
                    tier=0,
                    effect_kind=EffectKind.VITAL_BONUS,
                    vital_target=vital_target,
                    target_gift__isnull=True,  # exclude gift-specific rows from batch
                ).exclude(vital_bonus_amount__isnull=True)
            )

        # --- GIFT threads: prefer gift-specific, fall back to null (per-thread) ---
        total = self._gift_vital_bonus_total(gift_threads, vital_target)

        # --- Non-GIFT: sum contributions ---
        for row in non_gift_effects:
            level = thread_level.get((row.target_kind, row.resonance_id), 0)
            if row.min_thread_level > level:
                continue
            multiplier = thread_level_multiplier(level)
            total += row.vital_bonus_amount * multiplier
        # round(), not int() truncation: thread_level_multiplier (#1718) returns a
        # fractional Decimal for levels 1-9, so `total` may now be a Decimal;
        # rounding to the nearest int is fairer to the player than flooring, and
        # this method's return type is `int`.
        return round(total)

    @staticmethod
    def _gift_vital_bonus_total(gift_threads: list[Thread], vital_target: str) -> Decimal | int:
        """Sum tier-0 VITAL_BONUS for GIFT threads, gift-specific rows preferred.

        Extracted from ``passive_vital_bonuses`` to keep that method under the
        complexity ceiling. GIFT threads cannot join the batched non-GIFT query: each
        needs ``get_pull_effects_for_thread``'s gift-specific-then-null preference, or
        one gift's authored row would leak onto another gift's thread. Returns an
        unrounded running total — the caller rounds once, after folding in the non-GIFT
        half.
        """
        total: Decimal | int = 0
        for t in gift_threads:
            rows = get_pull_effects_for_thread(
                t,
                t.resonance,
                tier=0,
                effect_kind=EffectKind.VITAL_BONUS,
                vital_target=vital_target,
            )
            multiplier = thread_level_multiplier(t.level)
            for row in rows:
                if row.min_thread_level > t.level or row.vital_bonus_amount is None:
                    continue
                total += row.vital_bonus_amount * multiplier
        return total

    def passive_damage_type_resistance(self, damage_type: DamageType) -> int:
        """Sum flat tier-0 RESISTANCE for one damage type across owned threads (#1580).

        The species-gift thread's RESISTANCE effect offsets the species drawback's
        ``ConditionResistanceModifier`` vulnerability on the same incoming-damage
        subtraction in ``apply_damage_to_participant``. Unlike VITAL_BONUS, the
        passive contribution is FLAT (not scaled by ``level_multiplier``) — the
        ``min_thread_level`` gate is the level mechanism (the resistance switches on
        at a threshold). A null ``resistance_damage_type`` matches any damage type
        (parity with null ``ConditionResistanceModifier`` rows).

        Mirrors ``passive_vital_bonuses``: GIFT threads use gift-specific preference
        (a gift-specific row wins over a null-gift fallback) and are resolved
        per-thread; non-GIFT threads are batched in a single query.
        """
        threads = self._all
        if not threads:
            return 0
        gift_threads = [t for t in threads if t.target_kind == TargetKind.GIFT]
        non_gift_threads = [t for t in threads if t.target_kind != TargetKind.GIFT]
        return self._gift_resistance_total(gift_threads, damage_type) + (
            self._non_gift_resistance_total(non_gift_threads, damage_type)
        )

    @staticmethod
    def _resistance_matches(row: ThreadPullEffect, damage_type: DamageType) -> bool:
        """True iff a RESISTANCE row covers ``damage_type`` (null = all types)."""
        return row.resistance_damage_type_id in (damage_type.pk, None)

    def _gift_resistance_total(self, gift_threads: list[Thread], damage_type: DamageType) -> int:
        """Flat RESISTANCE total from GIFT threads (gift-specific preference, per-thread)."""
        total = 0
        for t in gift_threads:
            rows = get_pull_effects_for_thread(
                t, t.resonance, tier=0, effect_kind=EffectKind.RESISTANCE
            )
            for row in rows:
                if row.min_thread_level > t.level or row.resistance_amount is None:
                    continue
                if self._resistance_matches(row, damage_type):
                    total += row.resistance_amount
        return total

    def _non_gift_resistance_total(
        self, non_gift_threads: list[Thread], damage_type: DamageType
    ) -> int:
        """Flat RESISTANCE total from non-GIFT threads (single batched query)."""
        if not non_gift_threads:
            return 0

        from django.db.models import Q  # noqa: PLC0415

        thread_level: dict[tuple[str, int], int] = {}
        for t in non_gift_threads:
            key = (t.target_kind, t.resonance_id)
            thread_level[key] = max(thread_level.get(key, 0), t.level)

        q = Q()
        for target_kind, resonance_id in thread_level:
            q |= Q(target_kind=target_kind, resonance_id=resonance_id)
        rows = ThreadPullEffect.objects.filter(
            q,
            tier=0,
            effect_kind=EffectKind.RESISTANCE,
            target_gift__isnull=True,
        ).exclude(resistance_amount__isnull=True)

        total = 0
        for row in rows:
            level = thread_level.get((row.target_kind, row.resonance_id), 0)
            if row.min_thread_level > level or not self._resistance_matches(row, damage_type):
                continue
            total += row.resistance_amount
        return total

    def passive_capability_grants(self) -> dict[int, int]:
        """Return CapabilityType PK -> value granted by tier-0 CAPABILITY_GRANT effects.

        Thin accessor over the per-handler cached grant dict
        (``_passive_capability_grants_cache``). Cleared by ``invalidate()``
        alongside ``_all`` so a sweep over many techniques reuses one memoized
        result (one set of queries per character per request, not per
        requirement). ``set(handler.passive_capability_grants())`` still yields
        the granted CapabilityType PKs (dict iteration is over keys) — the
        shape callers that only care about membership (e.g.
        ``world.covenants.services``) already rely on.
        """
        return self._passive_capability_grants_cache

    @cached_property
    def _passive_capability_grants_cache(self) -> dict[int, int]:
        """Compute CapabilityType PK -> value granted by tier-0 CAPABILITY_GRANT effects.

        Derive-on-read mirror of ``passive_vital_bonuses``. For COVENANT_ROLE
        threads the grant only applies while the character holds an active,
        *engaged* CharacterCovenantRole for that role (Slice A §3.6 / #751).
        Other thread kinds always pass (anchor-in-scope via PROTECT — see
        ``passive_vital_bonuses``). Single batched query; no N+1.

        **#2708 magnitude curve — two distinct sources, only one is curved.**
        ``ThreadPullEffect`` CAPABILITY_GRANT rows are thread-sourced: they carry a
        level (via the granting thread) and a ``capability_grant_value`` base, so
        each qualifying thread's contribution is run through
        ``grant_points_from_power(row.capability_grant_value, power=context_free_power,
        sensitivity=thread_level_multiplier(thread.level))`` — a level-10 thread now
        outweighs a level-1 thread granting the same capability, where before both
        contributed an identical flat +1. ``CovenantRole.granted_capabilities`` (#2022,
        the M2M listed directly on an engaged role) is NOT thread-sourced — it has no
        thread, no level, and no ``capability_grant_value`` to curve — so it stays flat
        at 1, exactly as before. Curving it would mean inventing a sensitivity for a
        source that has none. ``power`` is ``context_free_power`` (Task 2): a passive
        grant is not tied to any one cast, so the context-free power baseline is the
        only power figure available here. ``CapabilityPowerConfig`` is fetched ONCE for
        the whole cache build and threaded through every ``grant_points_from_power``
        call — never once per grant (the N+1 shape #2708 review already caught twice
        elsewhere in this file). Multiple sources granting the same capability fold via
        MAX, not sum (ADR-0034 individuation), matching ``_get_technique_sources``.
        """
        threads = self._all
        if not threads:
            return {}

        from django.db.models import Q  # noqa: PLC0415

        from world.magic.services.capability_curve import (  # noqa: PLC0415
            get_capability_power_config,
        )

        # GIFT threads require gift-specific preference logic; separate them from
        # the non-GIFT batch to avoid cross-gift row leakage.
        gift_threads = [t for t in threads if t.target_kind == TargetKind.GIFT]
        non_gift_threads = [t for t in threads if t.target_kind != TargetKind.GIFT]

        threads_by_key: dict[tuple[str, int], list[Thread]] = {}
        for t in non_gift_threads:
            threads_by_key.setdefault((t.target_kind, t.resonance_id), []).append(t)

        non_gift_effects: list[ThreadPullEffect] = []
        if threads_by_key:
            q = Q()
            for target_kind, resonance_id in threads_by_key:
                q |= Q(target_kind=target_kind, resonance_id=resonance_id)
            non_gift_effects = list(
                ThreadPullEffect.objects.filter(
                    q,
                    tier=0,
                    effect_kind=EffectKind.CAPABILITY_GRANT,
                    target_gift__isnull=True,  # exclude gift-specific rows from batch
                )
                .exclude(capability_grant__isnull=True)
                .select_related("capability_grant")
            )

        from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

        engaged_role_ids = set(
            CharacterCovenantRole.objects.filter(
                character_sheet=self.character.sheet_data,
                engaged=True,
                left_at__isnull=True,
            ).values_list("covenant_role_id", flat=True)
        )

        config = get_capability_power_config()  # fetched once for the whole build
        power = self.context_free_power

        granted: dict[int, int] = {}

        def _fold(capability_id: int, value: int) -> None:
            granted[capability_id] = max(granted.get(capability_id, 0), value)

        # Non-GIFT batch processing: curved per qualifying thread.
        for capability_id, value in self._non_gift_capability_grant_ids(
            non_gift_effects, threads_by_key, engaged_role_ids, power=power, config=config
        ).items():
            _fold(capability_id, value)

        # GIFT threads: prefer gift-specific, fall back to null (per-thread), curved.
        for capability_id, value in self._gift_capability_grant_ids(
            gift_threads, config=config
        ).items():
            _fold(capability_id, value)

        # #2022: Role-granted capabilities from the CovenantRole.granted_capabilities
        # M2M — these are capabilities directly listed on the role (not via
        # ThreadPullEffect). They apply while the role is engaged. No thread, no
        # level, no capability_grant_value — flat 1, never curved.
        if engaged_role_ids:
            from world.covenants.models import CovenantRole  # noqa: PLC0415

            role_capability_ids = set(
                CovenantRole.objects.filter(
                    pk__in=engaged_role_ids,
                ).values_list("granted_capabilities", flat=True)
            )
            role_capability_ids.discard(None)
            for capability_id in role_capability_ids:
                _fold(capability_id, 1)

        return granted

    @staticmethod
    def _non_gift_capability_grant_ids(
        non_gift_effects: list[ThreadPullEffect],
        threads_by_key: dict[tuple[str, int], list[Thread]],
        engaged_role_ids: set[int],
        *,
        power: int,
        config: CapabilityPowerConfig | None,
    ) -> dict[int, int]:
        """Return CapabilityType PK -> curved value for the non-GIFT batch (#2708).

        Extracted from ``_passive_capability_grants_cache`` to keep that method below
        the complexity ceiling. Preserves the pre-#2708 gates unchanged (``min_thread_level``
        and the COVENANT_ROLE engagement check) — only the magnitude, via
        ``grant_points_from_power``, is new. Multiple qualifying threads for the same row
        fold via MAX (ADR-0034 individuation).
        """
        from world.magic.services.capability_curve import grant_points_from_power  # noqa: PLC0415

        granted: dict[int, int] = {}
        for row in non_gift_effects:
            candidates = threads_by_key.get((row.target_kind, row.resonance_id), [])
            for t in candidates:
                if row.min_thread_level > t.level:
                    continue
                if (
                    row.target_kind == TargetKind.COVENANT_ROLE
                    and t.target_covenant_role_id not in engaged_role_ids
                ):
                    continue
                value = grant_points_from_power(
                    row.capability_grant_value,
                    power=power,
                    sensitivity=thread_level_multiplier(t.level),
                    config=config,
                )
                granted[row.capability_grant_id] = max(
                    granted.get(row.capability_grant_id, 0), value
                )
        return granted

    @cached_property
    def context_free_power(self) -> int:
        """Power contributions that hold regardless of what the character is doing (#2708).

        Derived with ``channeled_intensity=0`` and ``technique=None``, so it carries the
        character-level term plus globally-scoped (null-scoped) character and condition
        modifiers, and nothing technique- or thread-contextual. Gift-scoped aura and
        touchstone terms return 0 without a technique by construction.

        ``applicable_threads=[]`` is passed explicitly but is not load-bearing:
        ``_derive_power`` normalizes ``None`` to ``[]`` internally
        (``applicable_threads or []``), so ``None``, ``[]``, and omitting the kwarg are
        byte-identical here. The thread term below is zero because nothing populates the
        list, not because ``[]`` suppresses any resolution — no layer anywhere resolves a
        character's real threads on its own. A later contextual thread term must actively
        resolve and pass a populated list; nothing here is primed to switch on.

        Memoized here rather than recomputed per grant: ``_derive_power`` costs roughly a
        dozen queries, and the agency oracle sweeps every known technique. One derivation
        per character per request keeps that sweep constant-query. Cleared by
        ``invalidate()`` alongside ``_all``.

        **STALENESS CONTRACT (#2708 C1 review, I2 — read before adding a POWER source):**
        this ``cached_property`` lives on ``CharacterThreadHandler``, which hangs off
        ``character.threads`` — a ``cached_property`` on the ``Character`` typeclass, so
        it survives as long as the underlying ``ObjectDB`` stays resident in the
        SharedMemoryModel idmapper, NOT just one request. ``invalidate()`` is called only
        from ~6 thread/covenant/gift mutation sites (``world/covenants/services.py``,
        ``world/magic/specialization/services.py``, ``world/magic/services/crossing.py``,
        ``world/magic/services/signature.py``, ``world/magic/services/threads.py``). But
        the value this method derives now depends on ``get_modifier_breakdown`` +
        ``get_condition_modifier_breakdown`` (null-scoped POWER contributions from
        distinctions/species/equipment AND conditions) and, via the power-term providers,
        ``sheet.current_level``. NOTHING in ``world.conditions`` (applying/removing a
        POWER-boosting condition), ``world.progression`` (leveling), or
        ``world.distinctions`` (granting/revoking a POWER-scoped distinction) calls
        ``threads.invalidate()``. A character who gains such a condition, levels, or
        gains a distinction after this property is first read keeps the STALE value —
        and, symmetrically, keeps an inflated value after a boosting condition expires —
        until something on the thread/covenant/gift list happens to invalidate the whole
        handler. Pre-#2708 this cache held only thread-derived data, so its invalidation
        contract was exactly right; #2708 widened what it depends on without widening who
        clears it. Fixing this needs either (a) invalidating from every condition/
        progression/distinction write path that touches a POWER-category
        ``ModifierTarget`` (broad, cross-app, real risk of missing a site — the same
        failure shape that created this gap), or (b) narrowing this cache's scope so it
        cannot outlive the state it reads (conflicts with the O(1)-sweep reason it's
        memoized here at all, per the ``_get_technique_sources`` query-count
        regression tests). Neither is safely
        scoped to a fold-in fix; this docstring is the deliberate (c) — flag it loudly
        for whoever turns the curve on (i.e. creates the first ``CapabilityPowerConfig``
        row), since that is the moment this staleness starts actually moving capability
        magnitudes rather than being inert.
        """
        from world.magic.services.techniques import _derive_power  # noqa: PLC0415

        return _derive_power(
            channeled_intensity=0,
            technique=None,
            character=self.character,
            applicable_threads=[],
        ).total

    @cached_property
    def _tier0_intensity_bumps(self) -> dict[int, int]:
        """Thread pk -> its tier-0 INTENSITY_BUMP total, batched once per character (#2708).

        One or two queries (non-GIFT threads batched by ``(target_kind, resonance_id)``;
        GIFT threads batched separately so gift-specific rows can be preferred over the
        null-``target_gift`` fallback, resolved in memory) covering every tier-0
        INTENSITY_BUMP row that could possibly apply to any of the character's threads,
        level-scaled the same way ``resolve_pull_effects`` scales an active pull
        (``round(intensity_bump_amount * thread_level_multiplier(thread.level))``, gated
        by ``min_thread_level <= thread.level``) — see
        ``world/magic/services/resonance.py`` around lines 716-734. Memoizing here is what
        keeps ``contextual_thread_power`` query-free per context, so the agency oracle's
        technique sweep stays constant-query. Cleared by ``invalidate()``.

        Does not replicate the FACET-kind worn-item quality-tier scaling
        ``resolve_pull_effects`` applies on top of the level multiplier (it would require
        a per-thread equipment query, defeating the point of this cache) — a tier-0
        INTENSITY_BUMP row authored against a FACET thread would under-scale here relative
        to an active pull of the same thread. No such content exists today.
        ``_non_gift_tier0_intensity_bumps`` guards against silently under-scaling one:
        a FACET-kind row is skipped (with a ``logger.warning``) rather than folded into
        the batch, so the day one is authored this surfaces loudly instead of quietly
        disagreeing with an active pull of the same thread.
        """
        threads = self._all
        if not threads:
            return {}

        gift_threads = [t for t in threads if t.target_kind == TargetKind.GIFT]
        non_gift_threads = [t for t in threads if t.target_kind != TargetKind.GIFT]

        bumps: dict[int, int] = self._non_gift_tier0_intensity_bumps(non_gift_threads)
        for pk, amount in self._gift_tier0_intensity_bumps(gift_threads).items():
            bumps[pk] = bumps.get(pk, 0) + amount
        return bumps

    @staticmethod
    def _non_gift_tier0_intensity_bumps(non_gift_threads: list[Thread]) -> dict[int, int]:
        """Tier-0 INTENSITY_BUMP totals for non-GIFT threads (single batched query).

        FACET-kind rows are skipped loudly (``logger.warning``) rather than folded into
        the generic batch: ``resolve_pull_effects`` scales a FACET pull by the worn-item
        quality-tier aggregate (``resonance.py`` ~lines 749-776) on top of the level
        multiplier this batch applies; replicating that here would need a per-thread
        equipment query, defeating the point of this cache (see the docstring on
        ``_tier0_intensity_bumps``). Silently computing an under-scaled value would let a
        passive contribution and a paid pull of the same thread disagree with no error —
        this makes that divergence impossible to miss instead.
        """
        if not non_gift_threads:
            return {}

        from django.db.models import Q  # noqa: PLC0415

        by_key: dict[tuple[str, int], list[Thread]] = {}
        for t in non_gift_threads:
            by_key.setdefault((t.target_kind, t.resonance_id), []).append(t)

        q = Q()
        for target_kind, resonance_id in by_key:
            q |= Q(target_kind=target_kind, resonance_id=resonance_id)
        rows = ThreadPullEffect.objects.filter(
            q,
            tier=0,
            effect_kind=EffectKind.INTENSITY_BUMP,
            target_gift__isnull=True,
        ).exclude(intensity_bump_amount__isnull=True)

        bumps: dict[int, int] = {}
        for row in rows:
            if row.target_kind == TargetKind.FACET:
                logger.warning(
                    "ThreadPullEffect %s is a FACET-kind tier-0 INTENSITY_BUMP row. "
                    "CharacterThreadHandler.contextual_thread_power does not replicate "
                    "resolve_pull_effects' worn-item quality-tier scaling for FACET "
                    "threads (world/magic/services/resonance.py, FACET branch of "
                    "resolve_pull_effects), so this row is skipped here rather than "
                    "silently under-scaled (#2708).",
                    row.pk,
                )
                continue
            for t in by_key.get((row.target_kind, row.resonance_id), []):
                if row.min_thread_level > t.level:
                    continue
                scaled = round(row.intensity_bump_amount * thread_level_multiplier(t.level))
                bumps[t.pk] = bumps.get(t.pk, 0) + scaled
        return bumps

    @staticmethod
    def _gift_tier0_intensity_bumps(gift_threads: list[Thread]) -> dict[int, int]:
        """Tier-0 INTENSITY_BUMP totals for GIFT threads.

        One batched query; gift-specific rows are preferred over the null-``target_gift``
        fallback per thread, resolved in memory (mirrors ``get_pull_effects_for_thread``'s
        per-thread preference without re-querying per thread).
        """
        if not gift_threads:
            return {}

        from django.db.models import Q  # noqa: PLC0415

        gift_ids = {t.target_gift_id for t in gift_threads}
        resonance_ids = {t.resonance_id for t in gift_threads}
        rows = list(
            ThreadPullEffect.objects.filter(
                Q(target_gift_id__in=gift_ids) | Q(target_gift__isnull=True),
                target_kind=TargetKind.GIFT,
                resonance_id__in=resonance_ids,
                tier=0,
                effect_kind=EffectKind.INTENSITY_BUMP,
            ).exclude(intensity_bump_amount__isnull=True)
        )

        by_resonance_gift: dict[tuple[int, int], list[ThreadPullEffect]] = {}
        by_resonance_null: dict[int, list[ThreadPullEffect]] = {}
        for row in rows:
            if row.target_gift_id is not None:
                by_resonance_gift.setdefault((row.resonance_id, row.target_gift_id), []).append(row)
            else:
                by_resonance_null.setdefault(row.resonance_id, []).append(row)

        bumps: dict[int, int] = {}
        for t in gift_threads:
            candidates = by_resonance_gift.get((t.resonance_id, t.target_gift_id))
            if candidates is None:
                candidates = by_resonance_null.get(t.resonance_id, [])
            total = 0
            for row in candidates:
                if row.min_thread_level > t.level:
                    continue
                total += round(row.intensity_bump_amount * thread_level_multiplier(t.level))
            if total:
                bumps[t.pk] = total
        return bumps

    @cached_property
    def _gift_id_by_technique_cache(self) -> dict[tuple[int, ...], dict[int, int]]:
        """Memoizes ``resolve_gift_ids_by_technique`` per distinct ``involved_techniques``.

        ``contextual_thread_power`` is swept once per technique by the capability oracle
        (Task 5), each call carrying a different ``ctx.involved_techniques`` singleton — so
        keying only on "have we resolved gift ids at all this request" (the pre-fix
        behaviour) still re-issued a ``Technique`` query on *every* call for any character
        who owns a GIFT thread. This dict caps that at one query per distinct
        ``involved_techniques`` value for the handler's lifetime (repeat calls with the
        same context: zero queries). It does NOT collapse an N-distinct-context sweep to
        one query on its own — see ``contextual_thread_power``'s ``gift_id_by_technique=``
        parameter for the shape that does. Cleared by ``invalidate()``.
        """
        return {}

    def _resolve_gift_id_by_technique_cached(
        self, involved_techniques: tuple[int, ...]
    ) -> dict[int, int]:
        """Return cached technique->gift mapping, resolving+caching on miss."""
        cache = self._gift_id_by_technique_cache
        cached = cache.get(involved_techniques)
        if cached is None:
            cached = resolve_gift_ids_by_technique(involved_techniques)
            cache[involved_techniques] = cached
        return cached

    def contextual_thread_power(
        self, ctx: PullActionContext, *, gift_id_by_technique: Mapping[int, int] | None = None
    ) -> int:
        """Tier-0 INTENSITY_BUMP from threads ambiently active for ``ctx`` (#2708).

        The contextual sibling of ``context_free_power``: sums the batched, level-scaled
        tier-0 INTENSITY_BUMP contribution (``_tier0_intensity_bumps``) of every owned
        thread that ``_anchor_ambiently_active`` (Task 3's demonstrable-activation gate,
        not the paid-pull ``_anchor_in_action`` predicate) confirms is genuinely engaged by
        ``ctx`` right now — a pyromancer's fire-gift thread must not raise their ability to
        climb a wall.

        Pure in-memory over the already-cached ``self._all`` and the batched bump map — no
        queries after the first call, EXCEPT for resolving ``ctx.involved_techniques``'s
        gift ids, which needs a real ``Technique`` query and is only skippable when the
        character owns no GIFT thread carrying tier-0 bump content (checked against
        ``bumps``, not merely "owns any GIFT thread" — a GIFT thread with no bump content
        can never change the answer, so the query is skipped even then).

        ``gift_id_by_technique`` is a technique_id -> gift_id mapping, NOT a flattened set
        of gift ids — ``_anchor_ambiently_active``/``_gift_in_action`` always narrow it
        down to THIS call's own ``ctx.involved_techniques`` before deciding. That
        narrowing is what makes it safe to pass a mapping covering more techniques than
        this one call needs — a GIFT-B thread can never read as active for a GIFT-A
        technique's call just because the mapping also happens to know GIFT B's
        technique. (A pre-flattened gift-id set has no way to be narrowed back down per
        call and is exactly the shape #2708 review's Critical finding flagged as unsound —
        a caller supplying the union of a whole sweep's gift ids on every call would leak
        every owned GIFT thread's gift into every technique's evaluation.)

        Two ways this stays cheap under repeated/swept calls, in order of preference:

        - **Batch callers that sweep many techniques** (Task 5's capability oracle: one
          call per technique, each with its own singleton ``involved_techniques``) should
          resolve the technique->gift mapping for the WHOLE technique set ONCE via
          ``resolve_gift_ids_by_technique`` (pass the union of every technique in the
          sweep) and pass the result as ``gift_id_by_technique=`` on every call — this is
          what keeps an N-technique sweep at one query total instead of N. Per-call
          narrowing (see above) makes this correct even though the mapping spans
          techniques/gifts outside any one call's own context. When supplied, no cache
          lookup or query happens here at all.
        - **Callers that don't precompute** fall back to ``_gift_id_by_technique_cache``,
          which memoizes per distinct ``involved_techniques`` tuple — free for repeated
          calls with an unchanged context, but still one query per distinct tuple (a
          sweep with a genuinely distinct singleton per technique is NOT collapsed by this
          path alone; use ``gift_id_by_technique=`` for that case).
        """
        bumps = self._tier0_intensity_bumps
        if not bumps:
            return 0
        if gift_id_by_technique is None:
            has_active_gift_bump = any(
                t.target_kind == TargetKind.GIFT and t.pk in bumps for t in self._all
            )
            if has_active_gift_bump and ctx.involved_techniques:
                gift_id_by_technique = self._resolve_gift_id_by_technique_cached(
                    ctx.involved_techniques
                )
            else:
                gift_id_by_technique = {}
        total = 0
        for thread in self._all:
            bump = bumps.get(thread.pk)
            if not bump:
                continue
            if _anchor_ambiently_active(
                thread, ctx, character=self.character, gift_id_by_technique=gift_id_by_technique
            ):
                total += bump
        return total

    def _gift_capability_grant_ids(
        self, gift_threads: list[Thread], *, config: CapabilityPowerConfig | None
    ) -> dict[int, int]:
        """Return CapabilityType PK -> curved value from GIFT threads (#2708).

        Extracted from ``_passive_capability_grants_cache`` to keep that method
        below the complexity ceiling. Called only when the character has active
        GIFT threads. Preserves the gift-specific-vs-null-fallback preference
        (``get_pull_effects_for_thread``); only the magnitude is new. ``config`` is
        the ``CapabilityPowerConfig`` already fetched once by the caller — never
        re-fetched per gift thread.
        """
        from world.magic.services.capability_curve import grant_points_from_power  # noqa: PLC0415

        granted: dict[int, int] = {}
        for t in gift_threads:
            rows = get_pull_effects_for_thread(
                t,
                t.resonance,
                tier=0,
                effect_kind=EffectKind.CAPABILITY_GRANT,
            )
            for row in rows:
                if row.min_thread_level > t.level:
                    continue
                if row.capability_grant_id is not None:
                    value = grant_points_from_power(
                        row.capability_grant_value,
                        power=self.context_free_power,
                        sensitivity=thread_level_multiplier(t.level),
                        config=config,
                    )
                    granted[row.capability_grant_id] = max(
                        granted.get(row.capability_grant_id, 0), value
                    )
        return granted

    def invalidate(self) -> None:
        """Clear the cached thread list and any pull-side cache derived from threads.

        Called by mutation services after threads are created, retired, or levelled.
        Also clears ``combat_pulls._active`` if it has been loaded: thread mutations
        can shift the effective level multiplier on pull-resolved effects, so the
        active-pull snapshot must be refreshed alongside the thread list.
        """
        self.__dict__.pop("_all", None)
        self.__dict__.pop("_rows_by_thread", None)
        self.__dict__.pop("_passive_capability_grants_cache", None)
        self.__dict__.pop("context_free_power", None)
        self.__dict__.pop("_tier0_intensity_bumps", None)
        self.__dict__.pop("_gift_id_by_technique_cache", None)
        # Clear the pull-side cached_property only if the combat_pulls handler is
        # already instantiated (avoids triggering an import cycle on cold access).
        combat_pulls_handler = self.character.__dict__.get("combat_pulls")
        if combat_pulls_handler is not None:
            combat_pulls_handler.invalidate()


class CharacterFeelingHandler:
    """What each feeling a character carries is called, and why (#5614). Cached.

    A feeling with depth is a condition a mood word names. For each such condition she is
    aware of, this keeps the word and her latest reason: her own word and reason when she
    declared into it (``declarations_into``), else the first word that names the condition and
    no reason (a GM laid it). Her ``feel`` list, her conditions panel, her sheet and a study of
    her all read it, and once loaded none of them makes a query.

    It is worked out again when she declares (``declare_mood`` calls ``invalidate``) and
    whenever her condition rows change (the condition handler's ``version``). Depth is not kept
    here: it is the severity on the condition row itself. A word staff rename is picked up at
    the next of those changes.
    """

    def __init__(self, character: Character) -> None:
        self.character = character
        self._named: dict[int, tuple[str, str]] | None = None
        self._seen_version: int | None = None

    def named(self) -> dict[int, tuple[str, str]]:
        """Condition instance id -> ``(word, reason)`` for every feeling with depth on her."""
        conditions = self.character.conditions
        rows = conditions.current()
        if self._named is None or self._seen_version != conditions.version:
            self._named = self._load(rows)
            self._seen_version = conditions.version
        return self._named

    def _load(self, rows: list[ConditionInstance]) -> dict[int, tuple[str, str]]:
        from world.character_sheets.models import MoodOption  # noqa: PLC0415
        from world.magic.services.kindling import declarations_into  # noqa: PLC0415

        aware = [row for row in rows if row.is_aware]
        if not aware:
            return {}
        first_word: dict[int, str] = {}
        for word in MoodOption.objects.filter(condition_id__in={row.condition_id for row in aware}):
            first_word.setdefault(word.condition_id, word.name)
        feelings = [row for row in aware if row.condition_id in first_word]
        if not feelings:
            return {}
        # A sheet shares its character's primary key.
        hers = declarations_into(self.character.pk, feelings)
        return {
            row.pk: (
                (hers[row.pk].mood.name, hers[row.pk].reason)
                if row.pk in hers
                else (first_word[row.condition_id], "")
            )
            for row in feelings
        }

    def invalidate(self) -> None:
        """Drop the names and reasons so the next read works them out again."""
        self._named = None


class CharacterResonanceHandler:
    """Handler for a character's CharacterResonance rows (Spec A §3.7).

    Reads ``CharacterSheet.cached_resonances``, the one copy of the rows, which every
    save and delete of a row clears. Until #5642 this handler kept a second copy that a
    gain never cleared, so a new resonance was missing from the sheet's list.
    """

    def __init__(self, character: Character) -> None:
        self.character = character

    @property
    def _by_resonance(self) -> dict[int, CharacterResonance]:
        return {cr.resonance_id: cr for cr in self.character.sheet_data.cached_resonances}

    def all(self) -> list[CharacterResonance]:
        """Return all CharacterResonance rows for this character."""
        return list(self._by_resonance.values())

    def balance(self, resonance: Resonance) -> int:
        """Return the spendable balance for ``resonance``; 0 if no row exists."""
        cr = self._by_resonance.get(resonance.pk)
        return cr.balance if cr else 0

    def lifetime(self, resonance: Resonance) -> int:
        """Return the lifetime_earned value for ``resonance``; 0 if no row exists."""
        cr = self._by_resonance.get(resonance.pk)
        return cr.lifetime_earned if cr else 0

    def get_or_create(self, resonance: Resonance) -> CharacterResonance:
        """Return the CharacterResonance row, creating it lazily if absent."""
        cr = self._by_resonance.get(resonance.pk)
        if cr is None:
            sheet = self.character.sheet_data
            # Peek, don't read: sheet.cached_resonances would force a query when
            # cold (the common case here), defeating the point of this
            # optimization. A cold cache re-queries correctly on next real
            # access regardless, so there's nothing to lose by skipping the
            # mutation when nothing is cached yet.
            cached = sheet.__dict__.get("cached_resonances")
            cr, created = CharacterResonance.objects.get_or_create(
                character_sheet=sheet,
                resonance=resonance,
                defaults={"balance": 0, "lifetime_earned": 0},
            )
            if created and cached is not None:
                sheet.cached_resonances = [*cached, cr]
        return cr

    def most_recently_earned(self) -> CharacterResonance | None:
        """Return the row with the highest lifetime_earned; ties broken by ``-pk``.

        Used by Mage Scars (`_apply_magical_scars`) to derive origin
        affinity / resonance from the character's magical history. Returns
        ``None`` when the character has earned no resonances yet.
        """
        rows = list(self._by_resonance.values())
        if not rows:
            return None
        return max(rows, key=lambda cr: (cr.lifetime_earned, cr.pk))

    def invalidate(self) -> None:
        """Drop the sheet's cached rows, for a service that rolled its writes back."""
        sheet = self.character.sheet_data
        pop_cached_rows(type(sheet), sheet.pk, "cached_resonances")


class CharacterTechniqueHandler:
    """Per-character technique inventory with effect properties pre-resolved.

    Single underlying ``cached_property`` prefetches every Technique the
    character has been granted; each technique's own marks (``Technique.properties``,
    #5066) drive clash-opposition matching. Subset methods do list-comps over
    the cache.

    Mutation contract: services that grant or revoke a CharacterTechnique
    call ``handler.invalidate()`` afterwards.

    Used by the combat-resolution-loop PR (Phase 2): clash participation
    services read eligibility from ``helper_eligible_for(clash_props)``;
    ``_detect_clash_flavor`` reads ``effect_property_ids_for(technique)`` to
    match PC and NPC opposition props.
    """

    def __init__(self, character: Character) -> None:
        self.character = character

    @cached_property
    def _state(self) -> list[Technique]:
        """ONE prefetched list of every Technique the character has."""
        return list(
            Technique.objects.filter(
                character_grants__character__character=self.character,
            ).select_related(
                "gift",
                "effect_type",
                "action_template",
                "action_template__check_type",
            )
        )

    def all(self) -> list[Technique]:
        """Return every Technique the character has."""
        return list(self._state)

    def clash_capable(self) -> list[Technique]:
        """Return Techniques with clash_capable=True."""
        return [t for t in self._state if t.clash_capable]

    def effect_property_ids_for(self, technique: Technique) -> frozenset[int]:
        """Return the effect-Property pks carried by ``technique``: its own marks (#5066).

        Read from the prefetched ``Technique.properties``, never the gift's resonances.
        Returns an empty frozenset for techniques the character doesn't have.
        """
        if not any(t.pk == technique.pk for t in self._state):
            return frozenset()
        return self._marks_of([technique])[technique.pk]

    @staticmethod
    def _marks_of(techniques: list[Technique]) -> dict[int, frozenset[int]]:
        """The techniques' marks, in one query; never cached, so a mark staff tick reaches
        the next read (#5066)."""
        from world.magic.services.technique_marks import (  # noqa: PLC0415
            effect_property_ids_by_technique,
        )

        return effect_property_ids_by_technique(t.pk for t in techniques)

    def helper_eligible_for(
        self,
        clash_property_ids: frozenset[int] | set[int],
    ) -> list[Technique]:
        """Return clash-capable Techniques whose effect properties overlap.

        Used to surface helper-eligible techniques for an active clash —
        a Technique is eligible iff it is clash-capable AND its effect
        property set shares at least one Property with the clash's
        opposition props.
        """
        if not clash_property_ids:
            return []
        capable = [t for t in self._state if t.clash_capable]
        marks = self._marks_of(capable)
        return [t for t in capable if marks[t.pk] & clash_property_ids]

    @cached_property
    def _holds(self) -> dict[int, CharacterTechnique]:
        """Every hold (``CharacterTechnique``) keyed by technique pk, with what a display or
        cast reads off it (#4099)."""
        from world.magic.models import CharacterTechnique  # noqa: PLC0415

        return {
            hold.technique_id: hold
            for hold in CharacterTechnique.objects.filter(
                character_id=self.character.pk
            ).select_related("technique", "price", "early_form", "early_form__resonance")
        }

    def hold_for(self, technique: Technique) -> CharacterTechnique | None:
        """The character's hold of ``technique``, or ``None``. Reads the cached map."""
        return self._holds.get(technique.pk)

    def invalidate(self) -> None:
        """Clear the cached technique list and holds. Called by mutation services."""
        self.__dict__.pop("_state", None)
        self.__dict__.pop("_holds", None)


class CharacterWeavingUnlockHandler:
    """Cached handler for a character's weaving unlocks (ADR-0093).

    Loads all CharacterThreadWeavingUnlock rows once with select_related on
    the unlock. All lookups are list comprehensions against the cached list —
    never .filter()/.exists() in service functions.
    """

    def __init__(self, character: Character) -> None:
        self.character = character

    @cached_property
    def _rows(self) -> list:
        from world.magic.models import CharacterThreadWeavingUnlock  # noqa: PLC0415

        return list(
            CharacterThreadWeavingUnlock.objects.filter(
                character_id=self.character.pk
            ).select_related("unlock")
        )

    def has_unlock_for_kind(self, kind: str) -> bool:
        """Return True if the character has any unlock with the given target_kind."""
        return any(r.unlock.target_kind == kind for r in self._rows)

    def has_unlock_for_trait(self, trait) -> bool:
        """Return True if the character has a TRAIT-kind unlock for the given trait."""
        return any(
            r.unlock.target_kind == TargetKind.TRAIT and r.unlock.unlock_trait_id == trait.pk
            for r in self._rows
        )

    def has_unlock_for_gift(self, gift) -> bool:
        """Return True if the character has a TECHNIQUE-kind unlock for the given gift."""
        return any(
            r.unlock.target_kind == TargetKind.TECHNIQUE and r.unlock.unlock_gift_id == gift.pk
            for r in self._rows
        )

    def has_unlock_for_relationship(self, side) -> bool:
        """Return True if the character holds a RELATIONSHIP_TRACK unlock matching any
        type the given side has an open label for (#3957)."""
        type_ids = set(side.open_labels().values_list("type_id", flat=True))
        return any(
            r.unlock.target_kind == TargetKind.RELATIONSHIP_TRACK
            and r.unlock.unlock_type_id in type_ids
            for r in self._rows
        )

    def invalidate(self) -> None:
        """Clear the cached unlock list. Called by mutator services."""
        self.__dict__.pop("_rows", None)
