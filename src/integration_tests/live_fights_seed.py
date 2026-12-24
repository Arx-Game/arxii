"""The rooms ``live_fights.py`` plays in, one per case, for a throwaway database (#5753).

Built with the factories and services the journeys use, before anybody plays. What a case is
about (a choice, a removal, a refusal) is never done here: the script does it on the server.
"""

from __future__ import annotations

import json
from typing import Any

from django.db import transaction
from django.test import override_settings
from evennia.accounts.models import AccountDB

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.live_fights import PASSWORD, ROUTS, SEED_FILE, username_of
from integration_tests.live_seeds import _played_character, _seed_duel_rules
from world.battles.factories import BattleFactory, BattlePlaceFactory
from world.checks.factories import CheckTypeFactory
from world.combat.constants import CONCENTRATION_CHECK_TYPE_NAME, PaceMode
from world.combat.duels import create_lethal_duel
from world.combat.factories import (
    ClashFactory,
    CombatEncounterFactory,
    CombatOpponentFactory,
    CreatureTemplateFactory,
    SocialManeuverConfigFactory,
    ThreatPoolFactory,
    seed_scaling_defaults,
)
from world.combat.services import add_participant
from world.conditions.services import apply_condition
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.magic.audere_majora import PendingAudereMajoraOffer
from world.magic.constants import RitualExecutionKind
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    RitualCheckConfigFactory,
    RitualFactory,
    TechniqueFactory,
    wire_audere_power_multipliers,
)
from world.magic.tests.majora_fixtures import build_crossing_world
from world.missions.constants import OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionOpponentLineFactory,
    MissionTemplateFactory,
)
from world.missions.services.run import staff_assign_mission
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.seeds.modifier_values import seed_anima_cost_multipliers
from world.seeds.test_account import seed_test_account
from world.traits.models import CharacterTraitValue
from world.vitals.constants import CharacterLifeState
from world.vitals.models import CharacterVitals
from world.vitals.seeds import ensure_unconscious_condition

HEALTH = 200
FOE_HEALTH = 5000
ANIMA = 50
TRAINED = 100
#: At or below 50 a foe falters, which is what allows a Parley; at or below 25 it runs.
FALTERING, RUNNING, STEADY = 45, 10, 100
SOCIAL_VERBS = ("taunt", "demoralize", "parley")


def seed() -> None:
    """Write every room in one transaction, and their ids to the file the script reads."""
    with transaction.atomic():
        rooms = _Rooms()
        rooms.duels()
        rooms.fights_with_a_gm()
        rooms.fighters_who_cannot_act()
        rooms.crossings()
        rooms.foes_who_run()
        rooms.a_battle_front()
        rooms.a_mission_with_a_standoff()
        rooms.staff_in_a_scene_without_a_gm()
    SEED_FILE.write_text(json.dumps(rooms.ids))
    print("seeded", len(rooms.ids), "ids")


class _Rooms:
    def __init__(self) -> None:
        self.traits = _seed_duel_rules()
        seed_scaling_defaults()
        seed_anima_cost_multipliers()
        CheckTypeFactory(name=CONCENTRATION_CHECK_TYPE_NAME)
        checks = {
            f"{verb}_check_type": CheckTypeFactory(name=verb.title()) for verb in SOCIAL_VERBS
        }
        SocialManeuverConfigFactory(**checks)
        self.pool = ThreatPoolFactory(name="Empty Threats")
        self.slow = TechniqueFactory(
            name="Slow Fire", windup_rounds=2, action_template=ActionTemplateFactory()
        )
        self.unready = TechniqueFactory(name="Unready Spark", action_template=None)
        self.push = TechniqueFactory(name="Great Push", action_template=ActionTemplateFactory())
        ritual = RitualFactory(
            name="Long Vigil",
            hedge_accessible=True,
            execution_kind=RitualExecutionKind.SERVICE,
            service_function_path="world.magic.services.placeholder_ritual",
        )
        RitualCheckConfigFactory(ritual=ritual, sustained_rounds=2)
        self.ids: dict[str, Any] = {"pool": self.pool.pk, "ritual": ritual.pk}

    # -- what a room is made of -------------------------------------------------------

    def _account(self, name: str) -> Any:
        username = username_of(name)
        seed_test_account(username=username, email=f"{username}@example.com", password=PASSWORD)
        return AccountDB.objects.get(username=username)

    def _fit_to_fight(self, character: Any, name: str, *techniques: Any) -> None:
        sheet = character.sheet_data
        CharacterVitals.objects.update_or_create(
            character_sheet=sheet,
            defaults={"health": HEALTH, "max_health": HEALTH, "base_max_health": HEALTH},
        )
        if sheet.anima_or_none is None:
            CharacterAnimaFactory(character=sheet, current=ANIMA, maximum=ANIMA)
        for each in self.traits:
            CharacterTraitValue.objects.update_or_create(
                character=sheet, trait=each, defaults={"value": TRAINED}
            )
        for technique in techniques:
            CharacterTechniqueFactory(character=sheet, technique=technique)
        self.ids[name] = {"character": character.pk}

    def _player(self, name: str, room: Any, *techniques: Any) -> Any:
        tenure = _played_character(self._account(name), name, room)
        character = tenure.roster_entry.character_sheet.character
        self._fit_to_fight(character, name, *techniques)
        return character

    def _room(self, case: str) -> Any:
        return ObjectDBFactory(db_key=f"Yard {case}", db_typeclass_path="typeclasses.rooms.Room")

    def _room_with_a_gm(self, case: str) -> tuple[Any, Any]:
        room = self._room(case)
        scene = SceneFactory(room=room, is_active=True)
        orla = self._player(f"Orla {case}", room)
        GMProfileFactory(account=orla.db_account, level=GMLevel.JUNIOR)
        SceneParticipationFactory(scene=scene, account=orla.db_account, is_gm=True)
        self.ids[f"scene {case}"] = scene.pk
        return room, scene

    def _fight(self, case: str, room: Any, scene: Any, fighters: list[Any]) -> Any:
        """Before round one, on the default pace, against two foes who do no harm."""
        encounter = CombatEncounterFactory(
            room=room,
            scene=scene,
            status=RoundStatus.BETWEEN_ROUNDS,
            round_number=0,
            pace_mode=PaceMode.TIMED,
        )
        for name, morale in (("Brute", FALTERING), ("Bruiser", STEADY)):
            foe = CombatOpponentFactory(
                encounter=encounter,
                name=name,
                health=FOE_HEALTH,
                max_health=FOE_HEALTH,
                threat_pool=None,
            )
            foe.morale, foe.max_morale = morale, STEADY
            foe.save(update_fields=["morale", "max_morale"])
        for fighter in fighters:
            add_participant(encounter, fighter.sheet_data)
        self.ids[f"fight {case}"] = encounter.pk
        return encounter

    # -- the cases --------------------------------------------------------------------

    def duels(self) -> None:
        """Two players in a room with no scene, and one who will be offered a lethal duel."""
        for case in ("Instant", "Bothflee"):
            room = self._room(case)
            self._player(f"Wynn {case}", room)
            self._player(f"Tobias {case}", room)
        room, _ = self._room_with_a_gm("Lethal")
        self._player("Wynn Lethal", room)

    def fights_with_a_gm(self) -> None:
        for case in ("Lastchoice", "Unready", "Removal", "Ritual", "Decline", "Clash", "Norules"):
            room, scene = self._room_with_a_gm(case)
            wynn = self._player(f"Wynn {case}", room, self.unready)
            tobias = self._player(f"Tobias {case}", room, self.push)
            encounter = self._fight(case, room, scene, [wynn, tobias])
            if case == "Lastchoice":
                ItemInstanceFactory(
                    template=ItemTemplateFactory(name="Tonic"),
                    game_object=ObjectDBFactory(db_key="Tonic", location=tobias),
                )
            if case == "Clash":
                brute = encounter.opponents.get(name="Brute")
                ClashFactory(encounter=encounter, npc_opponent=brute)

    def fighters_who_cannot_act(self) -> None:
        """One unconscious, one dead, and one who can begin a technique of several rounds."""
        room, scene = self._room_with_a_gm("Unable")
        wynn = self._player("Wynn Unable", room)
        faint = self._player("Faint Unable", room)
        dead = self._player("Dead Unable", room)
        busy = self._player("Busy Unable", room, self.slow)
        self._fight("Unable", room, scene, [wynn, faint, dead, busy])
        with override_settings(SEED_SAMPLE_CONTENT=True):
            unconscious = ensure_unconscious_condition()
        apply_condition(faint, unconscious)
        vitals = CharacterVitals.objects.get(character_sheet=dead.sheet_data)
        vitals.life_state = CharacterLifeState.DEAD
        vitals.save(update_fields=["life_state"])

    def crossings(self) -> None:
        """An undecided Audere Majora crossing for one fighter of each of two fights."""
        room, scene = self._room_with_a_gm("Accept")
        wire_audere_power_multipliers()
        crosser, sheet, threshold, _, path, offer = build_crossing_world(5, " Accept")
        owner = self._account("Wynn Accept")
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=sheet),
            player_data=owner.player_data,
            player_number=1,
            end_date=None,
        )
        crosser.key, crosser.location, crosser.db_account = "Wynn Accept", room, owner
        crosser.save()
        owner.at_post_create_character(crosser)
        self._fit_to_fight(crosser, "Wynn Accept")
        self._fight("Accept", room, scene, [crosser, self._player("Tobias Accept", room)])
        declined = PendingAudereMajoraOffer.objects.create(
            character_sheet_id=self.ids["Wynn Decline"]["character"],
            threshold=threshold,
            fired_intensity=offer.fired_intensity,
            soulfray_stage_order=offer.soulfray_stage_order,
        )
        self.ids.update(
            {"offer Accept": offer.pk, "path Accept": path.pk, "offer Decline": declined.pk}
        )

    def foes_who_run(self) -> None:
        """Lethal duels whose foe runs when it next acts. Several, because the dice decide
        whether the player gets away in the same round."""
        for number in range(1, ROUTS + 1):
            room = self._room(f"Rout{number}")
            SceneFactory(room=room, is_active=True)
            encounter = create_lethal_duel(
                self._player(f"Wynn Rout{number}", room).sheet_data,
                {"name": "The Ogre", "max_health": FOE_HEALTH, "threat_pool": self.pool},
                room,
            )
            ogre = encounter.opponents.get()
            ogre.morale, ogre.max_morale = RUNNING, STEADY
            ogre.save(update_fields=["morale", "max_morale"])
            self.ids[f"fight Rout{number}"] = encounter.pk

    def a_battle_front(self) -> None:
        room, scene = self._room_with_a_gm("Front")
        self._player("Wynn Front", room)
        BattlePlaceFactory(battle=BattleFactory(scene=scene), name="The Breach")

    def a_mission_with_a_standoff(self) -> None:
        room = self._room("Standoff")
        SceneFactory(room=room, is_active=True)
        wynn = self._player("Wynn Standoff", room)
        template = MissionTemplateFactory(name="The Toll Road")
        option = MissionOptionFactory(
            node=MissionNodeFactory(template=template, key="entry", is_entry=True),
            order=0,
            option_kind=OptionKind.ENCOUNTER,
            source_kind=OptionSource.AUTHORED,
            authored_ic_framing="[Face the toll men]",
            encounter_risk_level="moderate",
            opens_as_standoff=True,
        )
        MissionOptionOpponentLineFactory(
            option=option,
            creature_template=CreatureTemplateFactory(name="Toll Men"),
            count=1,
            order=0,
        )
        self.ids["option"] = option.pk
        self.ids["run"] = staff_assign_mission(template, wynn).pk

    def staff_in_a_scene_without_a_gm(self) -> None:
        room = self._room("Manual")
        SceneFactory(room=room, is_active=True)
        self._player("Wynn Manual", room)
        staff = self._player("Staff Manual", room).db_account
        staff.is_staff = staff.is_superuser = True
        staff.save()
