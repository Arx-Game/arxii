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
from commands.syntax.forms import Form

if TYPE_CHECKING:
    from actions.types import DispatchResult
    from world.combat.models import CombatParticipant

# The switch that declares a cast into the passive slot (``cast/secondary``).
SECONDARY_SWITCH = "secondary"


class _CombatCommandMixin:
    """Shared helpers for combat telnet commands.

    Reports a dispatch through the form path, led by the compulsion warning when the declare
    goes against it, and finds the caller's participant in a DECLARING round
    (``_combat_participant_or_none``). Lines are read by the commands' forms; a technique is
    found by the action's own shape (``CastableTechnique``, ``KnownTechnique``).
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


class CmdDeclareTechnique(_CombatCommandMixin, DispatchCommand):
    """Cast a technique, in combat or out of it.

    To see everything you can cast and what each one does, type 'cast' by itself.

    Out of combat, the technique is cast at once. In a combat round where actions are being
    declared, you declare the technique, and the round resolves once everyone has declared.

    To aim at a target, add 'at <name>'. To set how hard you try, add 'effort=<level>'. The
    levels are very_low, low, medium, high and extreme. The default is medium.

    With a healing technique, 'wound=<n>' mends one wound of the target. 'wounds <name>' shows
    the numbers. Without a number, the heal mends the wound with the most left to heal.

    'cast/secondary' declares the technique as a passive action. The technique's category
    decides which passive slot it fills.

    Some Paths cast subtly and hide your casting. 'cast/openly' shows this one cast openly. It
    cannot hide a cast that would be seen anyway.

    To pull threads, add 'pull=<thread>[:<resonance>][,...]'. The threads may have different
    resonances. Each is paid from its own resonance unless you name another after a colon.
    'burn=<resonance>:<n>[,<resonance>:<n>]' spends that much of each resonance to push harder.
    'tier=<1-3>' sets the tier of the pull, and 'beseech=<n>' makes an emergency draw on a
    covenant thread.

    'givein=<resonance>:<tier>' gives in to a kindled resonance. You give up control to gain
    intensity. The tier says how much control you give up for the rest of the fight, typed by
    name or depth, as in 'givein=Wrath:lose yourself'. The more strongly the resonance is
    kindled, the deeper the tier you may take, and Berserk is the deepest. Your control roll
    decides how much intensity you gain. 'combat' by itself lists the tiers, and 'resonance
    kindled' shows what is kindled.

    If you have an active Soulfray stage, a cast may ask you to type 'accept soulfray' first.
    'cast/soulfray' agrees in advance, and keeps this cast's protective ward up after your anima
    runs out. 'cast/base' casts the base form. 'variant=<resonance>' chooses the variant for
    that resonance.
    """

    key = "cast"
    aliases = ["declare"]
    locks = "cmd:all()"
    forms = (
        Form("", ListCastableAction),
        Form(
            "<technique> [at <aim>] [pull=<pull>] [burn=<burn>] [givein=<givein>]"
            " [variant=<variant>] [position=<position>] [first=<first>]"
            " [second=<second>]",
            CastTechniqueAction,
        ),
    )

    def _declares_a_round_action(self) -> bool:
        """A secondary (passive-slot) declaration leaves the focused action as it was."""
        return SECONDARY_SWITCH not in self.switches


class CmdClashCommit(_CombatCommandMixin, DispatchCommand):
    """Add a technique to a Clash during a combat round where actions are being declared.

    Name the opponent you are clashing with. The round resolves once everyone has declared.
    'effort=<n>' adds n steps of effort to the roll and to the anima cost.

    You can pull threads the same way as with 'cast', and 'burn=<resonance>:<n>' spends
    resonance on the pull to push harder. You get one pull per round, so if you already pulled
    on a cast this round, you cannot pull on a clash.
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
