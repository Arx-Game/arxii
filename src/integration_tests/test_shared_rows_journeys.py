"""Journeys for #5789: two rows on a page that share a tag, a gender or a room both show it.

The game keeps one shared copy of each database row. A page that loaded a many-to-many list
for several rows at once used to give a shared entry to one of them, twice, and the other
showed nothing. Each case here gives two rows the same entry and reads both through the page or
the command a player or staff member uses.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

from django.db import transaction
from django.test import tag
from django.urls import reverse
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import ObjectDBFactory
from flows.consts import FlowActionChoices
from flows.factories import (
    FlowDefinitionFactory,
    FlowStepDefinitionFactory,
    TriggerDefinitionFactory,
)
from integration_tests.test_lists_stay_fresh_journeys import FreshListCase, face
from world.achievements.factories import CharacterAchievementFactory, DiscoveryFactory
from world.areas.factories import AreaFactory
from world.buildings.models import (
    BuildingPermitDetails,
    PolishCategory,
    ProjectTemplate,
    TierThreshold,
)
from world.buildings.seeds import ensure_building_permit_template, ensure_house_kind
from world.character_creation.factories import (
    BeginningsFactory,
    CharacterDraftFactory,
    OriginTemplateFactory,
)
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome, seed_doubling_ladder
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory, PathFactory
from world.combat.factories import (
    CombatOpponentActionFactory,
    CombatPullFactory,
    CombatPullResolvedEffectFactory,
    ThreatPoolEntryFactory,
)
from world.combat.models import CombatEncounter, CombatParticipant, CombatPullThread
from world.combat.pull_helpers import round_pull_bonus
from world.combat.services.rounds.resolution import resolve_round
from world.combat.test_helpers import Fight, make_fight, seed_damage_levels
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.distinctions.factories import DistinctionFactory, DistinctionTagFactory
from world.forms.factories import (
    AlternateSelfFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
    SpeciesFormTraitFactory,
)
from world.items.factories import ItemInstanceFactory
from world.locations.constants import StatKey
from world.magic.constants import EffectKind, RestrictionKind
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterGiftFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    PathGiftGrantFactory,
    ResonanceFactory,
    RestrictionFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    ThreadFactory,
    TraditionFactory,
    seed_primum_tuning,
)
from world.mechanics.factories import (
    ChallengeCategoryFactory,
    CharacterModifierFactory,
    PropertyFactory,
)
from world.missions.constants import (
    ConflictMode,
    GiverKind,
    JointCombine,
    NodeLocationMode,
    OptionKind,
)
from world.missions.factories import (
    MissionAssistPatternFactory,
    MissionCategoryFactory,
    MissionGiverFactory,
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionInstance, MissionOption, MissionRenownAward
from world.missions.services.run import staff_assign_mission
from world.npc_services.constants import DrawMode, OfferKind
from world.npc_services.factories import (
    NPCRoleFactory,
    NPCServiceOfferFactory,
    PermitOfferDetailsFactory,
)
from world.projects.constants import ProjectKind
from world.relationships.factories import RelationshipConditionFactory
from world.relationships.services import get_or_create_side, relationship_gated_contributions
from world.roster.factories import (
    FamilyFactory,
    KinSlotPoolFactory,
    KinspersonFactory,
    RosterTenureFactory,
)
from world.scenes.factories import SceneFactory
from world.secrets.factories import SecretFactory
from world.societies.constants import RenownMagnitude, RenownRisk
from world.societies.factories import (
    LegendEntryFactory,
    OrganizationFactory,
    OrganizationMembershipFactory,
    PhilosophicalArchetypeFactory,
    SocietyFactory,
    SocietyReputationFactory,
    VacancyFactory,
)
from world.societies.houses.factories import HoldingKindFactory, HouseTemplateFactory
from world.societies.houses.models import HouseCharterQuestion, HouseFeature
from world.societies.models import LegendEntry
from world.species.factories import SpeciesFactory, SubspeciesFactory
from world.traits.factories import CheckOutcomeFactory, CheckSystemSetupFactory, StatTraitFactory

if TYPE_CHECKING:
    from rest_framework.test import APIClient

REGRESSION = "regression"


class SharedRowCase(FreshListCase):
    """Reads one list of two rows that share an entry."""

    def shown(self, url: str, key: str, *pks: int, client: APIClient | None = None) -> list[Any]:
        """What the rows ``pks`` of the page at ``url`` show under ``key``, in that order."""
        rows = {row["id"]: row[key] for row in self.read(url, client)}
        return [rows[pk] for pk in pks]

    def details(self, url: str, key: str, *pks: int) -> list[Any]:
        """The same, from the page of each row, after the page that lists them was read."""
        self.read(url)
        return [self.read(f"{url}{pk}/")[key] for pk in pks]


@tag(REGRESSION)
class TheOpeningsOfAFamily(SharedRowCase):
    """Two seats and two pools of House Pell ask for a woman; a new player looks at them."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        from world.character_sheets.models import Gender

        woman = Gender.objects.get_or_create(key="female", defaults={"display_name": "Female"})[0]
        beginning = BeginningsFactory()
        family = FamilyFactory(name="Pell", origin_realm=beginning.starting_area.realm)
        house = OrganizationFactory(name="House Pell", family=family)
        maud = KinspersonFactory(name="Maud", family=family)
        seats = [
            KinspersonFactory(name=name, family=family, is_appable=True)
            for name in ("A niece", "An aunt")
        ]
        pools = [
            KinSlotPoolFactory(family=family, description=words, parents=[maud])
            for words in ("Daughters of Maud", "Wards of Maud")
        ]
        for opening in (*seats, *pools):
            opening.allowed_genders.set([woman])
        VacancyFactory(organization=house, name="Niece", kin_node=seats[0])
        VacancyFactory(organization=house, name="Aunt", kin_node=seats[1])
        VacancyFactory(organization=house, name="Daughter", kin_pool=pools[0])
        VacancyFactory(organization=house, name="Ward", kin_pool=pools[1])
        cls.woman = woman.display_name
        draft = CharacterDraftFactory(
            selected_area=beginning.starting_area,
            selected_beginnings=beginning,
            selected_origin_template=OriginTemplateFactory(
                beginning=beginning, allows_name_family=False, allows_no_family=True
            ),
        )
        cls.keys = {
            "family": family.pk,
            "draft": draft.pk,
            "account": draft.account_id,
            "woman": woman.pk,
            "daughters": pools[0].pk,
        }
        flush_cache()

    def openings(self) -> dict[str, tuple[list[str], list[str] | None]]:
        """Each opening on the character creation page: who it is for, and its parents."""
        from evennia.accounts.models import AccountDB

        player = self.api(AccountDB.objects.get(pk=self.keys["account"]))
        rows = self.read(f"/api/character-creation/vacancies/?draft={self.keys['draft']}", player)
        return {
            row["name"]: (
                (row["kin_node"] or row["kin_pool"])["allowed_genders"],
                row["kin_pool"] and row["kin_pool"]["parent_names"],
            )
            for row in rows
        }

    def test_two_openings_for_a_woman_both_say_so(self) -> None:
        """Regression for #5789. Of two openings that ask for a woman, one read
        "Female/Female" and the other was open to anybody."""
        self.assertEqual(
            self.openings(),
            {
                "Niece": ([self.woman], None),
                "Aunt": ([self.woman], None),
                "Daughter": ([self.woman], ["Maud"]),
                "Ward": ([self.woman], ["Maud"]),
            },
        )

    def test_the_seats_of_the_family_page_both_say_so(self) -> None:
        """Regression for #5789. The family's own list of open seats had the same fault."""
        page = self.read(f"/api/roster/families/{self.keys['family']}/slots/")
        for kind in ("slots", "pools"):
            asked = [row["allowed_genders"] for row in page[kind]]
            self.assertShows(kind, asked, [[self.woman], [self.woman]])
        self.assertShows(
            "parents", [row["parent_names"] for row in page["pools"]], [["Maud"], ["Maud"]]
        )

    def test_an_opening_is_taken_by_the_rule_the_page_showed(self) -> None:
        """Regression for #5789. After somebody read the page, a person minted from one of the
        two pools had no parent and no gender asked of them, or the parent twice."""
        from world.roster.models import KinSlotPool
        from world.roster.services.kinship import mint_from_pool, parents_of

        self.openings()
        for pool in KinSlotPool.objects.filter(family=self.keys["family"]):
            seat = mint_from_pool(pool)
            with self.subTest(pool=pool.description):
                asked = [gender.display_name for gender in seat.allowed_genders.all()]
                self.assertEqual(asked, [self.woman])
                self.assertEqual([edge.parent.name for edge in parents_of(seat, None)], ["Maud"])

    def test_an_edit_and_a_deletion_reach_both_openings(self) -> None:
        """Regression for #5789. Staff change one pool in the admin, and then delete the gender
        it was about: the page follows both, on both pools."""
        from world.character_sheets.models import Gender

        self.openings()
        man = Gender.objects.get_or_create(key="male", defaults={"display_name": "Male"})[0]
        url = self.admin_page("kinslotpool", self.keys["daughters"])
        post = self.change_post(url) | {"allowed_genders": [str(man.pk)]}
        self.assertEqual(self.client.post(url, post).status_code, 302)
        asked = {name: genders for name, (genders, _parents) in self.openings().items()}
        self.assertShows("after the edit", asked["Daughter"], [man.display_name])
        self.assertShows("the other opening", asked["Ward"], [self.woman])
        Gender.objects.get(pk=self.keys["woman"]).delete()
        asked = {name: genders for name, (genders, _parents) in self.openings().items()}
        self.assertShows(
            "after the deletion",
            asked,
            {"Niece": [], "Aunt": [], "Daughter": [man.display_name], "Ward": []},
        )


@tag(REGRESSION)
class TheCatalogPages(SharedRowCase):
    """The pages that list what staff wrote: two entries of each kind share a third."""

    def test_two_upbringings_with_one_family_recipe(self) -> None:
        """Regression for #5789. Of two Upbringings with the same family recipe, one offered
        none; of two recipes with the same question, feature or holding, one had none."""
        question = HouseCharterQuestion.objects.create(
            name="House Quiddity", prompt="What is your house proud of?", max_picks=1
        )
        hearth = HouseFeature.objects.create(name="Great Hearth")
        farm = HoldingKindFactory(name="Farmland")
        served = OrganizationFactory(name="House Varnholt")
        recipes = [HouseTemplateFactory(name=name) for name in ("Bannermen", "Stewards")]
        for recipe in recipes:
            recipe.charter_questions.add(question)
            recipe.features.add(hearth)
            recipe.holdings.add(farm)
            recipe.served_house_choices.add(served)
        upbringings = [OriginTemplateFactory(family_templates=recipes) for _ in range(2)]
        offered = self.shown(
            "/api/character-creation/origin-templates/",
            "family_templates",
            *(upbringing.pk for upbringing in upbringings),
        )
        for templates in offered:
            names = {template["name"] for template in templates}
            self.assertShows("recipes", names, {"Bannermen", "Stewards"})
        for key, name in (
            ("charter_questions", question.name),
            ("features", hearth.name),
            ("holdings", farm.name),
            ("served_house_choices", served.name),
        ):
            shown = [[row["name"] for row in recipe[key]] for recipe in offered[0]]
            self.assertShows(key, shown, [[name], [name]])

    def test_two_paths_from_one_parent_and_two_classes_of_one_trait(self) -> None:
        """Regression for #5789. Of two paths that follow one path, one had no parent on its
        page, and of two classes with one core trait, one had none."""
        root = PathFactory(name="Path of the Ford")
        paths = [PathFactory(name=name) for name in ("Path of Reeds", "Path of Stones")]
        for path in paths:
            path.parent_paths.add(root)
        nerve = StatTraitFactory(name="nerve")
        classes = [CharacterClassFactory(name=name) for name in ("Ferrier", "Reeve")]
        for made in classes:
            made.core_traits.add(nerve)
        shown = self.details("/api/classes/paths/", "parent_path_ids", *(p.pk for p in paths))
        self.assertShows("parent paths", shown, [[root.pk], [root.pk]])
        shown = self.details("/api/classes/classes/", "core_trait_ids", *(c.pk for c in classes))
        self.assertShows("core traits", shown, [[nerve.pk], [nerve.pk]])

    def test_two_conditions_with_one_trigger(self) -> None:
        """Regression for #5789. Of two conditions wired to one trigger, the lists staff wire
        them on showed it on one, and the page of the flow named one of them."""
        flow = FlowDefinitionFactory()
        triggers = [TriggerDefinitionFactory(flow_definition=flow) for _ in range(2)]
        wired = [ConditionTemplateFactory(name=name) for name in ("Bleeding", "Burning")]
        for condition in wired:
            condition.reactive_triggers.set(triggers)
        expected = {trigger.pk for trigger in triggers}
        by_category = self.read("/api/conditions/templates/by_category/")
        grouped = {
            row["id"]: set(row["reactive_trigger_ids"])
            for group in by_category.values()
            for row in group["conditions"]
        }
        self.assertShows("by category", [grouped[row.pk] for row in wired], [expected, expected])
        shown = self.shown(
            "/api/conditions/templates/", "reactive_trigger_ids", *(row.pk for row in wired)
        )
        self.assertShows("triggers", [set(ids) for ids in shown], [expected, expected])
        run_by = self.read(f"/api/flows/flows/{flow.pk}/")["interactions"]["run_by"]
        named = [sorted(row["name"] for row in run["installing_templates"]) for run in run_by]
        self.assertShows("flow page", named, [["Bleeding", "Burning"]] * 2)

        url = f"/api/conditions/templates/{wired[0].pk}/set_reactive_triggers/"
        self.staff.patch(url, {"trigger_definition_ids": [triggers[0].pk]}, format="json")
        shown = self.shown(
            "/api/conditions/templates/", "reactive_trigger_ids", *(row.pk for row in wired)
        )
        self.assertShows("after an edit", [len(ids) for ids in shown], [1, 2])
        # Edited from the other end: the trigger takes on a condition.
        triggers[1].installing_templates.add(wired[0])
        shown = self.shown("/api/conditions/templates/", "reactive_trigger_ids", wired[0].pk)
        self.assertShows("after an edit of the trigger", len(shown[0]), 2)

    def test_what_staff_read_of_a_conditions_mechanics(self) -> None:
        """Regression for #5789. Of two conditions with one property or one trigger, the
        mechanics column of the admin's list said one does nothing by itself."""
        flying, trigger = PropertyFactory(name="flying"), TriggerDefinitionFactory()
        for name in ("Lifted", "Winged"):
            ConditionTemplateFactory(name=name).properties.add(flying)
        for name in ("Thorned", "Warded"):
            ConditionTemplateFactory(name=name).reactive_triggers.add(trigger)
        page = self.client.get(reverse("admin:arxii_conditiontemplate_changelist"))
        column = page.context["cl"].model_admin.get_mechanics_diagnostic
        read = {row.name: str(column(row)) for row in page.context["cl"].result_list}
        for name in ("Lifted", "Winged"):
            self.assertShows(name, "property" in read[name], True)
        for name in ("Thorned", "Warded"):
            self.assertShows(name, "reactive trigger" in read[name], True)

    def test_two_distinctions_with_one_tag_and_one_rival(self) -> None:
        """Regression for #5789. Of two distinctions with one tag, one had none, and of two
        that a third shuts out, one was still open to a draft that holds the third."""
        lucky = DistinctionTagFactory(name="Luck")
        cursed = DistinctionFactory(name="Ill-Starred")
        blessed = [DistinctionFactory(name=name) for name in ("Charmed Life", "Second Chance")]
        for distinction in blessed:
            distinction.tags.add(lucky)
            distinction.mutually_exclusive_with.add(cursed)
        draft = CharacterDraftFactory(draft_data={"distinctions": [{"distinction_id": cursed.pk}]})
        url = f"/api/distinctions/distinctions/?draft_id={draft.pk}"
        player = self.api(draft.account)
        pks = [distinction.pk for distinction in blessed]
        tags = self.shown(url, "tags", *pks, client=player)
        self.assertShows("tags", [[row["name"] for row in tag] for tag in tags], [["Luck"]] * 2)
        self.assertShows("locked", self.shown(url, "is_locked", *pks, client=player), [True, True])
        # A rival is written from either side.
        cursed.mutually_exclusive_with.remove(blessed[0])
        locked = self.shown(url, "is_locked", *pks, client=player)
        self.assertShows("locked after an edit", locked, [False, True])

    def test_a_subspecies_and_its_parent_with_one_eye_color(self) -> None:
        """Regression for #5789. A subspecies that lists one of its parent's colors offered
        every color of the parent, or the color twice."""
        elf = SpeciesFactory(name="Elf")
        wood_elf = SubspeciesFactory(name="Wood Elf", parent=elf)
        eyes = FormTraitFactory(name="leaf_eyes")
        green, gray = (FormTraitOptionFactory(trait=eyes, name=name) for name in ("green", "gray"))
        SpeciesFormTraitFactory(species=wood_elf, trait=eyes).allowed_options.set([green])
        SpeciesFormTraitFactory(species=elf, trait=eyes).allowed_options.set([green, gray])
        for species, names in ((wood_elf, ["green"]), (elf, ["green", "gray"])):
            page = self.read(f"/api/character-creation/form-options/{species.pk}/")
            (listed,) = [row for row in page["traits"] if row["trait"]["name"] == eyes.name]
            shown = [option["name"] for option in listed["options"]]
            self.assertShows(species.name, shown, names)

    def test_two_gifts_of_one_resonance(self) -> None:
        """Regression for #5789. Of two gifts of one resonance, one had none in the list of
        gifts and among a character's own."""
        ember = ResonanceFactory(name="Ember")
        gifts = [GiftFactory(name=name) for name in ("Hearthcraft", "Pyrecraft")]
        holder = self.make_player("Mira", room=self.make_room()).sheet_data
        for gift in gifts:
            gift.resonances.add(ember)
            CharacterGiftFactory(character=holder, gift=gift)
        mine = {
            row["gift"]: [found["name"] for found in row["gift_detail"]["resonances"]]
            for row in self.read("/api/magic/character-gifts/")
        }
        self.assertShows("her gifts", mine, {gift.pk: ["Ember"] for gift in gifts})
        shown = self.details("/api/magic/gifts/", "resonances", *(gift.pk for gift in gifts))
        self.assertShows(
            "gifts", [[row["name"] for row in rows] for rows in shown], [["Ember"]] * 2
        )

    def test_the_gifts_on_a_sheet(self) -> None:
        """Regression for #5789. The magic section of a sheet had the same fault."""
        ember = ResonanceFactory(name="Ember")
        mira = self.make_player("Mira", room=self.make_room())
        for name in ("Hearthcraft", "Pyrecraft"):
            gift = GiftFactory(name=name)
            gift.resonances.add(ember)
            CharacterGiftFactory(character=mira.sheet_data, gift=gift)
        page = self.read(f"/api/character-sheets/{mira.pk}/", self.api(self.account_of(mira)))
        shown = {gift["name"]: gift["resonances"] for gift in page["magic"]["gifts"]}
        self.assertEqual(shown, {"Hearthcraft": ["Ember"], "Pyrecraft": ["Ember"]})

    def test_two_restrictions_of_one_effect(self) -> None:
        """Regression for #5789. Of two restrictions for one kind of effect, one named none, in
        the technique builder's list and in the admin's."""
        bolt = EffectTypeFactory(name="Bolt")
        limits = [
            RestrictionFactory(name=name, kind=RestrictionKind.DESIGN, allowed_effect_types=[bolt])
            for name in ("Only by night", "Only in rain")
        ]
        shown = self.shown(
            "/api/magic/restrictions/", "allowed_effect_type_ids", *(row.pk for row in limits)
        )
        self.assertShows("builder", shown, [[bolt.pk], [bolt.pk]])
        page = self.client.get(reverse("admin:arxii_restriction_changelist"))
        self.assertShows("admin", page.content.decode().count(">Bolt<"), 2)

    def test_two_missions_of_one_category_and_two_givers_of_one_mission(self) -> None:
        """Regression for #5789. In the mission studio one of two missions of a category had
        none, and one of two givers of a mission had none."""
        errand = MissionCategoryFactory(name="Errand")
        missions = [MissionTemplateFactory(name=name) for name in ("Carry a letter", "Fetch salt")]
        givers = [MissionGiverFactory(name=name) for name in ("The Lantern", "The Square")]
        for mission, giver in zip(missions, givers, strict=True):
            mission.categories.add(errand)
            giver.templates.add(missions[0])
        pks = [mission.pk for mission in missions]
        url = "/api/missions/templates/"
        self.assertShows("category", self.shown(url, "categories", *pks), [[errand.pk]] * 2)
        shown = self.shown("/api/missions/givers/", "templates", *(row.pk for row in givers))
        self.assertShows("giver", shown, [[missions[0].pk]] * 2)

        body = {"categories": []}
        saved = self.staff.patch(f"{url}{pks[0]}/", body, format="json")
        self.assertEqual((saved.status_code, saved.json()["categories"]), (200, []))
        self.assertShows("after an edit", self.shown(url, "categories", *pks), [[], [errand.pk]])
        errand.delete()
        self.assertShows("after a deletion", self.shown(url, "categories", *pks), [[], []])

    def test_two_decoration_plans_that_need_one_rank(self) -> None:
        """Regression for #5789. Of two plans that need a Grand house, one asked for nothing."""
        elegance = PolishCategory.objects.create(name="Elegance")
        grand = TierThreshold.objects.create(category=elegance, tier_name="Grand", min_value=500)
        plans = [
            ProjectTemplate.objects.create(name=name, project_kind=ProjectKind.INTERIOR_DESIGN)
            for name in ("Gilded ceiling", "Marble stair")
        ]
        for plan in plans:
            plan.tier_prerequisites.add(grand)
        url = "/api/buildings/decoration-templates/"
        shown = self.shown(url, "tier_prerequisites", *(plan.pk for plan in plans))
        self.assertEqual(shown, [[str(grand)], [str(grand)]])

    def test_two_gifts_that_share_the_only_technique_a_path_teaches(self) -> None:
        """Regression for #5789. Of two gifts whose list for a path held one same technique,
        character creation offered one."""
        path = PathFactory(name="Path of the Ford")
        word = TechniqueFactory(
            name="Ford Word", action_template=ActionTemplateFactory(), damage_profile=False
        )
        for gift in (word.gift, GiftFactory(name="River Tongue")):
            PathGiftGrantFactory(path=path, gift=gift).starter_techniques.add(word)
        draft = CharacterDraftFactory(selected_path=path, selected_tradition=TraditionFactory())
        rows = self.read(
            f"/api/character-creation/gifts/?draft_id={draft.pk}", self.api(draft.account)
        )
        self.assertEqual({row["name"] for row in rows}, {word.gift.name, "River Tongue"})


@tag(REGRESSION)
class ThePagesOfPlay(SharedRowCase):
    """Ysmay and Hobb stand at the Lantern; what they read and do names a shared entry."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        lantern = cls.make_room("The Lantern")
        cls.keys = {
            "lantern": lantern.pk,
            "ysmay": cls.make_player("Ysmay", room=lantern).pk,
            "hobb": cls.make_player("Hobb", room=lantern).pk,
        }
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.lantern, self.ysmay, self.hobb = (
            ObjectDB.objects.get(pk=self.keys[name]) for name in ("lantern", "ysmay", "hobb")
        )
        self.player = self.api(self.account_of(self.ysmay))

    # -- news ---------------------------------------------------------------------

    def test_two_deeds_and_two_scandals_of_one_kind(self) -> None:
        """Regression for #5789. Of two deeds of one kind, and of two scandals, one had no
        kind, in the public news and in the news of a house."""
        theft = PhilosophicalArchetypeFactory(name="Theft Scandal")
        town = SocietyFactory(name="The Town")
        SocietyReputationFactory(persona=face(self.ysmay), society=town, value=300)
        house = OrganizationFactory(name="House Pell")
        OrganizationMembershipFactory(organization=house, persona=face(self.ysmay), rank=1)
        deeds = [LegendEntryFactory(title=t, persona=face(self.ysmay)) for t in ("Spoons", "Forks")]
        scandals = [
            SecretFactory(content=words, subject_sheet=self.ysmay.sheet_data)
            for words in ("She took the plates", "She took the cups")
        ]
        for row, aware in (
            *((deed, deed.societies_aware) for deed in deeds),
            *((scandal, scandal.societies_exposed) for scandal in scandals),
        ):
            row.archetypes.add(theft)
            aware.add(town)

        def kinds(url: str) -> dict[str, str | None]:
            told = {row["headline"]: row["category"] for row in self.read(url, self.player)}
            return {row.title: told[row.title] for row in deeds} | {
                row.content: told[row.content] for row in scandals
            }

        expected = dict.fromkeys(
            ("Spoons", "Forks", "She took the plates", "She took the cups"), theft.name
        )
        for url in ("/api/tidings/feed/", f"/api/societies/organizations/{house.pk}/feed/"):
            self.assertShows(url, kinds(url), expected)
        theft.delete()
        self.assertShows(
            "after a deletion", kinds("/api/tidings/feed/"), dict.fromkeys(expected, None)
        )

    def test_two_achievements_the_same_two_people_found_first(self) -> None:
        """Regression for #5789. Of two achievements a pair were the first to earn together,
        the second of the pair was credited with one."""
        hobb = self.hobb.sheet_data
        tenure = hobb.roster_entry.current_tenure
        for _ in range(2):
            found = DiscoveryFactory(discovered_by_tenure=RosterTenureFactory())
            found.shared_with_tenures.add(tenure)
            CharacterAchievementFactory(
                character_sheet=hobb, achievement=found.achievement, earned_by_tenure=tenure
            )
        rows = self.read(
            f"/api/achievements/character-achievements/?character_sheet={hobb.pk}",
            self.api(self.account_of(self.hobb)),
        )
        self.assertEqual([row["is_discoverer"] for row in rows], [True, True])

    # -- what a character has -----------------------------------------------------

    def test_two_other_selves_with_one_technique(self) -> None:
        """Regression for #5789. Of two shapes that share a technique, one was listed as having
        none."""
        claw = TechniqueFactory(name="Claw")
        for name in ("The Wolf", "The Bear"):
            AlternateSelfFactory(character=self.ysmay.sheet_data, display_name=name).techniques.add(
                claw
            )
        rows = self.read("/api/forms/alternate-selves/", self.player)
        self.assertEqual(
            {row["display_name"]: row["has_techniques"] for row in rows},
            {"The Wolf": True, "The Bear": True},
        )

    def test_two_trophies_of_one_deed(self) -> None:
        """Regression for #5789. Of two pieces won in one deed, one was no trophy after
        somebody looked at what the character carries."""
        deed = LegendEntryFactory(title="The gorge crossing", persona=face(self.ysmay))
        for name in ("lantern", "rope"):
            piece = ItemInstanceFactory(
                holder_character_sheet=self.ysmay.sheet_data,
                game_object=ObjectDBFactory(db_key=name, location=self.ysmay),
            )
            piece.legend_deeds.add(deed)
        self.read(f"/api/items/inventory/?character={self.ysmay.pk}", self.player)
        for name in ("lantern", "rope"):
            told = self.telnet(self.ysmay, f"look {name}")
            self.assertShows(name, told.count("Trophy of The gorge crossing."), 1)

    def test_two_feelings_that_open_one_kind_of_favor(self) -> None:
        """Regression for #5789. Of two feelings toward somebody that count their allure, one
        counted for nothing and the other twice."""
        allure = CharacterModifierFactory(character=self.hobb.sheet_data, value=10)
        side = get_or_create_side(source=face(self.ysmay), target=face(self.hobb))
        for name in ("Smitten", "Curious"):
            feeling = RelationshipConditionFactory(name=name)
            feeling.gates_modifiers.add(allure.target)
            side.conditions.add(feeling)
        flush_cache()
        counted = relationship_gated_contributions(
            perceiver=ObjectDB.objects.get(pk=self.ysmay.pk).sheet_data,
            perceived=ObjectDB.objects.get(pk=self.hobb.pk).sheet_data,
        )
        self.assertEqual(
            sorted((line.source_label.split(":")[0], line.value) for line in counted),
            [("Curious", 10), ("Smitten", 10)],
        )

    def test_two_permits_for_one_ward(self) -> None:
        """Regression for #5789. Of two permits a clerk sells for the same ward, one was good
        nowhere once the clerk had shown them."""
        ensure_building_permit_template()
        ward = AreaFactory(name="Rivergate")
        clerk = NPCRoleFactory(name="clerk")
        offers = []
        for size in (8, 9):
            offer = NPCServiceOfferFactory(
                role=clerk, kind=OfferKind.PERMIT, draw_mode=DrawMode.MENU
            )
            PermitOfferDetailsFactory(
                offer=offer, building_kind=ensure_house_kind(), default_max_target_size=size
            ).default_approved_wards.add(ward)
            offers.append(offer)
        for offer in offers:
            self.client.force_login(self.account_of(self.ysmay))
            url = "/api/npc-services/interactions/"
            json = {"content_type": "application/json"}
            started = self.client.post(f"{url}start/", {"role_id": clerk.pk}, **json)
            self.assertEqual(started.status_code, 201, started.content)
            taken = self.client.post(f"{url}resolve/", {"offer_id": offer.pk}, **json)
            self.assertEqual(taken.status_code, 200, taken.content)
            self.client.post(f"{url}end/", {}, **json)
        sold = {
            permit.max_target_size: [area.name for area in permit.approved_wards.all()]
            for permit in BuildingPermitDetails.objects.all()
        }
        self.assertEqual(sold, {8: ["Rivergate"], 9: ["Rivergate"]})

    # -- fights -------------------------------------------------------------------

    def fight(self) -> Fight:
        """Ysmay and Hobb against two brutes, in the Lantern."""
        sheets = [self.ysmay.sheet_data, self.hobb.sheet_data]
        return make_fight(pcs=sheets, opponents=2, room=self.lantern, pc_health=500)

    def test_two_attacks_that_lay_one_condition(self) -> None:
        """Regression for #5789. Of two attacks of a round that poison, one did not."""
        seed_damage_levels()
        venom = ConditionTemplateFactory(name="Venom")
        fight = self.fight()
        for brute, target in zip(fight.opponents, fight.participants, strict=True):
            bite = ThreatPoolEntryFactory(name=f"Bite at {target.pk}")
            bite.conditions_applied.add(venom)
            CombatOpponentActionFactory(opponent=brute, threat_entry=bite).targets.add(target)
        flush_cache()
        resolve_round(
            CombatEncounter.objects.get(pk=fight.encounter.pk),
            defense_check_fn=lambda *_args, **_kwargs: MagicMock(success_level=-1),
        )
        poisoned = ConditionInstance.objects.filter(condition=venom).values_list(
            "target__db_key", flat=True
        )
        self.assertEqual(sorted(poisoned), ["Hobb", "Ysmay"])

    def test_a_guard_is_declared_after_somebody_read_the_conditions(self) -> None:
        """Regression for #5789. Once the list of conditions had been read, a character who
        guards an ally with a technique got an error."""
        barrier = FlowDefinitionFactory()
        FlowStepDefinitionFactory(
            flow=barrier,
            action=FlowActionChoices.CALL_SERVICE_FUNCTION,
            variable_name="world.magic.services.effect_handlers.absorb_pool",
        )
        shield = ConditionTemplateFactory(name="Shielded")
        shield.reactive_triggers.add(TriggerDefinitionFactory(flow_definition=barrier))
        braced = ConditionTemplateFactory(name="Braced")
        ward = TechniqueFactory(name="Ward")
        for condition in (braced, shield):
            TechniqueAppliedConditionFactory(technique=ward, condition=condition)
        CharacterTechniqueFactory(character=self.ysmay.sheet_data, technique=ward)
        ally = self.fight().participants[1]
        seen = "/api/conditions/templates/"

        def guard(name: str) -> None:
            with self.subTest(after=name):
                answer = self.web(
                    self.ysmay,
                    "combat_interpose",
                    ally_participant_id=ally.pk,
                    technique_id=ward.pk,
                )
                self.assertTrue(answer.detail.success, answer.detail.message)

        self.read(seen)
        guard("a look at the list")
        # Staff wire another trigger to one of the two, so only one is read anew.
        for condition in (braced, shield):
            self.read(seen)
            condition.reactive_triggers.add(TriggerDefinitionFactory())
            guard(f"an edit of {condition.name}")

    def test_one_thread_pulled_in_two_fights(self) -> None:
        """Regression for #5789. A bonus that a pull gives as a whole was lost in one fight
        when the same thread was pulled in another."""
        strand = ThreadFactory(owner=self.ysmay.sheet_data, as_track_thread=True)
        seats = [self.fight().participants[0] for _ in range(2)]
        for seat in seats:
            pull = CombatPullFactory(participant=seat)
            CombatPullThread.objects.create(
                pull=pull, thread=strand, paying_resonance=strand.resonance
            )
            CombatPullResolvedEffectFactory(
                pull=pull, source_thread=strand, authored_value=None, scaled_value=6
            )
        cast = TechniqueFactory()
        flush_cache()
        bonuses = [
            round_pull_bonus(
                CombatParticipant.objects.get(pk=seat.pk),
                kind=EffectKind.FLAT_BONUS,
                technique_id=cast.pk,
                cast_check=None,
            )
            for seat in seats
        ]
        self.assertEqual(bonuses, [6, 6])

    def test_two_techniques_that_need_wet_air(self) -> None:
        """Regression for #5789. Of two techniques that are hard to cast in a dry room, one
        gave no warning once the list of techniques had been read."""
        wet = RestrictionFactory(
            name="Needs wet air",
            kind=RestrictionKind.DESIGN,
            surroundings_stat=StatKey.WET,
            surroundings_min=1,
        )
        spells = [
            TechniqueFactory(
                name=name,
                effect_type=BinaryEffectTypeFactory(),
                damage_profile=False,
                action_template=ActionTemplateFactory(),
                restrictions=[wet],
            )
            for name in ("Squall", "Drizzle")
        ]
        for spell in spells:
            CharacterTechniqueFactory(character=self.ysmay.sheet_data, technique=spell)
        CharacterAnimaFactory(character=self.ysmay.sheet_data, current=30, maximum=30)
        CheckSystemSetupFactory.create()
        seed_primum_tuning()
        SceneFactory(room=self.lantern)
        listed = self.shown("/api/magic/techniques/", "restriction_ids", *(s.pk for s in spells))
        self.assertShows("list", listed, [[wet.pk], [wet.pk]])
        url = reverse("sceneactionrequest-castable-techniques")
        rows = self.read(f"{url}?initiator_persona={face(self.ysmay).pk}", self.player)
        warned = {
            row["name"]: any(
                "Needs wet air" in line["text"] for line in row["cast_preview"]["surroundings"]
            )
            for row in rows
        }
        self.assertShows("warning", warned, {"Squall": True, "Drizzle": True})

    # -- missions -----------------------------------------------------------------

    def run_with_choices(self, *names: str, **node: Any) -> tuple[MissionInstance, list]:
        """Ysmay runs a mission whose first step has ``names`` as its choices."""
        template = MissionTemplateFactory(name="Carry a letter")
        step = MissionNodeFactory(template=template, key="entry", is_entry=True, **node)
        choices = [
            MissionOptionFactory(node=step, order=order, key=name, authored_ic_framing=name)
            for order, name in enumerate(names)
        ]
        return staff_assign_mission(template, self.ysmay), choices

    def test_two_missions_that_wait_in_one_room(self) -> None:
        """Regression for #5789. Of two missions whose next step is in one room, the journal
        said where to go for one."""
        square = self.make_room("The Square").room_profile
        for name in ("Carry a letter", "Fetch salt"):
            template = MissionTemplateFactory(name=name)
            MissionNodeFactory(
                template=template,
                key="entry",
                is_entry=True,
                location_mode=NodeLocationMode.ROOMS,
            ).locations.add(square)
            staff_assign_mission(template, self.ysmay)
        rows = self.read("/api/missions/journal/", self.player)
        self.assertEqual([row["compass_rooms"] for row in rows], [["The Square"]] * 2)

    def test_two_choices_that_can_be_made_in_one_room(self) -> None:
        """Regression for #5789. Of two choices of a step that can be made in one room, one
        could be made anywhere, alone or in a group."""
        square = self.make_room("The Square").room_profile
        run, choices = self.run_with_choices("Knock", "Wait")
        for choice in choices:
            choice.locations.add(square)

        def journal() -> dict[str, Any]:
            (row,) = self.read("/api/missions/journal/", self.player)
            return {key: row[key] for key in ("compass_rooms", "compass_anywhere")}

        only_there = {"compass_rooms": ["The Square"], "compass_anywhere": False}
        self.assertShows("journal", journal(), only_there)
        beat = f"/api/missions/journal/{run.pk}/beat/"
        self.assertShows("alone", self.read(beat, self.player)["options"], [])
        step = run.current_node
        step.conflict_mode, step.joint_combine = ConflictMode.JOINT, JointCombine.ANY
        step.save()
        group = self.read(f"/api/missions/journal/{run.pk}/group-beat/", self.player)
        self.assertShows("in a group", group["group_beat"]["options"], [])

        # The room is taken out of one choice, which may then be made anywhere.
        MissionOption.objects.get(pk=choices[0].pk).locations.clear()
        (offered,) = self.read(beat, self.player)["options"]
        self.assertEqual(offered["label"], "Knock")

    def test_two_ways_to_help_with_one_check(self) -> None:
        """Regression for #5789. Of two ways to help that belong to one check, or one kind of
        challenge, one was not offered."""
        climb = CheckTypeFactory(name="Climb")
        seed_doubling_ladder()
        reach = CapabilityTypeFactory(name="reach", innate_level_tenths=10)
        names = ("Hold the rope", "Call the holds")
        patterns = [MissionAssistPatternFactory(name=name, capability=reach) for name in names]
        for pattern in patterns:
            pattern.check_types.add(climb)
        run, _choices = self.run_with_choices(
            conflict_mode=ConflictMode.JOINT, joint_combine=JointCombine.ANY
        )
        MissionOptionFactory(
            node=run.current_node, option_kind=OptionKind.CHECK, authored_check_type=climb
        )

        def offered() -> list[str]:
            from world.missions.services.play import group_beat

            beat = group_beat(run, self.ysmay).group_beat
            return sorted(move.label for move in beat.support_moves)

        self.assertShows("check", offered(), sorted(names))
        cliff = ChallengeCategoryFactory(name="Cliff")
        for pattern in patterns:
            pattern.check_types.clear()
            pattern.challenge_categories.add(cliff)
        with patch(
            "world.missions.services.support._node_challenge_category_ids", return_value={cliff.pk}
        ):
            self.assertShows("challenge", offered(), sorted(names))

    def test_a_mission_two_givers_share_is_still_given_after_a_look_around(self) -> None:
        """Regression for #5789. After somebody asked what work is near, a place that gives the
        same mission as another place gave none."""
        area = AreaFactory()
        places = [self.make_room("The Square"), self.make_room("The Wharf")]
        errand = MissionTemplateFactory(name="Carry a letter")
        MissionNodeFactory(template=errand, key="entry", is_entry=True)
        for room in places:
            room.room_profile.area = area
            room.room_profile.save()
            giver = MissionGiverFactory(giver_kind=GiverKind.ROOM_TRIGGER, target=room)
            giver.templates.add(errand)
        profile = self.lantern.room_profile
        profile.area = area
        profile.save()
        self.telnet(self.ysmay, "mission opportunities")
        for walker, place in zip((self.ysmay, self.hobb), places, strict=True):
            walker.move_to(place, quiet=True)
            given = "Carry a letter" in self.telnet(walker, "mission")
            self.assertShows(place.key, given, True)

    def test_two_rewards_of_renown_of_one_kind(self) -> None:
        """Regression for #5789. Of two deeds a mission makes of one kind, one had no kind."""
        valor = PhilosophicalArchetypeFactory(name="Valor")
        run, _choices = self.run_with_choices()
        # As dangerous as it gets, for somebody of her level: only then is a deed recorded.
        CharacterClassLevelFactory(character=self.ysmay.sheet_data, level=5, is_primary=True)
        run.template.risk_tier, run.template.level_band_min = 5, 5
        run.template.save()
        won = CheckOutcomeFactory(name="Success", success_level=1)
        choice = MissionOptionFactory(
            node=run.current_node,
            option_kind=OptionKind.CHECK,
            authored_check_type=CheckTypeFactory(name="Climb"),
        )
        route = MissionOptionRouteFactory(option=choice, outcome_tier=won, target_node=None)
        for _ in range(2):
            MissionRenownAward.objects.create(
                route=route, magnitude=RenownMagnitude.SMALL, risk=RenownRisk.EXTREME
            ).archetypes.add(valor)
        flush_cache()
        with force_check_outcome(won):
            self.telnet(
                ObjectDB.objects.get(pk=self.ysmay.pk), f"mission resolve {run.pk} option=1"
            )
        made = [[kind.name for kind in deed.archetypes.all()] for deed in LegendEntry.objects.all()]
        self.assertEqual(made, [["Valor"], ["Valor"]])

    # -- the hook itself ----------------------------------------------------------

    def test_an_edit_that_is_rolled_back_leaves_no_trace(self) -> None:
        """Regression for #5789. A list read inside a write that is undone reads again after."""
        errand = MissionCategoryFactory(name="Errand")
        mission = MissionTemplateFactory()
        mission.categories.add(errand)
        url = f"/api/missions/templates/{mission.pk}/"
        kept = [errand.pk]
        self.assertEqual(self.read(url)["categories"], kept)
        with self.assertRaises(RuntimeError), transaction.atomic():
            mission.categories.clear()
            self.assertEqual(self.read(url)["categories"], [])
            raise RuntimeError
        self.assertEqual(self.read(url)["categories"], kept)
        with self.assertRaises(RuntimeError), transaction.atomic():
            errand.delete()
            self.assertEqual(self.read(url)["categories"], [])
            raise RuntimeError
        self.assertEqual(self.read(url)["categories"], kept)
