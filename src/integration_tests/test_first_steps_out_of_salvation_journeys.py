"""Journeys for the first missions of a new character in and beside Salvation (ADR-5747).

The rows are the ones migrations 0227 and 0233 write: each function runs here, with the
models a deploy would hand it, over a City Center, a starting area named Salvation and a
teacher of the anima ritual. Edda's Beginning is one of Salvation's. Wrenna is of The Blessed,
who go the road of 0227 as the Beginnings of Arx do.
"""

from __future__ import annotations

from importlib import import_module
from types import SimpleNamespace
from typing import ClassVar

from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ConsequencePoolFactory
from evennia_extensions.factories import AccountFactory
from integration_tests.harness import ComesAndGoes
from world.areas.factories import AreaFactory
from world.areas.services import get_room_profile
from world.character_creation.constants import FALLBACK_STARTING_ROOM_FIXTURE_KEY
from world.character_creation.factories import BeginningTraditionFactory, make_unknown_upbringing
from world.character_creation.models import Beginnings
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.models import CharacterSheet
from world.checks.test_helpers import force_check_outcome
from world.magic.factories import (
    CharacterResonanceFactory,
    ResonanceFactory,
    ensure_conversion_pairs,
)
from world.magic.services.anima import get_character_anima_ritual
from world.missions.constants import MissionStatus
from world.missions.models import MissionInstance
from world.npc_services.constants import OfferKind
from world.npc_services.factories import NPCRoleFactory, NPCServiceOfferFactory
from world.npc_services.models import AnimaRitualOfferDetails
from world.roster.services.selection import set_selected_entry
from world.skills.factories import MagicSkillFactory, SkillFactory
from world.traits.models import Trait
from world.traits.services import ensure_canonical_check_outcome

FIRST_STEPS = import_module("world.migrations.0227_placeholder_first_steps")
WAY_OUT = import_module("world.migrations.0233_placeholder_way_out_of_salvation")

START = "/api/npc-services/interactions/start/"
END = "/api/npc-services/interactions/end/"
TEACHING = "Learn your anima ritual"
THE_MISSION = f"{FIRST_STEPS.MARK} take the ritual mission"


class FirstStepsOutOfSalvation(FinalizationTestMixin, ComesAndGoes):
    #: The model and key of each row of the scenario, by the name a test reads it under.
    kept: ClassVar[dict] = {}

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls._flush_common_caches()
        rows = SimpleNamespace()
        cls._setup_finalization_base(rows, prefix="Salvation", height_min=700, height_max=800)
        rows.area.name = WAY_OUT.CITY
        # It names no room, so a Beginning with none of its own leads to the City Center.
        rows.area.default_starting_room = None
        rows.area.save()
        blessed = Beginnings.objects.create(
            name=WAY_OUT.STARTS_ELSEWHERE,
            description="Test",
            starting_area=rows.area,
            is_active=True,
        )
        blessed.allowed_species.add(rows.species)
        BeginningTraditionFactory(beginning=blessed, tradition=rows.tradition)

        center = get_room_profile(cls.make_room("City Center"))
        center.area = AreaFactory(name="Arx")
        center.fixture_key = FALLBACK_STARTING_ROOM_FIXTURE_KEY
        center.published_at = timezone.now()
        center.save()

        _celestial, primal, abyssal = ensure_conversion_pairs()
        for affinity, skill in ((primal, "Reflection"), (abyssal, "Villainy")):
            affinity.skill = MagicSkillFactory(name=skill)
            affinity.save()
        role = NPCRoleFactory(name="Ritual Teacher")
        teaching = NPCServiceOfferFactory(role=role, kind=OfferKind.ANIMA_RITUAL, label=TEACHING)
        AnimaRitualOfferDetails.objects.create(
            offer=teaching, consequence_pool=ConsequencePoolFactory(name="Learning a ritual")
        )

        # The historical models a deploy hands each function.
        historical = MigrationLoader(connection).project_state().apps
        FIRST_STEPS.add_placeholder_first_steps(historical, None)
        WAY_OUT.add_way_out_of_salvation(historical, None)

        kept = {
            name: (type(row), row.pk)
            for name, row in {
                "area": rows.area,
                "species": rows.species,
                "gender": rows.gender,
                "tarot_card": rows.tarot_card,
                "salvation": rows.beginnings,
                "salvation_upbringing": rows.unknown_upbringing,
                "blessed": blessed,
                "blessed_upbringing": make_unknown_upbringing(blessed),
                "height_band": rows.height_band,
                "build": rows.build,
                "path": rows.path,
                "tradition": rows.tradition,
                "gift": rows.gift,
                "technique": rows.technique,
                "resonance": rows.resonance,
                "role": role,
                "hollow": ResonanceFactory(name="Hollow", affinity=primal),
                "ruin": ResonanceFactory(name="Ruin", affinity=abyssal),
                "ritualism": SkillFactory(name="Ritualism"),
            }.items()
        }
        cls.kept = kept
        cls.staff_pk = AccountDB.objects.create(username="reviewer", is_staff=True).pk
        ensure_canonical_check_outcome("Success")
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        for name, (model, pk) in self.kept.items():
            setattr(self, name, model.objects.get(pk=pk))

    def approve(self, first_name: str, beginnings: str) -> ObjectDB:
        """Submit a character of ``beginnings``, have staff approve it, and enter the world."""
        self.beginnings = getattr(self, beginnings)
        self.unknown_upbringing = getattr(self, f"{beginnings}_upbringing")
        self.account = AccountFactory(username=first_name.lower())
        draft = self._create_base_draft(first_name=first_name)
        sent = self.api(self.account).post(f"/api/character-creation/drafts/{draft.pk}/submit/")
        self.assertEqual(sent.status_code, 201, sent.content)
        url = f"/api/character-creation/applications/{sent.json()['id']}/"
        staff = self.api(AccountDB.objects.get(pk=self.staff_pk))
        self.assertEqual(staff.post(f"{url}claim/").status_code, 200)
        approved = staff.post(f"{url}approve/", {"comment": ""}, format="json")
        self.assertEqual(approved.status_code, 200, approved.content)
        sheet = CharacterSheet.objects.get(character__db_key__startswith=first_name)
        character = sheet.character
        character.db_account = self.account
        character.save()
        # What the web client's character picker writes, so a page reads as this character.
        set_selected_entry(self.account.player_data, sheet.roster_entry)
        self.arrive(character)
        return character

    def walk(self, character: ObjectDB, *lines: str) -> None:
        for line in lines:
            self.telnet(character, line)

    def assertInRoom(self, character: ObjectDB, room: str) -> None:  # noqa: N802
        self.assertEqual(character.location.db_key, f"{FIRST_STEPS.MARK} {room}")

    def first_mission(self, character: ObjectDB) -> MissionInstance:
        # Approval also grants the game's own Academy orientation, which is not one of these.
        return MissionInstance.objects.get(
            participants__character=character.sheet_data,
            template__name__startswith=FIRST_STEPS.MARK,
        )

    def take_a_step(self, character: ObjectDB, run: MissionInstance) -> None:
        self.telnet(character, f"mission resolve {run.pk} option=1")

    def teacher_offers(self, character: ObjectDB) -> set[str]:
        client = self.api(character.db_account)
        started = client.post(START, {"role_id": self.role.pk}, format="json")
        self.assertEqual(started.status_code, 201, started.content)
        self.assertEqual(client.post(END, {}, format="json").status_code, 200)
        return {offer["label"] for offer in started.data["available_offers"]}

    def assertFinished(self, run: MissionInstance) -> None:  # noqa: N802
        run.refresh_from_db()
        self.assertIn(run.status, (MissionStatus.COMPLETE, MissionStatus.RESOLVED))

    def test_the_lesson_mission_is_offered_after_the_new_first_mission(self) -> None:
        edda = self.approve("Edda", "salvation")
        self.assertInRoom(edda, "Salvation, room 1")
        run = self.first_mission(edda)
        self.assertEqual(run.template.name, WAY_OUT.MISSION)
        self.take_a_step(edda, run)
        self.walk(edda, "onward")
        self.take_a_step(edda, run)
        self.walk(edda, "onward")
        self.take_a_step(edda, run)
        self.assertFinished(run)
        # The end of a run moves nobody: this mission makes no room of its own.
        self.assertInRoom(edda, "Salvation, room 3")
        self.walk(edda, "academy")
        self.assertInRoom(edda, "Shroudwatch Academy")

        self.assertEqual(self.teacher_offers(edda), {TEACHING, THE_MISSION})

    def test_the_lesson_mission_is_offered_after_the_first_mission_of_0227(self) -> None:
        wrenna = self.approve("Wrenna", "blessed")
        self.assertEqual(wrenna.location.db_key, "City Center")
        run = self.first_mission(wrenna)
        self.assertEqual(run.template.name, FIRST_STEPS.FIRST_MISSION)
        self.walk(wrenna, "home")
        self.take_a_step(wrenna, run)
        self.take_a_step(wrenna, run)
        self.walk(wrenna, "out", "academy")
        self.assertNotIn(THE_MISSION, self.teacher_offers(wrenna))
        self.take_a_step(wrenna, run)
        self.assertFinished(run)

        self.assertEqual(self.teacher_offers(wrenna), {TEACHING, THE_MISSION})

    def test_who_abandons_is_not_moved_and_can_still_learn_from_the_teacher(self) -> None:
        edda = self.approve("Edda", "salvation")
        run = self.first_mission(edda)
        self.walk(edda, "onward")

        self.telnet(edda, f"mission abandon {run.pk}")

        run.refresh_from_db()
        self.assertEqual(run.status, MissionStatus.ABANDONED)
        self.assertInRoom(edda, "Salvation, room 2")

        self.walk(edda, "onward", "academy")
        self.assertEqual(self.teacher_offers(edda), {TEACHING})
        for held in (self.hollow, self.ruin):
            CharacterResonanceFactory(character_sheet=edda.sheet_data, resonance=held)
        with force_check_outcome(ensure_canonical_check_outcome("Success")):
            learned = self.api(edda.db_account).post(
                f"/api/magic/anima-ritual/define/?character_sheet={edda.sheet_data.pk}",
                {
                    "name": "The Vigil",
                    "description": "She keeps a candle lit.",
                    "stat_id": Trait.objects.get(name="willpower").pk,
                    "skill_id": self.ritualism.pk,
                    "primal_resonance_id": self.hollow.pk,
                    "outward_resonance_id": self.ruin.pk,
                },
                format="json",
            )
        self.assertEqual(learned.status_code, 201, learned.content)
        self.assertIsNotNone(get_character_anima_ritual(edda))

    def test_signing_in_with_no_location_puts_her_where_she_signed_out(self) -> None:
        edda = self.approve("Edda", "salvation")
        self.walk(edda, "onward")

        self.leave(edda)
        self.assertIsNone(edda.location)
        self.arrive(edda)

        self.assertInRoom(edda, "Salvation, room 2")
        self.assertEqual(edda.home.db_key, f"{FIRST_STEPS.MARK} Salvation, room 1")
