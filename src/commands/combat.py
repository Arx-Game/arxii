"""Combat telnet commands — scene-adaptive cast and clash-commit shells.

``CmdDeclareTechnique`` (key ``cast``, alias ``declare``)
---------------------------------------------------------
Routes through the SCENE_ADAPTIVE backend so it works both inside and outside
combat:
- Outside combat: ``dispatch_player_action`` runs ``CastTechniqueAction.execute()``
  immediately (non-combat cast via ``request_technique_cast``).
- Inside a DECLARING combat round: ``dispatch_player_action`` calls
  ``CastTechniqueAction.round_declaration()`` which builds a ``CombatRoundAction``
  declaration row; the round resolves when all participants have declared.

Target resolution is context-sensitive:
- Combat context (``_combat_participant_or_none()`` returns non-None):
  ``at <name>`` is resolved by the technique's own targeting relationship
  (``derive_target_relationship``): ENEMY → ``CombatOpponent`` →
  ``focused_opponent_target_id``; ALLY/SELF → ``CombatParticipant`` →
  ``focused_ally_target_id``.
- Non-combat context: ``at <name>`` is resolved as a ``Persona`` → ``target_persona_id``.

The optional ``secondary`` keyword declares the technique in its derived passive
slot (PHYSICAL → ``passive-physical``, SOCIAL → ``passive-social``, MENTAL →
``passive-mental``) instead of the focused slot.

``CmdClashCommit`` (key ``clash``)
------------------------------------
Commits a technique to an active Clash during a DECLARING round.
Routes through the COMBAT backend, wiring the resolved ``Clash.pk`` as
``clash_id`` on the ``ActionRef``.  The dispatcher routes to
``_dispatch_clash_contribution`` which calls ``declare_clash_contribution``.

Syntax: ``clash <opponent> with <technique> [effort=<n>]``
         ``[pull=<thread>[,…] [tier=N] [beseech=N]]``

The optional pull keywords are parsed by the same mixin helpers used by
``CmdDeclareTechnique`` — no duplicate implementation.  When present, a
``CastPullDeclaration`` is resolved and passed as ``cast_pull`` in the dispatch
kwargs; ``_dispatch_clash_contribution`` commits the pull immediately via
``world.combat.pull_helpers.commit_combat_pull`` so the clash read-path
(``_sum_active_flat_bonuses`` / ``compute_intensity_for_clash``) reflects the
pull during round resolution.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from actions.constants import ActionCategory, CombatActionSlot
from actions.errors import TARGET_INVALID_MESSAGE, TARGET_MISSING_MESSAGE
from commands.command import DispatchCommand
from commands.exceptions import CommandError
from commands.parsing import parse_whole_number
from commands.pull_parsing import (
    _BASE_KEYWORD,
    _EFFORT_PREFIX,
    _GIVE_IN_PREFIX,
    _OPENLY_KEYWORD,
    _SECONDARY_KEYWORD,
    PullParsingMixin,
)

if TYPE_CHECKING:
    from actions.types import ActionRef, DispatchResult
    from world.combat.models import CombatParticipant
    from world.magic.models import Technique
    from world.magic.types.pull import CastPullDeclaration

# Keyword prefix used to parse position=<name> from cast command args (#2019).
_POSITION_PREFIX = "position="
# Keyword prefix used to parse variant=<resonance> from cast command args (#1619).
_VARIANT_PREFIX = "variant="
# Keyword prefix used to parse wound=<n> from cast command args (#5436): the heal's wound, by
# its number in the `wounds <name>` listing.
_WOUND_PREFIX = "wound="
# Trailing consent keyword (#3573): a standalone "soulfray" token on `cast`/`declare`
# pre-consents to hold a ward-bearing cast's protective condition alive past zero
# anima via Soulfray, skipping the two-step "accept soulfray"/"decline soulfray"
# offer prompt (world.magic.offer_handlers.SoulfrayPendingHandler) that would
# otherwise gate a cast made while the caster has an active Soulfray stage. Mirrors
# `combat interpose ... soulfray` (commands/combat_maneuvers.py, #3573 Task 1).
_SOULFRAY_KEYWORD = "soulfray"
# Below this many reachable forms, the bare-`cast` listing says nothing about them
# (#2901) — naming a single option is no help, and the list is already dense.
_MIN_FORMS_WORTH_LISTING = 2
# Keyword prefix used to parse position_a=<name>,position_b=<name> pair tokens from
# cast command args (#2206) — arrives as a single whitespace token, kept whole (not
# stripped) so _resolve_position_params's `val.startswith("position_a=")` branch fires.
_POSITION_PAIR_PREFIX = "position_a="
# Usage hint for the clash command (shared across three error sites in _parse_args).
_CLASH_USAGE = (
    "Usage: clash <opponent> with <technique> [effort=<n>]"
    " [pull=<thread>[,…] [tier=N] [beseech=N] [burn=<resonance>:<n>[,…]]]"
)

# Mapping from ActionCategory to the corresponding passive CombatActionSlot.
_SECONDARY_SLOT: dict[str, str] = {
    ActionCategory.PHYSICAL: CombatActionSlot.PASSIVE_PHYSICAL,
    ActionCategory.SOCIAL: CombatActionSlot.PASSIVE_SOCIAL,
    ActionCategory.MENTAL: CombatActionSlot.PASSIVE_MENTAL,
}


class NoSuchTargetError(CommandError):
    """An ``at <name>`` that no opponent or ally in the fight answers to."""


class _CombatCommandMixin(PullParsingMixin):
    """Shared helpers for combat telnet commands.

    Provides ``_combat_participant_or_none``, ``_find_technique_id``, and
    inherits pull-keyword parsing from ``PullParsingMixin``
    (``_extract_pull_keywords``, ``_resolve_cast_pull``, and related statics),
    so that ``CmdDeclareTechnique`` and ``CmdClashCommit`` can reuse the same
    logic without duplicating it.

    ``_find_technique_id`` is CharacterTechnique-only (never an ultimate) — used
    by ``CmdClashCommit`` directly, and by ``CmdDeclareTechnique`` only outside an
    active combat declaration. ``CmdDeclareTechnique._resolve_technique`` additionally
    matches a readied Audere ultimate by name, but only while
    ``_combat_participant_or_none()`` is not None (#4098: "castable only in combat
    encounters" — clash, scene casts, and every other combat maneuver keep the
    CharacterTechnique-only gate).
    """

    def _declares_a_round_action(self) -> bool:
        """Whether this command just declared the round's action (a plan or mark does not)."""
        return True

    def _report_dispatch_result(self, result: DispatchResult) -> None:
        """Confirm the dispatch, led by the compulsion's warning when the declare goes
        against it (#4802)."""
        if self._declares_a_round_action() and self._dispatch_succeeded(result):
            warning = self._compulsion_warning()
            if warning:
                self.msg(warning)
        super()._report_dispatch_result(result)

    @staticmethod
    def _dispatch_succeeded(result: DispatchResult) -> bool:
        """A deferred round declaration landed, or the immediate result succeeded."""
        if result.deferred:
            return True
        return result.detail is not None and result.detail.success

    def _compulsion_warning(self) -> str | None:
        """The "Against X" line for the caller's declared action this round, or None."""
        from world.combat.compulsion import compulsion_warning  # noqa: PLC0415
        from world.combat.models import CombatRoundAction  # noqa: PLC0415

        participant = self._combat_participant_or_none()
        if participant is None:
            return None
        action = CombatRoundAction.objects.filter(
            participant=participant, round_number=participant.encounter.round_number
        ).first()
        if action is None:
            return None
        return compulsion_warning(participant, action)

    def _combat_participant_or_none(self) -> CombatParticipant | None:
        """Return the caller's active CombatParticipant in a DECLARING encounter, or None.

        Unlike ``_active_participant`` (which raises), this returns ``None`` when the
        caller is not in an active DECLARING combat round so the non-combat path can
        proceed without branching the dispatch regime.
        """
        from world.combat.constants import ParticipantStatus  # noqa: PLC0415
        from world.combat.models import CombatParticipant  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        return (
            CombatParticipant.objects.filter(
                character_sheet=self.caller.sheet_data,
                status=ParticipantStatus.ACTIVE,
                encounter__status=RoundStatus.DECLARING,
            )
            .select_related("encounter")
            .order_by("-encounter__created_at")
            .first()
        )

    def _find_technique_id(self, technique_name: str) -> int:
        """Return the pk of the technique matching *technique_name*.

        Matches case-insensitively against ``Technique.name`` for techniques
        the caller knows (via ``CharacterTechnique``).

        Raises:
            CommandError: If no matching known technique is found.
        """
        from world.magic.models import CharacterTechnique  # noqa: PLC0415

        ct = (
            CharacterTechnique.objects.filter(
                character=self.caller.sheet_data,
                technique__name__iexact=technique_name,
            )
            .select_related("technique")
            .first()
        )
        if ct is None:
            msg = f"You don't know a technique called '{technique_name}'."
            raise CommandError(msg)
        return ct.technique_id


class CmdDeclareTechnique(_CombatCommandMixin, DispatchCommand):
    """Cast a technique. Works both in and out of combat.

    Usage:
        cast
        cast <technique> [at <target>] [effort=<level>] [secondary] [base] [openly] [soulfray]
        cast <technique> at <target> wound=<n>
        cast <technique> [at <target>] givein=<resonance>:<tier>
        declare <technique> [at <target>] [effort=<level>] [secondary] [base] [openly] [soulfray]

    Bare ``cast`` lists everything you can cast, with what each one does.

    Outside combat: casts the technique immediately in the active scene.
    In a DECLARING combat round: declares the technique for this round;
    the round resolves once all participants have declared.

    Optionally focus a specific target with ``at <name>`` and set your effort
    level with ``effort=<level>`` (very_low/low/medium/high/extreme;
    defaults to medium).

    Use ``wound=<n>`` with a healing technique to mend one wound of the target, by its number
    in ``wounds <name>``; without it the heal mends the wound with the most left to heal.

    Use ``secondary`` to declare the technique as a passive action in its
    arena slot (the technique's action_category decides the slot).

    Use ``openly`` to waive your Path style's cast concealment for this one
    cast, a one-way choice: it can only remove concealment a subtle style
    already imposes, never add concealment to an overt one.

    With a thread pull (``pull=<thread>[,…]``; the threads may be of any resonances,
    each paid from its own), ``burn=<resonance>:<n>[,<resonance>:<n>]`` burns that much
    of each resonance you hold to push harder.

    Use ``givein=<resonance>:<tier>`` to give in to a kindled resonance, surrendering
    control for intensity: the tier (by name or depth; write spaces as ``_``, as in
    ``givein=Wrath:lose_yourself``) is how much control you surrender for the rest of the
    fight, how strongly the resonance is kindled sets the deepest tier you may take, and
    your control roll decides how much intensity it buys. The deepest tier is Berserk.
    Bare ``combat`` lists the tiers, and ``resonance kindled`` shows what is kindled.

    Use ``soulfray`` to consent up front to holding this cast's protective
    ward alive past zero anima by drawing on Soulfray, skipping the separate
    ``accept soulfray`` prompt that would otherwise gate a cast made while you
    have an active Soulfray stage.
    """

    key = "cast"
    aliases = ["declare"]
    locks = "cmd:all()"

    # -- Parsed state cached on first call to resolve_action_ref ---------------

    _technique_name: str | None = None
    _target_name: str | None = None
    _effort: str = "medium"
    _secondary: bool = False
    _parsed: bool = False
    _participant: CombatParticipant | None = None
    # Pull-related parsed state (None means no pull declared).
    _pull_thread_str: str | None = None
    _pull_tier: int = 1
    _beseech_bonus: int = 0
    # Resonance burned with the pull, ``(name, points)`` pairs (#4736,
    # #5347); empty means none.
    _burn: tuple[tuple[str, int], ...] = ()
    # Fury-related parsed state (None means no fury declared).
    _fury_str: str | None = None
    _give_in_str: str | None = None
    # Base-form opt-out (#1581 Task 8).
    _use_base_form: bool = False
    # Cast-concealment waiver (#2710 Task 6).
    _cast_openly: bool = False
    # Soulfray pre-consent (#3573) - see _SOULFRAY_KEYWORD above.
    _confirm_soulfray: bool = False
    # #1619: Variant resonance selection for multi-resonance characters.
    _variant_resonance_str: str | None = None
    # #5436: the heal's wound, by its number in the target's `wounds` listing (1-based).
    _wound_number: int | None = None

    # --------------------------------------------------------------------------

    def _declares_a_round_action(self) -> bool:
        """A secondary (passive-slot) declaration leaves the focused action as it was."""
        return not self._secondary

    def _parse_args(self) -> None:
        """Parse ``self.args`` once; cache technique name, optional target, effort, secondary.

        Also extracts optional pull=<thread>[,…], tier=<1-3>,
        and beseech=<n> keywords for a thread-pull declaration.  All keyword=value
        pairs are order-independent and are stripped before the positional
        ``<technique>`` and ``at <target>`` parsing.
        """
        if self._parsed:
            return

        import re  # noqa: PLC0415

        from world.fatigue.constants import EffortLevel  # noqa: PLC0415

        raw = (self.args or "").strip()
        if not raw:
            msg = (
                "Usage: cast <technique> [at <target>] [effort=<level>] "
                "[secondary] [base] [openly] [soulfray]"
            )
            raise CommandError(msg)

        # Strip pull=<threads>, tier=<1-3> if present FIRST so
        # that effort= and pull keywords are fully order-independent.  (If effort=
        # were split first, any pull keyword that follows effort= in the input string
        # would be silently discarded.)
        # _extract_pull_keywords also validates the tier range and refuses resonance=.
        raw, pull_thread_str, pull_tier, beseech_bonus = self._extract_pull_keywords(raw)
        # Strip burn=<resonance>:<n> (#4736, #5347): resonance burned with the pull.
        raw, burn = self._extract_burn_keyword(raw, has_pull=pull_thread_str is not None)

        # Strip givein=<resonance>:<tier> if present (a single token).
        # Done before effort=/secondary/at parsing so the keywords are fully
        # order-independent and never swallowed into the technique/target name.
        raw, give_in_str, fury_str = self._extract_fury_keywords(raw)

        # #2019: Strip position=<name> or position_a=<name>,position_b=<name>
        # keywords (order-independent). Resolved to PKs in resolve_action_args.
        raw, position_str = self._extract_position_keywords(raw)

        # #1619: Strip variant=<resonance> keyword (order-independent). The
        # value is a single token (resonance name). Resolved to a PK in
        # resolve_action_args.
        raw, variant_str = self._extract_variant_keyword(raw)

        # #5436: Strip wound=<n> (order-independent); resolved against the target in
        # resolve_action_args.
        raw, wound_number = self._extract_wound_keyword(raw)

        # Strip off effort=<level> if present.  After pull keywords are removed,
        # only effort= and positional tokens remain, so a simple split is safe.
        effort_str: str = EffortLevel.MEDIUM
        if _EFFORT_PREFIX in raw.lower():
            # Split case-insensitively so "Effort=HIGH" is handled correctly.
            parts = re.split(re.escape(_EFFORT_PREFIX), raw, flags=re.IGNORECASE)
            raw = parts[0].strip()
            effort_val = parts[1].strip().lower()
            valid_values = {v.value for v in EffortLevel}
            if effort_val not in valid_values:
                choices = "/".join(sorted(valid_values))
                msg = f"Invalid effort level '{effort_val}'. Choose from: {choices}"
                raise CommandError(msg)
            effort_str = effort_val

        # Strip standalone trailing "secondary", "base", "openly", and "soulfray"
        # keywords (case-insensitive, whole word).  Must come after effort=
        # stripping so the remaining raw is clean.  All four keywords can coexist
        # on the same command line in any order.
        raw, secondary, use_base_form, cast_openly, confirm_soulfray = (
            self._strip_cast_mode_keywords(raw)
        )

        # Split on the first " at " (case-insensitive) to separate technique from
        # the optional target. A literal search avoids a backtracking-prone regex.
        at_index = raw.lower().find(" at ")
        if at_index != -1:
            self._technique_name = raw[:at_index].strip()
            self._target_name = raw[at_index + len(" at ") :].strip()
        else:
            self._technique_name = raw.strip()
            self._target_name = None

        if not self._technique_name:
            msg = (
                "Usage: cast <technique> [at <target>] [effort=<level>] "
                "[secondary] [base] [openly] [soulfray]"
            )
            raise CommandError(msg)

        self._effort = effort_str
        self._secondary = secondary
        self._use_base_form = use_base_form
        self._cast_openly = cast_openly
        self._confirm_soulfray = confirm_soulfray
        self._pull_thread_str = pull_thread_str
        self._pull_tier = pull_tier
        self._beseech_bonus = beseech_bonus
        self._burn = burn
        self._fury_str = fury_str
        self._give_in_str = give_in_str
        self._position_str, self._variant_resonance_str, self._wound_number = (
            position_str,
            variant_str,
            wound_number,
        )
        self._parsed = True

    @staticmethod
    def _strip_trailing_keyword(raw: str, kw: str) -> tuple[str, bool]:
        """Strip a standalone trailing *kw* from *raw* (case-insensitive, whole word).

        Returns ``(remainder, found)`` where *remainder* is the raw string with the
        keyword removed (and trailing whitespace stripped), and *found* is True when
        the keyword was present.  Plain string ops avoid a backtracking-prone regex.
        """
        stripped = raw.rstrip()
        if stripped.lower().endswith(kw) and (
            len(stripped) == len(kw) or stripped[-len(kw) - 1].isspace()
        ):
            return stripped[: -len(kw)].rstrip(), True
        return raw, False

    def _strip_cast_mode_keywords(self, raw: str) -> tuple[str, bool, bool, bool, bool]:
        """Strip trailing ``secondary``, ``base``, ``openly``, ``soulfray`` keywords.

        All four keywords are standalone trailing tokens (case-insensitive, whole
        word), in any order.  Loops until none is the trailing token so that any
        order (e.g. ``secondary base openly``, ``openly base``) yields the correct
        flags - fixing the fixed-order stripping bug (#1581 Task 9), extended for
        ``openly`` (#2710 Task 6) and ``soulfray`` (#3573).

        Returns ``(remainder, secondary, use_base_form, cast_openly, confirm_soulfray)``.
        """
        secondary = False
        use_base_form = False
        cast_openly = False
        confirm_soulfray = False
        changed = True
        while changed:
            changed = False
            raw, found = self._strip_trailing_keyword(raw, _SECONDARY_KEYWORD)
            if found:
                secondary = True
                changed = True
            raw, found = self._strip_trailing_keyword(raw, _BASE_KEYWORD)
            if found:
                use_base_form = True
                changed = True
            raw, found = self._strip_trailing_keyword(raw, _OPENLY_KEYWORD)
            if found:
                cast_openly = True
                changed = True
            raw, found = self._strip_trailing_keyword(raw, _SOULFRAY_KEYWORD)
            if found:
                confirm_soulfray = True
                changed = True
        return raw, secondary, use_base_form, cast_openly, confirm_soulfray

    @staticmethod
    def _extract_fury_keywords(raw: str) -> tuple[str, str | None, str | None]:
        """Strip the ``givein=<resonance>:<tier>`` token from *raw*.

        The value is one token (no spaces; ``_`` stands for a space in either name).
        Returns ``(remainder, resonance_val, tier_val)``; both are ``None`` when the keyword
        is absent.

        Raises:
            CommandError: If ``givein=`` does not name both a resonance and a tier.
        """
        resonance_val: str | None = None
        tier_val: str | None = None
        kept: list[str] = []
        for token in raw.split():
            if not token.lower().startswith(_GIVE_IN_PREFIX):
                kept.append(token)
                continue
            resonance_val, _sep, tier_val = token[len(_GIVE_IN_PREFIX) :].partition(":")
            if not resonance_val or not tier_val:
                msg = "Usage: givein=<resonance>:<tier>, for example givein=Wrath:give_in."
                raise CommandError(msg)
        return " ".join(kept), resonance_val, tier_val

    @staticmethod
    def _spaced(value: str) -> str:
        """A typed name token with each ``_`` read as the space it stands for."""
        return value.replace("_", " ")

    def _extract_position_keywords(self, raw: str) -> tuple[str, str | None]:
        """Strip ``position=<name>`` or ``position_a=<name>,position_b=<name>`` tokens (#2019).

        The pair form arrives as a single whitespace token (no space around the
        comma), so it is captured whole — kept with its ``position_a=`` prefix
        intact — because ``_resolve_position_params``'s
        ``val.startswith("position_a=")`` branch (#2206) expects that prefix to
        still be present. The single form is stripped of its ``position=``
        prefix, matching the pre-#2206 behavior.

        Returns ``(remainder, position_str)`` where *position_str* is either the
        raw value after ``position=`` (e.g. ``"center"``) or the full
        ``position_a=<name>,position_b=<name>`` token. ``None`` when neither
        keyword was present.
        """
        kept: list[str] = []
        position_val: str | None = None
        for token in raw.split():
            lower = token.lower()
            if lower.startswith(_POSITION_PAIR_PREFIX):
                position_val = token
            elif lower.startswith(_POSITION_PREFIX):
                position_val = token[len(_POSITION_PREFIX) :] or None
            else:
                kept.append(token)
        return " ".join(kept), position_val

    @staticmethod
    def _extract_variant_keyword(raw: str) -> tuple[str, str | None]:
        """Strip ``variant=<resonance>`` token from *raw* (#1619).

        The value is a single token (resonance name). Returns
        ``(remainder, variant_val)`` where *variant_val* is the resonance
        name string, or ``None`` when the keyword was absent.
        """
        kept: list[str] = []
        variant_val: str | None = None
        for token in raw.split():
            if token.lower().startswith(_VARIANT_PREFIX):
                variant_val = token[len(_VARIANT_PREFIX) :] or None
            else:
                kept.append(token)
        return " ".join(kept), variant_val

    @staticmethod
    def _extract_wound_keyword(raw: str) -> tuple[str, int | None]:
        """Strip the ``wound=<n>`` token from *raw* (#5436).

        Returns ``(remainder, number)``; the number is ``None`` when the keyword is absent.

        Raises:
            CommandError: If the value is not a whole number of 1 or more.
        """
        kept: list[str] = []
        number: int | None = None
        for token in raw.split():
            if token.lower().startswith(_WOUND_PREFIX):
                number = parse_whole_number("wound", token[len(_WOUND_PREFIX) :], minimum=1)
            else:
                kept.append(token)
        return " ".join(kept), number

    def _resolve_variant_resonance(self) -> int | None:
        """Resolve ``variant=<resonance>`` into a Resonance PK (#1619).

        Returns ``None`` when no variant was declared.

        Raises:
            CommandError: If the named resonance doesn't exist.
        """
        if not self._variant_resonance_str:
            return None

        from world.magic.models import Resonance  # noqa: PLC0415

        resonance = Resonance.objects.filter(name__iexact=self._variant_resonance_str).first()
        if resonance is None:
            msg = f"No resonance named '{self._variant_resonance_str}' found."
            raise CommandError(msg)
        return resonance.pk

    def _resolve_position_params(self) -> dict[str, int] | None:
        """Resolve ``position=`` into a ``position_params`` dict for the cast (#2019).

        Parses the raw position string into Position PKs:
        - ``position=<name>`` → ``{"destination_position_id": <pk>}``
        - ``position_a=<name>,position_b=<name>``
          → ``{"position_a_id": <pk>, "position_b_id": <pk>}``

        Returns ``None`` when no position was declared.

        Raises:
            CommandError: If a named position doesn't exist in the caller's room.
        """
        if not self._position_str:
            return None

        from world.areas.positioning.models import Position  # noqa: PLC0415

        room = self.caller.location
        if room is None:
            msg = "You must be in a room to target a position."
            raise CommandError(msg)

        val = self._position_str

        # Barricade-style: position_a=<name>,position_b=<name>
        if val.startswith(_POSITION_PAIR_PREFIX):
            # Strip the inner prefix and split on comma
            inner = val[len(_POSITION_PAIR_PREFIX) :]
            if "," not in inner:
                msg = "Usage: position_a=<name>,position_b=<name>"
                raise CommandError(msg)
            parts = inner.split(",", 1)
            name_a = parts[0].strip()
            rest = parts[1].strip()
            if not rest.lower().startswith("position_b="):
                msg = "Expected position_b=<name> after position_a=<name>."
                raise CommandError(msg)
            name_b = rest[len("position_b=") :].strip()

            try:
                pos_a = Position.objects.get(room=room, name__iexact=name_a)
            except Position.DoesNotExist:
                msg = f"No position '{name_a}' in this room."
                raise CommandError(msg) from None
            try:
                pos_b = Position.objects.get(room=room, name__iexact=name_b)
            except Position.DoesNotExist:
                msg = f"No position '{name_b}' in this room."
                raise CommandError(msg) from None
            return {"position_a_id": pos_a.pk, "position_b_id": pos_b.pk}

        # Phase Jump / Force Grip style: position=<name>
        try:
            pos = Position.objects.get(room=room, name__iexact=val)
        except Position.DoesNotExist:
            msg = f"No position '{val}' in this room."
            raise CommandError(msg) from None
        return {"destination_position_id": pos.pk}

    def _resolve_fury_commitment_id(self) -> int | None:
        """Return the pk of the FuryTier named after the colon in ``givein=`` (name or depth).

        Returns ``None`` when no ``givein=`` was declared.

        Raises:
            CommandError: If a fury tier was named but no matching tier exists.
        """
        if not self._fury_str:
            return None

        from world.magic.models import FuryTier  # noqa: PLC0415

        value = self._spaced(self._fury_str)
        tier = FuryTier.objects.filter(name__iexact=value).first()
        if tier is None and value.isdigit():
            tier = FuryTier.objects.filter(depth=int(value)).first()
        if tier is None:
            msg = f"No fury tier called '{value}'."
            raise CommandError(msg)
        return tier.pk

    def _inject_fury_kwargs(self, kwargs: dict[str, Any]) -> None:
        """Add ``fury_commitment_id`` / ``fury_resonance_id`` to *kwargs* for ``givein=``."""
        fury_commitment_id = self._resolve_fury_commitment_id()
        if fury_commitment_id is not None:
            kwargs["fury_commitment_id"] = fury_commitment_id
        fury_resonance_id = self._resolve_fury_resonance_id()
        if fury_resonance_id is not None:
            kwargs["fury_resonance_id"] = fury_resonance_id

    def _inject_cast_mode_kwargs(self, kwargs: dict[str, Any]) -> None:
        """Add ``use_base_form`` / ``cast_openly`` / ``confirm_soulfray_risk`` when declared.

        Each is only injected when explicitly declared via its trailing keyword
        (``base`` / ``openly`` / ``soulfray``), keeping the defaults (variant
        applied, concealment respected, soulfray halt-and-prompt) from polluting
        kwargs unnecessarily. ``confirm_soulfray_risk`` (#3573) mirrors
        ``combat interpose ... soulfray``'s pre-consent token (#3573 Task 1) -
        CastTechniqueAction.execute's own default (False) is what makes a plain
        `cast` on a soulfray-afflicted caster halt and prompt for the separate
        "accept soulfray" offer; this keyword skips straight past that.
        """
        if self._use_base_form:
            kwargs["use_base_form"] = True
        if self._cast_openly:
            kwargs["cast_openly"] = True
        if self._confirm_soulfray:
            kwargs["confirm_soulfray_risk"] = True

    def _resolve_fury_resonance_id(self) -> int | None:
        """Return the Resonance pk named by ``givein=``.

        Returns ``None`` when no ``givein=`` was declared.

        Raises:
            CommandError: If a resonance was named but no resonance has that name.
        """
        if not self._give_in_str:
            return None

        from world.magic.models import Resonance  # noqa: PLC0415

        name = self._spaced(self._give_in_str)
        resonance = Resonance.objects.filter(name__iexact=name).first()
        if resonance is None:
            msg = f"No resonance called '{name}' to give in to."
            raise CommandError(msg)
        return resonance.pk

    # -- Resolution helpers ----------------------------------------------------

    def _active_participant(self) -> CombatParticipant:
        """Return the caller's active CombatParticipant in a DECLARING encounter.

        Raises:
            CommandError: If no active DECLARING combat is found.
        """
        participant = self._combat_participant_or_none()
        if participant is None:
            msg = "You are not in an active combat round."
            raise CommandError(msg)
        return participant

    def _resolve_technique_id(self) -> int:
        """Return the pk of the technique named by ``self._technique_name``.

        Delegates to ``_resolve_technique``. Keeps the zero-argument call
        signature used by the rest of this class.

        Raises:
            CommandError: If no matching known technique is found.
        """
        return self._resolve_technique().pk

    def _resolve_technique(self) -> Technique:
        """Return the ``Technique`` object named by ``self._technique_name``.

        A known technique (via ``CharacterTechnique``) by name, same as
        ``_find_technique_id``. Additionally, while an active DECLARING combat
        round admits this cast as a round declaration, also matches this
        Audere's readied ultimate by name (#4098) — ``castable_technique_named``
        (``world.magic.services.ultimates``) checks known techniques first, so
        this never shadows an ordinarily-known technique. Gated on the combat
        declaration path specifically: a non-combat (scene) cast or a clash
        contribution (``CmdClashCommit``, which calls ``_find_technique_id``
        directly, never this method) must never resolve an ultimate by name.

        Raises:
            CommandError: If no matching known technique (or, in combat, readied
                ultimate) is found.
        """
        name = self._technique_name or ""
        if self._combat_participant_or_none() is not None:
            from world.magic.services.ultimates import castable_technique_named  # noqa: PLC0415

            technique = castable_technique_named(self.caller.sheet_data, name)
            if technique is None:
                msg = f"You don't know a technique called '{name}'."
                raise CommandError(msg)
            return technique

        from world.magic.models import CharacterTechnique  # noqa: PLC0415

        ct = (
            CharacterTechnique.objects.filter(
                character=self.caller.sheet_data,
                technique__name__iexact=name,
            )
            .select_related("technique")
            .first()
        )
        if ct is None:
            msg = f"You don't know a technique called '{name}'."
            raise CommandError(msg)
        return ct.technique

    def _resolve_ally_target_id(self, participant: CombatParticipant) -> int | None:
        """Return the pk of the ``CombatParticipant`` named by ``self._target_name``.

        Scoped to the encounter so cross-encounter names cannot be targeted.

        Returns ``None`` when no target name was provided.

        Raises:
            CommandError: If a target name was given but no matching active
                participant was found.
        """
        if not self._target_name:
            return None

        from world.combat.constants import ParticipantStatus  # noqa: PLC0415
        from world.combat.models import CombatParticipant  # noqa: PLC0415

        name = self._target_name
        from world.scenes.name_search import rows_named  # noqa: PLC0415

        matches = rows_named(
            self.caller,
            CombatParticipant.objects.filter(
                encounter=participant.encounter, status=ParticipantStatus.ACTIVE
            ).select_related("character_sheet__character"),
            name,
            character=lambda row: row.character_sheet.character,
        )
        if not matches:
            msg = f"No active ally named '{name}' in this encounter."
            raise NoSuchTargetError(msg)
        if len(matches) > 1:
            msg = f"More than one ally named '{name}' — be more specific."
            raise CommandError(msg)
        return matches[0].pk

    def _resolve_opponent_target_id(self) -> int | None:
        """Return the pk of the CombatOpponent named by ``self._target_name``.

        Scoped to the caller's active encounter so stale/cross-encounter ids
        cannot be targeted.

        Returns ``None`` when no target name was provided (untargeted cast).

        Raises:
            CommandError: If a target name was given but no matching active
                opponent was found.
        """
        if not self._target_name:
            return None

        from world.combat.constants import OpponentStatus  # noqa: PLC0415
        from world.combat.models import CombatOpponent  # noqa: PLC0415

        # Reuse the participant cached by resolve_action_ref; fall back to querying.
        participant = (
            self._participant if self._participant is not None else self._active_participant()
        )
        name = self._target_name
        matches = list(
            CombatOpponent.objects.filter(
                encounter=participant.encounter,
                status=OpponentStatus.ACTIVE,
                name__iexact=name,
            )
        )
        if not matches:
            msg = f"No active opponent named '{name}' in this encounter."
            raise NoSuchTargetError(msg)
        if len(matches) > 1:
            msg = f"More than one opponent named '{name}' — be more specific."
            raise CommandError(msg)
        return matches[0].pk

    def _resolve_volatile_object_id(self) -> int | None:
        """The pk of the volatile object in the caller's room named by ``self._target_name``.

        Reached only when no opponent or ally has the name. Evennia's own search finds the
        object (so ``keg-2`` picks the second keg); only a volatile one counts. Returns
        ``None`` when none matches, so the caller keeps its "no opponent named" refusal.

        Raises:
            CommandError: If several volatile objects match the name.
        """
        from world.mechanics.services import volatile_object_property  # noqa: PLC0415

        found = self.caller.search(self._target_name, location=self.caller.location, quiet=True)
        volatile = [obj for obj in found if volatile_object_property(obj) is not None]
        if len(volatile) > 1:
            msg = (
                f"More than one object is named {self._target_name}. "
                "Type more of the name to pick one."
            )
            raise CommandError(msg)
        return volatile[0].pk if volatile else None

    def _resolve_target_persona_id(self) -> int | None:
        """Return the pk of the Persona named by ``self._target_name``, or None.

        Used on the non-combat path when ``at <name>`` names a scene participant.
        The lookup scopes to the characters who posed in the active scene (#5288), not to every
        character on a participating account.

        Raises:
            CommandError: If a target name was given but no matching Persona exists
                in the active scene.
        """
        if not self._target_name:
            return None

        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.scenes.known_faces import rows_with_face_named  # noqa: PLC0415

        name = self._target_name
        scene = get_active_scene(self.caller.location)
        if scene is None:
            msg = "There is no active scene here."
            raise CommandError(msg)

        took_part = scene.persona_handler.took_part_personas()
        for persona in rows_with_face_named(took_part, name, face=lambda row: row):
            return persona.pk

        msg = f"No persona named '{self._target_name}' is participating in this scene."
        raise CommandError(msg)

    def _cast_pull(self) -> CastPullDeclaration | None:
        """Return a ``CastPullDeclaration`` if pull= was declared, else ``None``.

        Delegates to the mixin's ``_resolve_cast_pull`` using cached parsed state.
        """
        return self._resolve_cast_pull(
            self._pull_thread_str,
            self._pull_tier,
            self._beseech_bonus,
            burn=self._burn,
        )

    # -- DispatchCommand interface ---------------------------------------------

    def func(self) -> None:
        """Dispatch the cast, or list what the caller can cast when given no argument.

        Telnet had no cast list at all before #2898 — bare ``cast`` raised a usage
        error, and the sheet's magic section printed name and level only, so a
        player could not find out what any technique did from any telnet surface.
        This is the telnet face of the web castable-techniques list; both read
        ``castable_technique_links_for_sheet``.
        """
        if (self.args or "").strip():
            super().func()
            return
        self.msg("\n".join(self._castable_listing()))

    def _surroundings_lines(self, technique: Technique) -> list[str]:
        """#5018: the cast's cost here and its surroundings lines, as the web card shows."""
        from actions.player_interface import _cast_preview  # noqa: PLC0415
        from world.magic.types.substance import SurroundingsKind  # noqa: PLC0415

        preview = _cast_preview(self.caller, technique, lethal=True)
        if not preview.surroundings:
            return []
        lines = [f"Cost here: {preview.effective_anima_cost} anima"]
        for line in preview.surroundings:
            if line.kind == SurroundingsKind.SOURCE:
                amount = f" {line.amount}"
            elif line.kind == SurroundingsKind.POWER:
                amount = f" {line.amount:+d} power"
            else:
                amount = ""
            detail = f": {line.detail}" if line.detail else ""
            lines.append(f"{line.text}{detail}{amount}")
        return lines

    def _castable_listing(self) -> list[str]:
        """Lines for the bare-``cast`` listing: every castable technique and what it does."""
        from world.magic.services.substance import substance_gift_ids  # noqa: PLC0415
        from world.magic.services.technique_forms import (  # noqa: PLC0415
            available_technique_forms,
        )
        from world.magic.services.technique_personalization import (  # noqa: PLC0415
            hold_display_name,
        )
        from world.scenes.cast_services import (  # noqa: PLC0415
            castable_technique_links_for_sheet,
        )

        sheet = self.caller.sheet_data
        # The links rather than the bare techniques: the form list needs them to
        # spot a role-granted technique (#2901), and this way it is one fetch.
        links = {ct.technique_id: ct for ct in castable_technique_links_for_sheet(sheet.pk)}
        if not links:
            return ["You know no techniques you can cast."]
        lines = ["|wYou can cast:|n"]
        # #5018: only her gift's techniques read the room; the rest cost nothing extra here.
        substance_gifts = substance_gift_ids(self.caller)
        for link in links.values():
            technique = link.technique
            # #4099: the player's own name, with the catalog name alongside it so
            # the player always sees what to type — the catalog name stays the
            # only lookup key.
            shown = hold_display_name(link, fallback=technique.name)
            label = shown if shown == technique.name else f"{shown} ({technique.name})"
            lines.append(f"  |w{label}|n")
            lines.append(f"    {technique.cached_effect_summary['summary']}")
            if link.custom_description:
                lines.append(f"    {link.custom_description}")
            elif technique.description:
                lines.append(f"    {technique.description}")
            forms_line = self._forms_line(
                available_technique_forms(
                    self.caller, technique, character_technique=link, sheet=sheet
                )
            )
            if forms_line:
                lines.append(f"    {forms_line}")
            if technique.gift_id in substance_gifts:
                lines.extend(f"    {line}" for line in self._surroundings_lines(technique))
        lines.append("")
        lines.append("Use |wcast <technique> [at <target>]|n to work one.")
        return lines

    @staticmethod
    def _forms_line(forms: list) -> str:
        """One compact line naming the caster's alternate forms, or ``""`` (#2901).

        The cast list is already dense, so this is an affordance rather than a
        catalogue: enough to reveal that ``base`` and ``variant=<resonance>``
        exist and what they are called. The sheet carries the full block,
        including forms not yet unlocked.

        Silent when only the base form is reachable, since naming one option is
        no help.
        """
        unlocked = [form for form in forms if not form["is_locked"]]
        if len(unlocked) < _MIN_FORMS_WORTH_LISTING:
            return ""
        parts = []
        for form in unlocked:
            label = "base" if form["variant_id"] is None else f"{form['resonance_name']}"
            if form["variant_id"] is not None:
                label = f"{label} ({form['name']})"
            parts.append(f"{label} (default)" if form["is_default"] else label)
        return "Forms: " + " | ".join(parts)

    def resolve_action_ref(self) -> ActionRef:
        """Build a SCENE_ADAPTIVE ``ActionRef`` for the named technique.

        Parses args on the first call and caches the results so
        ``resolve_action_args`` can reuse them without re-parsing.

        Routes through the SCENE_ADAPTIVE backend so the dispatcher decides
        whether to run immediately (non-combat) or defer as a round declaration
        (inside a DECLARING combat round) — no gating on active combat here.

        When ``secondary`` was parsed, the action_slot is derived from the
        technique's ``action_category`` and included in the ref so
        ``round_declaration`` routes to the correct passive slot.
        """
        from actions.constants import ActionBackend  # noqa: PLC0415
        from actions.types import ActionRef  # noqa: PLC0415

        self._parse_args()
        technique_id = self._resolve_technique_id()

        action_slot = None
        if self._secondary:
            technique = self._resolve_technique()
            action_slot = _SECONDARY_SLOT.get(technique.action_category)

        return ActionRef(
            backend=ActionBackend.SCENE_ADAPTIVE,
            registry_key="cast_technique",
            technique_id=technique_id,
            action_slot=action_slot,
        )

    def resolve_action_args(self) -> dict[str, Any]:
        """Return dispatch kwargs; routes target resolution by context.

        Always includes ``effort_level``.  If ``at <target>`` was given in a
        combat context the technique's authored target relationship decides
        the kwarg:
        - ``ENEMY`` → ``focused_opponent_target_id`` (CombatOpponent pk).
        - ``ALLY``/``SELF`` → ``focused_ally_target_id`` (CombatParticipant pk).

        In a non-combat context ``at <target>`` resolves as
        ``target_persona_id`` (Persona pk).

        When ``secondary`` was parsed, ``action_slot`` is forwarded so
        ``CastTechniqueAction.round_declaration`` routes to the passive slot.
        """
        self._parse_args()
        kwargs: dict[str, Any] = {"effort_level": self._effort}

        if self._secondary:
            technique = self._resolve_technique()
            slot = _SECONDARY_SLOT.get(technique.action_category)
            if slot is not None:
                kwargs["action_slot"] = slot

        # Resolve an optional thread pull declaration and inject into kwargs.
        cast_pull = self._cast_pull()
        if cast_pull is not None:
            kwargs["cast_pull"] = cast_pull

        # Resolve an optional fury commitment (tier + bonded anchor). Fury is a
        # combat/clash lever; round_declaration forwards these into the
        # CombatRoundAction, where resolve_combat_technique consumes them.
        self._inject_fury_kwargs(kwargs)

        # Base-form / cast-concealment / soulfray-consent trailing keywords: only
        # inject when explicitly declared, to keep the defaults from polluting
        # kwargs unnecessarily.
        self._inject_cast_mode_kwargs(kwargs)

        if self._target_name:
            self._inject_target_kwargs(kwargs)

        # #5436: wound=<n> names a wound on the target's `wounds` listing.
        focused_wound_id = self._resolve_focused_wound_id(kwargs)
        if focused_wound_id is not None:
            kwargs["focused_wound_id"] = focused_wound_id

        # #2019: Resolve position= keyword into position_params for the cast.
        position_params = self._resolve_position_params()
        if position_params is not None:
            kwargs["position_params"] = position_params

        # #1619: Resolve variant=<resonance> keyword into preferred_resonance_id.
        preferred_resonance_id = self._resolve_variant_resonance()
        if preferred_resonance_id is not None:
            kwargs["preferred_resonance_id"] = preferred_resonance_id

        return kwargs

    def _resolve_focused_wound_id(self, kwargs: dict[str, Any]) -> int | None:
        """The pk of the wound ``wound=<n>`` names on the target's listing (#5436).

        The target is the ally the cast was aimed at: in a fight the participant
        (``focused_ally_target_id``), out of one the persona (``target_persona_id``). The number
        is its place in ``wounds <name>``, which both read from ``listed_wounds_of``.

        Returns ``None`` when no wound was named.

        Raises:
            CommandError: If a wound was named with no ally target, or the number is past the
                end of the target's listing.
        """
        if self._wound_number is None:
            return None

        from world.combat.models import CombatParticipant  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415
        from world.vitals.wounds import listed_wounds_of  # noqa: PLC0415

        ally_id = kwargs.get("focused_ally_target_id")
        persona_id = kwargs.get("target_persona_id")
        if ally_id is not None:
            sheet = CombatParticipant.objects.get(pk=ally_id).character_sheet
        elif persona_id is not None:
            sheet = Persona.objects.get(pk=persona_id).character_sheet
        else:
            raise CommandError(TARGET_MISSING_MESSAGE)
        wounds = listed_wounds_of(sheet)
        if self._wound_number > len(wounds):
            raise CommandError(TARGET_INVALID_MESSAGE)
        return wounds[self._wound_number - 1].pk

    def _inject_target_kwargs(self, kwargs: dict[str, Any]) -> None:
        """Resolve ``at <target>`` into the right kwarg based on combat context.

        In a DECLARING combat round the technique's authored target relationship
        decides the kwarg (``ENEMY`` → ``focused_opponent_target_id``;
        ``ALLY``/``SELF`` → ``focused_ally_target_id``). Outside combat it
        resolves as ``target_persona_id``.
        """
        from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415
        from world.magic.services.targeting import derive_target_relationship  # noqa: PLC0415

        # Check whether we're in a DECLARING combat round to decide how to
        # resolve the target name. Cache the participant for later helpers.
        participant = self._combat_participant_or_none()
        if participant is None:
            persona_id = self._resolve_target_persona_id()
            if persona_id is not None:
                kwargs["target_persona_id"] = persona_id
            return
        self._participant = participant
        # Use the technique's authored relationship to route target resolution.
        relationship = derive_target_relationship(self._resolve_technique())
        try:
            self._inject_combat_target_kwargs(kwargs, participant, relationship)
        except NoSuchTargetError:
            # No opponent by that name: it may name a volatile object (#4154), for an
            # attack only. An ally or self technique keeps "No active ally named".
            # An ambiguous name ("more than one opponent") is still reported as it was.
            if relationship != ConditionTargetKind.ENEMY or not self._inject_volatile_object(
                kwargs
            ):
                raise

    def _inject_combat_target_kwargs(
        self,
        kwargs: dict[str, Any],
        participant: CombatParticipant,
        relationship: Any,
    ) -> None:
        """Resolve ``at <target>`` as an opponent (ENEMY) or an ally in the encounter."""
        from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415

        if relationship == ConditionTargetKind.ENEMY:
            opp_id = self._resolve_opponent_target_id()
            if opp_id is not None:
                kwargs["focused_opponent_target_id"] = opp_id
            return
        # ALLY or SELF: resolve as a CombatParticipant in this encounter.
        ally_id = self._resolve_ally_target_id(participant)
        if ally_id is not None:
            kwargs["focused_ally_target_id"] = ally_id

    def _inject_volatile_object(self, kwargs: dict[str, Any]) -> bool:
        """Put the volatile object the target name names into *kwargs*; False when none."""
        object_id = self._resolve_volatile_object_id()
        if object_id is None:
            return False
        kwargs["volatile_object_target_id"] = object_id
        return True


class CmdClashCommit(_CombatCommandMixin, DispatchCommand):
    """Commit a technique to an active Clash during a DECLARING combat round.

    Usage:
        clash <opponent> with <technique> [effort=<n>]
            [pull=<thread>[,…] [tier=N] [beseech=N] [burn=<resonance>:<n>[,…]]]

    ``burn=<resonance>:<n>`` (with a pull) burns resonance to push harder.
    ``effort=<n>`` puts n steps of effort into the roll, and into its anima cost.

    Identifies the active Clash against the named NPC opponent and declares a
    ClashContributionDeclaration via the COMBAT backend dispatcher.  The round
    resolves when all participants have declared; the clash post-pass then drives
    ``run_clash_round`` and writes ``ClashContribution`` audit rows.

    The optional pull keywords work identically to the cast command: when present,
    ``_dispatch_clash_contribution`` commits a ``CombatPull`` at declaration time so
    the clash read-path (``_sum_active_flat_bonuses`` / ``compute_intensity_for_clash``)
    reflects the pull during round resolution.  The one-pull-per-round cap still
    applies: a player who pulled on a cast this round cannot also pull on a clash.
    """

    key = "clash"
    locks = "cmd:all()"

    # -- Parsed state -----------------------------------------------------------

    _opponent_name: str | None = None
    _technique_name: str | None = None
    _effort: int = 0
    _parsed: bool = False
    # Pull-related parsed state (None means no pull declared).
    _pull_thread_str: str | None = None
    _pull_tier: int = 1
    _beseech_bonus: int = 0
    _burn: tuple[tuple[str, int], ...] = ()

    # ---------------------------------------------------------------------------

    def _declares_a_round_action(self) -> bool:
        """A clash contribution does not replace the round's declared action."""
        return False

    def _parse_args(self) -> None:
        """Parse ``self.args`` once; cache opponent, technique, and optional pull."""
        if self._parsed:
            return

        raw = (self.args or "").strip()
        if not raw:
            raise CommandError(_CLASH_USAGE)

        # Strip pull=<threads>, tier=<1-3>, beseech=<n> FIRST — order-independent.
        # _extract_pull_keywords also validates the tier range and refuses resonance=: a
        # burn names its own resonances (#5347).
        raw, pull_thread_str, pull_tier, beseech_bonus = self._extract_pull_keywords(raw)
        # Strip burn=<resonance>:<n> (#4736, #5347).
        raw, burn = self._extract_burn_keyword(raw, has_pull=pull_thread_str is not None)
        raw, effort = self._extract_clash_effort(raw)

        # Split on " with " (case-insensitive) to separate opponent from technique.
        with_index = raw.lower().find(" with ")
        if with_index == -1:
            raise CommandError(_CLASH_USAGE)

        self._opponent_name = raw[:with_index].strip()
        self._technique_name = raw[with_index + len(" with ") :].strip()

        if not self._opponent_name or not self._technique_name:
            raise CommandError(_CLASH_USAGE)

        self._effort = effort
        self._pull_thread_str = pull_thread_str
        self._pull_tier = pull_tier
        self._beseech_bonus = beseech_bonus
        self._burn = burn
        self._parsed = True

    @staticmethod
    def _extract_clash_effort(raw: str) -> tuple[str, int]:
        """Strip ``effort=<n>`` from *raw*: the steps of effort put into the contribution.

        Returns ``(remainder, steps)``; 0 when the keyword is absent.
        """
        from world.combat.clash import MAX_CLASH_EFFORT  # noqa: PLC0415

        kept: list[str] = []
        steps = 0
        for token in raw.split():
            if token.lower().startswith(_EFFORT_PREFIX):
                steps = parse_whole_number(
                    "effort", token[len(_EFFORT_PREFIX) :], maximum=MAX_CLASH_EFFORT
                )
            else:
                kept.append(token)
        return " ".join(kept), steps

    def _resolve_clash(self, participant: CombatParticipant) -> Any:
        """Return the active Clash for this participant's encounter against the named opponent.

        Raises:
            CommandError: If no active Clash matches or the name is ambiguous.
        """
        from world.combat.constants import ClashStatus  # noqa: PLC0415
        from world.combat.models import Clash  # noqa: PLC0415

        name = self._opponent_name or ""
        matches = list(
            Clash.objects.filter(
                encounter=participant.encounter,
                status=ClashStatus.ACTIVE,
                npc_opponent__name__iexact=name,
            ).select_related("npc_opponent")
        )
        if not matches:
            msg = f"No active Clash against '{name}' in this encounter."
            raise CommandError(msg)
        if len(matches) > 1:
            msg = f"More than one active Clash against '{name}' — be more specific."
            raise CommandError(msg)
        return matches[0]

    # -- DispatchCommand interface ---------------------------------------------

    def resolve_action_ref(self) -> ActionRef:
        """Build a COMBAT ``ActionRef`` carrying the resolved Clash pk.

        Locates the caller's active DECLARING participant, then finds the
        active Clash against the named opponent.  Raises ``CommandError`` when
        the caller is not in a DECLARING round or no matching Clash is found.
        """
        from actions.constants import ActionBackend  # noqa: PLC0415
        from actions.types import ActionRef  # noqa: PLC0415

        self._parse_args()

        participant = self._combat_participant_or_none()
        if participant is None:
            msg = "You are not in an active combat round."
            raise CommandError(msg)

        clash = self._resolve_clash(participant)

        # ClashActionSlot.FOCUSED.value == "FOCUSED" (TextChoices first element).
        # Pass the string literal directly to avoid a ty false-positive on
        # TextChoices value extraction (same pattern used in player_interface.py).
        return ActionRef(
            backend=ActionBackend.COMBAT,
            clash_id=clash.pk,
            clash_action_slot="FOCUSED",
        )

    def resolve_action_args(self) -> dict[str, Any]:
        """Return ``technique_id`` and optional ``cast_pull``.

        When pull keywords were parsed, resolves a ``CastPullDeclaration`` and
        includes it as ``cast_pull`` — ``_dispatch_clash_contribution`` commits the
        pull via ``world.combat.pull_helpers.commit_combat_pull`` at declaration time.
        """
        self._parse_args()
        technique_id = self._find_technique_id(self._technique_name or "")
        kwargs: dict[str, Any] = {"technique_id": technique_id}
        if self._effort:
            kwargs["effort_level"] = self._effort
        cast_pull = self._resolve_cast_pull(
            self._pull_thread_str,
            self._pull_tier,
            self._beseech_bonus,
            burn=self._burn,
        )
        if cast_pull is not None:
            kwargs["cast_pull"] = cast_pull
        return kwargs
