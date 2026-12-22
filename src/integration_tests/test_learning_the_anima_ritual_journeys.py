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

from unittest import mock

from django.urls import reverse
from django.utils import timezone
from evennia.utils.ansi import strip_ansi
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
from world.magic.factories import (
    CharacterResonanceFactory,
    ResonanceFactory,
    TechniqueStyleFactory,
    ensure_conversion_pairs,
)
from world.magic.models import PendingAlteration
from world.magic.services.alterations import enforce_advancement_gate
from world.magic.services.anima import get_character_anima_ritual
from world.missions.constants import ExternalAct, OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionTemplateFactory,
)
from world.missions.services.run import staff_assign_mission
from world.narrative.models import NarrativeMessageDelivery
from world.npc_services.constants import OfferKind
from world.npc_services.factories import NPCRoleFactory, NPCServiceOfferFactory
from world.npc_services.functionaries import place_functionary
from world.npc_services.models import AnimaRitualOfferDetails
from world.progression.factories import CharacterPathHistoryFactory
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.skills.factories import MagicSkillFactory, SkillFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.factories import StatTraitFactory
from world.traits.services import ensure_canonical_check_outcome

DEFINE = "/api/magic/anima-ritual/define/"
RESONANCES = "/api/magic/anima-ritual/resonances/"
START = "/api/npc-services/interactions/start/"
NOT_HERE = "That cannot be done now. No Ritual Teacher functionary is here."


class _TheTeacherIsPlaced(JourneyCase):
    """Wren stands in the Practice Hall with Magister Orrin, who can teach her."""

    def setUp(self) -> None:
        super().setUp()
        _celestial, primal, abyssal = ensure_conversion_pairs()
        self.reflection = MagicSkillFactory(name="Reflection")
        self.villainy = MagicSkillFactory(name="Villainy")
        primal.skill = self.reflection
        primal.save()
        abyssal.skill = self.villainy
        abyssal.save()
        self.hollow = ResonanceFactory(name="Hollow", affinity=primal)
        self.ruin = ResonanceFactory(name="Ruin", affinity=abyssal)
        self.willpower = StatTraitFactory(name="willpower")
        self.ritualism = SkillFactory(name="Ritualism")
        self.outcomes = {
            name: ensure_canonical_check_outcome(name) for name in CANONICAL_OUTCOME_LEVELS
        }

        self.hall = self.published_room("The Practice Hall")
        self.lantern = self.published_room("The Lantern")
        self.wren = self.newcomer("Wren")

        self.pool = ConsequencePoolFactory(name="Learning a ritual")
        self.bad = ConsequenceFactory(
            outcome_tier=self.outcomes["Failure"], label="A mark that fades by morning"
        )
        ConsequencePoolEntryFactory(pool=self.pool, consequence=self.bad)
        ConsequenceEffectFactory(
            consequence=self.bad,
            effect_type=EffectType.MAGICAL_SCARS,
            condition_severity=1,
            scar_is_cosmetic=True,
        )
        self.role = NPCRoleFactory(name="Ritual Teacher")
        self.offer = NPCServiceOfferFactory(
            role=self.role,
            kind=OfferKind.ANIMA_RITUAL,
            label="Learn your anima ritual",
            check_difficulty_level=2,
        )
        self.details = AnimaRitualOfferDetails.objects.create(
            offer=self.offer, consequence_pool=self.pool
        )
        self.orrin = place_functionary(
            role=self.role, room=self.hall.room_profile, name_override="Magister Orrin"
        )

    def published_room(self, name: str):
        room = self.make_room(name)
        room.room_profile.published_at = timezone.now()
        room.room_profile.save()
        return room

    def newcomer(self, name: str, *, room=None):
        """A played character in the hall who holds Hollow and Ruin and has no ritual."""
        character = self.make_player(name, room=room or self.hall)
        for held in (self.hollow, self.ruin):
            CharacterResonanceFactory(character_sheet=character.sheet_data, resonance=held)
        return character

    def body(self, who) -> dict:
        return {
            "character_sheet_id": who.sheet_data.pk,
            "name": f"The Vigil of {who.key}",
            "description": "She keeps a candle lit and speaks her losses to it.",
            "stat_id": self.willpower.pk,
            "skill_id": self.ritualism.pk,
            "primal_resonance_id": self.hollow.pk,
            "outward_resonance_id": self.ruin.pk,
        }

    def create(self, who, *, account=None):
        client = self.api(account or self.account_of(who))
        return client.post(DEFINE, self.body(who), format="json")

    def teacher_shown(self, who, *, account=None) -> dict | None:
        """Who the sheet says teaches the ritual, or None when it shows the create button."""
        answer = self.api(account or self.account_of(who)).get(
            RESONANCES, {"character_sheet_id": who.sheet_data.pk}
        )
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
                who = self.newcomer(f"Student of {name}")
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
        enforce_advancement_gate(self.wren.sheet_data)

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
        with (
            mock.patch(
                "world.checks.consequence_resolution.apply_resolution", side_effect=RuntimeError
            ),
            self.assertLogs("world.npc_services.anima_ritual_teaching", "ERROR"),
        ):
            answer = self.create(self.wren)

        self.assertEqual(answer.status_code, status.HTTP_201_CREATED, answer.data)
        self.assertEqual(answer.data["message"], "")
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
                who = self.newcomer(f"Student when {case}", room=self.lantern)
                self.assertIsNotNone(self.teacher_shown(who))
                before = getattr(row, field)
                setattr(row, field, value)
                row.save()

                self.assertMadeWithNoRoll(who)

                setattr(row, field, before)
                row.save()

    def test_removing_the_teacher_brings_the_button_back(self) -> None:
        self.orrin.delete()

        self.assertMadeWithNoRoll(self.wren)

    def test_a_story_npcs_sheet_keeps_the_button(self) -> None:
        """TehomCD: "keep it for NPC sheets so a GM could have an anima ritual that involves
        a player"."""
        hobb = self.newcomer("Hobb", room=self.lantern)
        entry = hobb.sheet_data.roster_entry
        entry.move_to_roster(RosterFactory(roster_type=RosterType.NPC))

        self.assertMadeWithNoRoll(hobb)

    def test_staff_make_a_players_ritual_with_no_roll_but_learn_their_own(self) -> None:
        warden = self.newcomer("Warden", room=self.lantern)
        account = self.account_of(warden)
        account.is_staff = True
        account.save()

        self.assertMadeWithNoRoll(self.wren, account=account)
        self.assertIsNotNone(self.teacher_shown(warden))
        self.assertEqual(self.create(warden).data["detail"], NOT_HERE)


class AMissionStepWaitsForTheRitual(_TheTeacherIsPlaced):
    def setUp(self) -> None:
        super().setUp()
        self.template = MissionTemplateFactory(name="First Lessons")
        self.step = MissionNodeFactory(template=self.template, key="learn", is_entry=True)
        self.after = MissionNodeFactory(template=self.template, key="after")
        MissionOptionFactory(
            node=self.step,
            order=0,
            option_kind=OptionKind.EXTERNAL_ACT,
            source_kind=OptionSource.AUTHORED,
            required_act=ExternalAct.ANIMA_RITUAL_LEARNED,
            branch_target=self.after,
        ).full_clean()

    def assertStepIs(self, mission, node) -> None:  # noqa: N802
        mission.refresh_from_db()
        self.assertEqual(mission.current_node, node)

    def test_the_step_moves_on_when_she_learns_her_ritual(self) -> None:
        mission = staff_assign_mission(self.template, self.wren)
        self.assertStepIs(mission, self.step)

        self.create(self.wren)

        self.assertStepIs(mission, self.after)

    def test_the_step_moves_on_when_the_sheet_makes_the_ritual(self) -> None:
        self.orrin.delete()
        mission = staff_assign_mission(self.template, self.wren)

        self.create(self.wren)

        self.assertStepIs(mission, self.after)

    def test_a_character_who_has_a_ritual_passes_the_step_at_once(self) -> None:
        self.create(self.wren)

        mission = staff_assign_mission(self.template, self.wren)

        self.assertStepIs(mission, self.after)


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
        ):
            with self.subTest(field):
                answer = self.client.post(url, {**self.change_post(url), field: value})
                self.assertEqual(answer.status_code, status.HTTP_200_OK)
                self.assertContains(answer, sentence)
