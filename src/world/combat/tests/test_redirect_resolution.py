"""Tests for guardian redirect declaration + resolution (#2210).

Mirrors ``test_guardian_reactions.py``'s ``TechniqueGuardianBarrierResolutionTest``
setup shape: a guardian who knows Mirror Ward (the seeded REDIRECT-flavor
protective technique, ``world.magic.effect_palette_content.ensure_reflect_content``)
declares Interpose "with" it, damage lands on the ward, and the REAL dispatch
path (``apply_damage_to_participant`` -> ``_try_interpose`` -> (technique set)
-> ``_try_technique_interpose``) resolves the REDIRECT branch.

Untagged (SQLite fast tier): the technique branch never calls
``apply_condition``/``get_available_actions`` (no DISTINCT ON dependency).
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, override_settings
from evennia import create_object

from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.services import place_in_position
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.constants import (
    CombatAllegiance,
    CombatManeuver,
    OpponentStatus,
    ParticipantStatus,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    CombatRoundAction,
)
from world.combat.interpose_content import ensure_interpose_content
from world.combat.redirect_content import ensure_redirect_content
from world.combat.services import apply_damage_to_participant, declare_interpose
from world.magic.effect_palette_content import REFLECT_TECHNIQUE_NAME, ensure_reflect_content
from world.magic.factories import CharacterAnimaFactory
from world.magic.models import CharacterTechnique, Technique
from world.mechanics.models import ObjectProperty
from world.mechanics.services import volatile_object_property
from world.scenes.constants import RoundStatus
from world.scenes.models import PendingSuddenHarm, Persona
from world.vitals.models import CharacterVitals


def _make_vitals(participant, health: int = 100, max_health: int = 100) -> CharacterVitals:
    vitals, _ = CharacterVitals.objects.get_or_create(
        character_sheet=participant.character_sheet,
        defaults={"health": health, "max_health": max_health},
    )
    vitals.health = health
    vitals.max_health = max_health
    vitals.save()
    return vitals


def _fake_perform_check(success_level: int):
    def _inner(character, check_type, *args, **kwargs):
        # perform_check's result always names the check it rolled
        return SimpleNamespace(success_level=success_level, outcome=None, check_type=check_type)

    return _inner


@override_settings(SEED_SAMPLE_CONTENT=True)  # gates on #2698
class RedirectDeclarationTest(TestCase):
    """declare_interpose accepts a REDIRECT-flavor technique + validates destinations."""

    def setUp(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()

        ensure_reflect_content()
        self.mirror_ward = Technique.objects.get(name=REFLECT_TECHNIQUE_NAME)

        self.room = create_object("typeclasses.rooms.Room", key="RedirectDeclareRoom", nohome=True)
        self.encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, room=self.room)

        self.guardian_sheet = CharacterSheetFactory()
        self.guardian_participant = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.guardian_sheet,
            status=ParticipantStatus.ACTIVE,
        )
        CharacterTechnique.objects.create(character=self.guardian_sheet, technique=self.mirror_ward)

    def test_redirect_technique_now_accepted(self) -> None:
        action = declare_interpose(self.guardian_participant, technique=self.mirror_ward)
        self.assertEqual(action.focused_action_id, self.mirror_ward.pk)
        self.assertIsNone(action.redirect_opponent_target_id)
        self.assertIsNone(action.redirect_object_target_id)

    def test_wrong_encounter_enemy_rejected(self) -> None:
        other_encounter = CombatEncounterFactory(status=RoundStatus.DECLARING)
        other_opponent = CombatOpponentFactory(
            encounter=other_encounter, status=OpponentStatus.ACTIVE
        )
        with self.assertRaises(ValueError):
            declare_interpose(
                self.guardian_participant,
                technique=self.mirror_ward,
                redirect_opponent_target=other_opponent,
            )

    def test_non_volatile_object_rejected(self) -> None:
        plain = create_object("typeclasses.objects.Object", key="PlainCrate", location=self.room)
        with self.assertRaises(ValueError):
            declare_interpose(
                self.guardian_participant,
                technique=self.mirror_ward,
                redirect_object_target=plain,
            )

    def test_volatile_object_accepted(self) -> None:
        volatile_property = ensure_redirect_content()
        keg = create_object("typeclasses.objects.Object", key="PowderKeg", location=self.room)
        ObjectProperty.objects.create(object=keg, property=volatile_property)

        action = declare_interpose(
            self.guardian_participant,
            technique=self.mirror_ward,
            redirect_object_target=keg,
        )
        self.assertEqual(action.redirect_object_target_id, keg.pk)


@override_settings(SEED_SAMPLE_CONTENT=True)  # gates on #2698
class _RedirectResolutionTestBase(TestCase):
    """Shared setup: a guardian knows Mirror Ward, wards a specific ally."""

    def setUp(self) -> None:
        from evennia.utils.idmapper import models as idmapper_models

        idmapper_models.flush_cache()

        ensure_interpose_content()
        ensure_reflect_content()
        self.mirror_ward = Technique.objects.get(name=REFLECT_TECHNIQUE_NAME)

        self.room = create_object("typeclasses.rooms.Room", key="RedirectResolveRoom", nohome=True)
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.RESOLVING, round_number=1, room=self.room
        )

        self.guardian_sheet = CharacterSheetFactory()
        self.guardian_participant = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.guardian_sheet,
            status=ParticipantStatus.ACTIVE,
        )
        self.guardian = self.guardian_sheet.character
        self.guardian.db_location = self.room
        self.guardian.save(update_fields=["db_location"])

        self.ally_sheet = CharacterSheetFactory()
        self.ally_participant = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.ally_sheet,
            status=ParticipantStatus.ACTIVE,
        )
        self.ally = self.ally_sheet.character
        self.ally.db_location = self.room
        self.ally.save(update_fields=["db_location"])

        CharacterTechnique.objects.create(character=self.guardian_sheet, technique=self.mirror_ward)
        self.starting_anima = 10
        self.anima = CharacterAnimaFactory(
            character=self.guardian.sheet_data, current=self.starting_anima, maximum=10
        )
        self.ally_vitals = _make_vitals(self.ally_participant, health=100, max_health=100)
        _make_vitals(self.guardian_participant)

    def _declare(self, **redirect_kwargs) -> CombatRoundAction:
        return CombatRoundAction.objects.create(
            participant=self.guardian_participant,
            round_number=1,
            maneuver=CombatManeuver.INTERPOSE,
            focused_ally_target=self.ally_participant,
            focused_action=self.mirror_ward,
            is_ready=True,
            **redirect_kwargs,
        )


class RedirectAwayResolutionTest(_RedirectResolutionTestBase):
    """No declared destination (the default) — the universal 'away' fallback."""

    def test_away_zeroes_damage_and_broadcasts(self) -> None:
        self._declare()

        with patch("world.combat.services.perform_check", side_effect=_fake_perform_check(2)):
            apply_damage_to_participant(self.ally_participant, 40)

        self.ally_vitals.refresh_from_db()
        self.assertEqual(
            self.ally_vitals.health,
            100,
            "a clean block must still zero the damage reaching the ward",
        )


class RedirectChosenEnemyResolutionTest(_RedirectResolutionTestBase):
    """The declared opponent takes the saved amount; a defeated one degrades to away."""

    def setUp(self) -> None:
        super().setUp()
        self.opponent = CombatOpponentFactory(
            encounter=self.encounter,
            status=OpponentStatus.ACTIVE,
            health=100,
            max_health=100,
        )

    def test_clean_grade_sends_full_saved_amount(self) -> None:
        self._declare(redirect_opponent_target=self.opponent)

        with patch("world.combat.services.perform_check", side_effect=_fake_perform_check(2)):
            apply_damage_to_participant(self.ally_participant, 40)

        self.ally_vitals.refresh_from_db()
        self.opponent.refresh_from_db()
        self.assertEqual(self.ally_vitals.health, 100, "the ward takes no damage")
        self.assertEqual(
            self.opponent.health,
            60,
            "a clean block sends the FULL prevented amount (40) to the enemy",
        )

    def test_partial_grade_sends_half_saved_amount(self) -> None:
        self._declare(redirect_opponent_target=self.opponent)

        # success_level == 0 -> partial block, halving the prevented amount.
        with patch("world.combat.services.perform_check", side_effect=_fake_perform_check(0)):
            apply_damage_to_participant(self.ally_participant, 40)

        self.ally_vitals.refresh_from_db()
        self.opponent.refresh_from_db()
        self.assertEqual(self.ally_vitals.health, 80, "a partial block halves the ward's damage")
        self.assertEqual(
            self.opponent.health,
            80,
            "a partial block sends only the prevented HALF (20) to the enemy",
        )

    def test_defeated_target_degrades_to_away(self) -> None:
        self.opponent.status = OpponentStatus.DEFEATED
        self.opponent.save(update_fields=["status"])
        self._declare(redirect_opponent_target=self.opponent)

        with patch("world.combat.services.perform_check", side_effect=_fake_perform_check(2)):
            apply_damage_to_participant(self.ally_participant, 40)

        self.ally_vitals.refresh_from_db()
        self.opponent.refresh_from_db()
        self.assertEqual(self.ally_vitals.health, 100, "the ward is still shielded")
        self.assertEqual(
            self.opponent.health, 100, "a defeated declared target must not take the redirect"
        )


class RedirectVolatileObjectResolutionTest(_RedirectResolutionTestBase):
    """The declared volatile object detonates once, then degrades to away."""

    def setUp(self) -> None:
        super().setUp()
        self.volatile_property = ensure_redirect_content()
        self.keg = create_object("typeclasses.objects.Object", key="PowderKeg", location=self.room)
        self.object_property = ObjectProperty.objects.create(
            object=self.keg, property=self.volatile_property
        )
        self.position = PositionFactory(room=self.room)
        place_in_position(self.keg, self.position)
        place_in_position(self.ally, self.position)

    def test_detonation_consumes_property(self) -> None:
        self._declare(redirect_object_target=self.keg)

        with patch("world.combat.services.perform_check", side_effect=_fake_perform_check(2)):
            apply_damage_to_participant(self.ally_participant, 40)

        self.assertFalse(
            ObjectProperty.objects.filter(pk=self.object_property.pk).exists(),
            "the volatile ObjectProperty must be consumed (deleted) — one-shot",
        )

    def test_already_consumed_object_degrades_to_away(self) -> None:
        self.object_property.delete()
        self._declare(redirect_object_target=self.keg)

        with patch("world.combat.services.perform_check", side_effect=_fake_perform_check(2)):
            apply_damage_to_participant(self.ally_participant, 40)

        self.ally_vitals.refresh_from_db()
        self.assertEqual(
            self.ally_vitals.health, 100, "the ward is still shielded even on degrade-to-away"
        )


@override_settings(SEED_SAMPLE_CONTENT=True)  # the "Fire" DamageType is sample-gated (#2698)
class _VolatileEnemyBase(_RedirectResolutionTestBase):
    """A keg, a guardian, an ally PC and one enemy, all at one spot."""

    def setUp(self) -> None:
        super().setUp()
        self.volatile_property = ensure_redirect_content()
        self.keg = create_object("typeclasses.objects.Object", key="PowderKeg", location=self.room)
        ObjectProperty.objects.create(object=self.keg, property=self.volatile_property)
        self.position = PositionFactory(room=self.room)
        place_in_position(self.keg, self.position)
        place_in_position(self.ally, self.position)
        self.opponent = CombatOpponentFactory(
            encounter=self.encounter,
            status=OpponentStatus.ACTIVE,
            health=100,
            max_health=100,
        )
        place_in_position(self.opponent.objectdb, self.position)

    def _detonate_and_read(self, opponents):
        """Declare the redirect into the keg, run the blow, and return the broadcasts."""
        self._declare(redirect_object_target=self.keg)
        with (
            patch("world.combat.services.perform_check", side_effect=_fake_perform_check(2)),
            patch("world.combat.interaction_services.broadcast_action_outcome") as mock_broadcast,
        ):
            apply_damage_to_participant(self.ally_participant, 40)
        for opponent in opponents:
            opponent.refresh_from_db()
        return [c.kwargs.get("narration", "") for c in mock_broadcast.call_args_list]


@override_settings(SEED_SAMPLE_CONTENT=True)  # the "Fire" DamageType is sample-gated (#2698)
class RedirectVolatileObjectEnemyDamageTest(_VolatileEnemyBase):
    """A detonation hurts the enemies at the object's position only (#4376, #4154).

    Real path, no mocked pool: the enemy's objectdb has no character vitals, so
    the pool's DEAL_DAMAGE must reach the enemy through ``apply_damage_to_opponent``.
    """

    def test_detonation_damages_enemy_not_pc_or_ally(self) -> None:
        # Expected, written before the run: the authored blast is 15 Fire damage.
        # Enemy 100 -> 85 (no soak or resistance on a fresh mook). A PC standing at the
        # spot takes nothing and has no harm held for it; neither does an ALLY-allegiance
        # opponent there (owner ruling C: enemies only).
        friendly = CombatOpponentFactory(
            encounter=self.encounter,
            status=OpponentStatus.ACTIVE,
            allegiance=CombatAllegiance.ALLY,
            health=100,
            max_health=100,
        )
        place_in_position(friendly.objectdb, self.position)
        guardian_vitals = CharacterVitals.objects.get(
            character_sheet=self.guardian_participant.character_sheet
        )
        self._detonate_and_read([self.opponent, friendly])
        self.ally_vitals.refresh_from_db()
        guardian_vitals.refresh_from_db()
        with self.subTest("enemy at the spot takes the blast"):
            self.assertEqual(self.opponent.health, 85)
        with self.subTest("ally-allegiance opponent at the spot is untouched"):
            self.assertEqual(friendly.health, 100)
        with self.subTest("PC at the spot takes nothing and has no held harm"):
            self.assertEqual(self.ally_vitals.health, 100)
            self.assertFalse(PendingSuddenHarm.objects.filter(target_sheet=self.ally_sheet))
        with self.subTest("guardian is not the damage target"):
            self.assertEqual(guardian_vitals.health, 100)

    def test_all_enemies_at_the_spot_share_one_summary_line(self) -> None:
        second = CombatOpponentFactory(
            encounter=self.encounter,
            status=OpponentStatus.ACTIVE,
            health=100,
            max_health=100,
            name="Second Opponent",
        )
        place_in_position(second.objectdb, self.position)
        narrations = self._detonate_and_read([self.opponent, second])
        self.assertEqual(self.opponent.health, 85)
        self.assertEqual(second.health, 85)
        persona_name = Persona.objects.get(character_sheet=self.guardian_sheet).name
        self.assertIn(f"{persona_name} sets off PowderKeg: 2 caught.", narrations)
        self.assertFalse(
            [n for n in narrations if "caught in the blast" in n],
            f"no per-enemy damage lines; broadcasts={narrations}",
        )


@override_settings(SEED_SAMPLE_CONTENT=True)  # the "Fire" DamageType is sample-gated (#2698)
class RedirectVolatileObjectNonDamageEffectsTest(_VolatileEnemyBase):
    """The pool's non-damage effects and the shared service's tier and spending rules (#4154).

    Reuses the enemy-damage setup: a keg, a guardian, an ally PC and one enemy, all at one
    spot. Each test swaps the keg's detonation pool for the consequences it needs.
    """

    def _use_pool(self, *consequences) -> None:
        from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory

        pool = ConsequencePoolFactory()
        for consequence in consequences:
            ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        detonation = self.volatile_property.detonation
        detonation.consequence_pool = pool
        detonation.save(update_fields=["consequence_pool"])

    def test_add_property_lands_on_the_room_not_on_enemy_or_pc(self) -> None:
        from world.checks.constants import EffectTarget, EffectType
        from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
        from world.mechanics.factories import PropertyFactory

        scorched = PropertyFactory(name="Scorched ground")
        consequence = ConsequenceFactory()
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.ADD_PROPERTY,
            target=EffectTarget.LOCATION,
            property=scorched,
        )
        self._use_pool(consequence)

        self._detonate_and_read([self.opponent])

        holders = set(
            ObjectProperty.objects.filter(property=scorched).values_list("object_id", flat=True)
        )
        self.assertEqual(holders, {self.room.pk}, "once, on the room, and nowhere else")

    def test_sever_edge_cuts_the_path_at_the_spot(self) -> None:
        from world.areas.positioning.services import connect_positions, edge_between
        from world.checks.constants import EffectType
        from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory

        bridge = PositionFactory(room=self.room, name="bridge")
        far_bank = PositionFactory(room=self.room, name="far bank")
        connect_positions(bridge, far_bank)
        consequence = ConsequenceFactory()
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.SEVER_EDGE,
            position_name="bridge",
            position_name_b="far bank",
        )
        self._use_pool(consequence)

        self._detonate_and_read([self.opponent])

        self.assertIsNone(edge_between(bridge, far_bank))

    def test_condition_goes_to_the_caught_enemy_only(self) -> None:
        from world.checks.constants import EffectType
        from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
        from world.conditions.factories import ConditionTemplateFactory
        from world.conditions.services import has_condition

        singed = ConditionTemplateFactory(name="Singed by the blast")
        consequence = ConsequenceFactory()
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.APPLY_CONDITION,
            condition_template=singed,
        )
        self._use_pool(consequence)

        self._detonate_and_read([self.opponent])

        with self.subTest("the caught enemy has it"):
            self.assertTrue(has_condition(self.opponent.objectdb, singed))
        for label, bearer in (
            ("the ally PC", self.ally),
            ("the guardian", self.guardian),
            ("the keg", self.keg),
        ):
            with self.subTest(f"{label} does not"):
                self.assertFalse(has_condition(bearer, singed))

    def test_tiered_detonation_fires_only_that_tiers_consequence(self) -> None:
        from world.checks.constants import EffectType
        from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
        from world.combat.services.detonation import detonate_volatile_object
        from world.conditions.models import DamageType
        from world.traits.factories import CheckOutcomeFactory

        fire = DamageType.objects.get(name="Fire")
        success = CheckOutcomeFactory(name="Detonation success", success_level=1)
        great = CheckOutcomeFactory(name="Detonation great", success_level=2)
        modest = ConsequenceFactory(outcome_tier=success, label="A modest blast")
        huge = ConsequenceFactory(outcome_tier=great, label="A huge blast")
        for consequence, amount in ((modest, 7), (huge, 30)):
            ConsequenceEffectFactory(
                consequence=consequence,
                effect_type=EffectType.DEAL_DAMAGE,
                damage_amount=amount,
                damage_type=fire,
            )
        self._use_pool(modest, huge)

        with patch("world.combat.interaction_services.broadcast_action_outcome") as mock_broadcast:
            result = detonate_volatile_object(
                self.encounter,
                volatile_object_property(self.keg),
                outcome_tier=success,
                actor_label="Ash",
            )

        self.opponent.refresh_from_db()
        narrations = [c.kwargs.get("narration", "") for c in mock_broadcast.call_args_list]
        self.assertEqual(self.opponent.health, 93, "only the success tier's 7 damage")
        self.assertEqual(result.consequence, modest)
        self.assertEqual(
            narrations, ["Ash sets off PowderKeg: 1 caught.", "A modest blast"], narrations
        )

    def test_spent_object_deactivates_challenges_aimed_at_it(self) -> None:
        from world.combat.services.detonation import detonate_volatile_object
        from world.mechanics.factories import ChallengeInstanceFactory
        from world.mechanics.models import ChallengeInstance

        aimed = ChallengeInstanceFactory(location=self.room, target_object=self.keg)
        elsewhere = ChallengeInstanceFactory(location=self.room)

        detonate_volatile_object(
            self.encounter,
            volatile_object_property(self.keg),
            outcome_tier=None,
            actor_label="Ash",
        )

        self.assertFalse(ChallengeInstance.objects.get(pk=aimed.pk).is_active)
        self.assertTrue(ChallengeInstance.objects.get(pk=elsewhere.pk).is_active)
        self.assertIsNone(volatile_object_property(self.keg), "the object is spent")


@override_settings(SEED_SAMPLE_CONTENT=True)  # gates on #2698
class VolatileObjectsSerializerTest(TestCase):
    """EncounterDetailSerializer.volatile_objects lists volatile objects in the room (#2210)."""

    def test_volatile_object_listed_with_position(self) -> None:
        from world.combat.serializers import EncounterDetailSerializer

        room = create_object("typeclasses.rooms.Room", key="VolatileSerRoom", nohome=True)
        encounter = CombatEncounterFactory(room=room)
        volatile_property = ensure_redirect_content()
        keg = create_object("typeclasses.objects.Object", key="SerKeg", location=room)
        ObjectProperty.objects.create(object=keg, property=volatile_property)
        position = PositionFactory(room=room, name="hearth")
        place_in_position(keg, position)

        entries = EncounterDetailSerializer().get_volatile_objects(encounter)

        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["id"], keg.pk)
        self.assertEqual(entries[0]["name"], "SerKeg")
        self.assertEqual(entries[0]["position_id"], position.pk)
        self.assertEqual(entries[0]["position_name"], "hearth")

    def test_no_room_returns_empty_list(self) -> None:
        from world.combat.serializers import EncounterDetailSerializer

        encounter = CombatEncounterFactory(room=None)
        self.assertEqual(EncounterDetailSerializer().get_volatile_objects(encounter), [])
