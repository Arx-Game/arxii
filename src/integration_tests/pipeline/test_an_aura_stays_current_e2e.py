"""An aura is kept in memory and changes the moment what kindles it changes (#5642).

Owner's rule: "aura should be cached and update when someone's resonance changes."

One shared situation. Mira stands in the Hollow while a scene runs, and something of every
kind kindles one of her resonances: her own rage, the rage of someone here, a thread to
Brann who is badly hurt, a thread to an organization Corin is in, a covenant in bad shape, a
mission's theme, and a Rally. The first test asks again in the scene, in a charged room, in
a fight and with Brann masked, and pins the second answer at no query. Each other test makes
one kind of change after an answer has filled every kept list: the next answer shows it, and
asking once more is free again. A kept list its writer does not clear fails here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.db import connection, transaction
from django.test import TestCase, tag

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from integration_tests.pipeline.test_look_queries_e2e import _make_player, _Recorder
from world.character_sheets.factories import CharacterSheetFactory, MoodOptionFactory
from world.combat.constants import ClashStatus, LockPcRole, OpponentStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    CombatRoundActionFactory,
    LockClashFactory,
)
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.covenants.models import CharacterCovenantRole
from world.covenants.perks.constants import Situation
from world.magic.constants import KindlingSource, TargetKind
from world.magic.factories import (
    AffinityFactory,
    CharacterResonanceFactory,
    KindledStrengthTierFactory,
    KindlingConfigFactory,
    KindlingFactory,
    KindlingSituationFactory,
    ResonanceChargeStepFactory,
    ResonanceFactory,
    ThreadFactory,
)
from world.magic.models import KindledStrengthTier, Kindling
from world.magic.services.gain import tag_room_resonance
from world.magic.services.kindling import kindle_by_gm, kindled_resonances_now
from world.magic.services.moods import declare_mood
from world.mechanics.factories import PropertyFactory
from world.missions.constants import MissionStatus
from world.missions.factories import (
    MissionInstanceFactory,
    MissionParticipantFactory,
    MissionThemeFactory,
)
from world.missions.services.themes import forget_themes
from world.relationships.factories import deepen_side_to_tier
from world.roster.factories import NPCLoanFactory
from world.roster.services.npc_lending import end_loan
from world.scenes.factories import SceneFactory
from world.scenes.services import create_mask, set_active_persona
from world.societies.factories import OrganizationMembershipFactory
from world.societies.membership_services import leave_organization
from world.vitals.models import CharacterVitals

TIE_IN_DANGER = "Someone you have a thread to is in danger here."
BAD_SHAPE = "The covenant members here are in bad shape together."


class _Rollback(Exception):
    """Raised to roll a block back."""


class AnAuraStaysCurrent(TestCase):
    """What Mira's aura shows, asked again and after every kind of change."""

    def setUp(self) -> None:
        KindledStrengthTier.objects.all().delete()
        self.tiers = {
            rank: KindledStrengthTierFactory(
                rank=rank, name=name, min_bond_tier=rank, min_severity=rank
            )
            for rank, name in ((1, "Faint"), (2, "Strong"), (3, "Blazing"))
        }
        self.room = ObjectDBFactory(db_key="The Hollow", db_typeclass_path="typeclasses.rooms.Room")
        self.scene = SceneFactory(room=self.room)
        self.mira, self.brann, self.corin = (
            _make_player(name, self.room) for name in ("Mira", "Brann", "Corin")
        )
        self.sheet = self.mira.sheet_data
        self.primal = AffinityFactory(name="Primal")
        self.feeling = PropertyFactory()
        KindlingConfigFactory(harm_property=PropertyFactory(), mood_fatigue_cost=1)
        self.resonances = {
            name: ResonanceFactory(name=name, affinity=self.primal, feeling=self.feeling)
            for name in (
                "Accord",
                "Banner",
                "Devotion",
                "Fellowship",
                "Fury",
                "Malice",
                "Place",
                "Quest",
                "Spite",
            )
        }
        for resonance in self.resonances.values():
            CharacterResonanceFactory(character_sheet=self.sheet, resonance=resonance)

        self.rage = ConditionTemplateFactory(name="Rage", is_visible_to_others=True)
        self.rage.properties.add(self.feeling)
        self.own_rage = ConditionInstanceFactory(target=self.mira, condition=self.rage, severity=2)
        self.brann_rage = ConditionInstanceFactory(
            target=self.brann, condition=self.rage, severity=1
        )
        self.rows = {
            name: KindlingSituationFactory(
                resonance=self.resonances.get(name), situation=situation, strength=strength, **more
            )
            for name, situation, strength, more in (
                ("Fury", Situation.OWN_FEELING, None, {}),
                ("Accord", Situation.SHARED_FEELING, None, {}),
                ("Malice", Situation.TARGET_IN_STATE_THEY_CAUSED, None, {}),
                ("Devotion", Situation.THREAD_ANCHOR_PRESENT, None, {}),
                ("Banner", Situation.THREAD_ANCHOR_PRESENT, 1, {}),
                ("Place", Situation.PLACE_CHARGED, None, {}),
                ("her thread, danger", Situation.THREAD_TIE_IN_DANGER, 3, {}),
                (
                    "her thread, covenant",
                    Situation.COVENANT_IN_BAD_SHAPE,
                    2,
                    {"threshold_percent": 60},
                ),
            )
        }

        # Threads: to Brann, to an organization Corin is in, and to her role in a covenant.
        self.side = ThreadFactory(
            owner=self.sheet, resonance=self.resonances["Devotion"], as_track_thread=True
        ).target_relationship
        self.side.target = self.brann.sheet_data
        self.side.target_persona = self.brann.sheet_data.primary_persona
        self.side.save()
        deepen_side_to_tier(self.side, 2)
        self.membership = OrganizationMembershipFactory(
            persona=self.corin.sheet_data.primary_persona
        )
        ThreadFactory(
            owner=self.sheet,
            resonance=self.resonances["Devotion"],
            target_kind=TargetKind.ORGANIZATION,
            target_trait=None,
            target_organization=self.membership.organization,
        )
        covenant = CovenantFactory()
        role = CovenantRoleFactory(covenant_type=covenant.covenant_type)
        for who in (self.mira, self.corin):
            CharacterCovenantRoleFactory(
                character_sheet=who.sheet_data, covenant=covenant, covenant_role=role
            )
        ThreadFactory(
            owner=self.sheet,
            resonance=self.resonances["Fellowship"],
            target_kind=TargetKind.COVENANT_ROLE,
            target_trait=None,
            target_covenant_role=role,
            level=10,
        )
        self.mira.threads.invalidate()
        self.vitals = {
            who: CharacterVitals.objects.create(
                character_sheet=who.sheet_data, health=health, max_health=100, base_max_health=100
            )
            for who, health in ((self.mira, 20), (self.brann, 10), (self.corin, 20))
        }

        theme = MissionThemeFactory(player_text="Captives.")
        KindlingSituationFactory(
            resonance=self.resonances["Quest"],
            situation=Situation.MISSION_THEME,
            mission_theme=theme,
            strength=1,
        )
        self.mission = MissionInstanceFactory()
        self.mission.template.themes.add(theme)
        MissionParticipantFactory(instance=self.mission, character=self.sheet)
        KindlingFactory(
            character_sheet=self.sheet,
            resonance=self.resonances["Spite"],
            source=KindlingSource.RALLY,
            kindled_by=self.brann.sheet_data,
            encounter=None,
            scene=self.scene,
        )

    # -- asking ---------------------------------------------------------------------------

    def aura(self) -> dict[str, str]:
        """Each kindled resonance, as ``"<strength>: <first reason>"``."""
        return {
            row.resonance.name: f"{row.tier.name}: {row.reasons[0]}"
            for row in kindled_resonances_now(self.sheet)
            if row.tier is not None
        }

    def aura_twice(self, what: str = "") -> dict[str, str]:
        """The aura, asked twice: the second answer is the same and reads nothing."""
        first = self.aura()
        recorder = _Recorder()
        with connection.execute_wrapper(recorder):
            again = self.aura()
        if recorder.queries:
            self.fail(f"{what}: {len(recorder.queries)} queries\n{recorder.report()}")
        self.assertEqual(again, first)
        return first

    def after(self, write: Callable[[], Any]) -> dict[str, str]:
        """Fill every kept list, make ``write``, then ask again."""
        self.aura()
        write()
        return self.aura_twice()

    def start_a_fight(self) -> None:
        """Mira faces a foe she has left raging, and Brann is held."""
        self.encounter = CombatEncounterFactory(room=self.room, scene=self.scene)
        me = CombatParticipantFactory(encounter=self.encounter, character_sheet=self.sheet)
        CombatParticipantFactory(encounter=self.encounter, character_sheet=self.brann.sheet_data)
        foe = CharacterFactory(db_key="Foe", location=self.room)
        CharacterSheetFactory(character=foe)
        self.foe = CombatOpponentFactory(
            encounter=self.encounter, persona=foe.sheet_data.primary_persona
        )
        self.foe_rage = ConditionInstanceFactory(
            target=foe, condition=self.rage, severity=2, source_character=self.mira
        )
        CombatRoundActionFactory(
            participant=me,
            round_number=self.encounter.round_number,
            focused_opponent_target=self.foe,
        )
        self.clash = LockClashFactory(
            encounter=self.encounter,
            initiator=self.brann.sheet_data,
            lock_pc_role=LockPcRole.ESCAPING,
        )

    # -- the tests --------------------------------------------------------------------------

    def test_asking_again_reads_nothing(self) -> None:
        in_the_scene = {
            "Accord": "Faint: Those around you carry Rage",
            "Banner": "Faint: Brann is here",
            "Devotion": f"Blazing: {TIE_IN_DANGER}",
            "Fellowship": f"Strong: {BAD_SHAPE}",
            "Fury": "Strong: You carry Rage",
            "Quest": "Faint: Captives.",
            "Spite": "Faint: Brann rallied you",
        }
        self.assertEqual(self.aura_twice("in the scene"), in_the_scene)

        ResonanceChargeStepFactory(rank=1, starts_at=10, kindled_strength=self.tiers[2])
        charge = tag_room_resonance(self.room.room_profile, self.resonances["Place"])
        charge.value = 15
        charge.save(update_fields=["value"])
        charged = {**in_the_scene, "Place": "Strong: This place is charged with Primal resonance"}
        self.assertEqual(self.aura_twice("in a charged room"), charged)

        self.start_a_fight()
        fighting = {**charged, "Malice": "Strong: You left Foe in the grip of Rage"}
        fighting["Accord"] = "Strong: Those around you carry Rage"
        self.assertEqual(self.aura_twice("in a fight"), fighting)

        mask = create_mask(self.brann.sheet_data, name="Stag Mask")
        set_active_persona(self.brann.sheet_data, mask)
        masked = self.aura_twice("with Brann masked")
        self.assertNotIn("Brann", str(masked))
        # Her thread is to Brann's own face, so nobody she knows is hurt here.
        self.assertNotIn("Devotion", masked)

    def test_what_she_and_others_feel(self) -> None:
        def note(depth: int, words: str) -> Callable[[], None]:
            def lay() -> None:
                self.own_rage.delete()
                self.own_rage = ConditionInstanceFactory(
                    target=self.mira,
                    condition=self.rage,
                    severity=depth,
                    source_description=words,
                )

            return lay

        self.assertEqual(self.after(note(1, "The bells."))["Fury"], "Faint: Rage: The bells.")
        self.assertEqual(self.after(note(3, "The fire."))["Fury"], "Blazing: Rage: The fire.")
        self.assertNotIn("Fury", self.after(self.own_rage.delete))
        hidden = ConditionTemplateFactory(
            category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        after = self.after(
            lambda: ConditionInstanceFactory(target=self.brann, condition=hidden, severity=1)
        )
        self.assertNotIn("Accord", after)
        self.assertNotIn("Devotion", after)

    def test_what_she_declares(self) -> None:
        grief = ConditionTemplateFactory(name="Grief", max_stacks=3)
        grief.properties.add(self.feeling)
        mourning = MoodOptionFactory(name="Mourning", condition=grief, fatigue_category="social")
        self.own_rage.delete()
        after = self.after(lambda: declare_mood(self.sheet, mourning, reason="He is gone."))
        self.assertEqual(after["Fury"], "Faint: Mourning: He is gone.")
        after = self.after(lambda: declare_mood(self.sheet, mourning, reason="I was late."))
        self.assertTrue(after["Fury"].endswith("Mourning: I was late."), after["Fury"])

    @tag("regression")
    def test_a_second_feeling_laid_on_her(self) -> None:
        """Regression for #5642. The kept names of what she feels were never worked out again
        after a second feeling was laid, because the count they were checked against began
        again with every write to her conditions."""
        words = {}
        for word, depth in (("Mourning", 1), ("Dread", 3)):
            condition = ConditionTemplateFactory(name=f"{word} on her")
            condition.properties.add(self.feeling)
            MoodOptionFactory(name=word, condition=condition)
            words[word] = (condition, depth)

        def lay(word: str) -> Callable[[], Any]:
            condition, depth = words[word]
            return lambda: apply_condition(self.mira, condition, severity=depth)

        def named() -> set[str]:
            """What her ``feel`` list, her sheet and her conditions panel call her feelings."""
            return {word for word, _reason in self.mira.feelings.named().values()}

        self.own_rage.delete()
        lay("Mourning")()
        self.assertEqual(named(), {"Mourning"})
        self.assertTrue(self.after(lay("Dread"))["Fury"].startswith("Blazing"))
        self.assertEqual(named(), {"Mourning", "Dread"})

    def test_the_people_she_is_tied_to(self) -> None:
        def heal() -> None:
            self.vitals[self.brann].health = 90
            self.vitals[self.brann].save(update_fields=["health"])

        self.assertEqual(self.after(heal)["Devotion"], "Strong: Brann is here")
        deeper = self.after(lambda: deepen_side_to_tier(self.side, 3))
        self.assertEqual(deeper["Devotion"], "Blazing: Brann is here")
        away = ObjectDBFactory(db_key="Elsewhere", db_typeclass_path="typeclasses.rooms.Room")
        gone = self.after(lambda: self.brann.move_to(away, quiet=True))
        self.assertNotIn("Devotion", gone)
        self.assertNotIn("Accord", gone)
        organization = self.membership.organization.name
        self.assertEqual(gone["Banner"], f"Faint: {organization} is here")
        self.assertNotIn("Banner", self.after(lambda: leave_organization(self.membership)))

    @tag("regression")
    def test_health_written_on_another_copy(self) -> None:
        """Regression for #5642. When the server frees memory, the row a blow writes and the one
        a held character keeps become two copies, and the aura went on reading the kept one."""

        def heal() -> None:
            CharacterVitals.flush_instance_cache(force=True)
            row = CharacterVitals.objects.get(character_sheet=self.brann.sheet_data)
            row.health = 90
            row.save(update_fields=["health"])

        self.assertEqual(self.aura_twice()["Devotion"], f"Blazing: {TIE_IN_DANGER}")
        self.assertEqual(self.after(heal)["Devotion"], "Strong: Brann is here")

    def test_one_player_behind_both(self) -> None:
        """Lending Brann to Mira's own player ends the danger's hold; taking him back brings
        it again."""
        loan = None

        def lend() -> None:
            nonlocal loan
            loan = NPCLoanFactory(
                roster_entry=self.brann.sheet_data.roster_entry,
                borrower=self.sheet.roster_entry.current_tenure.player_data.account,
                status="active",
            )

        self.assertEqual(self.after(lend)["Devotion"], "Strong: Brann is here")
        back = self.after(lambda: end_loan(loan, by=None))
        self.assertEqual(back["Devotion"], f"Blazing: {TIE_IN_DANGER}")

    def test_her_covenant_and_her_mission(self) -> None:
        mine = CharacterCovenantRole.objects.get(character_sheet=self.sheet)
        his = CharacterCovenantRole.objects.get(character_sheet=self.corin.sheet_data)

        def heal() -> None:
            self.vitals[self.mira].health = 100
            self.vitals[self.mira].save(update_fields=["health"])

        # Together they are at the threshold; without Corin she alone is above it.
        self.assertNotIn("Fellowship", self.after(heal))
        self.vitals[self.mira].health = 70
        self.vitals[self.mira].save(update_fields=["health"])
        self.assertEqual(self.aura_twice()["Fellowship"], f"Strong: {BAD_SHAPE}")
        # A staff edit saves the row and calls no covenant service.
        his.left_at = self.scene.date_started
        self.assertNotIn("Fellowship", self.after(his.save))
        his.left_at = None
        self.assertIn("Fellowship", self.after(his.save))
        self.assertNotIn("Fellowship", self.after(mine.delete))

        def drop_the_theme() -> None:
            self.mission.template.themes.clear()
            forget_themes(self.mission.template)

        self.assertNotIn("Quest", self.after(drop_the_theme))

    def test_a_mission_that_ends(self) -> None:
        def finish() -> None:
            self.mission.status = MissionStatus.COMPLETE
            self.mission.save(update_fields=["status"])

        self.assertNotIn("Quest", self.after(finish))

    def test_what_a_gm_or_a_rally_kindles(self) -> None:
        spite = self.resonances["Spite"]

        def by_gm(rank: int) -> Kindling:
            return kindle_by_gm(
                sheet=self.sheet,
                resonance=spite,
                tier=self.tiers[rank],
                scene=self.scene,
                gm=None,
            )

        self.assertEqual(self.after(lambda: by_gm(1))["Spite"], "Strong: Brann rallied you")
        self.assertEqual(self.after(lambda: by_gm(2))["Spite"], "Blazing: The GM has kindled it")

        def ends_with_the_scene() -> None:
            self.scene.finish_scene()

        self.assertNotIn("Spite", self.after(ends_with_the_scene))

    def test_the_fight_moves_on(self) -> None:
        self.start_a_fight()
        self.vitals[self.brann].health = 90
        self.vitals[self.brann].save(update_fields=["health"])
        self.assertEqual(self.aura_twice()["Devotion"], f"Blazing: {TIE_IN_DANGER}")

        def free_brann() -> None:
            self.clash.status = ClashStatus.RESOLVED
            self.clash.save(update_fields=["status"])

        self.assertEqual(self.after(free_brann)["Devotion"], "Strong: Brann is here")

        def next_round() -> None:
            self.encounter.round_number += 1
            self.encounter.save(update_fields=["round_number"])

        self.assertNotIn("Malice", self.after(next_round))

        def foe_falls() -> None:
            self.foe.status = OpponentStatus.DEFEATED
            self.foe.save(update_fields=["status"])
            self.foe.objectdb.move_to(None, to_none=True, quiet=True)

        self.assertEqual(self.after(foe_falls)["Accord"], "Faint: Those around you carry Rage")

    def test_what_staff_edit(self) -> None:
        def rename() -> None:
            self.tiers[2].name = "Bright"
            self.tiers[2].save(update_fields=["name"])

        self.assertEqual(self.after(rename)["Fury"], "Bright: You carry Rage")

        def retire() -> None:
            self.rows["Fury"].is_active = False
            self.rows["Fury"].save(update_fields=["is_active"])

        self.assertNotIn("Fury", self.after(retire))
        new = self.after(
            lambda: KindlingSituationFactory(
                resonance=self.resonances["Fury"],
                situation=Situation.SOMEONE_IN_TROUBLE,
                strength=1,
            )
        )
        self.assertEqual(new["Fury"], "Faint: Someone here is in trouble")

    @tag("regression")
    def test_equal_reasons_keep_one_order(self) -> None:
        """Regression for #5642. Brann and the organization both kindle Banner at one strength,
        and the first by name is the one read. It was the first thread the database gave, and
        a thread saved again can move behind the others."""
        organization = self.membership.organization
        organization.name = "Ashen Hall"
        organization.save(update_fields=["name"])

        self.assertEqual(self.aura_twice()["Banner"], "Faint: Ashen Hall is here")

    @tag("regression")
    def test_a_write_that_rolls_back(self) -> None:
        """Regression for #5642. A list read inside a block kept what the block's rollback
        took back, so an act that was stopped would have left its kindling in the aura."""
        spite = self.resonances["Spite"]
        kindle_by_gm(
            sheet=self.sheet,
            resonance=spite,
            tier=self.tiers[1],
            scene=self.scene,
            gm=None,
        )
        before = self.aura_twice()
        self.assertEqual(before["Spite"], "Strong: Brann rallied you")

        def stopped(write: Callable[[], Any], name: str, inside: str) -> None:
            with self.assertRaises(_Rollback), transaction.atomic():
                write()
                self.assertEqual(self.aura().get(name, ""), inside)
                raise _Rollback
            self.assertEqual(self.aura_twice(), before)

        stopped(
            lambda: kindle_by_gm(
                sheet=self.sheet,
                resonance=spite,
                tier=self.tiers[2],
                scene=self.scene,
                gm=None,
            ),
            "Spite",
            "Blazing: The GM has kindled it",
        )
        stopped(
            lambda: KindlingFactory(
                character_sheet=self.sheet,
                resonance=self.resonances["Malice"],
                source=KindlingSource.GM,
                encounter=None,
                scene=self.scene,
                strength=1,
            ),
            "Malice",
            "Faint: The GM has kindled it",
        )
        stopped(Kindling.objects.all().delete, "Spite", "")
        stopped(ConditionInstance.objects.filter(target=self.mira).delete, "Fury", "")
