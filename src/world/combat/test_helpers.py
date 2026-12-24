"""Test-only helpers for combat. NOT a production code path.

``make_fight`` is where a combat test starts: it builds a fight in progress, and a test
changes the one thing it is about. Add a default here before adding a private setup helper
to a test file (#5584). A test class gets its fight from the ``FightSetup`` mixin and reads
``self.fight``, so the class never calls the builder itself.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, cast

from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.combat.models import CombatEncounter, CombatOpponent, CombatParticipant
    from world.combat.services import CombatTechniqueResolver
    from world.vitals.harm.types import HarmTaken


@dataclass
class Fight:
    """A fight in progress, as ``make_fight`` built it.

    The room and the scene are ``encounter.room`` and ``encounter.scene``. A class whose tests
    change a fight they share keeps primary keys on the class, never this object (see "Many
    rules on one situation" in ``docs/testing/README.md``).
    """

    encounter: CombatEncounter
    participants: list[CombatParticipant]
    opponents: list[CombatOpponent]

    @property
    def participant(self) -> CombatParticipant:
        """The first player character's seat in the fight."""
        return self.participants[0]

    @property
    def sheets(self) -> list[CharacterSheet]:
        """The player characters, in seat order."""
        return [participant.character_sheet for participant in self.participants]

    @property
    def sheet(self) -> CharacterSheet:
        """The first player character."""
        return self.participants[0].character_sheet

    @property
    def opponent(self) -> CombatOpponent:
        """The first opponent."""
        return self.opponents[0]


def make_fight(  # noqa: PLR0913 - one keyword for each thing combat tests vary
    *,
    pcs: int | Sequence[CharacterSheet] = 1,
    opponents: int = 1,
    status: str = RoundStatus.DECLARING,
    round_number: int = 1,
    pc_health: int | None = 100,
    pc_max_health: int | None = None,
    pc_anima: int | None = None,
    seat_fields: Mapping[str, object] | None = None,
    opponent_fields: Mapping[str, object] | None = None,
    **encounter_fields: object,
) -> Fight:
    """A fight in progress: an encounter, its player characters and its opponents.

    With no arguments this is the fight most combat tests want: round 1 in its declaring
    phase, one player character at 100 health, and one mook opponent with the opponent
    factory's own numbers.

    ``pcs`` is how many player characters to make, or the sheets to seat. ``pc_health`` gives
    each character a vitals row at that health (``None`` makes no row), and a sheet that
    already has vitals keeps them. ``pc_max_health`` is the maximum when the character starts
    hurt (``pc_health=40, pc_max_health=100``). ``pc_anima`` gives each character that much
    anima. ``seat_fields`` are fields of every seat (``{"covenant_role": role}``).
    ``opponents`` is how many opponents to make and ``opponent_fields`` the fields each one
    gets (``{"tier": OpponentTier.BOSS, "health": 500}``); a test whose opponents differ
    passes ``opponents=0`` and adds its own with ``CombatOpponentFactory``.
    Anything else (``room``, ``scene``, ``risk_level``, ``encounter_type``, ...) is a field of
    the encounter.
    """
    from world.character_sheets.factories import CharacterSheetFactory
    from world.magic.factories import CharacterAnimaFactory
    from world.vitals.factories import CharacterVitalsFactory

    # FactoryBoy returns the model row; the type checker sees the factory class.
    encounter = cast(
        "CombatEncounter",
        CombatEncounterFactory(status=status, round_number=round_number, **encounter_fields),
    )
    sheets = [CharacterSheetFactory() for _ in range(pcs)] if isinstance(pcs, int) else pcs
    made_participants = []
    for sheet in sheets:
        if pc_health is not None:
            CharacterVitalsFactory(
                character_sheet=sheet,
                health=pc_health,
                max_health=pc_max_health or pc_health,
                base_max_health=pc_max_health or pc_health,
            )
        if pc_anima is not None:
            CharacterAnimaFactory(character=sheet, current=pc_anima, maximum=pc_anima)
        made_participants.append(
            CombatParticipantFactory(
                encounter=encounter, character_sheet=sheet, **(seat_fields or {})
            )
        )
    made_opponents = [
        CombatOpponentFactory(encounter=encounter, **(opponent_fields or {}))
        for _ in range(opponents)
    ]
    return Fight(
        encounter=encounter,
        participants=cast("list[CombatParticipant]", made_participants),
        opponents=cast("list[CombatOpponent]", made_opponents),
    )


class FightSetup:
    """Mixin: every test of the class starts with a fight in progress.

    Put it ahead of ``TestCase``. A test reads ``self.fight``, ``self.encounter``,
    ``self.participant``, ``self.sheet`` and ``self.opponent``, and never builds the fight
    itself, so a change to how a fight is built changes no test.

    A class whose fight differs from the usual one states the difference in
    ``fight_options``, which holds ``make_fight``'s keywords::

        class BossTests(FightSetup, TestCase):
            fight_options = {"pcs": 2, "opponent_fields": {"tier": OpponentTier.BOSS}}

    A row the fight needs is stated the same way, as a FactoryBoy declaration that the
    builder makes fresh for each fight::

        fight_options = {
            "escalation_curve": factory.SubFactory(EscalationCurveFactory, start_round=2),
        }

    The fight is built before each test. ``fight_once_for_class = True`` builds it once, in
    ``setUpTestData``, for a class whose own ``setUpTestData`` adds to it.

    A class's own ``setUp`` (or ``setUpTestData``) calls ``super()`` and then adds to the
    fight. A test that needs one more fight calls ``self.new_fight(...)`` and names only
    what differs from the class's fight.
    """

    fight_options: ClassVar[Mapping[str, Any]] = {}
    fight_once_for_class: ClassVar[bool] = False

    fight: Fight
    encounter: CombatEncounter
    participant: CombatParticipant
    sheet: CharacterSheet
    opponent: CombatOpponent

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()  # TestCase's, since this is mixed in ahead of it
        if cls.fight_once_for_class:
            _hold_fight(cls, make_fight(**cls.fight_options))

    def setUp(self) -> None:
        super().setUp()  # TestCase's, since this is mixed in ahead of it
        if not self.fight_once_for_class:
            _hold_fight(self, make_fight(**self.fight_options))

    def new_fight(self, **changes: Any) -> Fight:
        """One more fight like the class's own, with ``changes`` to its options."""
        return make_fight(**{**self.fight_options, **changes})


def _hold_fight(holder: FightSetup | type[FightSetup], fight: Fight) -> None:
    """Put the fight and its first seat and opponent on a test, or on a test class."""
    holder.fight = fight
    holder.encounter = fight.encounter
    if fight.participants:
        holder.participant = fight.participant
        holder.sheet = fight.sheet
    if fight.opponents:
        holder.opponent = fight.opponent


def seed_damage_levels() -> None:
    """The level tables a hit's damage is read from (#5424), which a test database lacks."""
    from evennia.utils.idmapper.models import flush_cache

    from world.seeds.modifier_values import seed_modifier_value_tables

    seed_modifier_value_tables()
    flush_cache()


def damage_dealt_by(resolver: CombatTechniqueResolver, outcome: str = "Success") -> list:
    """The damage results of the resolver's cast with every roll landing as ``outcome``.

    Runs the steps ``__call__`` runs for damage: the attack roll against each target, then
    each landed target's impact roll and damage. A cast with no target rolls nothing.
    """
    from world.checks.test_helpers import force_every_check_outcome
    from world.traits.services import ensure_canonical_check_outcome

    with force_every_check_outcome(ensure_canonical_check_outcome(outcome)):
        inputs = resolver._offense_inputs()
        target = resolver.action.focused_opponent_target
        targets = resolver._resolved_opponent_targets()
        attack = resolver._roll_against(inputs, target) if target is not None else None
        attacks = resolver._attack_rolls(inputs, attack, targets) if attack is not None else {}
        return resolver._apply_damage(
            attacks=attacks, targets=targets, inputs=inputs, ledger=None, check_result=attack
        )


def hit_participant(participant: CombatParticipant, damage: int, **hit: Any) -> HarmTaken:
    """Land a hit on a fighter as the game does, and return what it did to their health.

    ``hit`` holds ``blow_at``'s keywords. ``deal_harm`` rolls the injuries too, so a test that
    wants a knockout or a wound reads it off the character.
    """
    from world.combat.services import blow_at
    from world.vitals.harm.services import deal_harm

    return deal_harm(participant.character_sheet, blow_at(participant, damage, **hit)).taken
