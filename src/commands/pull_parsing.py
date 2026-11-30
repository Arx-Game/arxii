"""Shared pull-keyword parsing mixin for telnet commands (#1919).

Extracted from ``_CombatCommandMixin`` so that both combat commands
(``cast``/``clash``) and consent commands (``persuade``/``intimidate``/…)
can reuse the same pull-parser without duplicating logic.

The ``beseech=`` token is a COVENANT_ROLE combat mechanic (#1718) and is
meaningless for social actions. It stays in ``_PULL_KWARG_KEYS`` so
``_extract_pull_keywords`` extracts and removes it from the remainder
(otherwise it would contaminate target-name resolution). Social commands
extract the ``beseech=`` value but discard it — ``_resolve_cast_pull`` is
called with ``beseech_bonus=0`` so no emergency draw fires, and
``_charge_social_pull`` also passes ``beseech_bonus=0`` as defense-in-depth.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from commands.exceptions import CommandError
from commands.utils.held_resonance import held_resonance
from commands.utils.thread_lookup import find_thread
from world.magic.constants import MAX_RESONANCE_BURN

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Resonance, Thread
    from world.magic.types.pull import CastPullDeclaration


# Keyword prefix used to parse effort=<level> from command args.
_EFFORT_PREFIX = "effort="
# Standalone keyword that declares the technique as a passive secondary action.
_SECONDARY_KEYWORD = "secondary"
# Standalone keyword that opts out of gift-technique variant resolution.
_BASE_KEYWORD = "base"
# Standalone keyword that waives a subtle style's cast concealment for this cast (#2710).
_OPENLY_KEYWORD = "openly"
# Keyword prefix used to parse givein=<resonance>:<tier> from cast command args.
_GIVE_IN_PREFIX = "givein="
# Separates a pulled thread from the resonance paying for it: ``pull=<thread>:<resonance>``.
_PAYER_SEPARATOR = ":"
# Keyword prefix for burning resonance with a pull when straining (#4736).
_BURN_PREFIX = "burn="
# How a burn is written; the usage text both a malformed burn and a stray ``resonance=`` get.
_BURN_USAGE = "write burn=<resonance>:<points>, with a whole number of points, 0 or more."


class PullParsingMixin:
    """Shared pull-keyword parsing for telnet commands.

    Provides ``_extract_pull_keywords`` and ``_resolve_cast_pull`` (plus
    related statics) so that any command that accepts ``pull=`` / ``resonance=``
    / ``tier=`` / ``beseech=`` tokens can reuse the same parser.
    """

    # Pull-kwarg prefixes recognised by _extract_pull_keywords.
    _PULL_KWARG_KEYS: frozenset[str] = frozenset({"pull", "resonance", "tier", "beseech"})

    # -- Pull-keyword parsing --------------------------------------------------

    @staticmethod
    def _is_pull_stop_token(tok: str, pull_keys: frozenset[str]) -> bool:
        """Return True when *tok* marks the start of a non-pull keyword boundary.

        Stops on any ``pull_keys``-prefixed token (``pull=``, ``resonance=``,
        ``tier=``), on ``effort=`` / ``secondary``, and on ``givein=``
        (all handled elsewhere) so a greedy pull value never swallows them.
        """
        lower = tok.lower()
        return (
            any(lower.startswith(k + "=") for k in pull_keys)
            or lower.startswith((_EFFORT_PREFIX, _GIVE_IN_PREFIX, _BURN_PREFIX))
            or lower in (_SECONDARY_KEYWORD, _BASE_KEYWORD)
        )

    @staticmethod
    def _greedy_consume(
        tokens: list[str],
        start: int,
        initial: str,
        pull_keys: frozenset[str],
    ) -> tuple[str, int, set[int]]:
        """Greedily extend *initial* with tokens from *start* until a stop boundary.

        Returns ``(value, next_index, consumed_indices)`` where *consumed_indices*
        are the token positions that were merged into *value*.
        """
        consumed: set[int] = set()
        j = start
        while j < len(tokens):
            if PullParsingMixin._is_pull_stop_token(tokens[j], pull_keys):
                break
            consumed.add(j)
            initial = initial + " " + tokens[j]
            j += 1
        return initial.strip(), j, consumed

    @staticmethod
    def _validate_pull_tier(tier_val: str | None) -> int:
        """Return the integer tier (default 1) and raise CommandError when invalid."""
        if tier_val is None:
            return 1
        if not tier_val.isdigit() or int(tier_val) not in (1, 2, 3):
            msg = f"Invalid tier '{tier_val}' — choose 1, 2, or 3."
            raise CommandError(msg)
        return int(tier_val)

    @staticmethod
    def _validate_pull_beseech(beseech_val: str | None) -> int:
        """Return the integer emergency-draw bonus (default 0); raise CommandError if invalid.

        Mirrors ``_validate_pull_tier``'s shape: a single optional non-negative
        int token. 0 (absent) means no emergency thread-bond draw was invoked (#1718).
        """
        if beseech_val is None:
            return 0
        if not beseech_val.isdigit():
            msg = f"Invalid beseech amount '{beseech_val}' — must be a non-negative integer."
            raise CommandError(msg)
        return int(beseech_val)

    @classmethod
    def _extract_pull_keywords(
        cls,
        raw: str,
    ) -> tuple[str, str | None, int, int]:
        """Extract pull=, tier=, and beseech= tokens from *raw*, refusing resonance=.

        Each keyword's value is consumed greedily until the next known keyword
        prefix or end-of-string, so multi-word thread names (e.g. "Ember Strand")
        and comma-separated lists ("Strand A,Strand B") are captured intact.

        ``resonance=`` no longer names a burn (#5347): the burn names its own resonances,
        any she holds, so a command that types it is refused with the burn usage text
        instead of being silently ignored. It stays in ``_PULL_KWARG_KEYS`` only so its
        value is consumed greedily and the refusal reads cleanly.

        Raises:
            CommandError: If ``resonance=`` is present, if ``tier=`` is present but not
                1–3, or if ``beseech=`` is present but not a non-negative integer.

        Returns:
            ``(remainder, pull_val, pull_tier, beseech_bonus)``
            where *remainder* is *raw* with the three keywords stripped out,
            *pull_tier* defaults to 1 when ``tier=`` is absent, and
            *beseech_bonus* defaults to 0 when ``beseech=`` is absent (#1718).
        """
        pull_keys = cls._PULL_KWARG_KEYS
        tokens = raw.split()
        pull_val: str | None = None
        tier_val: str | None = None
        beseech_val: str | None = None
        skip_indices: set[int] = set()

        i = 0
        while i < len(tokens):
            lower_tok = tokens[i].lower()
            matched_key = next((k for k in pull_keys if lower_tok.startswith(k + "=")), None)
            if matched_key is None:
                i += 1
                continue

            skip_indices.add(i)
            initial = tokens[i][len(matched_key) + 1 :]  # strip "key="
            value, i, consumed = cls._greedy_consume(tokens, i + 1, initial, pull_keys)
            skip_indices.update(consumed)

            if matched_key == "pull":  # noqa: STRING_LITERAL
                pull_val = value or None
            elif matched_key == "resonance":  # noqa: STRING_LITERAL
                msg = f"resonance= is not used on a cast - {_BURN_USAGE}"
                raise CommandError(msg)
            elif matched_key == "tier":  # noqa: STRING_LITERAL
                tier_val = value or None
            else:
                beseech_val = value or None

        remainder = " ".join(t for idx, t in enumerate(tokens) if idx not in skip_indices)

        pull_tier = cls._validate_pull_tier(tier_val)
        beseech_bonus = cls._validate_pull_beseech(beseech_val)
        return remainder, pull_val, pull_tier, beseech_bonus

    @staticmethod
    def _extract_burn_keyword(
        raw: str, *, has_pull: bool
    ) -> tuple[str, tuple[tuple[str, int], ...]]:
        """Strip ``burn=<resonance>:<points>[,<resonance>:<points>]`` from *raw* (#5347).

        Order-independent, single token, like ``givein=``. Each part names one resonance
        she holds and how many points of it to burn.

        Returns ``(remainder, parts)``; ``parts`` is ``(resonance name, points)`` pairs in
        the order typed, empty when the keyword is absent. The names are resolved by
        ``_resolve_cast_pull``.

        Raises:
            CommandError: If a part is not ``<resonance>:<points>`` with whole points, a
                resonance is named twice, the points add up to more than the most a burn
                may ask, or a burn is asked for without ``pull=`` (no pull, no burn).
        """
        parts: list[tuple[str, int]] = []
        kept: list[str] = []
        for token in raw.split():
            if not token.lower().startswith(_BURN_PREFIX):
                kept.append(token)
                continue
            for entry in token[len(_BURN_PREFIX) :].split(","):
                name, separator, points_str = entry.rpartition(":")
                name = name.strip()
                # isdecimal, not isdigit: "²" is a digit that int() refuses.
                if not separator or not name or not points_str.isdecimal():
                    msg = f"Invalid burn '{entry}' - {_BURN_USAGE}"
                    raise CommandError(msg)
                parts.append((name, int(points_str)))
        names = [name.lower() for name, _points in parts]
        if len(set(names)) != len(names):
            msg = "Name each resonance you burn once: burn=<resonance>:<points>."
            raise CommandError(msg)
        if sum(points for _name, points in parts) > MAX_RESONANCE_BURN:
            msg = "That burn is too large - burn=<resonance>:<points>, 0 or more."
            raise CommandError(msg)
        if any(points > 0 for _name, points in parts) and not has_pull:
            from world.magic.exceptions import ResonanceBurnNeedsPull  # noqa: PLC0415

            raise CommandError(ResonanceBurnNeedsPull.user_message)
        return " ".join(kept), tuple(parts)

    def _thread_and_payer(self, sheet: CharacterSheet, val: str) -> tuple[Thread, Resonance | None]:
        """Resolve one ``pull=`` entry, ``<thread>`` or ``<thread>:<resonance>`` (#5123).

        A bare thread is paid by its leading resonance (the payer comes back ``None``). A
        named resonance must be one the character holds; it need not be one the thread
        carries (it pays, and brings no perks). A thread whose own name holds a colon still
        resolves by its whole name before the entry is split. A thread answers to its own
        name, its anchor's (a Gift thread by the Gift's name) or its number, see ``find_thread``.

        Raises:
            CommandError: No such active thread, or a resonance that is unknown or that the
                character does not hold. Each in plain words.
        """
        whole = find_thread(sheet, val) if _PAYER_SEPARATOR in val else None
        if whole is not None:
            return whole, None
        thread_text, separator, payer_text = val.rpartition(_PAYER_SEPARATOR)
        if not separator:
            thread_text, payer_text = val, ""
        thread_text, payer_text = thread_text.strip(), payer_text.strip()
        thread = find_thread(sheet, thread_text)
        if thread is None:
            msg = f"No active thread '{thread_text}' found. Check that the thread is active."
            raise CommandError(msg)
        if not separator:
            return thread, None
        if not payer_text:
            from world.magic.crossing.handlers import thread_display_name  # noqa: PLC0415

            name = thread_display_name(thread)
            msg = f"Name the resonance that pays for {name}: pull={name}:<resonance>."
            raise CommandError(msg)
        return thread, held_resonance(sheet, payer_text)

    def _resolve_cast_pull(
        self,
        pull_thread_str: str | None,
        pull_tier: int,
        beseech_bonus: int = 0,
        burn: tuple[tuple[str, int], ...] = (),
    ) -> CastPullDeclaration | None:
        """Return a ``CastPullDeclaration`` if *pull_thread_str* is set, else ``None``.

        Resolves threads by name/id owned by the caller's character sheet (active only).
        The threads may be of different resonances; each is paid from its own (#5066,
        maintainer ruling 2026-11-11). A burn names its own resonances, any she holds (#5347).

        Args:
            pull_thread_str: Comma-separated thread names/ids, or ``None``.
            pull_tier: Integer tier (1–3).
            beseech_bonus: Emergency thread-bond draw bonus (#1718); 0 means
                no emergency draw was invoked. Social commands always pass 0.
            burn: ``(resonance name, points)`` pairs to burn with the pull for strain
                (#4736, #5347), from ``_extract_burn_keyword``; empty for none.

        Raises:
            CommandError: If any thread is not found or is retired, or a burn names a
                resonance she does not hold.
        """
        if pull_thread_str is None:
            return None

        from world.magic.types.burn import BurnPartRequest  # noqa: PLC0415
        from world.magic.types.pull import CastPullDeclaration  # noqa: PLC0415

        sheet = self.caller.sheet_data
        thread_vals = [t.strip() for t in pull_thread_str.split(",") if t.strip()]
        if not thread_vals:
            msg = "pull= requires at least one thread name or id."
            raise CommandError(msg)

        threads: list[Thread] = []
        payers: dict[int, Resonance] = {}
        for val in thread_vals:
            thread, payer = self._thread_and_payer(sheet, val)
            threads.append(thread)
            if payer is not None:
                payers[thread.pk] = payer

        return CastPullDeclaration(
            tier=pull_tier,
            threads=tuple(threads),
            beseech_bonus=beseech_bonus,
            burn_parts=tuple(
                BurnPartRequest(resonance=held_resonance(sheet, name), points=points)
                for name, points in burn
            ),
            payers=payers,
        )
