"""Journeys for #5789: two rows on a page that share a tag, a room or a kind both show it.

The game keeps one shared copy of each row, and Django used to give a shared entry to one of
its owners twice and to the other not at all. ``core.prefetched_lists`` keeps the owners apart.
The first class has one case for each way a link is written, on the categories of missions.
The second reads the pages a player opens.
"""

from __future__ import annotations

from threading import Thread

from django.db import transaction
from django.db.models import prefetch_related_objects
from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory
from flows.consts import FlowActionChoices
from flows.factories import (
    FlowDefinitionFactory,
    FlowStepDefinitionFactory,
    TriggerDefinitionFactory,
)
from integration_tests.test_lists_in_one_place_journeys import TwiceReadCase
from world.character_creation.factories import CharacterDraftFactory
from world.combat.test_helpers import make_fight
from world.conditions.factories import ConditionTemplateFactory
from world.distinctions.factories import DistinctionFactory, DistinctionTagFactory
from world.magic.factories import (
    CharacterTechniqueFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.missions.constants import NodeLocationMode
from world.missions.factories import (
    MissionCategoryFactory,
    MissionNodeFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionCategory, MissionTemplate
from world.missions.services.run import staff_assign_mission
from world.societies.factories import (
    LegendEntryFactory,
    PhilosophicalArchetypeFactory,
    SocietyFactory,
    SocietyReputationFactory,
)

REGRESSION = "regression"


@tag(REGRESSION)
class EachOwnerHasTheSharedRow(TwiceReadCase):
    """Two missions are both errands."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        errand = MissionCategoryFactory(name="Errand")
        missions = [MissionTemplateFactory(name=name) for name in ("Letter", "Salt")]
        for mission in missions:
            mission.categories.add(errand)
        cls.keys = {"errand": errand.pk, "letter": missions[0].pk, "salt": missions[1].pk}
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.errand = MissionCategory.objects.get(pk=self.keys["errand"])
        self.letter, self.salt = (
            MissionTemplate.objects.get(pk=self.keys[name]) for name in ("letter", "salt")
        )
        self.assertEqual(self.kinds(), (["Errand"], ["Errand"]))

    def kinds(self) -> tuple[list[str], list[str]]:
        """The categories of both missions, the way a page loads them."""
        prefetch_related_objects([self.letter, self.salt], "categories")
        letter, salt = (
            sorted(row.name for row in mission.categories.all())
            for mission in (self.letter, self.salt)
        )
        return letter, salt

    def missions(self) -> list[str]:
        """The same links from the other side."""
        prefetch_related_objects([self.errand], "templates")
        return sorted(mission.name for mission in self.errand.templates.all())

    def test_a_link_that_is_written_from_either_side(self) -> None:
        """Regression for #5789. ``add``, ``remove``, ``set`` and ``clear`` reach both lists."""
        theft = MissionCategoryFactory(name="Theft")
        self.assertEqual(self.missions(), ["Letter", "Salt"])
        self.letter.categories.add(theft)
        self.letter.categories.remove(self.errand)
        self.assertEqual((self.kinds(), self.missions()), ((["Theft"], ["Errand"]), ["Salt"]))
        self.errand.templates.add(self.letter)
        self.errand.templates.remove(self.salt)
        self.assertEqual((self.kinds(), self.missions()), ((["Errand", "Theft"], []), ["Letter"]))
        self.salt.categories.set([self.errand.pk])
        self.errand.templates.through.objects.filter(missiontemplate=self.letter).delete()
        self.assertEqual((self.kinds(), self.missions()), (([], ["Errand"]), ["Salt"]))
        self.errand.templates.clear()
        self.assertEqual((self.kinds(), self.missions()), (([], []), []))

    def test_a_link_that_is_rolled_back_and_a_row_that_is_deleted(self) -> None:
        """Regression for #5789. A list read inside a write that is undone reads again after."""
        with transaction.atomic():
            self.letter.categories.clear()
            self.assertEqual(self.kinds(), ([], ["Errand"]))
            transaction.set_rollback(True)
        self.assertEqual(self.kinds(), (["Errand"], ["Errand"]))
        with transaction.atomic():
            MissionCategory.objects.filter(pk=self.errand.pk).delete()
            self.assertEqual(self.kinds(), ([], []))
            transaction.set_rollback(True)
        self.assertEqual(self.kinds(), (["Errand"], ["Errand"]))

    def test_the_owner_of_a_row_is_noted_for_one_thread(self) -> None:
        """Regression for #5789. Another request that reads the same tag in the same moment
        does not put its own owner in this one's place."""
        errand = self.errand
        # Both missions were read in ``setUp``, and Django left no note on the row itself.
        self.assertFalse([key for key in vars(errand) if key.startswith("_prefetch_related_val")])
        errand._prefetch_related_val_missiontemplate_id = self.letter.pk
        other = Thread(
            target=setattr, args=(errand, "_prefetch_related_val_missiontemplate_id", self.salt.pk)
        )
        other.start()
        other.join()
        self.assertEqual(errand._prefetch_related_val_missiontemplate_id, self.letter.pk)

    def test_a_second_look_asks_the_database_nothing(self) -> None:
        """Regression for #5789. Only an edit of its links costs a list a new read."""
        self.letter.save()
        self.assertEqual(self.questions(self.kinds), [])


@tag(REGRESSION)
class ThePagesShowTheSharedRow(TwiceReadCase):
    """Ysmay and Hobb stand at the Lantern."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        lantern = cls.make_room("The Lantern")
        cls.keys = {name: cls.make_player(name, room=lantern).pk for name in ("Ysmay", "Hobb")}
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.ysmay, self.hobb = (ObjectDB.objects.get(pk=pk) for pk in self.keys.values())
        self.player = self.api(self.account_of(self.ysmay))
        self.staff = self.api(AccountFactory(is_staff=True, is_superuser=True))

    def test_two_deeds_of_one_kind_in_the_news(self) -> None:
        """Regression for #5789. Of two deeds of one kind, one had no kind."""
        theft, town = PhilosophicalArchetypeFactory(name="Theft Scandal"), SocietyFactory()
        face = self.ysmay.sheet_data.primary_persona
        SocietyReputationFactory(persona=face, society=town, value=300)
        for title in ("Spoons", "Forks"):
            deed = LegendEntryFactory(title=title, persona=face)
            deed.archetypes.add(theft)
            deed.societies_aware.add(town)

        def kinds() -> dict[str, str | None]:
            page = self.page("/api/tidings/feed/", self.player)
            return {row["headline"]: row["category"] for row in page}

        self.assertEqual(kinds(), dict.fromkeys(("Spoons", "Forks"), "Theft Scandal"))
        theft.delete()
        # With no kind of scandal left, each reads as what it is (#5796).
        self.assertEqual(kinds(), dict.fromkeys(("Spoons", "Forks"), "Deed"))

    def test_two_missions_that_wait_in_one_room(self) -> None:
        """Regression for #5789. The journal said where to go for one of the two."""
        square = self.make_room("The Square").room_profile
        for name in ("Carry a letter", "Fetch salt"):
            template = MissionTemplateFactory(name=name)
            mode = NodeLocationMode.ROOMS
            step = MissionNodeFactory(
                template=template, key="entry", is_entry=True, location_mode=mode
            )
            step.locations.add(square)
            staff_assign_mission(template, self.ysmay)
        rows = self.page("/api/missions/journal/", self.player)
        self.assertEqual([row["compass_rooms"] for row in rows], [["The Square"]] * 2)

    def test_two_distinctions_with_one_tag_and_one_rival(self) -> None:
        """Regression for #5789. One had no tag, and one was open although its rival is held."""
        lucky, cursed = DistinctionTagFactory(name="Luck"), DistinctionFactory(name="Ill-Starred")
        blessed = [DistinctionFactory(name=name) for name in ("Charmed Life", "Second Chance")]
        for distinction in blessed:
            distinction.tags.add(lucky)
            distinction.mutually_exclusive_with.add(cursed)
        draft = CharacterDraftFactory(draft_data={"distinctions": [{"distinction_id": cursed.pk}]})
        reader = self.api(draft.account)

        def shown() -> list[tuple[list[str], bool]]:
            url = f"/api/distinctions/distinctions/?draft_id={draft.pk}"
            rows = {row["id"]: row for row in self.page(url, reader)}
            return [
                ([word["name"] for word in rows[each.pk]["tags"]], rows[each.pk]["is_locked"])
                for each in blessed
            ]

        self.assertEqual(shown(), [(["Luck"], True), (["Luck"], True)])
        # A rival is written from either side.
        cursed.mutually_exclusive_with.remove(blessed[0])
        blessed[1].tags.clear()
        self.assertEqual(shown(), [(["Luck"], False), ([], True)])

    def test_a_guard_is_declared_after_somebody_read_the_conditions(self) -> None:
        """Regression for #5789. Once the list of conditions had been read, a character who
        guards an ally with a technique got an error."""
        barrier = FlowDefinitionFactory()
        FlowStepDefinitionFactory(
            flow=barrier,
            action=FlowActionChoices.CALL_SERVICE_FUNCTION,
            variable_name="world.magic.services.effect_handlers.absorb_pool",
        )
        ward = TechniqueFactory(name="Ward")
        wired = [ConditionTemplateFactory(name=name) for name in ("Braced", "Shielded")]
        for condition in wired:
            TechniqueAppliedConditionFactory(technique=ward, condition=condition)
            condition.reactive_triggers.add(TriggerDefinitionFactory(flow_definition=barrier))
        CharacterTechniqueFactory(character=self.ysmay.sheet_data, technique=ward)
        ally = make_fight(pcs=[self.ysmay.sheet_data, self.hobb.sheet_data]).participants[1]

        for condition in wired:
            listed = self.page("/api/conditions/templates/", self.staff)
            counts = [
                len(row["reactive_trigger_ids"])
                for row in listed
                if row["name"] in ("Braced", "Shielded")
            ]
            self.assertTrue(all(counts), counts)
            answer = self.web(
                self.ysmay, "combat_interpose", ally_participant_id=ally.pk, technique_id=ward.pk
            )
            self.assertTrue(answer.detail.success, answer.detail.message)
            # Staff wire another trigger to one of the two, so only one is read anew.
            condition.reactive_triggers.add(TriggerDefinitionFactory())
