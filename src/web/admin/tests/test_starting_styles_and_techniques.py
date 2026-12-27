"""Journeys for the starting fighting styles and techniques on the default rows page (#5961,
#5965, #5967).

A superuser ticks Fighting styles, which makes the starting styles with the Traditions that
teach them and the vows each one works with. She ticks Starter techniques, and every Gift gets
an offense, a defense and a utility on each Path. Then a character casts the new ones in a fight.

Expected values come from the owner's rulings on the issues: eleven styles that every Tradition
teaches. 16 Gifts, 5 Paths and 3 jobs make 240 techniques, and a Path's three do the same thing
on every Gift. Every name starts with PLACEHOLDER, and staff's edits stay.
"""

from django.test import TestCase, tag
from django.urls import reverse
from evennia.utils.create import create_object
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import AccountFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import PathFactory
from world.combat.factories import CombatRoundActionFactory
from world.combat.models import CombatOpponent, CombatRoundAction
from world.combat.services import apply_damage_to_participant
from world.combat.services.techniques.pc_action import resolve_pc_technique
from world.combat.test_helpers import Fight, make_fight, seed_damage_levels
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import process_round_end
from world.covenants.factories import CombatStyleFactory, CovenantRoleFactory
from world.covenants.models import CombatStyle
from world.items.constants import GearArchetype
from world.items.crafting.models import AccentArchetypeAllowance
from world.magic.factories import (
    GiftFactory,
    PathGiftGrantFactory,
    SubstanceFactory,
    TraditionFactory,
)
from world.magic.models import Gift, PathGiftGrant, Technique
from world.magic.services.cg_catalog import cg_takeable_techniques
from world.magic.services.technique_effects import technique_is_underspecified
from world.mechanics.factories import ModifierTargetFactory
from world.npc_services.allegiance_outcomes import attempt_allegiance_break
from world.scenes.factories import SceneFactory
from world.seeds.default_rows import create_missing_default_rows
from world.seeds.default_rows.condition_rows import STACKING_RAGE
from world.seeds.default_rows.starter_technique_rows import (
    CHARM,
    DAMAGE_BY_SUBSTANCE,
    HIDDEN,
    SHARP_SENSES,
    STARTER_GIFTS,
    STRIKING_WARD,
    STRONGER_ATTACKS,
    WARD,
    lingering_harm,
)
from world.traits.factories import StatTraitFactory
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.constants import WoundKind
from world.vitals.models import Wound

ROWS_PAGE = "admin_default_rows"
#: The vows the list suggests styles for, by the first word of their slug.
SLUGS = (
    "warden",
    "front-line",
    "ambuscade",
    "fulmination",
    "lifeward",
    "cynosure",
    "sage",
    "pathfinder",
)
OLD = "PLACEHOLDER Evasion Style 2"
NEW = "PLACEHOLDER small or thrown weapons, evasion"
GROUPS = ("Gifts with -mancy names", "Starter techniques")
PATHS = ("Path of Steel", "Path of Whispers", "Path of the Voice", "Path of Tomes")
CHOSEN = "Path of the Chosen"
SHADOW_GIFT = "Shadowcraft"
MADE = 16 * 5 * 3


class AGameWithGifts(TestCase):
    """The rows staff wrote before: Paths, a few Gifts and checks."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()
        cls.warden_pk = AccountFactory(is_staff=True, is_superuser=True).pk
        for path in (*PATHS, CHOSEN):
            PathFactory(name=path, stage=1)
        for _, substance in STARTER_GIFTS:
            SubstanceFactory(name=substance)
        for damage in (*DAMAGE_BY_SUBSTANCE.values(), "Physical", "Psychic"):
            DamageTypeFactory(name=damage)
        combat, social, mental = (
            CheckCategoryFactory(name=name) for name in ("Combat", "Social", "Mental")
        )
        for name, category in (
            ("Melee Attack", combat),
            ("Ranged Attack", combat),
            ("Physical Defense", combat),
            ("Persuasion", social),
            ("Perception", mental),
            ("Search", mental),
            ("Medicine", mental),
        ):
            CheckTypeFactory(name=name, category=category)
        for outcome in ("Success", "Critical Success"):
            ensure_canonical_check_outcome(outcome)
        for name in ("Buff", "Debuff"):
            ConditionCategoryFactory(name=name)
        for name in ("Bleeding", "Bleeding Wound", STACKING_RAGE):
            ConditionTemplateFactory(name=name)
        ActionTemplateFactory(name="Technique Cast")
        # One old Gift has no substance yet, and another has a name of its own.
        blood = GiftFactory(name="Hemomancy", substance=None)
        for name in ("Pyromancy", "Cryomancy", "Geomancy", "Necromancy"):
            GiftFactory(name=name)
        shadow = GiftFactory(name=SHADOW_GIFT, substance=SubstanceFactory(name="shadow"))
        PathGiftGrantFactory(path=PathFactory(name=PATHS[0]), gift=blood)
        cls.shadow_pk = shadow.pk
        flush_cache()

    def setUp(self) -> None:
        self.client.force_login(AccountFactory._meta.model.objects.get(pk=self.warden_pk))

    def make(self, *groups: str) -> list[str]:
        """Make the new techniques from the default rows page."""
        page = self.client.post(reverse(ROWS_PAGE), {"group": list(groups or GROUPS)}, follow=True)
        return [str(message) for message in page.context["messages"]]


class MakingTheTechniques(AGameWithGifts):
    def test_the_default_rows_give_every_gift_three_techniques_on_each_path(self) -> None:
        # A Gift is found by its substance, and four have none until the first press.
        self.assertIn("Not done", " ".join(self.make()))
        said = self.make()

        self.assertEqual(len(said), 1, said)
        made = Technique.objects.filter(name__startswith="PLACEHOLDER ")
        self.assertEqual(made.count(), MADE)
        self.assertEqual(Gift.objects.exclude(substance=None).count(), 16)
        self.assertTrue(
            made.filter(name="PLACEHOLDER Path of Steel Offense Hemomancy Technique").exists()
        )
        # A Gift staff named keeps its name in its techniques.
        self.assertEqual(made.filter(gift=self.shadow_pk, name__contains=SHADOW_GIFT).count(), 15)
        # Every one can be taken in character creation, and does something.
        self.assertEqual(cg_takeable_techniques().filter(pk__in=made).count(), MADE)
        self.assertFalse([row.name for row in made if technique_is_underspecified(row)])
        for grant in PathGiftGrant.objects.all():
            self.assertEqual(grant.starter_techniques.count(), 3, grant)

    def test_techniques_ticked_without_their_gifts_say_which_group_they_wait_for(self) -> None:
        page = self.client.get(reverse(ROWS_PAGE))
        [techniques] = [g for g in page.context["groups"] if g.name == GROUPS[1]]
        self.assertEqual(techniques.needs, [GROUPS[0]])

        said = " ".join(self.make(GROUPS[1]))

        self.assertIn("needs the gift fire row first", said)

    def test_a_renamed_or_deleted_new_one_is_not_made_again(self) -> None:
        self.make()
        self.make()
        renamed, deleted = Technique.objects.filter(name__startswith="PLACEHOLDER ")[:2]
        renamed.name = "Written by staff"
        renamed.save()
        deleted.delete()

        self.make()

        self.assertEqual(
            Technique.objects.filter(name__startswith="PLACEHOLDER ").count(), MADE - 2
        )


class CastingTheNewTechniques(AGameWithGifts):
    """The Pyromancy ones in a fight, each cast landing as a plain Success."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        create_missing_default_rows(GROUPS)
        done = create_missing_default_rows(GROUPS)
        reasons = {row.blocked_by for row in done.blocked}
        reasons |= {f"{row.label}: {row.reason}" for row in done.refused}
        assert not reasons, reasons
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        room = create_object("typeclasses.rooms.Room", key="Yard", nohome=True)
        self.fight: Fight = make_fight(
            room=room,
            opponents=2,
            pc_health=60,
            pc_max_health=100,
            pc_anima=100,
            scene=SceneFactory(is_active=True),
            opponent_fields={"health": 200, "max_health": 200},
        )
        self.caster = self.fight.participant
        self.foe, self.other_foe = self.fight.opponents
        # A ward works through events, and an event is heard in a room.
        self.caster_od.location = room

    def cast(self, path: str, job: str, **target: object) -> None:
        technique = Technique.objects.get(name=f"PLACEHOLDER {path} {job} Pyromancy Technique")
        action = CombatRoundActionFactory(
            participant=self.caster,
            round_number=CombatRoundAction.objects.count() + 1,
            focused_action=technique,
            focused_category=technique.action_category,
            **target,
        )
        with self.every_roll("Success"):
            resolve_pc_technique(self.caster, action)

    def every_roll(self, outcome: str):
        return force_every_check_outcome(ensure_canonical_check_outcome(outcome))

    def held(self, target: object) -> set[str]:
        rows = ConditionInstance.objects.filter(target=target, resolved_at__isnull=True)
        return set(rows.values_list("condition__name", flat=True))

    def hurt(self, foe: CombatOpponent) -> int:
        return 200 - CombatOpponent.objects.get(pk=foe.pk).health

    def test_offenses_hurt_the_foe(self) -> None:
        for path in ("Path of Steel", "Path of Whispers", "Path of Tomes"):
            with self.subTest(path):
                before = self.hurt(self.foe)
                self.cast(path, "Offense", focused_opponent_target=self.foe)
                self.assertGreater(self.hurt(self.foe), before)
        self.assertIn("Bleeding", self.held(self.foe.objectdb))

    def test_the_blast_around_her_hurts_every_foe_and_mends_her(self) -> None:
        wound = self.wound()

        self.cast(CHOSEN, "Offense", focused_opponent_target=self.foe)

        self.assertGreater(self.hurt(self.foe), 0)
        self.assertGreater(self.hurt(self.other_foe), 0)
        # Up to a quarter of a 40 point wound.
        self.assertGreater(self.mended(wound), 0)
        self.assertLessEqual(self.mended(wound), 10)

    def test_the_voice_leaves_harm_that_lands_over_three_rounds(self) -> None:
        self.cast("Path of the Voice", "Offense", focused_opponent_target=self.foe)

        self.assertEqual(self.hurt(self.foe), 0)
        self.assertEqual(self.held(self.foe.objectdb), {lingering_harm("Fire")})
        ticks = []
        for _ in range(4):
            result = process_round_end(self.foe.objectdb)
            ticks.append([(kind.name, amount) for kind, amount in result.damage_dealt])
        self.assertEqual(ticks, [[("Fire", 2)]] * 3 + [[]])

    def test_defenses_and_buffs_land_on_her(self) -> None:
        for path, job, name in (
            ("Path of Steel", "Defense", STACKING_RAGE),
            ("Path of Whispers", "Defense", HIDDEN),
            ("Path of Whispers", "Utility", SHARP_SENSES),
        ):
            with self.subTest(name):
                self.cast(path, job)
                self.assertIn(name, self.held(self.caster_od))

    def test_a_ward_soaks_a_blow(self) -> None:
        for path, job, name, target in (
            ("Path of Tomes", "Defense", WARD, {}),
            (CHOSEN, "Defense", STRIKING_WARD, {"focused_ally_target": self.caster}),
        ):
            with self.subTest(path):
                self.cast(path, job, **target)
                [ward] = ConditionInstance.objects.filter(
                    target=self.caster_od, condition__name=name
                )
                full = ward.absorb_remaining
                self.assertGreater(full, 0)
                before = self.caster.character_sheet.vitals.health
                apply_damage_to_participant(self.caster, 5, damage_type=None)
                self.assertEqual(self.caster.character_sheet.vitals.health, before)
                ward.delete()

    def test_heals_mend_up_to_half_a_wound(self) -> None:
        for path, target in (
            ("Path of Steel", {}),
            (CHOSEN, {"focused_ally_target": self.caster}),
        ):
            with self.subTest(path):
                wound = self.wound()
                self.cast(path, "Utility", **target)
                self.assertGreater(self.mended(wound), 0)
                self.assertLessEqual(self.mended(wound), 20)
                wound.delete()
        self.assertIn(STRONGER_ATTACKS, self.held(self.caster_od))

    @tag("regression")
    def test_a_charm_hurts_when_it_breaks_and_not_before(self) -> None:
        """Regression for #5965. A Deal Damage consequence did nothing to a foe with no
        character sheet, so a charm that hurts when it breaks hurt nobody."""
        self.cast("Path of the Voice", "Utility", focused_opponent_target=self.foe)
        self.assertEqual(self.held(self.foe.objectdb), {CHARM})
        self.assertEqual(self.hurt(self.foe), 0)

        with self.every_roll("Success"):
            broken = attempt_allegiance_break(
                striker=self.caster.character_sheet, opponent=self.foe, damage_dealt=20
            )

        self.assertTrue(broken.broke)
        self.assertEqual(self.held(self.foe.objectdb), set())
        # A foe's toughness takes a little off the 5.
        self.assertIn(self.hurt(self.foe), range(1, 6))

    @property
    def caster_od(self):
        return self.caster.character_sheet.character

    def wound(self) -> Wound:
        return Wound.objects.create(
            character_sheet=self.caster.character_sheet, kind=WoundKind.MAJOR, damage_taken=40
        )

    def mended(self, wound: Wound) -> int:
        return Wound.objects.get(pk=wound.pk).health_mended_total


class MakingTheStyles(TestCase):
    """A game with an old placeholder style, a Tradition and the vows."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.warden = AccountFactory(is_staff=True, is_superuser=True)
        for stat in ("strength", "agility"):
            StatTraitFactory(name=stat)
        cls.tradition = TraditionFactory(name="The Vigil")
        CombatStyleFactory(name=OLD)
        for vow in SLUGS:
            CovenantRoleFactory(name=vow, slug=f"{vow}-vow")
        cls.other_vow_pk = CovenantRoleFactory(name="A vow of her own").pk

    def setUp(self) -> None:
        self.client.force_login(self.warden)

    def make(self) -> None:
        """Make the starting styles from the default rows page."""
        self.client.post(
            reverse(ROWS_PAGE), {"group": ["Fighting styles", "Small weapon crafting"]}, follow=True
        )

    def vows_of(self, name: str) -> set[str]:
        style = CombatStyle.objects.get(name=f"PLACEHOLDER {name}")
        return set(style.compatible_roles.values_list("name", flat=True))

    def test_each_style_starts_with_its_suggested_vows_and_every_vow_with_no_suggestion(
        self,
    ) -> None:
        self.make()

        own = {"A vow of her own"}
        everyone = {*SLUGS, *own}
        armored = {"warden", "front-line", "lifeward", *own}
        for name, vows in (
            ("small or thrown weapons, evasion", everyone - {"warden"}),
            ("larger one-handed weapon, evasion", everyone - {"fulmination"}),
            ("larger one-handed weapon, mitigation", armored),
            ("weapon and shield, mitigation", armored),
            ("big two-handed weapon, mitigation", armored),
            ("lance, mitigation", armored),
            ("unarmed or claws, evasion", everyone - {"fulmination"}),
            ("light or no armor, mitigation", everyone - {"fulmination"}),
            ("bow or crossbow, evasion", everyone - {"warden", "front-line"}),
            ("fights with magic, barrier", everyone - {"front-line", "ambuscade", "pathfinder"}),
            ("fights with magic, evasion", everyone - {"front-line"}),
        ):
            with self.subTest(name):
                self.assertEqual(self.vows_of(name), vows)

    def test_a_vow_staff_untick_stays_unticked_and_a_later_vow_is_added(self) -> None:
        self.make()
        style = CombatStyle.objects.get(name=NEW)
        style.compatible_roles.remove(self.other_vow_pk)
        CovenantRoleFactory(name="A later vow")

        self.make()

        vows = set(style.compatible_roles.values_list("name", flat=True))
        self.assertNotIn("A vow of her own", vows)
        self.assertIn("A later vow", vows)

    def test_the_default_rows_make_the_eleven_styles_for_every_tradition(self) -> None:
        self.make()

        made = CombatStyle.objects.exclude(name=OLD)
        self.assertEqual(made.count(), 11)
        self.assertTrue(all(style.name.startswith("PLACEHOLDER ") for style in made))
        for style in made:
            self.assertEqual([row.name for row in style.taught_by.all()], ["The Vigil"])

    def test_a_tradition_staff_untick_stays_unticked_and_a_later_one_is_added(self) -> None:
        self.make()
        unticked = CombatStyle.objects.get(name=NEW)
        unticked.taught_by.remove(self.tradition)
        late = TraditionFactory(name="A later Tradition")
        # Until the next press, no style lists it.
        self.assertFalse(late.combat_styles.exists())

        self.make()
        self.make()

        self.assertEqual(set(unticked.taught_by.all()), {late})
        others = CombatStyle.objects.exclude(name__in=[OLD, NEW])
        self.assertEqual(others.count(), 10)
        for style in others:
            self.assertEqual(set(style.taught_by.all()), {self.tradition, late})

    def test_small_weapons_take_an_accent_only_where_one_handed_weapons_do(self) -> None:
        # An accent with no list goes on anything, so a first row would narrow it.
        listed, free = (ModifierTargetFactory(name=name) for name in ("menace", "majesty"))
        AccentArchetypeAllowance.objects.create(
            target=listed, gear_archetype=GearArchetype.MELEE_ONE_HAND
        )

        self.make()

        small = GearArchetype.MELEE_SMALL
        self.assertTrue(
            AccentArchetypeAllowance.objects.filter(target=listed, gear_archetype=small).exists()
        )
        self.assertFalse(AccentArchetypeAllowance.objects.filter(target=free).exists())
