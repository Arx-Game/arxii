"""Combat maneuver telnet command — the ``combat <subverb>`` namespace (#1453, #1452).

A single command routes the non-cast/non-clash combat verbs (flee, cover,
interpose, succor, join, leave, ready, combo, revert, yield) through the shared
``dispatch_player_action`` seam — the same path the web uses. The verbs live
under the ``combat`` namespace rather than as bare top-level keys because broad
one-word keys (``join``/``leave``/``ready``/``cover``/``revert``) collide with
room exits, channels, and aliases. Mirrors ``CmdRitual`` (subverb routing) and
``CmdSheet`` (the section-hub pattern).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.core.exceptions import ObjectDoesNotExist

from actions.constants import ActionBackend
from commands.combat import _CombatCommandMixin
from commands.command import DispatchCommand
from commands.exceptions import CommandError

if TYPE_CHECKING:
    from actions.types import ActionRef
    from world.combat.types import ComboSlotFill, RoundCombo

# subverb -> registry action key. ``yield`` reuses the existing YieldAction.
_SUBVERBS: dict[str, str] = {
    "flee": "combat_flee",
    "cover": "combat_cover",
    "interpose": "combat_interpose",
    "succor": "combat_succor",
    "use": "combat_use",
    "join": "combat_join",
    "leave": "combat_leave",
    "ready": "combat_ready",
    "combo": "combat_combo",
    "revert": "combat_revert",
    "yield": "yield",
    "rally": "combat_rally",
    "digdeep": "combat_dig_deep",
    "demoralize": "combat_demoralize",
    "taunt": "combat_taunt",
    "parley": "combat_parley",
    "mark": "combat_mark",
    "dodge": "combat_dodge",
    "dodgewith": "dodge_settings",
    "dodgedefault": "dodge_settings",
    "autopull": "dodge_settings",
    "pull": "combat_pull",
    "steady": "combat_steady",
    "charge": "combat_charge",
    "strike": "combat_strike",
    "await": "combat_await_opening",
    "joust": "combat_joust",
    "engage": "combat_engage",
    "disengage": "combat_disengage",
}

# subverbs that set a reaction plan for the round.
_PLAN_SUBVERBS = {"dodge", "steady"}
# subverbs that set her standing dodge answers (#5066): which technique, the defensive pull.
_DODGE_SETTING_SUBVERBS = frozenset({"dodgewith", "dodgedefault", "autopull", "pull"})
_DEFAULT_WORD = "default"
_OFF_WORD = "off"
# subverbs that declare the round's focused action (#4802), so a compulsion may warn.
_DECLARING_SUBVERBS = frozenset(
    {
        "flee",
        "cover",
        "interpose",
        "succor",
        "use",
        "rally",
        "demoralize",
        "taunt",
        "parley",
        "charge",
        "await",
        "joust",
    }
)
# subverbs that take a single name argument.
_ALLY_SUBVERBS = {"cover", "interpose", "succor", "rally"}
_OPPONENT_SUBVERBS = {"demoralize", "parley", "engage", "mark"}

# Trailing-clause separator for ``interpose [ally] with <technique>`` (#2207) —
# mirrors ``CmdClashCommit``'s ``" with "`` split in ``commands/combat.py``.
_WITH_SEPARATOR = " with "

# Further trailing-clause separator for a redirect destination (#2210):
# ``interpose [ally] with <technique> into <away|enemy|object>``. Same
# padded-string split trick, applied to whatever ``with`` already carved off.
_INTO_SEPARATOR = " into "

# Explicit no-op spelling of the redirect "away" fallback (#2210) — matches
# omitting the "into" clause entirely.
_REDIRECT_AWAY_KEYWORD = "away"

# Trailing consent token (#3573): ``interpose ... soulfray`` records the
# guardian's consent to keep the reaction firing past zero anima at the cost
# of Soulfray. Stripped off the raw text before the ally/with/into parsing.
_SOULFRAY_TOKEN = "soulfray"  # noqa: S105 - a maneuver keyword, not a credential

# A Strike's enchantment clause and its throw word (#5026):
# ``strike <opponent> with <weapon> thrown using <technique> [soulfray]``.
_USING_SEPARATOR = " using "
_THROWN_TOKEN = "thrown"  # noqa: S105 - a maneuver keyword, not a credential


def _split_padded(text: str, separator: str) -> tuple[str, str] | None:
    """Split ``text`` on ``separator``, padding so a leading clause may be empty.

    Padding lets a bare ``with <technique>`` match the " with " separator at
    position 0. Both slices come off the SAME padded string, so the indexes stay
    consistent. Returns ``None`` when the separator is absent.
    """
    padded = f" {text} "
    index = padded.lower().find(separator)
    if index == -1:
        return None
    return padded[:index].strip(), padded[index + len(separator) :].strip()


_NOT_IN_ACTIVE_ROUND = "You are not in an active combat round."
_NOT_DECLARING = "You are not currently declaring in combat."

# Read-only listing subverb (#3553); not a dispatched action, so it lives
# outside ``_SUBVERBS``.
_COMBOS_SUBVERB = "combos"

# ``_require_rest`` argument-description literal, shared by cover/succor/rally.
_ARG_AN_ALLY = "an ally"


class CmdCombat(_CombatCommandMixin, DispatchCommand):
    """Take a combat action other than casting or clashing.

    Usage:
        combat                      - show your combat status + available actions
        combat flee                 - declare a desperate flee this round
        combat cover <ally>         - cover an ally's escape
        combat interpose [ally] [with <technique>] [into <destination>] [soulfray] - guard
                                     an ally (or any ally) from harm, optionally carrying a
                                     known protective technique; a REDIRECT technique's
                                     saved damage destination (enemy name, object name,
                                     or "away", the default) is declared with "into"
                                     - add "soulfray" to keep guarding past zero anima at
                                     the cost of Soulfray
        combat succor <ally>        - shelter an ally from environmental hazards
        combat use <item> [on <target>] - use a held on-use item this round
        combat rally <ally>[=<resonance>] - inspire an ally, bolstering their next action;
                                     name one of their resonances to kindle it for the fight
        combat digdeep [<resonance>] - roll resolve to raise your intensity (fatigue, or a
                                     free dig deep from an ally's rally); once a round;
                                     a kindled resonance you name makes the surge larger
        combat demoralize <opp>     - break an opponent's nerve (morale damage)
        combat taunt <opp|ally>      - draw an NPC's aggro, or goad an ally into a surge
        combat parley <opp>          - talk a wavering foe down mid-fight
        combat mark <opp>           - mark a foe for your covenant-mates this round
        combat dodge [<place>|here|off] - where you land if you dodge this round
        combat dodgewith <technique>|default - which technique answers your dodges
                                     this fight (default: your saved one)
        combat dodgedefault <technique> - save it as your dodge in every fight
        combat autopull <tier>|off   - pull threads for defense when attacked
                                     (answer the Soulfray check-in: accept/decline
                                     dodgesoulfray)
        combat pull <tier>=<thread>[:<resonance>][,...] - pull threads (of any resonances;
                                     name the payer after a colon) for the round on
                                     their own; they boost every use they relate to
                                     until your next turn
        combat steady [on|off] - steady an ally who loses their nerve
        combat charge <opp> with <technique> - mounted charge: close distance, then attack
        combat strike <opp> [with <weapon> [thrown]] [using <technique> [soulfray]]
                                   - attack with an equipped weapon, or bare hands when
                                     no weapon is named; throw a throwable weapon; cast a
                                     weapon technique into the blow (also: strike)
        combat await <technique> [soulfray] - wait for an opening: strike first at the
                                     first enemy to come within reach or attack you
        combat joust with <technique> - mounted, lance-armed opposed pass (duels only)
        combat engage <opp>          - challenge an opponent to a foil duel (engagement lock)
        combat disengage             - break your active engagement lock
        combat join                 - join the fight in your room
        combat leave                - leave an open encounter between rounds
        combat ready                - toggle your declared action as ready
        combat combos               - list the combos taking shape this round, slot by slot
        combat combo <name>         - chain your declared action into a combo
        combat revert               - undo a combo upgrade
        combat yield                - concede a duel
    """

    key = "combat"
    locks = "cmd:all()"

    _subverb: str = ""
    _rest: str = ""

    def func(self) -> None:
        """Route the leading subverb; bare ``combat`` shows the status hub."""
        raw = (self.args or "").strip()
        if not raw:
            self._show_status_hub()
            return
        parts = raw.split(maxsplit=1)
        self._subverb = parts[0].lower()
        self._rest = parts[1].strip() if len(parts) > 1 else ""
        if self._subverb == _COMBOS_SUBVERB:
            self._show_round_combos()
            return
        if self._subverb not in _SUBVERBS:
            options = ", ".join(_SUBVERBS)
            self.msg(f"Unknown combat action '{self._subverb}'. Try: {options}.")
            return
        super().func()  # resolve_action_ref + resolve_action_args + dispatch

    def _declares_a_round_action(self) -> bool:
        """Only the subverbs that declare a round action can go against a compulsion."""
        return self._subverb in _DECLARING_SUBVERBS

    def resolve_action_ref(self) -> ActionRef:
        """Build a REGISTRY ActionRef for the parsed subverb."""
        from actions.types import ActionRef  # noqa: PLC0415

        return ActionRef(backend=ActionBackend.REGISTRY, registry_key=_SUBVERBS[self._subverb])

    def resolve_action_args(self) -> dict[str, Any]:
        """Resolve name arguments (ally / opponent / combo) into dispatch kwargs."""
        if self._subverb in ("cover", "succor"):  # noqa: STRING_LITERAL
            return {"ally_participant_id": self._resolve_ally_pk(self._require_rest(_ARG_AN_ALLY))}
        if self._subverb == "interpose":  # noqa: STRING_LITERAL
            return self._resolve_interpose_args(self._rest)
        if self._subverb == "rally":  # noqa: STRING_LITERAL
            return self._resolve_rally_args(self._require_rest(_ARG_AN_ALLY))
        if self._subverb == "digdeep":  # noqa: STRING_LITERAL
            return self._resolve_dig_deep_args(self._rest)
        if self._subverb == "taunt":  # noqa: STRING_LITERAL
            return self._resolve_use_item_target(self._require_rest("an opponent or ally"))
        if self._subverb in _OPPONENT_SUBVERBS:
            return {"opponent_id": self._resolve_opponent_pk(self._require_rest("an opponent"))}
        if self._subverb == "combo":  # noqa: STRING_LITERAL
            return {"combo_id": self._resolve_combo_pk(self._require_rest("a combo name"))}
        if self._subverb == "use":  # noqa: STRING_LITERAL
            return self._resolve_use_item_args(self._require_rest("an item"))
        if self._subverb in _PLAN_SUBVERBS or self._subverb in _DODGE_SETTING_SUBVERBS:
            return self._resolve_plan_args()
        return self._resolve_technique_subverb_args()

    def _resolve_rally_args(self, text: str) -> dict[str, Any]:
        """``rally <ally>[=<resonance>]``: the ally, and the one of their resonances it names."""
        ally_text, _, resonance_text = text.partition("=")
        kwargs: dict[str, Any] = {"ally_participant_id": self._resolve_ally_pk(ally_text.strip())}
        if resonance_text.strip():
            kwargs["resonance_id"] = self._resonance_pk(resonance_text.strip())
        return kwargs

    def _resolve_dig_deep_args(self, text: str) -> dict[str, Any]:
        """``digdeep [<resonance>]``: dig deep, drawing on one of her own resonances."""
        return {"resonance_id": self._resonance_pk(text.strip())} if text.strip() else {}

    @staticmethod
    def _resonance_pk(name: str) -> int:
        """The pk of the resonance called ``name`` (whether it is held is the rules' call)."""
        from world.magic.models import Resonance  # noqa: PLC0415

        resonance = Resonance.objects.filter(name__iexact=name).first()
        if resonance is None:
            msg = f"No resonance named '{name}' found."
            raise CommandError(msg)
        return resonance.pk

    def _resolve_plan_args(self) -> dict[str, Any]:
        """The reaction plans: ``dodge ...`` (#4676), ``steady [on|off]`` (#4802), and the
        standing dodge answers (#5066)."""
        if self._subverb in _DODGE_SETTING_SUBVERBS:
            return self._resolve_dodge_setting_args()
        if self._subverb == "steady":  # noqa: STRING_LITERAL
            word = self._rest.strip().lower()
            if word not in ("", "on", "off"):  # noqa: STRING_LITERAL
                msg = "Usage: combat steady [on|off]."
                raise CommandError(msg)
            return {"steady": word != "off"}  # noqa: STRING_LITERAL
        return self._resolve_dodge_args(self._rest)

    def _resolve_dodge_setting_args(self) -> dict[str, Any]:
        """``dodgewith <technique>|default``, ``dodgedefault <technique>``,
        ``autopull <tier>|off`` (#5066)."""
        text = self._rest.strip()
        if self._subverb == "autopull":  # noqa: STRING_LITERAL
            return self._resolve_autopull_args(text)
        if self._subverb == "pull":  # noqa: STRING_LITERAL
            return self._resolve_round_pull_args(text)
        if not text:
            msg = f"Usage: combat {self._subverb} <technique>."
            raise CommandError(msg)
        if self._subverb == "dodgewith" and text.lower() == _DEFAULT_WORD:  # noqa: STRING_LITERAL
            return {"technique_id": ""}
        kwargs: dict[str, Any] = {"technique_id": self._find_technique_id(text)}
        if self._subverb == "dodgedefault":  # noqa: STRING_LITERAL
            kwargs["save_default"] = True
        return kwargs

    def _resolve_round_pull_args(self, text: str) -> dict[str, Any]:
        """``<tier>=<thread>[:<resonance>][,<thread>[:<resonance>]...]``: a pull on its own.

        The threads may be of any resonances; each is paid from its own, or from the
        resonance named after its colon (#5066, #5123).
        """
        from world.magic.types.pull import CastPullDeclaration  # noqa: PLC0415

        usage = "Usage: combat pull <tier>=<thread>[:<resonance>][,<thread>[:<resonance>]...]."
        tier, _, names = text.partition("=")
        tier = tier.strip()
        wanted = [n.strip() for n in names.split(",") if n.strip()]
        if not tier.isdigit() or not wanted:
            raise CommandError(usage)
        sheet = self.caller.sheet_data
        threads = []
        payers = {}
        for entry in wanted:
            thread, payer = self._thread_and_payer(sheet, entry)
            threads.append(thread)
            if payer is not None:
                payers[thread.pk] = payer
        declaration = CastPullDeclaration(tier=int(tier), threads=tuple(threads), payers=payers)
        return {"cast_pull": declaration}

    def _resolve_autopull_args(self, text: str) -> dict[str, Any]:
        """``off``, or ``<tier>`` naming the saved defensive pull's tier."""
        if text.lower() == _OFF_WORD:
            return {"auto_pull": False}
        if not text.isdigit():
            msg = "Usage: combat autopull <tier>, or combat autopull off."
            raise CommandError(msg)
        return {"auto_pull": True, "pull_tier": int(text)}

    @staticmethod
    def _resolve_dodge_args(text: str) -> dict[str, Any]:
        """``dodge`` / ``dodge here`` dodge in place, ``dodge off`` turns it off,
        ``dodge <place>`` sets where she lands (#4676)."""
        text = (text or "").strip()
        if text.lower() == "off":  # noqa: STRING_LITERAL
            return {"dodge": False}
        if not text or text.lower() == "here":  # noqa: STRING_LITERAL
            return {}
        return {"place": text}

    def _resolve_technique_subverb_args(self) -> dict[str, Any]:
        """charge / await / joust: the subverbs that carry a technique; and strike, the
        attack that carries none (#4858)."""
        if self._subverb == "strike":  # noqa: STRING_LITERAL
            return self._resolve_strike_args(self._require_rest("an opponent> [with <weapon"))
        if self._subverb == "charge":  # noqa: STRING_LITERAL
            return self._resolve_charge_args(self._require_rest("an opponent with <technique>"))
        if self._subverb == "await":  # noqa: STRING_LITERAL
            return self._resolve_await_args(self._require_rest("a technique"))
        if self._subverb == "joust":  # noqa: STRING_LITERAL
            technique_text = self._require_rest("a technique")
            # Accept both "joust with <technique>" and bare "joust <technique>".
            technique_text = technique_text.removeprefix("with ").strip()
            return {"technique_id": self._find_technique_id(technique_text)}
        return {}

    # -- helpers ---------------------------------------------------------------

    def _resolve_await_args(self, text: str) -> dict[str, Any]:
        """``<technique> [soulfray]`` for a waiting strike (#4608).

        A trailing ``soulfray`` consents to cast into Soulfray when the strike fires, as
        ``interpose ... soulfray`` does; without it such a strike lapses unpaid.
        """
        text = text.strip()
        consent = text.lower() == _SOULFRAY_TOKEN or text.lower().endswith(f" {_SOULFRAY_TOKEN}")
        if consent:
            text = text[: -len(_SOULFRAY_TOKEN)].strip()
        if not text:
            msg = "Usage: combat await <technique> [soulfray]."
            raise CommandError(msg)
        kwargs: dict[str, Any] = {"technique_id": self._find_technique_id(text)}
        if consent:
            kwargs["confirm_soulfray_risk"] = True
        return kwargs

    def _require_rest(self, what: str) -> str:
        if not self._rest:
            msg = f"Usage: combat {self._subverb} <{what}>."
            raise CommandError(msg)
        return self._rest

    def _resolve_interpose_args(self, text: str) -> dict[str, Any]:
        """Parse ``[ally] [with <technique>] [into <destination>]`` (#2207, #2210).

        All three clauses are optional: bare ``combat interpose`` guards any ally
        with a plain declaration; ``combat interpose <ally>`` names a specific
        ally; ``with <technique>`` (order-independent trailer split on
        ``" with "``, case-insensitive — mirrors ``CmdClashCommit``'s split,
        `commands/combat.py`) carries a known protective technique into the
        declaration. The technique name is resolved via `_find_technique_id`,
        which already gates on the caller knowing it — the service-layer check
        in ``declare_interpose`` is defense-in-depth for non-telnet callers.

        ``into <destination>`` (#2210) declares a REDIRECT technique's saved-
        damage destination, split off the technique clause the same padded-
        string way: ``into away`` (or omitting the clause entirely) is the
        default fallback; any other name resolves first against an active
        opponent, then a room object, in `_resolve_redirect_destination`.

        A trailing ``soulfray`` token (#3573) records the guardian's consent
        to keep the reaction firing past zero anima at the cost of Soulfray;
        stripped off the raw text before any of the above parsing runs.
        """
        text = text.strip()
        consent = text.lower() == _SOULFRAY_TOKEN or text.lower().endswith(f" {_SOULFRAY_TOKEN}")
        if consent:
            text = text[: -len(_SOULFRAY_TOKEN)].strip()

        ally_text, rest_text = text, ""
        with_clause = _split_padded(text, _WITH_SEPARATOR)
        if with_clause is not None:
            ally_text, rest_text = with_clause
            if not rest_text:
                msg = "Usage: combat interpose [ally] with <technique> [into <destination>]."
                raise CommandError(msg)

        technique_text, destination_text = rest_text, ""
        into_clause = _split_padded(rest_text, _INTO_SEPARATOR) if rest_text else None
        if into_clause is not None:
            technique_text, destination_text = into_clause
            if not technique_text or not destination_text:
                msg = "Usage: combat interpose [ally] with <technique> into <destination>."
                raise CommandError(msg)

        return self._interpose_kwargs(
            ally_text.strip(), technique_text, destination_text, consent=consent
        )

    def _interpose_kwargs(
        self, ally_text: str, technique_text: str, destination_text: str, *, consent: bool
    ) -> dict[str, Any]:
        """Turn the parsed interpose clauses into the declare_interpose payload."""
        kwargs: dict[str, Any] = {
            "ally_participant_id": self._resolve_ally_pk(ally_text) if ally_text else None,
        }
        if technique_text:
            kwargs["technique_id"] = self._find_technique_id(technique_text)
        if destination_text:
            kwargs.update(self._resolve_redirect_destination(destination_text))
        if consent:
            kwargs["confirm_soulfray_risk"] = True
        return kwargs

    def _resolve_redirect_destination(self, name: str) -> dict[str, Any]:
        """Resolve a redirect destination name (#2210): opponent, then room object.

        ``away`` (case-insensitive) is the explicit no-op spelling of the
        universal fallback — omitting the ``into`` clause entirely does the
        same thing, so this just short-circuits to an empty kwargs dict.
        """
        if name.lower() == _REDIRECT_AWAY_KEYWORD:
            return {}

        from world.combat.constants import OpponentStatus  # noqa: PLC0415
        from world.combat.models import CombatOpponent  # noqa: PLC0415

        participant = self._combat_participant_or_none()
        if participant is None:
            msg = _NOT_IN_ACTIVE_ROUND
            raise CommandError(msg)

        opponent = CombatOpponent.objects.filter(
            encounter=participant.encounter,
            status=OpponentStatus.ACTIVE,
            name__iexact=name,
        ).first()
        if opponent is not None:
            return {"redirect_opponent_target_id": opponent.pk}

        room = participant.encounter.room
        obj = None
        if room is not None:
            obj = next((o for o in room.contents if o.db_key.lower() == name.lower()), None)
        if obj is None:
            msg = f"No enemy or object named '{name}' to redirect into."
            raise CommandError(msg)
        return {"redirect_object_target_id": obj.pk}

    def _resolve_charge_args(self, text: str) -> dict[str, Any]:
        """Parse ``<opponent> with <technique>`` for the charge subverb (#1843).

        Unlike interpose's optional trailer, both clauses are required — a
        charge always names its target and the technique carrying the attack.
        """
        with_index = text.lower().find(_WITH_SEPARATOR)
        if with_index == -1:
            msg = "Usage: combat charge <opponent> with <technique>."
            raise CommandError(msg)
        opponent_text = text[:with_index].strip()
        technique_text = text[with_index + len(_WITH_SEPARATOR) :].strip()
        if not opponent_text or not technique_text:
            msg = "Usage: combat charge <opponent> with <technique>."
            raise CommandError(msg)
        return {
            "opponent_id": self._resolve_opponent_pk(opponent_text),
            "technique_id": self._find_technique_id(technique_text),
        }

    def _resolve_strike_args(self, text: str) -> dict[str, Any]:
        """Parse ``<opponent> [with <weapon> [thrown]] [using <technique> [soulfray]]``.

        A basic Strike (#4858). With no ``with`` clause the Strike is bare-handed. The
        weapon name is matched against the striker's equipped weapons by ``StrikeAction``
        itself. ``thrown`` after the weapon throws it (#5026); ``using <technique>`` casts
        a weapon technique into the Strike, and a trailing ``soulfray`` accepts the
        Soulfray risk of that cast, as ``await ... soulfray`` does (#5026).
        """
        usage = "Usage: combat strike <opponent> [with <weapon> [thrown]] [using <technique>]."
        kwargs: dict[str, Any] = {}
        using = _split_padded(text, _USING_SEPARATOR)
        if using is not None:
            text, technique_text = using
            technique_text = technique_text.strip()
            lowered = technique_text.lower()
            if lowered == _SOULFRAY_TOKEN or lowered.endswith(f" {_SOULFRAY_TOKEN}"):
                technique_text = technique_text[: -len(_SOULFRAY_TOKEN)].strip()
                kwargs["confirm_soulfray_risk"] = True
            if not technique_text:
                raise CommandError(usage)
            kwargs["technique_id"] = self._find_technique_id(technique_text)
        clause = _split_padded(text, _WITH_SEPARATOR)
        opponent_text, weapon_text = clause if clause is not None else (text.strip(), "")
        weapon_text = weapon_text.strip()
        if weapon_text.lower() == _THROWN_TOKEN or weapon_text.lower().endswith(
            f" {_THROWN_TOKEN}"
        ):
            weapon_text = weapon_text[: -len(_THROWN_TOKEN)].strip()
            kwargs["thrown"] = True
        if not opponent_text or (clause is not None and not weapon_text):
            raise CommandError(usage)
        kwargs["opponent_id"] = self._resolve_opponent_pk(opponent_text)
        if weapon_text:
            kwargs["weapon_name"] = weapon_text
        return kwargs

    def _resolve_ally_pk(self, name: str) -> int:
        """Return the pk of the active ally named *name* in the caller's encounter."""
        from world.combat.constants import ParticipantStatus  # noqa: PLC0415
        from world.combat.models import CombatParticipant  # noqa: PLC0415

        participant = self._combat_participant_or_none()
        if participant is None:
            msg = _NOT_IN_ACTIVE_ROUND
            raise CommandError(msg)
        matches = list(
            CombatParticipant.objects.filter(
                encounter=participant.encounter,
                status=ParticipantStatus.ACTIVE,
                character_sheet__character__db_key__iexact=name,
            )
        )
        if not matches:
            msg = f"No active ally named '{name}' in this encounter."
            raise CommandError(msg)
        if len(matches) > 1:
            msg = f"More than one ally named '{name}'. Be more specific."
            raise CommandError(msg)
        return matches[0].pk

    def _resolve_opponent_pk(self, name: str) -> int:
        """Return the pk of the active opponent named *name* in the caller's encounter."""
        from world.combat.constants import OpponentStatus  # noqa: PLC0415
        from world.combat.models import CombatOpponent  # noqa: PLC0415

        participant = self._combat_participant_or_none()
        if participant is None:
            msg = _NOT_IN_ACTIVE_ROUND
            raise CommandError(msg)
        matches = list(
            CombatOpponent.objects.filter(
                encounter=participant.encounter,
                status=OpponentStatus.ACTIVE,
                name__iexact=name,
            )
        )
        if not matches:
            msg = f"No active opponent named '{name}' in this encounter."
            raise CommandError(msg)
        if len(matches) > 1:
            msg = f"More than one opponent named '{name}'. Be more specific."
            raise CommandError(msg)
        return matches[0].pk

    def _resolve_use_item_args(self, text: str) -> dict[str, Any]:
        """Parse ``<item> [on <target>]`` (#2120, mirrors ``CmdUse``'s ``on`` grammar).

        The item name is resolved to a held ``ItemInstance`` by
        ``UseItemManeuverAction`` itself (kwarg ``item_name``); this only
        splits the text and, when a target clause is present, resolves it to
        an ally or opponent kwarg.
        """
        item_text, _, target_text = text.partition(" on ")
        item_text = item_text.strip()
        if not item_text:
            msg = "Use what?"
            raise CommandError(msg)
        kwargs: dict[str, Any] = {"item_name": item_text}
        target_text = target_text.strip()
        if target_text:
            kwargs.update(self._resolve_use_item_target(target_text))
        return kwargs

    def _resolve_use_item_target(self, name: str) -> dict[str, Any]:
        """Resolve a target name to an ally or opponent kwarg (#2120, #4737).

        One name may match an active ally or an active opponent -- USE_ITEM's target
        can be either (heal an ally / throw at a foe), and so can a taunt's (draw a foe's
        aggro / goad an ally) -- unlike the ally-only or opponent-only subverbs above.
        """
        from world.combat.constants import OpponentStatus, ParticipantStatus  # noqa: PLC0415
        from world.combat.models import CombatOpponent, CombatParticipant  # noqa: PLC0415

        participant = self._combat_participant_or_none()
        if participant is None:
            msg = _NOT_IN_ACTIVE_ROUND
            raise CommandError(msg)
        ally_matches = list(
            CombatParticipant.objects.filter(
                encounter=participant.encounter,
                status=ParticipantStatus.ACTIVE,
                character_sheet__character__db_key__iexact=name,
            )
        )
        opponent_matches = list(
            CombatOpponent.objects.filter(
                encounter=participant.encounter,
                status=OpponentStatus.ACTIVE,
                name__iexact=name,
            )
        )
        total = len(ally_matches) + len(opponent_matches)
        if total == 0:
            msg = f"No active ally or opponent named '{name}' in this encounter."
            raise CommandError(msg)
        if total > 1:
            msg = f"More than one target named '{name}'. Be more specific."
            raise CommandError(msg)
        if ally_matches:
            return {"ally_participant_id": ally_matches[0].pk}
        return {"opponent_id": opponent_matches[0].pk}

    def _resolve_combo_pk(self, name: str) -> int:
        from world.combat.models import ComboDefinition  # noqa: PLC0415

        combo = ComboDefinition.objects.filter(name__iexact=name).first()
        if combo is None:
            msg = f"No combo named '{name}'."
            raise CommandError(msg)
        return combo.pk

    def _render_resource_state(self, participant: Any, action: Any) -> list[str]:
        """Anima + soulfray (always, if present) + fury/Berserk (active round only).

        Read-only over existing services — no mechanics. ``participant`` is the
        caller's CombatParticipant or None; ``action`` is this round's
        CombatRoundAction (or None). Fury/Berserk are suppressed when
        ``participant`` is None (outside an encounter).
        """
        character = self.caller.puppet if hasattr(self.caller, "puppet") else self.caller
        lines: list[str] = []
        lines.extend(self._anima_lines(character))
        lines.extend(self._soulfray_lines(character))
        if participant is not None:
            lines.extend(self._pressure_lines(character))
            lines.extend(self._fury_and_berserk_lines(character, action))
        return lines

    @staticmethod
    def _pressure_lines(character: Any) -> list[str]:
        """Intensity and control on her engagement (whatever its type), and Fury's surrender.

        Telnet's copy of the web Pressure card (#4738).
        """
        from world.combat.services import engagement_of_any_type_for  # noqa: PLC0415

        engagement = engagement_of_any_type_for(character)
        if engagement is None:
            return []
        line = (
            f"Pressure: intensity {engagement.intensity_modifier:+d}, "
            f"control {engagement.control_modifier:+d}"
        )
        if engagement.fury_control_surrendered > 0:
            line += f"; Fury: surrendered {engagement.fury_control_surrendered} control"
        return [line]

    @staticmethod
    def _anima_lines(character: Any) -> list[str]:
        """Current/maximum anima, or nothing when there's no anima row yet."""
        try:
            anima = character.anima
        except (AttributeError, ObjectDoesNotExist):
            return []  # No anima row yet — omit rather than mislead with 0/0.
        return [f"Anima: {anima.current}/{anima.maximum}"]

    @staticmethod
    def _soulfray_lines(character: Any) -> list[str]:
        """Soulfray stage (with death-risk marker), or nothing when none."""
        from world.magic.services.soulfray import get_soulfray_warning  # noqa: PLC0415

        warning = get_soulfray_warning(character)
        if warning is None:
            return []
        risk = " - |rdeath risk|n" if warning.has_death_risk else ""
        return [f"Soulfray: {warning.stage_name}{risk}"]

    def _fury_and_berserk_lines(self, character: Any, action: Any) -> list[str]:
        """The Fury ladder, the declared tier, and Berserk for an in-encounter participant."""
        berserk = self._berserk_instance(character)
        lines = self._fury_tier_lines()
        if action is not None and action.fury_commitment_id:
            lines.append(self._fury_line(action))
        if berserk is not None:
            lines.append(self._berserk_line(berserk))
        return lines

    @staticmethod
    def _fury_tier_lines() -> list[str]:
        """The tiers ``cast ... givein=<resonance>:<tier>`` accepts, as the web lists them."""
        from world.magic.models import FuryTier  # noqa: PLC0415
        from world.magic.services.fury import fury_tier_label  # noqa: PLC0415

        labels = [fury_tier_label(tier) for tier in FuryTier.objects.order_by("depth")]
        if not labels:
            return []
        return [
            "Fury tiers: " + "; ".join(labels),
            "Give in with givein=<resonance>:<tier>, writing _ for a space (lose_yourself).",
        ]

    @staticmethod
    def _fury_line(action: Any) -> str:
        """The Fury tier declared this round and the resonance she gives in to."""
        from world.magic.services.fury import fury_tier_label  # noqa: PLC0415

        resonance_name = "unknown"
        if action.fury_resonance_id and action.fury_resonance is not None:
            resonance_name = action.fury_resonance.name
        return (
            f"Fury declared: {fury_tier_label(action.fury_commitment)}, "
            f"giving in to {resonance_name}"
        )

    @staticmethod
    def _berserk_line(berserk: Any) -> str:
        """One line describing the active Berserk condition and rounds left."""
        rounds = ""
        if berserk.rounds_remaining is not None:
            unit = "round" if berserk.rounds_remaining == 1 else "rounds"
            rounds = f" ({berserk.rounds_remaining} {unit} left)"
        return f"Berserk: active{rounds}"

    def _berserk_instance(self, character: Any) -> Any:
        """The active Berserk ConditionInstance on *character*, or None."""
        from world.conditions.models import ConditionInstance  # noqa: PLC0415
        from world.magic.services.fury import berserk_condition_id  # noqa: PLC0415

        berserk_id = berserk_condition_id()
        if berserk_id is None:
            return None
        return ConditionInstance.objects.filter(
            target=character,
            condition_id=berserk_id,
        ).first()

    @staticmethod
    def _pending_windups(encounter: Any) -> list[Any]:
        """Pending wind-ups on *encounter*, soonest-landing first (#3572)."""
        from world.combat.models import PendingOpponentAttack  # noqa: PLC0415

        return list(
            PendingOpponentAttack.objects.filter(encounter=encounter)
            .select_related("opponent", "target__character_sheet__character")
            .order_by("resolves_round", "id")
        )

    @staticmethod
    def _render_windup_lines(participant: Any, pending: list[Any]) -> list[str]:
        if not pending:
            return []
        from world.combat.constants import WINDUP_NO_TARGET_LABEL  # noqa: PLC0415

        round_number = participant.encounter.round_number
        lines = ["|wWind-ups|n:"]
        for row in pending:
            target = (
                str(row.target.character_sheet.character)
                if row.target_id
                else WINDUP_NO_TARGET_LABEL
            )
            left = max(row.resolves_round - round_number, 0)
            landing = "lands this round" if left == 0 else f"lands in {left}"
            notes = []
            if row.called_out:
                notes.append("called out")
            if row.downgrades:
                plural = "" if row.downgrades == 1 else "s"
                notes.append(f"{row.downgrades} stagger{plural}")
            suffix = f" ({', '.join(notes)})" if notes else ""
            lines.append(f"  {row.opponent.name} -> {target}, {landing}{suffix}")
        return lines

    @staticmethod
    def _render_mark_lines(participant: Any) -> list[str]:
        """One line per mark laid this round in the participant's encounter (#4603)."""
        from world.combat.models import CombatMark  # noqa: PLC0415

        marks = (
            CombatMark.objects.filter(
                encounter=participant.encounter,
                round_number=participant.encounter.round_number,
            )
            .select_related("participant__character_sheet__character", "opponent")
            .order_by("pk")
        )
        return [
            f"{mark.participant.character_sheet.character} marked {mark.opponent.name}."
            for mark in marks
        ]

    @staticmethod
    def _render_declared_line(action: Any) -> str:
        """This round's declared action and whether it is ready, or that there is none."""
        if action is None:
            return "You have not declared an action this round."
        from world.combat.services.declarations.rally import (  # noqa: PLC0415
            rally_survives,
        )

        ready = "ready" if action.is_ready else "not ready"
        maneuver = action.maneuver or "action"
        if rally_survives(action):
            alone = action.maneuver is None and action.focused_action_id is None
            maneuver = "rally" if alone else f"{maneuver} + rally"
        return f"Declared: {maneuver} ({ready})."

    def _show_status_hub(self) -> None:
        """Print resource/risk state + the declared action + available subverbs."""
        lines = [
            "|wCombat actions|n: "
            "flee, cover <ally>, "
            "interpose [ally] [with <technique>] [into <dest>] [soulfray], "
            "succor <ally>, "
            "use <item> [on <target>], "
            "rally <ally>, demoralize <opp>, taunt <opp|ally>, parley <opp>, mark <opp>, "
            "charge <opp> with <technique>, joust with <technique>, "
            "engage <opp>, disengage, "
            "join, leave, ready, "
            "combos, combo <name>, revert, yield"
        ]
        participant = self._combat_participant_or_none()
        if participant is None:
            lines.extend(self._render_resource_state(participant, None))
            lines.append(_NOT_DECLARING)
        else:
            from world.combat.models import CombatRoundAction  # noqa: PLC0415

            action = (
                CombatRoundAction.objects.select_related("fury_commitment", "fury_resonance")
                .filter(
                    participant=participant,
                    round_number=participant.encounter.round_number,
                )
                .first()
            )
            lines.extend(self._render_resource_state(participant, action))
            lines.append(self._render_declared_line(action))
            lines.extend(
                self._render_windup_lines(participant, self._pending_windups(participant.encounter))
            )
            lines.extend(self._render_mark_lines(participant))
        self.msg("\n".join(lines))

    def _show_round_combos(self) -> None:
        """List every combo taking shape this round, slot by slot (#3553).

        Mirrors the web ``available_combos`` payload: each slot's requirement
        and who fills it, the rider, and what a partial fill still needs.
        """
        participant = self._combat_participant_or_none()
        if participant is None:
            self.msg(_NOT_DECLARING)
            return
        from world.combat.services import scan_round_combos  # noqa: PLC0415

        round_combos = scan_round_combos(participant.encounter, participant.encounter.round_number)
        if not round_combos:
            self.msg("No combos are taking shape this round.")
            return
        lines = ["|wCombos this round|n:"]
        for round_combo in round_combos:
            lines.extend(self._render_round_combo(round_combo, participant.pk))
        self.msg("\n".join(lines))

    @staticmethod
    def _render_round_combo(round_combo: RoundCombo, own_participant_pk: int) -> list[str]:
        """Render one combo: header with fill count and rider, then a line per slot."""
        lines = [_round_combo_header(round_combo)]
        lines.extend(
            f"    {_round_combo_slot_line(fill, own_participant_pk)}"
            for fill in round_combo.slot_fills
        )
        open_slots = round_combo.open_slots
        if open_slots:
            needs = ", ".join(slot.requirement_label for slot in open_slots)
            count = "one more" if len(open_slots) == 1 else f"{len(open_slots)} more"
            lines.append(f"    Needs {count}: {needs}")
        return lines


def _round_combo_header(round_combo: RoundCombo) -> str:
    """``  Pincer (known): 1 of 2 slots filled; +7 damage, bypasses soak``."""
    combo = round_combo.combo
    known = "known" if round_combo.known_by_participant else "not known"
    if round_combo.complete:
        progress = "ready to chain"
    else:
        progress = f"{round_combo.filled_count} of {round_combo.slot_count} slots filled"
    rider: list[str] = []
    if combo.bonus_damage:
        rider.append(f"+{combo.bonus_damage} damage")
    if combo.bypass_soak:
        rider.append("bypasses soak")
    suffix = f"; {', '.join(rider)}" if rider else ""
    return f"  {combo.name} ({known}): {progress}{suffix}"


def _round_combo_slot_line(fill: ComboSlotFill, own_participant_pk: int) -> str:
    """``1. Attack - you (Firebolt)`` or ``2. Defense - open``."""
    if fill.match is None:
        filler = "open"
    else:
        who = "you" if fill.participant_id == own_participant_pk else fill.character_name
        filler = f"{who} ({fill.technique_name})"
    return f"{fill.slot.slot_number}. {fill.slot.requirement_label} - {filler}"


class CmdStrike(CmdCombat):
    """Strike an opponent with no technique (#4858).

    Usage:
        strike <opponent>                - attack with your bare hands
        strike <opponent> with <weapon>  - attack with one of your equipped weapons
        strike <opponent> with <weapon> thrown
                                         - throw a weapon made for throwing
        strike <opponent> with <weapon> using <technique> [soulfray]
                                         - cast a weapon technique into the blow; it
                                           costs its anima on this attack, hit or miss

    The same action as ``combat strike``: a hit roll on the strike skill for the
    weapon's kind, then a damage roll if it lands. It is your action for the round.
    """

    key = "strike"
    locks = "cmd:all()"

    def func(self) -> None:
        """Route straight to the ``strike`` subverb."""
        self._subverb = "strike"
        self._rest = (self.args or "").strip()
        if not self._rest:
            self.msg("Usage: strike <opponent> [with <weapon> [thrown]] [using <technique>].")
            return
        super(CmdCombat, self).func()  # resolve_action_ref + resolve_action_args + dispatch
