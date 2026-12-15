"""Combat telnet commands: the scene-adaptive ``cast`` and the ``clash`` shell.

``CmdDeclareTechnique`` (key ``cast``, alias ``declare``)
---------------------------------------------------------
Reads its line through its forms and dispatches ``CastTechniqueAction`` (SCENE_ADAPTIVE), so it
works both inside and outside combat:
- Outside combat: ``dispatch_player_action`` runs ``CastTechniqueAction.execute()``
  immediately (non-combat cast via ``request_technique_cast``).
- Inside a DECLARING combat round: ``dispatch_player_action`` calls
  ``CastTechniqueAction.round_declaration()`` which builds a ``CombatRoundAction``
  declaration row; the round resolves when all participants have declared.

What ``at <target>`` names is decided by the action's ``CastTarget`` shape from the technique's
own targeting relationship and from where the actor is (see ``actions.definitions.magic_shapes``).
Bare ``cast`` lists what the caster can cast (``ListCastableAction``).

``CmdClashCommit`` (key ``clash``)
------------------------------------
Commits a technique to an active Clash during a DECLARING round. Its line is read against
``ClashContributionAction``'s inputs, then dispatched through the COMBAT backend with the
resolved ``Clash.pk`` as ``clash_id`` on the ``ActionRef``; the dispatcher routes to
``_dispatch_clash_contribution`` which calls ``declare_clash_contribution``. The pull inputs are
the ones ``cast`` takes (``actions.definitions.pull_inputs``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from actions.constants import ActionBackend
from actions.definitions.cast import CastTechniqueAction, ListCastableAction
from actions.definitions.clash_contribution import ClashContributionAction, clash_engine_kwargs
from actions.definitions.fight_shapes import declaring_participant
from actions.errors import ActionDispatchError
from actions.types import ActionRef
from commands.command import DispatchCommand
from commands.exceptions import CommandError
from commands.pull_parsing import PullParsingMixin
from commands.syntax.forms import Form

if TYPE_CHECKING:
    from actions.types import DispatchResult
    from world.combat.models import CombatParticipant

# The switch that declares a cast into the passive slot (``cast/secondary``).
SECONDARY_SWITCH = "secondary"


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

    def _report_form_result(self, result: DispatchResult) -> None:
        """Confirm the dispatch, led by the compulsion's warning when the declare goes
        against it (#4802)."""
        if self._declares_a_round_action() and self._dispatch_succeeded(result):
            warning = self._compulsion_warning()
            if warning:
                self.msg(warning)
        super()._report_form_result(result)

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
        return declaring_participant(self.caller)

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

    Bare ``cast`` lists everything you can cast, with what each one does.

    Outside combat: casts the technique immediately in the active scene.
    In a DECLARING combat round: declares the technique for this round;
    the round resolves once all participants have declared.

    Optionally focus a specific target with ``at <name>`` and set your effort
    level with ``effort=<level>`` (very_low/low/medium/high/extreme;
    defaults to medium).

    Use ``wound=<n>`` with a healing technique to mend one wound of the target, by its number
    in ``wounds <name>``; without it the heal mends the wound with the most left to heal.

    Use ``/secondary`` to declare the technique as a passive action in its
    arena slot (the technique's action_category decides the slot).

    Use ``/openly`` to waive your Path style's cast concealment for this one
    cast, a one-way choice: it can only remove concealment a subtle style
    already imposes, never add concealment to an overt one.

    With a thread pull (``pull=<thread>[:<resonance>][,...]``; the threads may be of any
    resonances, each paid from its own unless you name the one that pays after a colon),
    ``burn=<resonance>:<n>[,<resonance>:<n>]`` burns that much of each resonance you hold to
    push harder. ``tier=<1-3>`` is the pull's tier and ``beseech=<n>`` an emergency draw on a
    covenant thread.

    Use ``givein=<resonance>:<tier>`` to give in to a kindled resonance, surrendering
    control for intensity: the tier (by name or depth, as in ``givein=Wrath:lose yourself``) is
    how much control you surrender for the rest of the fight, how strongly the resonance is
    kindled sets the deepest tier you may take, and your control roll decides how much intensity
    it buys. The deepest tier is Berserk. Bare ``combat`` lists the tiers, and
    ``resonance kindled`` shows what is kindled.

    Use ``/soulfray`` to consent up front to holding this cast's protective
    ward alive past zero anima by drawing on Soulfray, skipping the separate
    ``accept soulfray`` prompt that would otherwise gate a cast made while you
    have an active Soulfray stage. ``/base`` casts the base form, and
    ``variant=<resonance>`` names the resonance of the variant to manifest.
    """

    key = "cast"
    aliases = ["declare"]
    locks = "cmd:all()"
    forms = (
        Form("", ListCastableAction),
        Form(
            "<technique> [at <aim>] [pull=<pull>] [burn=<burn>] [givein=<givein>]"
            " [variant=<variant>] [position=<position>] [position_a=<position_a>]"
            " [position_b=<position_b>]",
            CastTechniqueAction,
        ),
    )

    def _declares_a_round_action(self) -> bool:
        """A secondary (passive-slot) declaration leaves the focused action as it was."""
        return SECONDARY_SWITCH not in self.switches


class CmdClashCommit(_CombatCommandMixin, DispatchCommand):
    """Commit a technique to an active Clash during a DECLARING combat round.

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
    forms = (
        Form(
            "<opponent> with <technique> [pull=<pull>] [burn=<burn>]",
            ClashContributionAction,
        ),
    )

    def _declares_a_round_action(self) -> bool:
        """A clash contribution does not replace the round's declared action."""
        return False

    def _run_forms(self) -> None:
        """Read the line, then declare the contribution through the COMBAT backend."""
        from actions.player_interface import dispatch_player_action  # noqa: PLC0415

        _ref, bound = self.parse_forms()
        try:
            ref = ActionRef(
                backend=ActionBackend.COMBAT,
                clash_id=bound["opponent"].pk,
                # ClashActionSlot.FOCUSED.value == "FOCUSED" (TextChoices first element).
                clash_action_slot="FOCUSED",
            )
            result = dispatch_player_action(
                self.caller, ref, clash_engine_kwargs(bound), from_telnet=True
            )
        except ActionDispatchError as err:
            raise CommandError(err.user_message) from err
        self._report_form_result(result)
