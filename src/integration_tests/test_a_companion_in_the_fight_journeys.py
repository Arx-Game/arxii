"""Journeys: what a bonded companion does in a fight and what the fight costs it (#5697).

Ysmay holds the Beastlord gift and keeps Old Grey, a wolf she can ride. Hobb stands beside
her. The kennel is built once and each test changes one piece of it.

The expected values come from ``docs/systems/companions.md`` and the docstrings of
``world.companions.services``:

    The API: "a foreign companion returns 404", and the replies in its table: 201
        ``{companion_id}``, 200 ``{opponent_id}``, 200 ``{vehicle_id}``, 400 ``{detail}``.
    A companion enters a duel as an ALLY with its archetype's numbers and a bond that never
        runs out ("persistent companion, not ephemeral"), and "a companion fights at its owner's
        side unless placed otherwise". In a battle it is a non-structural COMPANION vehicle
        with the archetype's strength.
    "one order per companion per round"; an attack needs an active enemy of this fight, and
        a defense needs an ally of this fight.
    "At LOW/MODERATE/HIGH risk it is a no-op ... At EXTREME or LETHAL risk it draws from the
        ``companion_defeat`` pool": recover does nothing, stay_incapacitated leaves the
        companion Savaged, die releases it. "A GM closing a scene administratively does not
        kill anyone's companion."
    Savaged: ``companion fight`` and ``companion deploy`` are refused while it holds, and "the
        companion is still present, poseable and rideable in every other respect". It lasts
        "72 IC hours" and ends by itself.
    A death writes one Narrator line for the scene. A battle scene has no room, so its owner
        is told directly.
    Promotion (ADR-4091): the caster's own active summon, an enemy under the caster's own
        charm ("read by field, never by the condition's name"), or a won-over enemy of a
        finished fight while "the charmer must still be in the room". The charm "is consumed
        on a successful bind" and the won-over body is deleted.
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.test import override_settings, tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.create import create_object
from evennia.utils.idmapper.models import flush_cache
from rest_framework.response import Response
from rest_framework.test import APIClient

from actions.constants import ActionCategory
from actions.models import ConsequencePool, ConsequencePoolEntry
from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from typeclasses.companions import CompanionObject
from world.areas.positioning.services import create_position, place_in_position, position_of
from world.battles.constants import BattleOutcome, BattleSideRole, BattleUnitStatus, VehicleKind
from world.battles.factories import (
    BattleFactory,
    BattleParticipantFactory,
    BattleSideFactory,
    BattleUnitFactory,
)
from world.battles.models import Battle, BattleVehicle
from world.battles.services import conclude_battle
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.combat.constants import (
    CombatAllegiance,
    EncounterOutcome,
    OpponentStatus,
    OpponentTier,
    RiskLevel,
    TargetSelection,
)
from world.combat.factories import (
    CombatOpponentActionFactory,
    CombatOpponentFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatOpponentAction,
    CombatParticipant,
    ThreatPool,
)
from world.combat.services import complete_encounter, resolve_round
from world.combat.test_helpers import make_fight, seed_damage_levels
from world.companions.constants import CompanionAbilityKind, CompanionOrderKind
from world.companions.content import ensure_companion_content
from world.companions.defeat_content import (
    SAVAGED_CONDITION_NAME,
    ensure_companion_defeat_conditions,
)
from world.companions.factories import (
    CompanionAbilityFactory,
    CompanionArchetypeFactory,
    CompanionFactory,
)
from world.companions.factories_combat import (
    COMPANION_DEFEAT_POOL_NAME,
    COMPANION_DIE_LABEL,
    COMPANION_RECOVER_LABEL,
    COMPANION_STAY_INCAPACITATED_LABEL,
    create_companion_defeat_pool,
)
from world.companions.models import (
    Companion,
    CompanionArchetype,
    CompanionDeployment,
    CompanionOrder,
    StablesDetails,
)
from world.companions.mount_content import MOUNTED_CONDITION_NAME, ensure_mount_conditions
from world.companions.seeds import ensure_stables_kind
from world.companions.services import handle_stables_progression
from world.conditions.constants import Allegiance
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import apply_condition, has_condition
from world.game_clock.factories import GameClockFactory
from world.locations.constants import LocationRole
from world.locations.factories import LocationTenancyFactory
from world.magic.factories import CharacterGiftFactory
from world.magic.models import Gift
from world.magic.specialization.services import provision_latent_gift_thread
from world.projects.factories import ProjectFactory
from world.room_features.constants import RoomFeatureServiceStrategy
from world.room_features.models import RoomFeatureKind, RoomFeatureProgressionDetails
from world.scenes.constants import InteractionMode, RoundStatus
from world.scenes.models import Interaction
from world.scenes.narrator import NARRATOR_PERSONA_NAME
from world.scenes.services import create_mask, set_active_persona
from world.traits.factories import CheckOutcomeFactory
from world.vitals.models import CharacterVitals

COMPANIONS = "/api/companions/companions/"
NO_SHAPE = "Old Grey is in no shape to fight."
CANNOT_PROMOTE = "That target cannot be promoted to a companion."


@override_settings(SEED_SAMPLE_CONTENT=True)
class KennelCase(JourneyCase):
    """Ysmay, Hobb, and Old Grey the wolf, all in the Kennels."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        with override_settings(SEED_SAMPLE_CONTENT=True):
            ensure_companion_defeat_conditions()
        ensure_mount_conditions()
        create_companion_defeat_pool()
        gift = ensure_companion_content()
        room = cls.make_room("The Kennels")
        ysmay = cls.make_player("Ysmay", room=room)
        hobb = cls.make_player("Hobb", room=room)
        CharacterGiftFactory(character=ysmay.sheet_data, gift=gift)
        thread = provision_latent_gift_thread(
            ysmay.sheet_data, gift, resonances=[gift.resonances.get()]
        )
        thread.level = 20
        thread.save(update_fields=["level"])
        wolf = CompanionArchetype.objects.get(name="Wolf")
        wolf.is_mount = True
        wolf.max_health = 75
        wolf.soak_value = 12
        wolf.tier = OpponentTier.ELITE
        wolf.strength = 42
        wolf.save()
        grey = CompanionFactory(
            owner=ysmay.sheet_data,
            archetype=wolf,
            granting_gift=gift,
            name="Old Grey",
            objectdb=create_object(CompanionObject, key="Old Grey", location=room, nohome=True),
        )
        cls.room_pk = room.pk
        cls.ysmay_pk = ysmay.pk
        cls.hobb_pk = hobb.pk
        cls.gift_pk = gift.pk
        cls.grey_pk = grey.pk
        flush_cache()

    def room(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.room_pk)

    def ysmay(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    def hobb(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hobb_pk)

    def grey(self) -> Companion:
        return Companion.objects.get(pk=self.grey_pk)

    def another_companion(self, name: str, *, owner: ObjectDB | None = None) -> Companion:
        """One more bonded wolf, standing in the Kennels."""
        character = owner or self.ysmay()
        companion = CompanionFactory(
            owner=character.sheet_data,
            archetype=self.grey().archetype,
            granting_gift=Gift.objects.get(pk=self.gift_pk),
            name=name,
            objectdb=create_object(CompanionObject, key=name, location=self.room(), nohome=True),
        )
        character.companions.invalidate()
        return companion

    def post(self, who: ObjectDB, companion: Companion, verb: str, **body: object) -> Response:
        url = f"{COMPANIONS}{companion.pk}/{verb}/"
        return self.api(self.account_of(who)).post(url, body, format="json")

    def open_fight(self, *, risk_level: str = RiskLevel.LOW) -> CombatEncounter:
        """A fight in the Kennels with Ysmay seated and one enemy, the Goblin."""
        fight = make_fight(
            pcs=[self.ysmay().sheet_data],
            opponent_fields={"name": "Goblin"},
            room=self.room(),
            risk_level=risk_level,
        )
        return fight.encounter

    def open_battle(self, *, risk_level: str = RiskLevel.LOW) -> Battle:
        """A battle with Ysmay on one side."""
        battle = BattleFactory(risk_level=risk_level)
        BattleParticipantFactory(
            battle=battle,
            side=BattleSideFactory(battle=battle),
            character_sheet=self.ysmay().sheet_data,
        )
        return battle

    def commit_grey(self, encounter: CombatEncounter) -> CombatOpponent:
        """Old Grey joins the fight on her word; returns his row in it."""
        self.assertIn("joins the fight", self.telnet(self.ysmay(), "companion fight Old Grey"))
        return CombatOpponent.objects.get(encounter=encounter, name="Old Grey")

    def savage_grey(self) -> None:
        apply_condition(self.grey().objectdb, ConditionTemplate.get_by_name(SAVAGED_CONDITION_NAME))


class SendingACompanionIn(KennelCase):
    def test_a_companion_goes_nowhere_without_a_fight_or_a_battle(self) -> None:
        ysmay = self.ysmay()
        for verb, reply in (
            ("fight", "You are not in active combat."),
            ("deploy", "You are not in a battle."),
        ):
            with self.subTest(verb=verb):
                refused = self.post(ysmay, self.grey(), verb)
                self.assertEqual((refused.status_code, refused.data["detail"]), (400, reply))
        # In a fight, with no companion named.
        self.open_fight()
        unnamed = self.web(ysmay, "companion_fight").detail
        self.assertEqual((unnamed.success, unnamed.message), (False, "Choose a target first."))
        self.assertFalse(CombatOpponent.objects.filter(name="Old Grey").exists())

    def test_a_companion_joins_her_fight_at_her_side(self) -> None:
        ysmay = self.ysmay()
        encounter = self.open_fight()
        spot = create_position(self.room(), "By the gate")
        place_in_position(ysmay, spot)

        reply = self.post(ysmay, self.grey(), "fight")

        self.assertEqual(reply.status_code, 200, reply.data)
        ally = CombatOpponent.objects.get(pk=reply.data["opponent_id"])
        self.assertEqual(ally.encounter_id, encounter.pk)
        self.assertEqual(ally.name, "Old Grey")
        self.assertEqual(ally.allegiance, CombatAllegiance.ALLY)
        self.assertEqual(ally.summoned_by_id, ysmay.sheet_data.pk)
        self.assertIsNone(ally.bond_expires_round)
        self.assertEqual(
            (ally.max_health, ally.soak_value, ally.tier), (75, 12, OpponentTier.ELITE)
        )
        self.assertEqual(ally.objectdb_id, self.grey().objectdb_id)
        self.assertEqual(position_of(ally.objectdb), spot)

    def test_a_companion_is_named_in_any_letter_case_or_by_number(self) -> None:
        self.open_fight()
        self.assertIn(
            "Old Grey joins the fight!", self.telnet(self.ysmay(), "companion fight old grey")
        )
        handler = self.ysmay().companions
        for given in ("old grey", str(self.grey_pk)):
            self.assertEqual(handler.find(given), self.grey())
        self.assertIsNone(handler.find("Old"))  # a whole name, not a part
        self.assertIsNone(handler.find(str(self.grey_pk + 1000)))

    def test_a_companion_is_deployed_into_her_battle_and_can_still_be_released(self) -> None:
        ysmay = self.ysmay()
        battle = self.open_battle()

        reply = self.post(ysmay, self.grey(), "deploy")

        self.assertEqual(reply.status_code, 200, reply.data)
        vehicle = BattleVehicle.objects.get(pk=reply.data["vehicle_id"])
        self.assertEqual(vehicle.vehicle_kind, VehicleKind.COMPANION)
        self.assertFalse(vehicle.is_structural)
        self.assertEqual(vehicle.unit.strength, 42)
        deployment = CompanionDeployment.objects.get(companion=self.grey())
        self.assertEqual((deployment.vehicle_id, deployment.battle_id), (vehicle.pk, battle.pk))

        body_pk = self.grey().objectdb_id
        released = self.post(ysmay, self.grey(), "release")
        self.assertEqual(released.status_code, 200, released.data)
        self.assertIsNotNone(self.grey().released_at)
        self.assertFalse(ObjectDB.objects.filter(pk=body_pk).exists())

    def test_a_savaged_companion_stays_out_until_it_mends(self) -> None:
        ysmay = self.ysmay()
        self.watch(self.hobb())
        self.open_fight()
        GameClockFactory(time_ratio=3)
        self.savage_grey()
        self.assertIn(NO_SHAPE, self.telnet(ysmay, "companion fight Old Grey"))
        self.assertIn(NO_SHAPE, self.telnet(ysmay, "companion deploy Old Grey"))
        # It is still here: she can pose it and ride it.
        self.telnet(ysmay, "companion emote Old Grey=pads in a slow circle.")
        self.assertTold(self.hobb(), "Old Grey pads in a slow circle.")
        self.assertIn("You mount Old Grey.", self.telnet(ysmay, "companion mount Old Grey"))

        wound = ConditionInstance.objects.get(
            target=self.grey().objectdb, condition__name=SAVAGED_CONDITION_NAME
        )
        # 72 in-character hours, on a clock that runs three to one.
        self.assertAlmostEqual(
            wound.expires_at, timezone.now() + timedelta(hours=24), delta=timedelta(minutes=5)
        )
        wound.expires_at = timezone.now() - timedelta(hours=1)
        wound.save(update_fields=["expires_at"])

        self.assertIn("Old Grey joins the fight!", self.telnet(ysmay, "companion fight Old Grey"))


class TheCompanionPages(KennelCase):
    def client_of(self, who: ObjectDB) -> APIClient:
        return self.api(self.account_of(who))

    def listed(self) -> dict[str, bool]:
        """Each companion on Ysmay's page, and whether it is marked as present."""
        rows = self.client_of(self.ysmay()).get(COMPANIONS).data["results"]
        return {row["name"]: row["is_present"] for row in rows}

    def test_a_bind_from_the_web_answers_with_the_companion_or_the_reason(self) -> None:
        ysmay = self.ysmay()
        client = self.client_of(ysmay)
        hawk = CompanionArchetype.objects.get(name="Hawk")
        body = {"archetype_id": hawk.pk, "gift_id": self.gift_pk, "name": "Skree"}
        nameless = client.post(f"{COMPANIONS}bind/", {"archetype_id": hawk.pk}, format="json")
        self.assertEqual(nameless.status_code, 400)
        with force_check_outcome(CheckOutcomeFactory(name="Resisted", success_level=-1)):
            resisted = client.post(f"{COMPANIONS}bind/", body, format="json")
        self.assertEqual(resisted.status_code, 400, resisted.data)
        self.assertEqual(resisted.data["detail"], "The Hawk resists your attempt to bind it.")
        self.assertFalse(Companion.objects.filter(name="Skree").exists())

        with force_check_outcome(CheckOutcomeFactory(name="Bound", success_level=1)):
            bound = client.post(f"{COMPANIONS}bind/", body, format="json")
        self.assertEqual(bound.status_code, 201, bound.data)
        skree = Companion.objects.get(pk=bound.data["companion_id"])
        self.assertEqual((skree.name, skree.owner_id), ("Skree", ysmay.sheet_data.pk))
        # A body of the companion kind, which sets off no traps or triggers as it follows her.
        self.assertEqual(
            (skree.objectdb.db_typeclass_path, skree.objectdb.location),
            ("typeclasses.companions.CompanionObject", self.room()),
        )

    def test_the_page_lists_her_own_companions_and_every_beast(self) -> None:
        self.another_companion("Hobb's Fang", owner=self.hobb())
        astray = self.another_companion("Ash")
        astray.objectdb.location = self.make_room("The Yard")
        self.assertEqual(self.listed(), {"Old Grey": True, "Ash": False})

        catalog = self.client_of(self.ysmay()).get("/api/companions/companion-archetypes/").data
        self.assertLessEqual(
            {("Hawk", "BEAST"), ("Wolf", "BEAST"), ("Direwolf", "BEAST")},
            {(row["name"], row["domain"]) for row in catalog},
        )

    def test_a_pose_from_the_web_is_sent_once(self) -> None:
        ysmay, grey = self.ysmay(), self.grey()
        self.watch(self.hobb())
        # A retry of one send is one pose; with no request id each send is its own.
        line = "Old Grey pricks up his ears."
        request_id = "5b1f9b7a-6b6b-4b8a-9b3d-1a2b3c4d5e6f"
        for _send in range(2):
            sent = self.post(ysmay, grey, "emote", text=line, client_request_id=request_id)
            self.assertEqual(sent.status_code, 200, sent.data)
        self.assertEqual(Interaction.objects.filter(content=line).count(), 1)
        self.assertTold(self.hobb(), line)
        # The pose is the wolf's to look at and hers to answer for.
        pose = Interaction.objects.get(content=line)
        self.assertEqual(
            (pose.mode, pose.attributed_companion_id, pose.persona.character_sheet_id),
            (InteractionMode.POSE, grey.pk, ysmay.sheet_data.pk),
        )
        for _send in range(2):
            self.assertEqual(self.post(ysmay, grey, "emote", text="He yawns.").status_code, 200)
        self.assertEqual(Interaction.objects.filter(content="He yawns.").count(), 2)
        self.assertEqual(self.post(ysmay, grey, "emote").status_code, 400)

    def test_companions_follow_her_and_one_left_behind_cannot_be_posed(self) -> None:
        ysmay = self.ysmay()
        ash = self.another_companion("Ash")
        yard = self.make_room("The Yard")
        ysmay.move_to(yard, quiet=True)
        self.assertEqual((self.grey().objectdb.location, ash.objectdb.location), (yard, yard))
        ash.objectdb.location = self.room()
        absent = self.post(ysmay, ash, "emote", text="Ash howls from afar.")
        self.assertEqual((absent.status_code, absent.data["detail"]), (400, "Ash is not here."))
        self.assertFalse(Interaction.objects.filter(content="Ash howls from afar.").exists())

    def test_letting_a_companion_go_from_the_web(self) -> None:
        ysmay = self.ysmay()
        ash = self.another_companion("Ash")
        self.assertCountEqual(
            [each.name for each in ysmay.companions.active()], ["Old Grey", "Ash"]
        )
        self.assertEqual(self.post(ysmay, ash, "release").status_code, 200)
        self.assertEqual(self.listed(), {"Old Grey": True})
        left = [each.name for each in ysmay.companions.active()]
        self.assertEqual(left, ["Old Grey"])

        husk = CompanionFactory(owner=ysmay.sheet_data, name="Husk")  # it has no body
        ysmay.companions.invalidate()
        refused = self.post(ysmay, husk, "release")
        self.assertEqual(
            (refused.status_code, refused.data["detail"]),
            (400, "Husk has no in-world presence."),
        )

    def test_another_players_companion_is_not_found(self) -> None:
        self.open_fight()
        self.open_battle()
        for verb in ("release", "fight", "deploy", "emote"):
            with self.subTest(verb=verb):
                reply = self.post(self.hobb(), self.grey(), verb, text="growls.")
                self.assertEqual(reply.status_code, 404)
        self.assertIsNone(self.grey().released_at)
        self.assertEqual(self.api().get(COMPANIONS).status_code, 403)

    def test_an_account_with_no_character_binds_nothing(self) -> None:
        hawk = CompanionArchetype.objects.get(name="Hawk")
        reply = self.api(AccountFactory()).post(
            f"{COMPANIONS}bind/",
            {"archetype_id": hawk.pk, "gift_id": self.gift_pk, "name": "Skree"},
            format="json",
        )
        self.assertEqual((reply.status_code, reply.data["detail"]), (400, "No active character."))
        self.assertFalse(Companion.objects.filter(name="Skree").exists())


class RidingACompanion(KennelCase):
    def mounted(self) -> bool:
        return has_condition(self.ysmay(), ConditionTemplate.get_by_name(MOUNTED_CONDITION_NAME))

    def test_she_rides_one_at_a_time_and_nobody_else_rides_hers(self) -> None:
        ysmay = self.ysmay()
        self.another_companion("Ash")
        self.assertIn("You mount Old Grey.", self.telnet(ysmay, "companion mount Old Grey"))
        self.assertIn(
            "You are already mounted on another companion.",
            self.telnet(ysmay, "companion mount Ash"),
        )
        # Hobb has no such companion to ride.
        his = self.web(self.hobb(), "mount_companion", companion_id=self.grey_pk).detail
        self.assertEqual((his.success, his.message), (False, f"'{self.grey_pk}' not found."))
        self.assertEqual(self.grey().ridden_by_id, ysmay.sheet_data.pk)

    def test_letting_a_ridden_companion_go_puts_her_on_foot(self) -> None:
        told = self.telnet(self.ysmay(), "companion mount Old Grey")
        self.assertIn("You mount Old Grey.", told)
        self.assertTrue(self.mounted())
        told = self.telnet(self.ysmay(), "companion release Old Grey")
        self.assertIn("Old Grey is released from your bond.", told)
        self.assertFalse(self.mounted())
        self.assertIsNone(self.grey().ridden_by_id)


class StablingACompanion(KennelCase):
    """Her thread gives 30. A Stables adds "capacity_bonus_per_level * instance.level"."""

    def raise_stables(self, room: ObjectDB, level: int) -> None:
        """The project that builds or raises the Stables in ``room`` is finished."""
        project = ProjectFactory()
        RoomFeatureProgressionDetails.objects.create(
            project=project,
            target_room_profile=RoomProfile.objects.get(objectdb=room),
            target_feature_kind=RoomFeatureKind.objects.get(
                service_strategy=RoomFeatureServiceStrategy.STABLES
            ),
            target_level=level,
        )
        handle_stables_progression(project, level, None)

    def test_a_stables_where_she_lives_adds_capacity(self) -> None:
        """ "a guest with a key gets no stalls off a friend's stables" (#3902)."""
        ensure_stables_kind()
        mews = self.make_room("The Mews")
        profile = RoomProfileFactory(objectdb=mews)
        self.raise_stables(mews, 1)
        hub = self.telnet(self.ysmay(), "companion")
        self.assertIn("Beastlord: 10/30 capacity (20 remaining)", hub)

        key = LocationTenancyFactory(
            room_profile=profile,
            tenant_persona=self.ysmay().sheet_data.primary_persona,
            kind=LocationRole.GUEST,
        )
        self.assertIn("Beastlord: 10/30 capacity", self.telnet(self.ysmay(), "companion"))

        key.kind = LocationRole.TENANT
        key.save(update_fields=["kind"])
        self.assertIn("Beastlord: 10/31 capacity", self.telnet(self.ysmay(), "companion"))

        # Raising it keeps the rate staff set on it.
        details = StablesDetails.objects.get(feature_instance__room_profile=profile)
        details.capacity_bonus_per_level = 2
        details.save(update_fields=["capacity_bonus_per_level"])
        self.raise_stables(mews, 3)
        self.assertIn("Beastlord: 10/36 capacity", self.telnet(self.ysmay(), "companion"))


class OrderingACompanion(KennelCase):
    """One order a round, and only at a target of the fight it is in."""

    def order(self, **where: object) -> CompanionOrder:
        return CompanionOrder.objects.get(companion=self.grey(), **where)

    def test_her_last_word_in_a_round_is_the_one_that_stands(self) -> None:
        ysmay = self.ysmay()
        encounter = self.open_fight()
        self.commit_grey(encounter)
        seat = CombatParticipant.objects.get(encounter=encounter)
        goblin = CombatOpponent.objects.get(encounter=encounter, name="Goblin")
        bite = CompanionAbilityFactory(
            archetype=self.grey().archetype,
            name="Throat Bite",
            ability_kind=CompanionAbilityKind.ATTACK,
            attack_category=ActionCategory.PHYSICAL,
        )

        told = self.telnet(ysmay, "companion order Old Grey hold")
        self.assertIn("You order Old Grey to hold back.", told)
        self.assertEqual(self.order(encounter=encounter).order_kind, CompanionOrderKind.HOLD)

        told = self.telnet(ysmay, "companion order Old Grey attack Goblin with Throat Bite")
        self.assertIn("You order Old Grey to attack Goblin.", told)
        order = self.order(encounter=encounter)
        self.assertEqual(order.order_kind, CompanionOrderKind.ATTACK_TARGET)
        self.assertEqual((order.target_opponent_id, order.ability_id), (goblin.pk, bite.pk))

        told = self.telnet(ysmay, "companion order Old Grey defend Ysmay")
        self.assertIn("You order Old Grey to defend you.", told)
        order = self.order(encounter=encounter)
        self.assertEqual(order.order_kind, CompanionOrderKind.DEFEND_ALLY)
        self.assertEqual(order.defending_participant_id, seat.pk)
        self.assertIsNone(order.target_opponent_id)

        # The next round takes an order of its own.
        encounter.round_number = 2
        encounter.save(update_fields=["round_number"])
        self.telnet(ysmay, "companion order Old Grey hold")
        self.assertEqual(
            set(
                CompanionOrder.objects.filter(companion=self.grey()).values_list(
                    "round_number", "order_kind"
                )
            ),
            {(1, CompanionOrderKind.DEFEND_ALLY), (2, CompanionOrderKind.HOLD)},
        )

    def test_an_order_that_cannot_be_followed_is_refused(self) -> None:
        ysmay = self.ysmay()
        encounter = self.open_fight()
        self.assertIn(
            "Old Grey is not in this fight.",
            self.telnet(ysmay, "companion order Old Grey hold"),
        )
        ally = self.commit_grey(encounter)
        fallen = CombatOpponentFactory(
            encounter=encounter, name="Dead Goblin", status=OpponentStatus.DEFEATED
        )
        elsewhere = make_fight()
        stranger = CompanionAbilityFactory(archetype=CompanionArchetypeFactory(), name="Sting")
        attack, defend = CompanionOrderKind.ATTACK_TARGET, CompanionOrderKind.DEFEND_ALLY
        for body, reply in (
            ({"order_kind": attack}, "Choose who Old Grey should attack."),
            ({"order_kind": attack, "target_id": ally.pk}, "Target is not an enemy."),
            ({"order_kind": attack, "target_id": fallen.pk}, "Target is no longer active."),
            (
                {"order_kind": attack, "target_id": elsewhere.opponent.pk},
                "Target is not in this encounter.",
            ),
            ({"order_kind": defend}, "Choose who Old Grey should defend."),
            (
                {"order_kind": defend, "ally_id": elsewhere.participant.pk},
                "Ally is not in this encounter.",
            ),
            (
                {"order_kind": CompanionOrderKind.HOLD, "ability_id": stranger.pk},
                "Old Grey does not have the ability Sting.",
            ),
        ):
            with self.subTest(reply=reply):
                answer = self.post(ysmay, self.grey(), "order", **body)
                self.assertEqual((answer.status_code, answer.data["detail"]), (400, reply))
        unnamed = self.web(ysmay, "order_companion", companion_id=self.grey_pk).detail
        self.assertEqual(
            (unnamed.success, unnamed.message),
            (False, "Choose a companion and give it an order."),
        )
        self.assertFalse(CompanionOrder.objects.exists())

    def test_a_companion_takes_orders_in_a_battle(self) -> None:
        ysmay = self.ysmay()
        battle = self.open_battle()
        self.assertIn(
            "Old Grey is not in this battle.",
            self.telnet(ysmay, "companion order Old Grey hold"),
        )
        told = self.telnet(ysmay, "companion deploy Old Grey")
        self.assertIn("is deployed into the battle!", told)
        foe = BattleUnitFactory(
            battle=battle, side=BattleSideFactory(battle=battle, role=BattleSideRole.DEFENDER)
        )

        # Old Grey's place in the battle is his alone: a wolf left behind still cannot be ordered.
        self.another_companion("Skoll")
        self.assertIn(
            "Skoll is not in this battle.",
            self.telnet(ysmay, "companion order Skoll hold"),
        )

        self.assertIn(
            "You order Old Grey to hold back.",
            self.telnet(ysmay, "companion order Old Grey hold"),
        )
        self.assertEqual(self.order(battle=battle).order_kind, CompanionOrderKind.HOLD)
        self.assertIn(
            f"You order Old Grey to attack {foe.name}.",
            self.telnet(ysmay, f"companion order Old Grey attack {foe.pk}"),
        )
        order = self.order(battle=battle)
        self.assertEqual(
            (order.order_kind, order.target_unit_id), (CompanionOrderKind.ATTACK_TARGET, foe.pk)
        )
        # A number from some other battle puts no name in the reply.
        stranger = BattleParticipantFactory()
        told = self.web(
            ysmay,
            "order_companion",
            companion_id=self.grey_pk,
            order_kind=CompanionOrderKind.DEFEND_ALLY,
            ally_id=stranger.pk,
        ).detail
        self.assertEqual(told.message, "You give Old Grey an order.")


class WhatADefeatCosts(KennelCase):
    """Old Grey falls. What he pays is decided when the fight ends, by its risk."""

    def draw_only(self, label: str) -> None:
        """Give every other outcome of the defeat pool a weight of 0."""
        pool = ConsequencePool.objects.get(name=COMPANION_DEFEAT_POOL_NAME)
        for entry in ConsequencePoolEntry.objects.filter(pool=pool).select_related("consequence"):
            if entry.consequence.label != label:
                entry.weight_override = 0
                entry.save(update_fields=["weight_override"])

    def savaged(self) -> bool:
        body = self.grey().objectdb
        return body is not None and has_condition(
            body, ConditionTemplate.get_by_name(SAVAGED_CONDITION_NAME)
        )

    def fall(self, risk_level: str, *, outcome: str = EncounterOutcome.VICTORY) -> CombatEncounter:
        """Old Grey is defeated in a fight at ``risk_level``, and the fight ends."""
        encounter = self.open_fight(risk_level=risk_level)
        ally = self.commit_grey(encounter)
        ally.status = OpponentStatus.DEFEATED
        ally.save(update_fields=["status"])
        complete_encounter(encounter, outcome=outcome)
        return encounter

    def loss_lines(self, scene: object) -> list[Interaction]:
        return list(
            Interaction.objects.filter(
                scene=scene,
                mode=InteractionMode.OUTCOME,
                content="Old Grey does not get up.",
            )
        )

    def test_a_death_at_lethal_risk_is_seen_by_the_room(self) -> None:
        self.watch(self.ysmay(), self.hobb())
        self.telnet(self.ysmay(), "companion mount Old Grey")
        self.draw_only(COMPANION_DIE_LABEL)
        body_pk = self.grey().objectdb_id

        encounter = self.fall(RiskLevel.LETHAL)

        self.assertIsNotNone(self.grey().released_at)
        self.assertFalse(ObjectDB.objects.filter(pk=body_pk).exists())
        # Nobody rides the dead.
        self.assertIsNone(self.grey().ridden_by_id)
        self.assertFalse(
            has_condition(self.ysmay(), ConditionTemplate.get_by_name(MOUNTED_CONDITION_NAME))
        )
        (line,) = self.loss_lines(encounter.scene)
        self.assertEqual(line.persona.name, NARRATOR_PERSONA_NAME)
        self.assertShownRow(self.hobb(), "Old Grey does not get up.")
        self.assertEqual(
            len(self.shown_rows(self.ysmay(), "Old Grey does not get up.")),
            1,
        )

    def test_a_fall_at_low_moderate_or_high_risk_costs_nothing(self) -> None:
        for risk_level in (RiskLevel.LOW, RiskLevel.MODERATE, RiskLevel.HIGH):
            with self.subTest(risk_level=risk_level):
                self.reset_grey()
                self.draw_only(COMPANION_DIE_LABEL)
                encounter = self.fall(risk_level)
                self.assertTrue(self.grey().is_active)
                self.assertIsNotNone(self.grey().objectdb)
                self.assertFalse(self.savaged())
                self.assertEqual(self.loss_lines(encounter.scene), [])

    def test_at_extreme_and_lethal_risk_the_draw_decides(self) -> None:
        for risk_level, drawn, savaged in (
            (RiskLevel.EXTREME, COMPANION_STAY_INCAPACITATED_LABEL, True),
            (RiskLevel.LETHAL, COMPANION_STAY_INCAPACITATED_LABEL, True),
            (RiskLevel.LETHAL, COMPANION_RECOVER_LABEL, False),
        ):
            with self.subTest(risk_level=risk_level, drawn=drawn):
                self.reset_grey()
                self.draw_only(drawn)
                encounter = self.fall(risk_level)
                self.assertTrue(self.grey().is_active)
                self.assertIsNotNone(self.grey().objectdb)
                self.assertEqual(self.savaged(), savaged)
                self.assertEqual(self.loss_lines(encounter.scene), [])

    def reset_grey(self) -> None:
        """Mend Old Grey, clear earlier fights and put the pool's own weights back."""
        ConditionInstance.objects.filter(target=self.grey().objectdb).delete()
        CombatParticipant.objects.filter(character_sheet=self.ysmay().sheet_data).delete()
        pool = ConsequencePool.objects.get(name=COMPANION_DEFEAT_POOL_NAME)
        ConsequencePoolEntry.objects.filter(pool=pool).delete()
        create_companion_defeat_pool()
        flush_cache()

    def test_a_scene_a_gm_closes_kills_nobodys_companion(self) -> None:
        self.draw_only(COMPANION_DIE_LABEL)
        encounter = self.fall(RiskLevel.LETHAL, outcome=EncounterOutcome.ABANDONED)
        self.assertTrue(self.grey().is_active)
        self.assertIsNotNone(self.grey().objectdb)
        self.assertEqual(self.loss_lines(encounter.scene), [])

    def test_a_summon_that_is_nobodys_companion_ends_the_fight_quietly(self) -> None:
        self.draw_only(COMPANION_DIE_LABEL)
        encounter = self.open_fight(risk_level=RiskLevel.LETHAL)
        CombatOpponentFactory(
            encounter=encounter,
            allegiance=CombatAllegiance.ALLY,
            summoned_by=self.ysmay().sheet_data,
            status=OpponentStatus.DEFEATED,
        )
        complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)
        self.assertTrue(self.grey().is_active)
        self.assertEqual(encounter.status, RoundStatus.COMPLETED)
        self.assertEqual(self.loss_lines(encounter.scene), [])

    def battle_with(self, unit_status: str, risk_level: str) -> Battle:
        """Old Grey's part in a battle at ``risk_level`` ends as ``unit_status``."""
        battle = self.open_battle(risk_level=risk_level)
        self.telnet(self.ysmay(), "companion deploy Old Grey")
        unit = CompanionDeployment.objects.get(companion=self.grey(), battle=battle).vehicle.unit
        unit.status = unit_status
        unit.save(update_fields=["status"])
        conclude_battle(battle=battle, outcome=BattleOutcome.ATTACKER_DECISIVE)
        return battle

    def test_a_death_in_battle_is_told_to_its_owner_once(self) -> None:
        self.connect_telnet(self.ysmay())
        self.watch(self.ysmay(), self.hobb())
        self.draw_only(COMPANION_DIE_LABEL)

        battle = self.battle_with(BattleUnitStatus.DESTROYED, RiskLevel.LETHAL)

        released_at = self.grey().released_at
        self.assertIsNotNone(released_at)
        self.assertEqual(len(self.loss_lines(battle.scene)), 1)
        self.assertShownRow(self.ysmay(), "Old Grey does not get up.")
        self.assertTold(self.ysmay(), "Old Grey does not get up.")
        self.assertNotShownRow(self.hobb(), "Old Grey does not get up.")

        conclude_battle(battle=battle, outcome=BattleOutcome.ATTACKER_DECISIVE)
        self.assertEqual(self.grey().released_at, released_at)
        self.assertEqual(len(self.loss_lines(battle.scene)), 1)

    def test_a_battle_spares_a_companion_that_stood_or_risked_little(self) -> None:
        self.draw_only(COMPANION_DIE_LABEL)
        for unit_status, risk_level in (
            (BattleUnitStatus.ACTIVE, RiskLevel.LETHAL),
            (BattleUnitStatus.DESTROYED, RiskLevel.LOW),
        ):
            with self.subTest(unit_status=unit_status, risk_level=risk_level):
                battle = self.battle_with(unit_status, risk_level)
                self.assertTrue(self.grey().is_active)
                self.assertEqual(self.loss_lines(battle.scene), [])
                battle.participants.all().delete()

    def test_a_companion_let_go_mid_battle_is_not_mourned(self) -> None:
        self.draw_only(COMPANION_DIE_LABEL)
        battle = self.open_battle(risk_level=RiskLevel.LETHAL)
        self.telnet(self.ysmay(), "companion deploy Old Grey")
        unit = CompanionDeployment.objects.get(companion=self.grey()).vehicle.unit
        self.telnet(self.ysmay(), "companion release Old Grey")
        unit.status = BattleUnitStatus.DESTROYED
        unit.save(update_fields=["status"])
        conclude_battle(battle=battle, outcome=BattleOutcome.ATTACKER_DECISIVE)
        self.assertEqual(self.loss_lines(battle.scene), [])


class PromotingAnEnemy(KennelCase):
    """Ysmay charms a nameless foe in her fight and binds it."""

    def setUp(self) -> None:
        super().setUp()
        # The charm is told by what it does; this one is not called Charmed.
        self.charm = ConditionTemplateFactory(
            name="Moonstruck",
            sets_allegiance=Allegiance.ALLY_OF_CASTER,
            allegiance_break_check_type=CheckTypeFactory(name="Moonstruck Break"),
        )
        CompanionArchetypeFactory(
            name="Marsh Cat",
            bind_difficulty_level=1,
            capacity_cost=5,
            charm_difficulty_reduction_tenths=40,
        )
        self.encounter = self.open_fight()
        self.foe = CombatOpponentFactory(
            encounter=self.encounter, name="Marsh Cat", threat_pool=ThreatPoolFactory()
        )

    def charm_by(self, charmer: ObjectDB) -> None:
        apply_condition(self.foe.objectdb, self.charm, source_character=charmer)

    def win(self) -> None:
        """The fight is over and the charmed foe was won over."""
        self.foe.status = OpponentStatus.WON_OVER
        self.foe.save(update_fields=["status"])
        self.encounter.status = RoundStatus.COMPLETED
        self.encounter.save(update_fields=["status"])

    def promote(self, name: str = "Reed", archetype: str = "Marsh Cat") -> str:
        """She binds the foe with a roll that succeeds."""
        success = CheckOutcomeFactory(name="Promoted", success_level=2)
        with force_check_outcome(success):
            detail = self.web(
                self.ysmay(),
                "promote_summon",
                combat_opponent_id=self.foe.pk,
                archetype_id=CompanionArchetype.objects.get(name=archetype).pk,
                gift_id=self.gift_pk,
                name=name,
            ).detail
        return detail.message

    def test_a_foe_she_charmed_is_bound_and_the_charm_is_spent(self) -> None:
        self.charm_by(self.ysmay())
        self.assertEqual(self.promote(), "Reed the Marsh Cat is now bonded to you.")
        reed = Companion.objects.get(name="Reed")
        self.assertEqual(reed.owner_id, self.ysmay().sheet_data.pk)
        self.assertEqual(reed.granting_gift_id, self.gift_pk)
        # A body of its own, not the foe's.
        self.assertNotEqual(reed.objectdb_id, self.foe.objectdb_id)
        self.assertFalse(has_condition(self.foe.objectdb, self.charm))

    def test_a_foe_that_is_not_hers_is_not_bound(self) -> None:
        self.assertEqual(self.promote(), CANNOT_PROMOTE)
        self.charm_by(self.hobb())
        self.assertEqual(self.promote(), CANNOT_PROMOTE)
        self.win()
        self.assertEqual(self.promote(), CANNOT_PROMOTE)
        self.assertFalse(Companion.objects.filter(name="Reed").exists())

    def test_a_beast_beyond_her_capacity_is_not_bound(self) -> None:
        self.charm_by(self.ysmay())
        CompanionArchetypeFactory(
            name="Mire Drake",
            bind_difficulty_level=1,
            capacity_cost=25,
            # 25 fits her 30, and not the 20 that Old Grey leaves.
        )
        self.assertEqual(
            self.promote(archetype="Mire Drake"),
            "You don't have enough Companion Capacity to bind a Mire Drake.",
        )
        self.assertFalse(Companion.objects.filter(name="Reed").exists())

    def test_a_foe_won_over_is_bound_after_the_fight_and_only_once(self) -> None:
        self.charm_by(self.ysmay())
        self.win()
        body_pk = self.foe.objectdb_id
        self.assertEqual(self.promote(), "Reed the Marsh Cat is now bonded to you.")
        self.assertFalse(ObjectDB.objects.filter(pk=body_pk).exists())
        self.assertFalse(ConditionInstance.objects.filter(condition=self.charm).exists())

        self.assertEqual(self.promote(name="Rush"), f"'{self.foe.pk}' not found.")
        self.assertFalse(Companion.objects.filter(name="Rush").exists())

    def test_a_foe_won_over_is_lost_when_she_leaves_the_room(self) -> None:
        self.charm_by(self.ysmay())
        self.win()
        self.ysmay().move_to(self.make_room("The Lane"), quiet=True)
        self.assertEqual(self.promote(), f"'{self.foe.pk}' not found.")
        self.assertFalse(Companion.objects.filter(name="Reed").exists())


class TwoCompanionsInOneFight(KennelCase):
    """One situation (#5853): Ysmay and Hobb against a Goblin and a Raider.

    Old Grey and Ash are both bonded to Ysmay, and a Wisp she summoned is nobody's companion.
    ``send`` puts companions into the fight. Every combatant with attacks goes for the
    weakest opponent it may strike, so left alone they all go for the Goblin.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()
        case = cls()
        case.another_companion("Ash")
        fight = make_fight(
            pcs=[case.ysmay().sheet_data, case.hobb().sheet_data],
            opponents=0,
            room=case.room(),
        )
        pool = ThreatPoolFactory()
        ThreatPoolEntryFactory(pool=pool, target_selection=TargetSelection.LOWEST_HEALTH)
        cls.encounter_pk = fight.encounter.pk
        cls.pool_pk = pool.pk
        cls.goblin_pk = CombatOpponentFactory(
            encounter=fight.encounter, name="Goblin", health=200, max_health=500
        ).pk
        cls.raider_pk = CombatOpponentFactory(
            encounter=fight.encounter, name="Raider", health=400, max_health=500
        ).pk
        cls.wisp_pk = CombatOpponentFactory(
            encounter=fight.encounter,
            name="Wisp",
            allegiance=CombatAllegiance.ALLY,
            summoned_by=case.ysmay().sheet_data,
            threat_pool=pool,
        ).pk
        flush_cache()

    def encounter(self) -> CombatEncounter:
        return CombatEncounter.objects.get(pk=self.encounter_pk)

    def foe(self, pk: int) -> CombatOpponent:
        return CombatOpponent.objects.get(pk=pk)

    def companion(self, name: str) -> Companion:
        return Companion.objects.get(name=name)

    def send(self, *names: str) -> None:
        """``companion fight`` for each, then the attack list the game does not yet give one."""
        for name in names:
            self.assertIn("joins the fight", self.telnet(self.ysmay(), f"companion fight {name}"))
            row = self.row(name)
            row.threat_pool = ThreatPool.objects.get(pk=self.pool_pk)
            row.save(update_fields=["threat_pool"])

    def row(self, name: str) -> CombatOpponent:
        """A companion's place in the fight."""
        return CombatOpponent.objects.get(encounter_id=self.encounter_pk, name=name)

    def struck_by(self, name: str) -> list[str]:
        """Whom ``name`` attacked in the round that was just resolved."""
        actions = CombatOpponentAction.objects.filter(opponent=self.row(name), round_number=1)
        return [target.name for action in actions for target in action.opponent_targets.all()]

    def resolve(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            resolve_round(self.encounter())

    def on_the_web(self, companion: str, kind: str, **body: object) -> tuple[bool, str]:
        """The order the combat page sends."""
        detail = self.web(
            self.ysmay(),
            "order_companion",
            companion_id=self.companion(companion).pk,
            order_kind=kind,
            **body,
        ).detail
        return detail.success, detail.message

    @tag("regression")
    def test_two_companions_each_do_what_telnet_told_them(self) -> None:
        """Regression for #5853. With a second companion, no order was carried out."""
        self.send("Old Grey", "Ash")
        ysmay = self.ysmay()
        self.assertIn(
            "You order Old Grey to attack Raider.",
            self.telnet(ysmay, "companion order Old Grey attack Raider"),
        )
        self.assertIn("You order Ash to hold back.", self.telnet(ysmay, "companion order Ash hold"))
        self.resolve()
        self.assertEqual(self.struck_by("Old Grey"), ["Raider"])
        self.assertEqual(self.struck_by("Ash"), [])
        # A summoned creature takes nobody's orders.
        self.assertEqual(self.struck_by("Wisp"), ["Goblin"])
        self.assertLess(self.foe(self.raider_pk).health, 400)

    @tag("regression")
    def test_two_companions_each_do_what_the_web_told_them(self) -> None:
        """Regression for #5853."""
        self.send("Old Grey", "Ash")
        self.assertEqual(
            self.on_the_web("Old Grey", CompanionOrderKind.HOLD),
            (True, "You order Old Grey to hold back."),
        )
        self.assertEqual(
            self.on_the_web("Ash", CompanionOrderKind.ATTACK_TARGET, target_id=self.raider_pk),
            (True, "You order Ash to attack Raider."),
        )
        self.resolve()
        self.assertEqual(self.struck_by("Old Grey"), [])
        self.assertEqual(self.struck_by("Ash"), ["Raider"])
        self.assertEqual(self.struck_by("Wisp"), ["Goblin"])

    @tag("regression")
    def test_a_companion_left_at_home_takes_no_order_and_gets_in_nobodys_way(self) -> None:
        """Regression for #5853. Another ally in the fight answered for the one at home."""
        self.send("Old Grey")
        refused = "Ash is not in this fight."
        self.assertIn(refused, self.telnet(self.ysmay(), "companion order Ash hold"))
        self.assertEqual(self.on_the_web("Ash", CompanionOrderKind.HOLD), (False, refused))
        self.assertFalse(CompanionOrder.objects.exists())
        self.assertIn(
            "You order Old Grey to attack Raider.",
            self.telnet(self.ysmay(), "companion order Old Grey attack Raider"),
        )
        self.resolve()
        self.assertEqual(self.struck_by("Old Grey"), ["Raider"])
        self.assertEqual(self.struck_by("Wisp"), ["Goblin"])

    @tag("regression")
    def test_a_summon_does_not_obey_the_only_companion_order(self) -> None:
        """Regression for #5853. A summon took the order of her one companion."""
        self.telnet(self.ysmay(), "companion release Ash")
        self.send("Old Grey")
        self.telnet(self.ysmay(), "companion order Old Grey hold")
        self.resolve()
        self.assertEqual(self.struck_by("Old Grey"), [])
        self.assertEqual(self.struck_by("Wisp"), ["Goblin"])

    def raider_strikes_hobb(self) -> tuple[int, int]:
        """Resolve a round in which the Raider hits Hobb; what Hobb and Ash lost."""
        encounter = self.encounter()
        seat = CombatParticipant.objects.get(
            encounter=encounter, character_sheet=self.hobb().sheet_data
        )
        blow = CombatOpponentActionFactory(
            opponent=self.foe(self.raider_pk),
            round_number=encounter.round_number,
            threat_entry=ThreatPoolEntryFactory(),
        )
        blow.targets.add(seat)
        vitals = CharacterVitals.objects.get(character_sheet=self.hobb().sheet_data)
        hobb_before, ash_before = vitals.health, self.row("Ash").health
        self.resolve()
        vitals.refresh_from_db()
        return hobb_before - vitals.health, ash_before - self.row("Ash").health

    def next_round(self) -> None:
        encounter = self.encounter()
        encounter.status = RoundStatus.DECLARING
        encounter.round_number += 1
        encounter.save(update_fields=["status", "round_number"])

    @tag("regression")
    def test_the_companion_told_to_defend_is_the_one_that_takes_the_blow(self) -> None:
        """Regression for #5853. The owner's first ally took it."""
        self.send("Old Grey", "Ash")
        self.assertIn(
            "You order Ash to defend Hobb.",
            self.telnet(self.ysmay(), "companion order Ash defend Hobb"),
        )
        grey_before = self.row("Old Grey").health
        hobb_lost, ash_lost = self.raider_strikes_hobb()
        self.assertEqual(hobb_lost, 0)
        self.assertGreater(ash_lost, 0)
        self.assertEqual(self.row("Old Grey").health, grey_before)

    @tag("regression")
    def test_a_defender_that_falls_passes_on_what_it_could_not_take(self) -> None:
        """Regression for #5853. The rest was counted from the companion's full health."""
        self.send("Ash")
        whole_blow, _ = self.raider_strikes_hobb()
        self.assertGreater(whole_blow, 1)
        self.next_round()
        ash = self.row("Ash")
        ash.health = 1
        ash.save(update_fields=["health"])
        seat = CombatParticipant.objects.get(
            encounter_id=self.encounter_pk, character_sheet=self.hobb().sheet_data
        )
        self.on_the_web("Ash", CompanionOrderKind.DEFEND_ALLY, ally_id=seat.pk)
        hobb_lost, _ = self.raider_strikes_hobb()
        self.assertEqual(self.row("Ash").status, OpponentStatus.DEFEATED)
        self.assertEqual(hobb_lost, whole_blow - 1)

    @tag("regression")
    def test_a_fallen_defender_leaves_the_blow_to_the_other_one_told(self) -> None:
        """Regression for #5853. Only one defense order was ever looked at."""
        self.send("Old Grey", "Ash")
        for name in ("Ash", "Old Grey"):
            self.telnet(self.ysmay(), f"companion order {name} defend Hobb")
        for fallen, standing in (("Old Grey", "Ash"), ("Ash", "Old Grey")):
            with self.subTest(fallen=fallen), transaction.atomic():
                row = self.row(fallen)
                row.status = OpponentStatus.DEFEATED
                row.save(update_fields=["status"])
                before = self.row(standing).health
                hobb_lost, _ = self.raider_strikes_hobb()
                self.assertEqual(hobb_lost, 0)
                self.assertLess(self.row(standing).health, before)
                transaction.set_rollback(True)
            flush_cache()

    @tag("regression")
    def test_a_masked_ally_is_named_by_the_mask(self) -> None:
        """Regression for #5853. The reply names her by the face she is shown."""
        self.send("Old Grey")
        mask = create_mask(self.hobb().sheet_data, name="Stag Mask")
        set_active_persona(self.hobb().sheet_data, mask)
        told = self.telnet(self.ysmay(), "companion order Old Grey defend Stag Mask")
        self.assertIn("You order Old Grey to defend Stag Mask.", told)
        self.assertNotIn("Hobb", told)
        seat = CombatParticipant.objects.get(
            encounter_id=self.encounter_pk, character_sheet=self.hobb().sheet_data
        )
        self.assertEqual(
            self.on_the_web("Old Grey", CompanionOrderKind.DEFEND_ALLY, ally_id=seat.pk),
            (True, "You order Old Grey to defend Stag Mask."),
        )
