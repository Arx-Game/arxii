"""Journeys for learning a first anima ritual from an NPC (#5603).

Wren was approved with no anima ritual. Magister Orrin stands in the Practice Hall and his role
has an Anima Ritual offer, so the sheet sends her to him: she talks to him, designs her ritual
in the same form the sheet used (#5210), and a roll follows. The web form posts to ``POST
/api/magic/anima-ritual/define/`` and the sheet reads ``GET /api/magic/anima-ritual/resonances/``.

Owner rulings (TehomCD, on #5603): the ritual is hers whatever the roll says and is the same on
every result; a bad roll leaves an "essentially cosmetic" side effect and a critical one a bonus;
placing the NPC turns the sheet's button off for players and keeps it for NPC sheets.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar
from unittest import mock

from django.urls import reverse
from django.utils import timezone
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache
from rest_framework import status

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from integration_tests.harness import AdminJourneyCase, JourneyCase
from world.checks.constants import EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.services import difficulty_points
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import PathFactory
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.services import has_condition
from world.magic.constants import GiftKind
from world.magic.factories import (
    CharacterResonanceFactory,
    GiftFactory,
    GiftUnlockFactory,
    ResonanceFactory,
    TechniqueStyleFactory,
    ensure_conversion_pairs,
)
from world.magic.models import PendingAlteration
from world.magic.services.anima import get_character_anima_ritual
from world.missions.constants import ExternalAct, OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.services.run import staff_assign_mission
from world.narrative.models import NarrativeMessageDelivery
from world.npc_services.constants import OfferKind
from world.npc_services.factories import (
    MissionOfferDetailsFactory,
    NPCRoleFactory,
    NPCServiceOfferFactory,
)
from world.npc_services.functionaries import place_functionary
from world.npc_services.models import AnimaRitualOfferDetails, NPCStanding
from world.progression.factories import (
    CharacterPathHistoryFactory,
    ExperiencePointsDataFactory,
)
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.skills.factories import MagicSkillFactory, SkillFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.factories import StatTraitFactory
from world.traits.models import CheckOutcome
from world.traits.services import ensure_canonical_check_outcome

if TYPE_CHECKING:
    from django.db.models import Model

DEFINE = "/api/magic/anima-ritual/define/"
RESONANCES = "/api/magic/anima-ritual/resonances/"
START = "/api/npc-services/interactions/start/"
NOT_HERE = "That cannot be done now. No Ritual Teacher functionary is here."
LEARNED = "The candle is yours to light now."
CLOSING = "Orrin sets the matches down. He would like to hear how it goes."
JOURNAL = "/api/missions/journal/"


class _TheTeacherIsPlaced(JourneyCase):
    """Wren stands in the Practice Hall with Magister Orrin, who can teach her."""

    #: The model and key of each row the scenario keeps, by the name a test reads it under.
    kept: ClassVar[dict[str, tuple[type[Model], int]]] = {}

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        _celestial, primal, abyssal = ensure_conversion_pairs()
        for affinity, skill in ((primal, "Reflection"), (abyssal, "Villainy")):
            affinity.skill = MagicSkillFactory(name=skill)
            affinity.save()
        hollow = ResonanceFactory(name="Hollow", affinity=primal)
        ruin = ResonanceFactory(name="Ruin", affinity=abyssal)
        outcomes = {name: ensure_canonical_check_outcome(name) for name in CANONICAL_OUTCOME_LEVELS}

        hall = cls.published_room("The Practice Hall")
        lantern = cls.published_room("The Lantern")

        pool = ConsequencePoolFactory(name="Learning a ritual")
        bad = ConsequenceFactory(
            outcome_tier=outcomes["Failure"], label="A mark that fades by morning"
        )
        ConsequencePoolEntryFactory(pool=pool, consequence=bad)
        ConsequenceEffectFactory(
            consequence=bad,
            effect_type=EffectType.MAGICAL_SCARS,
            condition_severity=1,
            scar_is_cosmetic=True,
        )
        role = NPCRoleFactory(name="Ritual Teacher")
        offer = NPCServiceOfferFactory(
            role=role,
            kind=OfferKind.ANIMA_RITUAL,
            label="Learn your anima ritual",
            check_difficulty_level=2,
        )
        details = AnimaRitualOfferDetails.objects.create(offer=offer, consequence_pool=pool)
        orrin = place_functionary(role=role, room=hall.room_profile, name_override="Magister Orrin")
        cls.keep(
            hollow=hollow,
            ruin=ruin,
            willpower=StatTraitFactory(name="willpower"),
            ritualism=SkillFactory(name="Ritualism"),
            hall=hall,
            lantern=lantern,
            pool=pool,
            role=role,
            offer=offer,
            details=details,
            orrin=orrin,
            wren=cls.newcomer("Wren", room=hall, holds=(hollow, ruin)),
        )

    @classmethod
    def keep(cls, **rows: Model) -> None:
        """Remember these rows by key. The class holds no instance, and each test reads its own
        copy, so what one test changes never reaches the next."""
        kept = {name: (type(row), row.pk) for name, row in rows.items()}
        cls.kept = {**cls.kept, **kept}
        flush_cache()

    @classmethod
    def kept_row(cls, name: str) -> Model:
        """A kept row read again, for a class that adds to the scenario."""
        model, pk = cls.kept[name]
        return model.objects.get(pk=pk)

    def setUp(self) -> None:
        super().setUp()
        for name, (model, pk) in self.kept.items():
            setattr(self, name, model.objects.get(pk=pk))
        self.outcomes = {row.name: row for row in CheckOutcome.objects.all()}

    @classmethod
    def published_room(cls, name: str):
        room = cls.make_room(name)
        room.room_profile.published_at = timezone.now()
        room.room_profile.save()
        return room

    @classmethod
    def newcomer(cls, name: str, *, room, holds):
        """A played character in ``room`` who holds these resonances and has no ritual."""
        character = cls.make_player(name, room=room)
        for held in holds:
            CharacterResonanceFactory(character_sheet=character.sheet_data, resonance=held)
        return character

    def another(self, name: str, *, room=None):
        """A second newcomer, in the hall unless told otherwise."""
        return self.newcomer(name, room=room or self.hall, holds=(self.hollow, self.ruin))

    def about(self, who, url: str) -> str:
        """The page names the character it is about, whoever the tab plays (#5593)."""
        return f"{url}?character_sheet={who.sheet_data.pk}"

    def body(self, who) -> dict:
        return {
            "name": f"The Vigil of {who.key}",
            "description": "She keeps a candle lit and speaks her losses to it.",
            "stat_id": self.willpower.pk,
            "skill_id": self.ritualism.pk,
            "primal_resonance_id": self.hollow.pk,
            "outward_resonance_id": self.ruin.pk,
        }

    def create(self, who, *, account=None):
        client = self.api(account or self.account_of(who))
        return client.post(self.about(who, DEFINE), self.body(who), format="json")

    def teacher_shown(self, who, *, account=None) -> dict | None:
        """Who the sheet says teaches the ritual, or None when it shows the create button."""
        answer = self.api(account or self.account_of(who)).get(self.about(who, RESONANCES))
        self.assertEqual(answer.status_code, status.HTTP_200_OK, answer.data)
        return answer.data["teacher"]

    def notices(self, who) -> list[str]:
        return list(
            NarrativeMessageDelivery.objects.filter(recipient_character_sheet=who.sheet_data)
            .order_by("pk")
            .values_list("message__body", flat=True)
        )

    def assertMadeWithNoRoll(self, who, *, account=None) -> None:  # noqa: N802
        self.assertIsNone(self.teacher_shown(who, account=account))
        with force_check_outcome(self.outcomes["Failure"]) as capture:
            answer = self.create(who, account=account)
        self.assertEqual(answer.status_code, status.HTTP_201_CREATED, answer.data)
        self.assertEqual(answer.data["message"], "")
        self.assertEqual(capture.calls, [])
        self.assertIsNotNone(get_character_anima_ritual(who))


class LearningFromTheTeacher(_TheTeacherIsPlaced):
    def test_every_result_makes_the_same_ritual(self) -> None:
        """TehomCD: "it has no influence over the animal ritual at all"."""
        for name, outcome in self.outcomes.items():
            with self.subTest(result=name):
                who = self.another(f"Student of {name}")
                with force_check_outcome(outcome):
                    answer = self.create(who)
                self.assertEqual(answer.status_code, status.HTTP_201_CREATED, answer.data)
                sheet = self.api(self.account_of(who)).get(
                    f"/api/character-sheets/{who.sheet_data.pk}/"
                )
                self.assertEqual(
                    sheet.data["magic"]["anima_ritual"],
                    {
                        "stat": "willpower",
                        "skill": "Ritualism",
                        "primal_resonance": "Hollow",
                        "outward_resonance": "Ruin",
                        "description": "She keeps a candle lit and speaks her losses to it.",
                    },
                )
                # Alone with no scene running, she reads the roll in the form's reply.
                self.assertIn(name, answer.data["message"])

    def test_the_roll_adds_her_paths_skill_and_reflection_only(self) -> None:
        """TehomCD: "their path skill and reflection". The outward pick's skill stays out."""
        weaving = MagicSkillFactory(name="Weaving the Weft")
        path = PathFactory(style=TechniqueStyleFactory(name="Weaving", skill=weaving))
        CharacterPathHistoryFactory(character=self.wren.sheet_data, path=path)

        with force_check_outcome(self.outcomes["Success"]) as capture:
            self.create(self.wren)

        (roll,) = capture.calls
        self.assertEqual(
            {term.trait.name for term in roll.extra_traits}, {"Weaving the Weft", "Reflection"}
        )
        self.assertEqual(
            set(roll.check_type.traits.values_list("trait__name", flat=True)),
            {"willpower", "Ritualism"},
        )
        self.assertEqual(roll.target_difficulty, difficulty_points(2))

    def test_a_failure_leaves_a_cosmetic_scar_that_holds_nothing_back(self) -> None:
        with force_check_outcome(self.outcomes["Failure"]):
            answer = self.create(self.wren)

        self.assertIn("A mark that fades by morning", answer.data["message"])
        scar = PendingAlteration.objects.get(character=self.wren.sheet_data)
        self.assertEqual((scar.tier, scar.is_cosmetic), (1, True))
        self.assertIn(
            "A cosmetic Mage Scar (tier 1) is queued. Describe it when you like; it does not "
            "hold back advancement.",
            self.notices(self.wren),
        )
        unlock = GiftUnlockFactory(gift=GiftFactory(name="Sight", kind=GiftKind.MINOR), xp_cost=25)
        ExperiencePointsDataFactory(
            account=self.account_of(self.wren), total_earned=30, total_spent=0
        )
        self.assertIn(
            "Unlocked Sight for 25 XP.", self.telnet(self.wren, f"learn gift {unlock.pk}")
        )

    def test_a_critical_success_gives_what_staff_wrote_for_it(self) -> None:
        steady = ConditionTemplateFactory(name="Steady Hands")
        gift = ConsequenceFactory(
            outcome_tier=self.outcomes["Critical Success"], label="Her hands stop shaking"
        )
        ConsequencePoolEntryFactory(pool=self.pool, consequence=gift)
        ConsequenceEffectFactory(
            consequence=gift, effect_type=EffectType.APPLY_CONDITION, condition_template=steady
        )

        with force_check_outcome(self.outcomes["Critical Success"]):
            answer = self.create(self.wren)

        self.assertIn("Her hands stop shaking", answer.data["message"])
        self.assertTrue(has_condition(self.wren, steady))
        self.assertIsNotNone(get_character_anima_ritual(self.wren))

    def test_a_broken_outcome_still_leaves_her_the_ritual(self) -> None:
        """She reads the roll, since anyone in the room already has, and loses only what the
        outcome would have done."""
        with (
            force_check_outcome(self.outcomes["Failure"]),
            mock.patch(
                "world.checks.consequence_resolution.apply_resolution", side_effect=RuntimeError
            ),
            self.assertLogs("world.npc_services.anima_ritual_teaching", "ERROR"),
        ):
            answer = self.create(self.wren)

        self.assertEqual(answer.status_code, status.HTTP_201_CREATED, answer.data)
        self.assertIn("Failure", answer.data["message"])
        self.assertFalse(PendingAlteration.objects.filter(character=self.wren.sheet_data).exists())
        self.assertIsNotNone(get_character_anima_ritual(self.wren))

    def test_the_offer_opens_the_form_and_closes_once_she_has_a_ritual(self) -> None:
        client = self.api(self.account_of(self.wren))
        started = client.post(START, {"role_id": self.role.pk}, format="json")
        self.assertEqual(started.status_code, status.HTTP_201_CREATED, started.data)
        (offered,) = started.data["available_offers"]
        self.assertEqual(
            (offered["kind"], offered["label"]), ("anima_ritual", "Learn your anima ritual")
        )
        client.post("/api/npc-services/interactions/end/", {}, format="json")

        # Telnet has no form, so the teacher says where it is, and nothing is made.
        self.telnet(self.wren, "hire Ritual Teacher")
        told = strip_ansi(self.telnet(self.wren, f"hire offer {self.offer.pk}"))
        self.assertIn("Magister Orrin is ready to teach you.", told)
        self.assertIsNone(get_character_anima_ritual(self.wren))

        self.create(self.wren)
        again = client.post(START, {"role_id": self.role.pk}, format="json")
        self.assertEqual(again.data["available_offers"], [])


class TheSheetSendsHerToTheTeacher(_TheTeacherIsPlaced):
    def test_the_sheet_names_the_teacher_and_a_create_elsewhere_is_refused(self) -> None:
        self.wren.location = self.lantern
        self.wren.save()

        self.assertEqual(
            self.teacher_shown(self.wren), {"name": "Magister Orrin", "room": "The Practice Hall"}
        )
        answer = self.create(self.wren)

        self.assertEqual(answer.status_code, status.HTTP_400_BAD_REQUEST, answer.data)
        self.assertEqual(answer.data["detail"], NOT_HERE)
        self.assertIsNone(get_character_anima_ritual(self.wren))

    def test_a_character_out_of_the_world_is_not_in_the_teachers_room(self) -> None:
        self.wren.location = None
        self.wren.save()

        self.assertEqual(self.create(self.wren).data["detail"], NOT_HERE)

    def test_the_teacher_in_her_own_room_is_the_one_she_learns_from(self) -> None:
        place_functionary(
            role=self.role, room=self.lantern.room_profile, name_override="Sister Ash"
        )
        self.wren.location = self.lantern
        self.wren.save()

        self.assertEqual(
            self.teacher_shown(self.wren), {"name": "Sister Ash", "room": "The Lantern"}
        )
        self.assertEqual(self.create(self.wren).status_code, status.HTTP_201_CREATED)

    def test_a_teacher_she_cannot_learn_from_leaves_her_the_button(self) -> None:
        """Each case is undone before the next, so each one alone brings the button back."""
        profile = self.hall.room_profile
        cases = {
            "the role is switched off": (self.role, "is_active", False),
            "the placement is switched off": (self.orrin, "is_active", False),
            "the room is not published": (profile, "published_at", None),
            "the offer's rule refuses her": (
                self.offer,
                "eligibility_rule",
                {"leaf": "min_character_level", "params": {"level": 20}},
            ),
        }
        for case, (row, field, value) in cases.items():
            with self.subTest(case):
                who = self.another(f"Student when {case}", room=self.lantern)
                self.assertIsNotNone(self.teacher_shown(who))
                before = getattr(row, field)
                setattr(row, field, value)
                row.save()

                self.assertMadeWithNoRoll(who)

                setattr(row, field, before)
                row.save()

    def test_a_teacher_who_turns_her_away_leaves_her_the_button(self) -> None:
        """Orrin dislikes Wren, so he offers her nothing, and nobody sends her to him."""
        client = self.api(self.account_of(self.wren))
        client.post(START, {"role_id": self.role.pk}, format="json")
        client.post("/api/npc-services/interactions/end/", {}, format="json")
        self.orrin.refresh_from_db()
        standing, _ = NPCStanding.objects.get_or_create(
            persona=self.wren.sheet_data.primary_persona, npc_persona=self.orrin.persona
        )
        standing.affection = -5
        standing.save()

        started = client.post(START, {"role_id": self.role.pk}, format="json")

        self.assertEqual(started.data["available_offers"], [])
        self.assertMadeWithNoRoll(self.wren)

    def test_a_teacher_resting_from_her_errand_leaves_her_the_button(self) -> None:
        """Wren takes an errand from Orrin, and he offers her nothing more for a day."""
        errand = MissionOfferDetailsFactory(
            offer=NPCServiceOfferFactory(role=self.role, kind=OfferKind.MISSION, label="An errand"),
            mission_template=MissionTemplateFactory(name="An errand"),
        )
        MissionNodeFactory(template=errand.mission_template, is_entry=True)
        self.assertIsNotNone(self.teacher_shown(self.wren))

        self.telnet(self.wren, "hire Ritual Teacher")
        self.assertIn(
            "Mission 'An errand' accepted.",
            self.telnet(self.wren, f"hire offer {errand.offer.pk}"),
        )

        started = self.api(self.account_of(self.wren)).post(
            START, {"role_id": self.role.pk}, format="json"
        )
        self.assertEqual(started.data["available_offers"], [])
        self.assertMadeWithNoRoll(self.wren)

    def test_removing_the_teacher_brings_the_button_back(self) -> None:
        self.orrin.delete()

        self.assertMadeWithNoRoll(self.wren)

    def test_a_story_npcs_sheet_keeps_the_button(self) -> None:
        """TehomCD: "keep it for NPC sheets so a GM could have an anima ritual that involves
        a player"."""
        hobb = self.another("Hobb", room=self.lantern)
        entry = hobb.sheet_data.roster_entry
        entry.move_to_roster(RosterFactory(roster_type=RosterType.NPC))

        self.assertMadeWithNoRoll(hobb)

    def test_staff_make_a_players_ritual_with_no_roll_but_learn_their_own(self) -> None:
        warden = self.another("Warden", room=self.lantern)
        account = self.account_of(warden)
        account.is_staff = True
        account.save()

        self.assertMadeWithNoRoll(self.wren, account=account)
        self.assertIsNotNone(self.teacher_shown(warden))
        self.assertEqual(self.create(warden).data["detail"], NOT_HERE)


class AMissionStepWaitsForTheRitual(_TheTeacherIsPlaced):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        template = MissionTemplateFactory(name="First Lessons")
        step = MissionNodeFactory(template=template, key="learn", is_entry=True)
        after = MissionNodeFactory(template=template, key="after")
        MissionOptionFactory(
            node=step,
            order=0,
            option_kind=OptionKind.EXTERNAL_ACT,
            source_kind=OptionSource.AUTHORED,
            required_act=ExternalAct.ANIMA_RITUAL_LEARNED,
            authored_ic_framing=LEARNED,
            branch_target=after,
        ).full_clean()
        cls.keep(template=template, step=step, after=after)

    def assertWaiting(self, mission) -> None:  # noqa: N802
        mission.refresh_from_db()
        self.assertEqual(mission.current_node, self.step)
        self.assertNotIn(LEARNED, "\n".join(self.notices(self.wren)))

    def assertMovedOn(self, mission) -> None:  # noqa: N802
        """The mission is on its next step and she read the line staff wrote for this one."""
        mission.refresh_from_db()
        self.assertEqual(mission.current_node, self.after)
        self.assertIn(LEARNED, "\n".join(self.notices(self.wren)))

    def test_the_step_moves_on_when_she_learns_her_ritual(self) -> None:
        mission = staff_assign_mission(self.template, self.wren)
        self.assertWaiting(mission)

        self.create(self.wren)

        self.assertMovedOn(mission)

    def test_the_step_moves_on_when_the_sheet_makes_the_ritual(self) -> None:
        self.orrin.delete()
        mission = staff_assign_mission(self.template, self.wren)

        self.create(self.wren)

        self.assertMovedOn(mission)

    def test_a_character_who_has_a_ritual_passes_the_step_at_once(self) -> None:
        self.create(self.wren)

        mission = staff_assign_mission(self.template, self.wren)

        self.assertMovedOn(mission)


class TheLessonEndsTheMission(_TheTeacherIsPlaced):
    """Orrin's errand is over once she has her ritual, and he wants to hear about it (#5686)."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        errand = MissionTemplateFactory(
            name="A Candle of Her Own", epilogue=CLOSING, report_to_role=cls.kept_row("role")
        )
        lesson = MissionOptionFactory(
            node=MissionNodeFactory(template=errand, key="learn", is_entry=True),
            order=0,
            option_kind=OptionKind.EXTERNAL_ACT,
            source_kind=OptionSource.AUTHORED,
            required_act=ExternalAct.ANIMA_RITUAL_LEARNED,
            authored_ic_framing="Learn a ritual from Orrin.",
        )
        MissionOptionRouteFactory(
            option=lesson, outcome_tier=None, target_node=None, outcome_text=LEARNED
        )
        cls.keep(errand=errand)

    def setUp(self) -> None:
        super().setUp()
        self.connect_telnet(self.wren)
        self.mission = staff_assign_mission(self.errand, self.wren)
        self.watch(self.wren)

    def pings(self) -> int:
        """How often her open pages were told that a mission of hers changed."""
        ping = {"mission_changed": ((), {})}
        return sum(kwargs == ping for _args, kwargs in self.mailbox(self.wren).calls)

    def journal_shows(self) -> tuple[str, str]:
        """The status and closing text of the mission in the journal her page fetches."""
        answer = self.api(self.account_of(self.wren)).get(JOURNAL)
        (entry,) = answer.data["results"]
        return entry["status"], entry["epilogue"]

    def test_she_reads_the_ending_and_finds_the_mission_waiting_for_her_report(self) -> None:
        self.assertEqual(self.journal_shows(), ("active", ""))

        with self.captureOnCommitCallbacks() as after_the_save:
            self.assertEqual(self.create(self.wren).status_code, status.HTTP_201_CREATED)
        self.assertEqual(self.pings(), 0, "a page told before the save reads the old journal")
        for callback in after_the_save:
            callback()

        # On the web her page is told to fetch the journal, which lists the mission as waiting.
        self.assertEqual(self.pings(), 1)
        self.assertEqual(self.journal_shows(), ("resolved", CLOSING))

        # On telnet she is told both texts, finds the mission waiting, and can read it again.
        said = self.said(self.wren)
        self.assertLess(said.index(LEARNED), said.index(CLOSING))
        self.assertIn(
            f"[#{self.mission.pk}] A Candle of Her Own (resolved)",
            self.telnet(self.wren, "mission"),
        )
        self.assertIn(CLOSING, self.telnet(self.wren, f"mission beat {self.mission.pk}"))

        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.wren, f"mission report {self.mission.pk} style=humble")
        self.assertEqual(self.pings(), 2)
        self.assertEqual(self.journal_shows(), ("complete", CLOSING))


class StaffWriteTheTeacher(_TheTeacherIsPlaced, AdminJourneyCase):
    """The admin pages refuse what would harm a new character or strand her."""

    def save_details(self) -> str:
        url = reverse("admin:arxii_animaritualofferdetails_change", args=[self.details.pk])
        answer = self.client.post(url, self.change_post(url))
        return "" if answer.status_code == status.HTTP_302_FOUND else answer.content.decode()

    def test_a_pool_that_is_worse_than_cosmetic_is_refused(self) -> None:
        self.assertEqual(self.save_details(), "")
        deadly = ConsequenceFactory(
            outcome_tier=self.outcomes["Critical Failure"],
            label="Burned out",
            character_loss=True,
        )
        lasting = ConsequenceFactory(
            outcome_tier=self.outcomes["Critical Failure"], label="A deep scar"
        )
        ConsequenceEffectFactory(
            consequence=lasting, effect_type=EffectType.MAGICAL_SCARS, condition_severity=2
        )
        for row in (deadly, lasting):
            ConsequencePoolEntryFactory(pool=self.pool, consequence=row)

        page = self.save_details()

        self.assertIn("Burned out can kill the character.", page)
        self.assertIn("A deep scar gives a Mage Scar that is not cosmetic", page)

    def test_required_content_says_what_stops_the_lesson(self) -> None:
        """An outcome added to the pool afterwards never passes the offer page's own check, so
        the panel staff read is what catches it."""
        self.assertEqual(self.listed_as_missing(), [])

        deadly = ConsequenceFactory(
            outcome_tier=self.outcomes["Critical Failure"],
            label="Burned out",
            character_loss=True,
        )
        ConsequencePoolEntryFactory(pool=self.pool, consequence=deadly)
        self.orrin.is_active = False
        self.orrin.save()

        self.assertEqual(
            self.listed_as_missing(),
            [
                "Ritual Teacher: Burned out can kill the character",
                "No NPC who teaches the anima ritual stands in a published room",
            ],
        )

    def listed_as_missing(self) -> list[str]:
        """What the Required content panel says about the lesson; each line is on the page."""
        panel = self.client.get(reverse("admin_ops_required_content"))
        rows = [
            row
            for row in panel.context["snapshot"].missing_tuning
            if row.dependency.key == "anima-ritual-teacher"
        ]
        lines = [line for row in rows for line in row.result.missing]
        for line in lines:
            self.assertContains(panel, line)
        return lines

    def test_an_offer_that_charges_or_hides_the_lesson_is_refused(self) -> None:
        url = reverse("admin:arxii_npcserviceoffer_change", args=[self.offer.pk])
        for field, value, sentence in (
            ("ap_cost", "5", "The first ritual is free."),
            ("rapport_requirement", "50", "no higher than the role"),
            ("cooldown", "1 00:00:00", "A character learns one ritual only."),
            ("draw_mode", "pool", "Set the draw mode to Menu."),
        ):
            with self.subTest(field):
                answer = self.client.post(url, {**self.change_post(url), field: value})
                self.assertEqual(answer.status_code, status.HTTP_200_OK)
                self.assertContains(answer, sentence)
