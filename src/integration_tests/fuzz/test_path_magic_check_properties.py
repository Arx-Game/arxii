"""Fuzz: the rules of the magic check that rolls the Path's stat and skill (#5394).

A character's Path names the stat and the magic skill her magic check rolls. Character
creation asks for no Anima Check, writes no anima ritual, and starts the Path's skill at 10.
Each class below holds one rule of that design, quoted in the owner's words from the issue.
Every example builds its characters fresh with factories and uses our own functions: a magic
check is a real cast in a scene (``request_technique_cast``), a new character is a real
``finalize_character``, and nothing of ours is patched.

How a roll is read: ``force_every_check_outcome`` (``world.checks.test_helpers``) pins the
result of every roll and its ``calls`` list keeps what each roll was about to use (the check
type, the terms, a stat override). ``_CastWorld.cast`` returns the cast's own roll from that
list, and ``_CastWorld.points`` makes that same roll again through ``perform_check`` to read
its trait points and its aspect bonus.

The expected numbers are worked out from the values an example draws, never read from the
code. ``setUpTestData`` authors the conversion table as one check point per rating point for
stats and for skills, so a stat at 30 and a skill at 10 are worth 40 trait points.

The shared catalog (traits, styles, the technique, the scene) is written once in
``setUpTestData``; a Hypothesis test's own ``setUp`` runs outside any transaction, so it would
leak rows between examples.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal

from django.forms.models import model_to_dict
from evennia import create_object
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
from rest_framework.test import APIClient

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import AccountFactory
from world.character_creation.constants import (
    CG_MODIFIER_CATEGORY,
    MAGIC_TRAINING_POINTS_TARGET,
)
from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import (
    DEFAULT_STATS,
    FinalizationTestMixin,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import (
    CheckTypeAspectFactory,
    CheckTypeFactory,
    CheckTypeTraitFactory,
)
from world.checks.models import CheckTypeAspect, CheckTypeTrait
from world.checks.services import perform_check
from world.checks.test_helpers import (
    CheckCall,
    force_every_check_outcome,
    make_player_character,
)
from world.checks.types import CheckResult
from world.classes.admin import PathAdminForm
from world.classes.factories import (
    AspectFactory,
    CharacterClassLevelFactory,
    PathAspectFactory,
    PathFactory,
)
from world.classes.models import Path, PathStage
from world.combat.stat_mapping import WEAPON_ARCHETYPE_STAT_MAP, weapon_stat_override
from world.covenants.perks.constants import Situation
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.models import EquippedItem
from world.magic.constants import GainSource, KindlingActKind
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    GiftFactory,
    KindledDeedAwardFactory,
    KindledStrengthTierFactory,
    KindlingSituationFactory,
    PathGiftGrantFactory,
    ResonanceFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
    ensure_conversion_pairs,
)
from world.magic.models import (
    CharacterRitualKnowledge,
    RecordedAct,
    ResonanceGrant,
    Ritual,
    RitualCheckConfig,
    Technique,
)
from world.magic.seeds_cast import get_magic_check_type
from world.magic.services.anima import change_anima_check, provision_player_anima_ritual
from world.magic.services.gain import get_resonance_gain_config
from world.magic.services.kindling import award_kindled_deeds
from world.magic.services.magic_skills import resolve_cast_check
from world.magic.services.marking import recorded_act_stat
from world.magic.services.teaching_fit import get_teaching_config
from world.magic.specialization.services import provision_latent_gift_thread
from world.magic.types.kindling import KindlingAct
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.missions.factories import (
    MissionInstanceFactory,
    MissionOptionFactory,
    MissionThemeFactory,
)
from world.progression.factories import CharacterPathHistoryFactory
from world.scenes.cast_services import request_technique_cast
from world.scenes.factories import SceneFactory
from world.skills.factories import MagicSkillFactory, SkillFactory, SkillPointBudgetFactory
from world.traits.constants import TraitType
from world.traits.factories import (
    CharacterTraitValueFactory,
    CheckSystemSetupFactory,
    StatTraitFactory,
    ensure_level_ladder,
)
from world.traits.models import CharacterTraitValue, CheckOutcome, PointConversionRange, Trait
from world.vitals.models import CharacterVitals

# The stats a Path may name here. The first five are the starting Paths' stats in the
# owner's ruling; strength and agility are the two a mapped weapon rolls.
STAT_NAMES = ("stamina", "composure", "charm", "intellect", "stability", "strength", "agility")
# The magic skills: two Paths' own, and one a technique names for itself.
PATH_SKILLS = ("Manifestation", "Fascination")
OWN_SKILL = "Evocation"
# The ordinary skills an anima ritual may be made with (a ritual never takes a Magic skill).
RITUAL_SKILLS = ("Ritualism", "Persuasion")
ALL_TRAIT_NAMES = (*STAT_NAMES, *PATH_SKILLS, OWN_SKILL, *RITUAL_SKILLS)
# The weapon kinds the game maps to a stat (``OTHER`` maps to none).
MAPPED_WEAPONS = tuple(
    archetype for archetype, stat in WEAPON_ARCHETYPE_STAT_MAP.items() if stat is not None
)

# A rating for every trait in the catalog: 0 (no row) to 60.
trait_values = st.fixed_dictionaries({name: st.integers(0, 60) for name in ALL_TRAIT_NAMES})


def _one_point_per_rating_point() -> None:
    """Author the conversion table: a stat or a skill is worth its rating in check points."""
    for trait_type in (TraitType.STAT, TraitType.SKILL):
        PointConversionRange.objects.get_or_create(
            trait_type=trait_type,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )


class _CastWorld:
    """The shared builder for the cast properties (a mixin for the test classes).

    The catalog is written once: seven stats, the magic skills, a casting style for each Path
    skill, a technique with no skill of its own and one that names Evocation, and a scene to
    cast in. Each example builds its own Path and caster.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        _one_point_per_rating_point()
        CheckSystemSetupFactory.create()
        # Widths for the aspect term: without a ladder no aspect could ever count.
        ensure_level_ladder()
        cls.success = CheckOutcome.objects.get(name="Success")
        cls.traits: dict[str, Trait] = {name: StatTraitFactory(name=name) for name in STAT_NAMES}
        for name in (*PATH_SKILLS, OWN_SKILL):
            cls.traits[name] = MagicSkillFactory(name=name)
        for name in RITUAL_SKILLS:
            cls.traits[name] = SkillFactory(name=name)
        cls.styles = {
            name: TechniqueStyleFactory(name=f"{name} style", skill=cls.traits[name])
            for name in PATH_SKILLS
        }
        _celestial, primal, _abyssal = ensure_conversion_pairs()
        cls.warmth = ResonanceFactory(name="Warmth", affinity=primal)
        cls.gift = GiftFactory()
        cls.template = ActionTemplateFactory()
        cls.technique = cls._technique()
        cls.own_skill_technique = cls._technique(skill=cls.traits[OWN_SKILL])
        room = create_object("typeclasses.rooms.Room", key="The Lantern", nohome=True)
        cls.scene = SceneFactory(room=room)
        # Made here so the one shared row outlives every example.
        cls.magic_check = get_magic_check_type()

    @classmethod
    def _technique(cls, **fields: object) -> Technique:
        """A harmless technique of the shared Gift that a caster works on herself."""
        return TechniqueFactory(
            gift=cls.gift,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=cls.template,
            **fields,
        )

    # -- the people -------------------------------------------------------------------

    def path(self, stats: Sequence[str], skill: str | None = "Manifestation", **fields) -> Path:
        """A Path whose magic check rolls ``stats`` (added in the order given) and ``skill``."""
        path = PathFactory(style=self.styles[skill] if skill else None, **fields)
        for name in stats:
            path.stats.add(self.traits[name])
        # cached_stats is remembered on the identity-mapped row.
        path.__dict__.pop("cached_stats", None)
        return path

    def caster(self, path: Path | None, values: Mapping[str, int]) -> CharacterSheet:
        """A player character on ``path`` who holds both techniques and the ratings in
        ``values`` (a trait at 0 gets no row)."""
        sheet = make_player_character(CharacterSheetFactory())
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        CharacterAuraFactory(character=sheet, celestial="0", primal="100", abyssal="0")
        CharacterResonanceFactory(character_sheet=sheet, resonance=self.warmth, balance=10)
        provision_latent_gift_thread(sheet, self.gift, resonances=[self.warmth])
        for technique in (self.technique, self.own_skill_technique):
            CharacterTechniqueFactory(character=sheet, technique=technique)
        if path is not None:
            CharacterPathHistoryFactory(character=sheet, path=path)
        for name, value in values.items():
            if value:
                CharacterTraitValueFactory(character=sheet, trait=self.traits[name], value=value)
        return sheet

    def ritual(self, sheet: CharacterSheet, stat: str, skill: str) -> Ritual:
        """Her anima ritual, made with ``stat`` and ``skill`` by the service that writes one."""
        account = sheet.roster_entry.current_tenure.player_data.account
        ritual = provision_player_anima_ritual(
            account,
            sheet,
            sheet.roster_entry,
            ritual_name=f"Rite of {sheet.pk}",
            stat=self.traits[stat],
            skill=self.traits[skill],
        )
        assert ritual is not None
        return ritual

    # -- the roll ---------------------------------------------------------------------

    def cast(self, sheet: CharacterSheet, technique: Technique | None = None) -> CheckCall:
        """She casts on herself in the scene; the cast's own roll, as it was about to be made."""
        with force_every_check_outcome(self.success) as capture:
            cast = request_technique_cast(
                scene=self.scene,
                initiator_persona=sheet.primary_persona,
                technique=technique or self.technique,
            )
        self.assertIsNotNone(cast.result, "the cast did not resolve")
        # A cast rolls the shared Magic Check or, for a caster with no Path, its template's.
        own = [
            call
            for call in capture.calls
            if call.check_type in (self.magic_check, self.template.check_type)
        ]
        self.assertEqual(len(own), 1, "a cast makes exactly one roll of its own")
        return own[0]

    def points(self, sheet: CharacterSheet, call: CheckCall) -> CheckResult:
        """The roll ``call`` describes, made again for ``sheet``, to read its points."""
        with force_every_check_outcome(self.success):
            return perform_check(
                sheet.character,
                call.check_type,
                extra_traits=call.extra_traits,
                stat_override=call.stat_override,
            )

    def term_names(self, call: CheckCall) -> list[str]:
        """The names of the terms a roll added, in order; every one must count in full."""
        for term in call.extra_traits:
            self.assertEqual(term.weight, Decimal("1.00"), f"{term.trait.name} is not in full")
        return [term.trait.name for term in call.extra_traits]


class TheMagicCheckRollsThePathsStatAndSkill(_CastWorld, HypothesisTestCase):
    """A magic check is the Path's stat plus the Path's magic skill, and nothing else."""

    @settings(max_examples=25, deadline=None)
    @given(
        path_stat=st.sampled_from(STAT_NAMES),
        values=trait_values,
        ritual=st.one_of(
            st.none(), st.tuples(st.sampled_from(STAT_NAMES), st.sampled_from(RITUAL_SKILLS))
        ),
    )
    def test_the_roll_is_the_path_stat_plus_the_path_skill_and_no_other_trait_moves_it(
        self, path_stat: str, values: dict[str, int], ritual: tuple[str, str] | None
    ) -> None:
        """Owner: "Now we plan for every technique to use one of those magic skills, and then
        a stat also specific to the path for a magic check".

        Given a Path whose stat is any one of seven and whose skill is Manifestation, any
        rating from 0 to 60 in every stat and skill, and either no anima ritual or one made
        with any stat and an ordinary skill: her cast rolls the shared Magic Check, the terms
        it adds are Manifestation and the Path's stat, each in full, and its trait points are
        exactly her rating in the Path's stat plus her rating in Manifestation. No other
        trait she holds, the ritual's stat and skill included, is in that number.
        """
        sheet = self.caster(self.path([path_stat]), values)
        if ritual is not None:
            self.ritual(sheet, *ritual)

        call = self.cast(sheet)

        self.assertEqual(call.check_type, self.magic_check)
        self.assertIsNone(call.stat_override)
        self.assertEqual(self.term_names(call), ["Manifestation", path_stat])
        self.assertEqual(
            self.points(sheet, call).trait_points, values[path_stat] + values["Manifestation"]
        )


class EachPathRollsItsOwn(_CastWorld, HypothesisTestCase):
    """Two characters alike in every rating roll differently when their Paths differ."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.steel = PathFactory(
            name="Path of Steel",
            style=cls.styles["Manifestation"],
            stats=[cls.traits["stamina"]],
        )
        cls.voice = PathFactory(
            name="Path of the Voice",
            style=cls.styles["Fascination"],
            stats=[cls.traits["charm"]],
        )

    @settings(max_examples=20, deadline=None)
    @given(values=trait_values)
    def test_steel_rolls_stamina_and_manifestation_and_voice_rolls_charm_and_fascination(
        self, values: dict[str, int]
    ) -> None:
        """Owner: "someone in CG would pick Path of Steel which has stamina as the path's
        stat, and manifestation as its skill."

        Given the Path of Steel (Stamina, Manifestation) and the Path of the Voice (Charm,
        Fascination, as the owner ruled them), and two characters with the same rating in
        every stat and skill, one on each Path, casting the same technique: the one on Steel
        rolls Manifestation and Stamina for her Stamina plus her Manifestation, and the one on
        the Voice rolls Fascination and Charm for her Charm plus her Fascination.
        """
        for path, stat, skill in (
            (self.steel, "stamina", "Manifestation"),
            (self.voice, "charm", "Fascination"),
        ):
            sheet = self.caster(path, values)

            call = self.cast(sheet)

            self.assertEqual(call.check_type, self.magic_check)
            self.assertEqual(self.term_names(call), [skill, stat])
            self.assertEqual(self.points(sheet, call).trait_points, values[stat] + values[skill])


class APathHoldsAsManyStatsAsItsStage(_CastWorld, HypothesisTestCase):
    """A Path gains a stat at each stage; every stat it holds counts in full."""

    @settings(max_examples=25, deadline=None)
    @given(order=st.permutations(STAT_NAMES[:6]), count=st.integers(1, 6), values=trait_values)
    def test_each_of_n_path_stats_counts_in_full_whatever_order_they_were_set_in(
        self, order: list[str], count: int, values: dict[str, int]
    ) -> None:
        """Owner: "Level 1-2 paths have 1 stat ... Level 21 paths gain one, so 6".

        Given a Path at stage n (1 to 6) holding n stats, set in any order, and any rating in
        each: her cast adds Manifestation and all n stats, each in full, and its trait points
        are her Manifestation plus the sum of her ratings in the n stats. The sum does not
        depend on the order the stats were set in.
        """
        chosen = order[:count]
        sheet = self.caster(self.path(chosen, stage=count), values)

        call = self.cast(sheet)

        names = self.term_names(call)
        self.assertEqual(names[0], "Manifestation")
        self.assertCountEqual(names[1:], chosen)
        self.assertEqual(
            self.points(sheet, call).trait_points,
            values["Manifestation"] + sum(values[name] for name in chosen),
        )

    @settings(max_examples=42, deadline=None)
    @given(stage=st.sampled_from(PathStage.values), count=st.integers(0, 6))
    def test_the_path_admin_form_refuses_more_stats_than_the_stage_number(
        self, stage: int, count: int
    ) -> None:
        """Owner: "Level 1-2 paths have 1 stat ... Level 21 paths gain one, so 6".

        Given a Path at any of the six stages (numbered 1 to 6) and staff choosing 0 to 6
        stats for it on the Path admin form: the form refuses the stats exactly when there
        are more of them than the stage number, and otherwise accepts the whole form. Fewer
        stats than the stage number, none included, is accepted: the stat is not set yet.
        """
        path = self.path([], stage=stage)
        chosen = [self.traits[name].pk for name in STAT_NAMES[:count]]
        data = {
            name: value
            for name, value in model_to_dict(path).items()
            if value is not None and name != "stats"
        }

        form = PathAdminForm(data={**data, "stats": chosen}, instance=path)

        if count > stage:
            self.assertFalse(form.is_valid())
            self.assertIn("stats", form.errors)
        else:
            self.assertTrue(form.is_valid(), form.errors)


class TheAnimaCheckNoLongerFeedsAMagicCheck(_CastWorld, HypothesisTestCase):
    """An anima ritual's statistic and skill are the ritual's own roll and no cast's."""

    @settings(max_examples=20, deadline=None)
    @given(
        path_stat=st.sampled_from(STAT_NAMES),
        values=trait_values,
        made_with=st.sampled_from(STAT_NAMES),
        changed_to=st.sampled_from(STAT_NAMES),
    )
    def test_editing_a_rituals_statistic_and_skill_never_changes_a_magic_check(
        self, path_stat: str, values: dict[str, int], made_with: str, changed_to: str
    ) -> None:
        """Owner: "the anima check that is in CG is dated and is no longer used. That is part
        of an earlier design we have abandoned, where we were having players define a single
        magic check using a stat+skill combination they would choose".

        Given a character on a Path with any stat, an anima ritual made with any stat and
        Ritualism, and any ratings: her cast rolls the Magic Check for her Path's stat plus
        Manifestation. After the ritual is changed to any stat and Persuasion, the ritual's
        own check type weighs the new pair, and her next cast rolls the same check type, the
        same terms and the same trait points as before.
        """
        sheet = self.caster(self.path([path_stat]), values)
        ritual = self.ritual(sheet, made_with, "Ritualism")
        expected = values[path_stat] + values["Manifestation"]

        before = self.cast(sheet)
        self.assertEqual(self.points(sheet, before).trait_points, expected)

        config = RitualCheckConfig.objects.get(ritual=ritual)
        change_anima_check(config, stat=self.traits[changed_to], skill=self.traits["Persuasion"])

        ritual_rolls = set(
            CheckTypeTrait.objects.filter(check_type=config.check_type).values_list(
                "trait__name", flat=True
            )
        )
        self.assertEqual(ritual_rolls, {changed_to, "Persuasion"})
        after = self.cast(sheet)
        self.assertEqual(after.check_type, self.magic_check)
        self.assertNotEqual(after.check_type, config.check_type)
        self.assertEqual(self.term_names(after), self.term_names(before))
        self.assertEqual(self.points(sheet, after).trait_points, expected)


class AgreedInferences(_CastWorld, HypothesisTestCase):
    """The four rules the agent inferred and the owner agreed to on 2026-12-02."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # The bonus resonance check: one stat of its own, which an act's own stat replaces.
        cls.bonus_check = CheckTypeFactory(name="Resonance bonus")
        CheckTypeTraitFactory(
            check_type=cls.bonus_check, trait=StatTraitFactory(name="willpower"), weight=Decimal(1)
        )
        get_resonance_gain_config()
        KindledDeedAwardFactory(outcome_tier=cls.success, amount=5)
        KindledStrengthTierFactory(rank=1, min_severity=1, earn_percent=100)

    @settings(max_examples=20, deadline=None)
    @given(values=trait_values)
    def test_a_path_with_no_stat_rolls_without_one(self, values: dict[str, int]) -> None:
        """Agreed inference: "until staff set it a cast on that Path rolls without it."

        Given a Path whose stat staff have not set, and any ratings: her cast still rolls the
        shared Magic Check, the only term it adds is Manifestation, and its trait points are
        exactly her Manifestation, whatever her stats are.
        """
        sheet = self.caster(self.path([]), values)

        call = self.cast(sheet)

        self.assertEqual(call.check_type, self.magic_check)
        self.assertEqual(self.term_names(call), ["Manifestation"])
        self.assertEqual(self.points(sheet, call).trait_points, values["Manifestation"])

    @settings(max_examples=20, deadline=None)
    @given(path_stat=st.sampled_from(STAT_NAMES), values=trait_values)
    def test_a_techniques_own_skill_is_rolled_in_place_of_the_paths(
        self, path_stat: str, values: dict[str, int]
    ) -> None:
        """Agreed inference: "Everything else about a cast stays as built, including a
        technique that names its own skill."

        Given a Path with any stat whose skill is Manifestation, and a technique that names
        Evocation as its own skill: her cast of it adds Evocation and the Path's stat, and its
        trait points are her Evocation plus her rating in the Path's stat. Her Manifestation
        is not in that number.
        """
        sheet = self.caster(self.path([path_stat]), values)

        call = self.cast(sheet, self.own_skill_technique)

        self.assertEqual(call.check_type, self.magic_check)
        self.assertEqual(self.term_names(call), [OWN_SKILL, path_stat])
        self.assertEqual(
            self.points(sheet, call).trait_points, values[OWN_SKILL] + values[path_stat]
        )

    @settings(max_examples=25, deadline=None)
    @given(
        path_stat=st.sampled_from(STAT_NAMES),
        weapon=st.sampled_from(MAPPED_WEAPONS),
        values=trait_values,
    )
    def test_a_mapped_weapon_rolls_its_stat_in_place_of_the_one_path_stat(
        self, path_stat: str, weapon: str, values: dict[str, int]
    ) -> None:
        """Agreed inference: "Everything else about a cast stays as built", which includes
        the weapon's stat: a two-handed, thrown or lance weapon rolls Strength and a
        one-handed or ranged weapon rolls Agility, in place of the roll's one stat.

        Given a Path with one stat, a wielded weapon of any mapped kind, and any ratings: the
        magic check rolled with the weapon's stat, the way a fight rolls a technique, has
        trait points of her rating in the weapon's stat plus her Manifestation. Her rating in
        the Path's stat is not in that number unless it is the weapon's stat.
        """
        weapon_stat = "strength" if weapon in _STRENGTH_WEAPONS else "agility"
        sheet = self.caster(self.path([path_stat]), values)
        template = ItemTemplateFactory(
            gear_archetype=weapon,
            base_weapon_damage=5,
            item_level=1,
            max_durability=30,
            weapon_class=None,
        )
        EquippedItem.objects.create(
            character=sheet,
            item_instance=ItemInstanceFactory(template=template, durability=30),
            body_region=BodyRegion.RIGHT_HAND,
            equipment_layer=EquipmentLayer.BASE,
        )
        sheet.character.equipped_items.invalidate()
        override = weapon_stat_override(sheet.character)
        self.assertEqual(override, weapon_stat)

        cast_check = resolve_cast_check(sheet.character, self.technique)
        with force_every_check_outcome(self.success):
            roll = perform_check(
                sheet.character,
                cast_check.check_type,
                extra_traits=cast_check.extra_traits,
                stat_override=override,
            )

        self.assertEqual(roll.check_type, self.magic_check)
        self.assertEqual(roll.trait_points, values[weapon_stat] + values["Manifestation"])

    @settings(max_examples=15, deadline=None)
    @given(path_stat=st.sampled_from(STAT_NAMES), values=trait_values)
    def test_the_bonus_resonance_check_after_a_magic_check_borrows_the_path_stat(
        self, path_stat: str, values: dict[str, int]
    ) -> None:
        """Agreed inference: "Everything else about a cast stays as built", which includes
        the bonus resonance check borrowing "the stat of the act's own roll" (ADR-5308). A
        magic check's own stat is its Path's.

        Given a Path with one stat and a bonus resonance check whose own stat is Willpower:
        her cast is written down as an act that keeps the Path's stat, which is the stat a
        later mark of that act borrows. An authored deed done with that same roll pays at once
        and its one bonus check is rolled with the Path's stat in place of Willpower.
        """
        config = get_resonance_gain_config()
        config.bonus_check_type = self.bonus_check
        config.save()
        sheet = self.caster(self.path([path_stat]), values)

        call = self.cast(sheet)

        act = RecordedAct.objects.get(character_sheet=sheet)
        self.assertEqual(act.check_type, self.magic_check)
        self.assertEqual(act.stat, self.traits[path_stat])
        self.assertEqual(recorded_act_stat(act), self.traits[path_stat])

        theme = MissionThemeFactory()
        option = MissionOptionFactory()
        option.themes.add(theme)
        KindlingSituationFactory(
            resonance=self.warmth,
            situation=Situation.MISSION_THEME,
            mission_theme=theme,
            strength=1,
        )
        with force_every_check_outcome(self.success) as capture:
            grants = award_kindled_deeds(
                sheet,
                act=KindlingAct(
                    kind=KindlingActKind.MISSION_OPTION,
                    mission_option=option,
                    label="Held the gate",
                    check_type=call.check_type,
                    extra_traits=call.extra_traits,
                ),
                outcome=self.success,
                mission=MissionInstanceFactory(),
            )

        self.assertEqual([grant.source for grant in grants], [GainSource.KINDLED_DEED])
        self.assertEqual(ResonanceGrant.objects.filter(character_sheet=sheet).count(), 1)
        bonus_rolls = [call for call in capture.calls if call.check_type == self.bonus_check]
        self.assertEqual([roll.stat_override for roll in bonus_rolls], [path_stat])


# The weapon kinds the game maps to Strength; the other mapped kinds roll Agility.
_STRENGTH_WEAPONS = (GearArchetype.MELEE_TWO_HAND, GearArchetype.THROWN, GearArchetype.LANCE)


class NoAspectCountsYet(_CastWorld, HypothesisTestCase):
    """The magic check counts no aspect, whatever aspects the Path has."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.aspects = [AspectFactory(name="Warfare"), AspectFactory(name="Arcana")]
        # A check that does list the Path's aspects, to show they would count on one.
        cls.listing_check = CheckTypeFactory(name="A check that lists both aspects")
        for aspect in cls.aspects:
            CheckTypeAspectFactory(check_type=cls.listing_check, aspect=aspect)

    @settings(max_examples=20, deadline=None)
    @given(
        path_stat=st.sampled_from(STAT_NAMES),
        weights=st.tuples(st.integers(1, 3), st.integers(1, 3)),
        level=st.integers(1, 10),
        values=trait_values,
    )
    def test_the_magic_checks_aspect_bonus_is_zero_whatever_the_paths_aspects_are(
        self, path_stat: str, weights: tuple[int, int], level: int, values: dict[str, int]
    ) -> None:
        """Owner, 2026-12-02: "let's not have any of the magic skills sit under these aspects
        yet, I'd have to think about it".

        Given a Path with two aspects at any weights from 1 to 3 (the starting Paths carry 2
        and 1), a character at any level from 1 to 10 and any ratings: her cast's aspect bonus
        is 0 and the shared Magic Check lists no aspect. The same character rolling a check
        that lists both aspects does get an aspect bonus, so the Path's aspects are real.
        """
        path = self.path([path_stat])
        for aspect, weight in zip(self.aspects, weights, strict=True):
            PathAspectFactory(character_path=path, aspect=aspect, weight=weight)
        sheet = self.caster(path, values)
        CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)

        call = self.cast(sheet)

        self.assertEqual(call.check_type, self.magic_check)
        self.assertFalse(CheckTypeAspect.objects.filter(check_type=self.magic_check).exists())
        self.assertEqual(self.points(sheet, call).aspect_bonus, 0)
        with force_every_check_outcome(self.success):
            listed = perform_check(sheet.character, self.listing_check)
        self.assertGreater(listed.aspect_bonus, 0)


# The stats a new character places, and a spread of the creation budget (350) around any
# value of one of them: the others start at 30 and move by 10 until the total is 350.
CREATION_STATS = tuple(DEFAULT_STATS)
# What the two offered Magic skills can take from the training pool: the Path's skill starts
# at 10 of a possible 30, so it takes 20; the other takes 30.
PATH_SKILL_SPENDS = (0, 10, 20)
OTHER_SKILL_SPENDS = (0, 10, 20, 30)


def creation_spread(path_stat: str, value: int) -> dict[str, int]:
    """Twelve stats from 10 to 50 that add up to 350, with ``path_stat`` at ``value``."""
    stats = dict.fromkeys(CREATION_STATS, 30)
    stats[path_stat] = value
    others = [name for name in CREATION_STATS if name != path_stat]
    owed = 350 - sum(stats.values())
    step = 10 if owed > 0 else -10
    for name in others[: abs(owed) // 10]:
        stats[name] += step
    assert sum(stats.values()) == 350
    return stats


class _CreationWorld(FinalizationTestMixin):
    """The shared builder for the creation properties (a mixin for the test classes).

    One Beginning, Tradition and Gift a draft can finish with, two Magic skills a draft is
    offered (Manifestation, which is the Path's, and Divination), and a training card for
    each pool size from 10 to 50. Each example builds its own Path and draft.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls._setup_finalization_base(cls, prefix="Path Check", height_min=900, height_max=1000)
        cls.account = AccountFactory()
        SkillPointBudgetFactory(pk=1)
        cls.manifestation = MagicSkillFactory(name="Manifestation")
        cls.divination = MagicSkillFactory(name="Divination")
        cls.style = TechniqueStyleFactory(name="Manifestation style", skill=cls.manifestation)
        pool_target = ModifierTargetFactory(
            name=MAGIC_TRAINING_POINTS_TARGET,
            category=ModifierCategoryFactory(name=CG_MODIFIER_CATEGORY),
        )
        cls.training = {}
        for points in (10, 20, 30, 40, 50):
            card = DistinctionFactory(name=f"Schooling worth {points}")
            DistinctionEffectFactory(distinction=card, target=pool_target, value_per_rank=points)
            cls.training[points] = card
        # The Tradition's fit bonuses are staff numbers; at 0 the pool is the card's alone.
        teaching = get_teaching_config()
        teaching.gift_fit_training_bonus = 0
        teaching.affinity_fit_training_bonus = 0
        teaching.save()

    def new_path(self, stat: Trait | None) -> Path:
        """A starting Path whose skill is Manifestation and whose stat is ``stat``."""
        path = PathFactory(
            stage=PathStage.PROSPECT, style=self.style, stats=[stat] if stat is not None else []
        )
        PathGiftGrantFactory(path=path, gift=self.gift).starter_techniques.set([self.technique])
        return path

    def finalized(
        self,
        path: Path,
        *,
        stats: Mapping[str, int] = DEFAULT_STATS,
        path_skill_spend: int = 0,
        other_skill_spend: int = 0,
    ) -> CharacterSheet:
        """A draft on ``path`` that spends its training pool as given, made into a character."""
        self._flush_common_caches()
        draft = self._create_base_draft(stats=dict(stats))
        draft.selected_path = path
        pool = path_skill_spend + other_skill_spend
        if pool:
            card = self.training[pool]
            draft.draft_data["distinctions"] = [
                {
                    "distinction_id": card.pk,
                    "distinction_name": card.name,
                    "distinction_slug": card.slug,
                    "category_slug": card.category.slug,
                    "rank": 1,
                    "cost": 0,
                    "notes": "",
                }
            ]
        spent = {self.manifestation.pk: path_skill_spend, self.divination.pk: other_skill_spend}
        draft.draft_data["magic_skills"] = {
            str(skill_id): points for skill_id, points in spent.items() if points
        }
        draft.save()
        return finalize_character(draft, add_to_roster=True).sheet_data

    @staticmethod
    def rating(sheet: CharacterSheet, trait: Trait) -> int | None:
        """Her stored rating in ``trait``, or None when she has no row for it."""
        return (
            CharacterTraitValue.objects.filter(character=sheet, trait=trait)
            .values_list("value", flat=True)
            .first()
        )


class ThePathSkillStartsAtTen(_CreationWorld, HypothesisTestCase):
    """A new character holds her Path's skill at 10 plus what her training put on it."""

    @settings(max_examples=12, deadline=None)
    @given(
        path_skill_spend=st.sampled_from(PATH_SKILL_SPENDS),
        other_skill_spend=st.sampled_from(OTHER_SKILL_SPENDS),
    )
    def test_the_finalized_rating_is_ten_plus_what_the_pool_spent_on_it(
        self, path_skill_spend: int, other_skill_spend: int
    ) -> None:
        """Owner: "The Path skill starts at 10, they can raise it higher if they wish."

        Given a draft whose Path's skill is Manifestation, with a training pool of 0 to 50
        spent in any split between Manifestation (0, 10 or 20) and Divination (0 to 30): the
        new character's Manifestation is exactly 10 plus the points spent on it, so exactly 10
        with an empty pool, and her Divination is exactly the points spent on it, with no
        rating at all when none were.
        """
        stamina = Trait.objects.get(name="stamina")
        sheet = self.finalized(
            self.new_path(stamina),
            path_skill_spend=path_skill_spend,
            other_skill_spend=other_skill_spend,
        )

        self.assertEqual(self.rating(sheet, self.manifestation), 10 + path_skill_spend)
        self.assertEqual(self.rating(sheet, self.divination), other_skill_spend or None)


class ThePathCardShowsTheStatWithNoMinimum(_CreationWorld, HypothesisTestCase):
    """The Path card names the Path's stat, and a new character may hold it at any value."""

    @settings(max_examples=12, deadline=None)
    @given(path_stat=st.sampled_from(CREATION_STATS), value=st.sampled_from((10, 20, 30, 40, 50)))
    def test_any_value_of_the_paths_stat_finalizes_and_the_card_lists_the_stat(
        self, path_stat: str, value: int
    ) -> None:
        """Owner: "The Path's stat should show on the Path card, with no minimum."

        Given a starting Path whose stat is any of the twelve, and a draft that places the
        creation budget with that stat at any value a stat can take (10 to 50, the lowest
        included): the Path card the player reads lists that one stat by name beside the
        Path's skill, Manifestation, and the draft becomes a character holding the stat at the
        value she placed.
        """
        stat = Trait.objects.get(name=path_stat)
        path = self.new_path(stat)

        client = APIClient()
        client.force_authenticate(user=self.account)
        listed = client.get("/api/character-creation/paths/")
        self.assertEqual(listed.status_code, 200, listed.content)
        card = next(row for row in listed.json() if row["id"] == path.pk)
        self.assertEqual(card["stats"], [{"id": stat.pk, "name": path_stat}])
        self.assertEqual(card["skill"], {"id": self.manifestation.pk, "name": "Manifestation"})

        sheet = self.finalized(path, stats=creation_spread(path_stat, value))

        self.assertEqual(self.rating(sheet, stat), value)


class CreationWritesNoAnimaRitual(_CreationWorld, HypothesisTestCase):
    """Character creation asks for no Anima Check and makes no anima ritual."""

    @settings(max_examples=12, deadline=None)
    @given(
        has_stat=st.booleans(),
        path_skill_spend=st.sampled_from(PATH_SKILL_SPENDS),
        other_skill_spend=st.sampled_from(OTHER_SKILL_SPENDS),
    )
    def test_finalize_writes_no_ritual_and_no_ritual_check_config(
        self, has_stat: bool, path_skill_spend: int, other_skill_spend: int
    ) -> None:
        """Owner: "the anima check that is in CG is dated and is no longer used." and "We
        should probably have anima ritual defined by a player post CG, as part of the
        onboarding process and introduction to magic, so we remove it from CG".

        Given a draft that names no Anima Check stat, skill or ritual name, on a Path with or
        without a stat and with any training spent: it becomes a character, and afterwards
        there are exactly as many ``Ritual`` and ``RitualCheckConfig`` rows as before and she
        knows no ritual.
        """
        rituals, configs = Ritual.objects.count(), RitualCheckConfig.objects.count()
        path = self.new_path(Trait.objects.get(name="stamina") if has_stat else None)

        sheet = self.finalized(
            path, path_skill_spend=path_skill_spend, other_skill_spend=other_skill_spend
        )

        self.assertEqual(Ritual.objects.count(), rituals)
        self.assertEqual(RitualCheckConfig.objects.count(), configs)
        self.assertFalse(
            CharacterRitualKnowledge.objects.filter(roster_entry=sheet.roster_entry).exists()
        )
