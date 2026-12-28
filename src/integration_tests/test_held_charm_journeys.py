"""A charm a cast carries waits for the player character it reaches; the cast never does (#5347).

Ysmay casts Honeyed Words at Hobb in the Lantern. The technique warms him (Warmed, a plain
condition that changes nothing about how he acts) and charms him (Charmed, a condition in a
behaviour-changing category). A perk her thread for the technique holds, Wolf's Hunger, can
carry a charm of its own.

The maintainer's ruling this pins (2026-11-30): every behaviour-changing condition, whether a
vow perk's added effect, the technique's own applied conditions or a thread perk carries it,
lands held and waits for the target's answer. Accepting lets it take hold, declining removes only
the held condition, and the rest of the cast always resolves at once. An NPC target, or the
caster herself, gets it at once, as for a vow perk's nudge.

What each journey asserts the player was told or saw: the offer line Hobb is told, the dispatch
reply to an accept, the typed ``nudge`` replies, and the condition list the web client reads
(the plain list, the list of nudges waiting for him, and which part of the cast offers each).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import patch

from django.test import tag
from django.utils import timezone
from evennia.objects.models import ObjectDB

from actions.factories import ActionTemplateFactory
from commands import pending_actions
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.constants import (
    Allegiance,
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
    DurationType,
    StackBehavior,
)
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionConditionInteractionFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import get_settle_config, settled_effects_tick
from world.magic.constants import TargetKind
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    ResonanceFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    ThreadPerkAppliedConditionFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models import Technique, Thread
from world.magic.models.techniques import ConditionTargetKind
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.action_models import SceneActionRequest
from world.scenes.factories import SceneFactory
from world.scenes.tests.cast_test_helpers import grant_technique
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals
from world.vitals.services import get_vitals_consequence_config

CONDITIONS_URL = "/api/conditions/character/"
DISPATCH_URL = "/api/actions/characters/{}/dispatch/"


class _YsmayCharmsHobb(JourneyCase):
    """Ysmay knows Honeyed Words, which warms and charms whoever it reaches; Hobb is beside her."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.room = self.make_room("The Lantern")
        self.scene = SceneFactory(room=self.room)
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        self.action_template = ActionTemplateFactory(check_type=check_type)
        self.warmed = ConditionTemplateFactory(
            name="Warmed", default_duration_type=DurationType.UNTIL_CURED
        )
        self.charmed = self.behaviour_changing("Charmed")
        self.honeyed_words = self.technique("Honeyed Words")
        self.ysmay = self.player("Ysmay", knows=self.honeyed_words)
        self.hobb = self.player("Hobb")
        self.watch(self.ysmay, self.hobb)

    # -- setup helpers ----------------------------------------------------------

    @staticmethod
    def behaviour_changing(name: str) -> ConditionTemplate:
        category = ConditionCategoryFactory(name="Sways the heart", alters_behavior=True)
        return ConditionTemplateFactory(
            name=name,
            category=category,
            default_duration_type=DurationType.UNTIL_CURED,
            # #5560: the long text read on looking it up, and the line told when it lands.
            description=f"<all about {name}>",
            player_description=f"<{name} lands>",
        )

    def technique(self, name: str) -> Technique:
        """A benign castable technique that lands Warmed on the one it reaches."""
        technique = TechniqueFactory(
            name=name,
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=self.action_template,
        )
        self.row(technique, self.warmed, ConditionTargetKind.ALLY)
        return technique

    @staticmethod
    def row(technique: Technique, condition: ConditionTemplate, kind: ConditionTargetKind) -> None:
        TechniqueAppliedConditionFactory(
            technique=technique, condition=condition, target_kind=kind, minimum_success_level=0
        )

    def player(self, name: str, *, knows: Technique | None = None) -> ObjectDB:
        character = self.make_player(name, room=self.room)
        sheet = character.sheet_data
        if knows is not None:
            grant_technique(sheet.primary_persona, knows)
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        return character

    def hold_perk(self, technique: Technique, *, name: str, charm: ConditionTemplate) -> None:
        """Her thread on ``technique`` holds a perk that lands ``charm`` on the one it reaches."""
        perk = ThreadPerkFactory(name=name)
        ThreadPerkAppliedConditionFactory(
            perk=perk,
            condition=charm,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=0,
            base_severity=1,
            stack_count=1,
        )
        thread = Thread.objects.create(
            owner=self.ysmay.sheet_data,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.TECHNIQUE,
            target_technique=technique,
        )
        ThreadPerkHoldingFactory(thread=thread, perk=perk)
        self.ysmay.threads.invalidate()

    # -- the cast and what it left ----------------------------------------------

    def cast(self, target: ObjectDB | None, technique: Technique | None = None) -> None:
        """Ysmay casts at ``target`` (None: on herself) the way the web client does."""
        pending_actions._LAST_ACTED.clear()
        aim = {} if target is None else {"target_persona_id": target.sheet_data.primary_persona.pk}
        with (
            force_check_outcome(CheckOutcome.objects.get(name="Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            result = self.web(
                self.ysmay,
                "cast_technique",
                technique_id=(technique or self.honeyed_words).pk,
                **aim,
            )
        self.assertTrue(result.detail.success, result.detail.message)

    def request_status(self) -> str:
        return SceneActionRequest.objects.filter(technique__isnull=False).get().status

    def row_of(self, character: ObjectDB, condition: ConditionTemplate) -> tuple[bool, bool] | None:
        """``(is_suppressed, awaiting_consent)`` as the database holds it, None when absent."""
        rows = ConditionInstance.objects.filter(target=character, condition=condition)
        return rows.values_list("is_suppressed", "awaiting_consent").first()

    def conditions_listed(self, character: ObjectDB, **query: str) -> list[dict]:
        """The rows the web client's condition list shows ``character``."""
        response = self.api_as(character).get(CONDITIONS_URL, query)
        self.assertEqual(response.status_code, 200, response.content)
        return sorted(response.json(), key=lambda row: row["name"])

    def names_listed(self, character: ObjectDB, **query: str) -> list[str]:
        return [row["name"] for row in self.conditions_listed(character, **query)]

    def held_pk(self, condition: ConditionTemplate) -> int:
        return (
            ConditionInstance.objects.filter(target=self.hobb, condition=condition)
            .values_list("pk", flat=True)
            .get()
        )

    def answer_by_api(self, instance_pk: int, *, accept: bool) -> dict:
        """Hobb answers through the dispatch endpoint, as the web nudge card does."""
        response = self.api(self.account_of(self.hobb)).post(
            DISPATCH_URL.format(self.hobb.pk),
            {
                "ref": {"backend": "registry", "registry_key": "answer_condition_consent"},
                "kwargs": {"condition_instance_id": instance_pk, "accept": accept},
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()


class ATechniquesCharmWaitsForHobbAndTheCastDoesNot(_YsmayCharmsHobb):
    """Honeyed Words carries Charmed itself: the cast lands on Hobb at once, and Charmed waits."""

    def setUp(self) -> None:
        super().setUp()
        self.row(self.honeyed_words, self.charmed, ConditionTargetKind.ALLY)

    def test_the_cast_resolves_at_once_and_only_the_charm_is_held(self) -> None:
        self.cast(self.hobb)

        # The cast did not wait for Hobb: it resolved, and Warmed is on him now.
        self.assertEqual(self.request_status(), ActionRequestStatus.RESOLVED)
        self.assertEqual(self.row_of(self.hobb, self.warmed), (False, False))
        # Charmed is held, off him until he answers, and he is told who offers it and how.
        self.assertEqual(self.row_of(self.hobb, self.charmed), (True, True))
        self.assertTold(self.hobb, "Ysmay's Honeyed Words reached you and offers Charmed.")
        self.assertTold(self.hobb, "Type 'nudge accept Charmed' to accept it")
        self.assertTold(self.hobb, "Decline, and the rest of the cast stays.")
        # The web shows him Warmed in his list and Charmed among the nudges waiting for him,
        # offered by the technique itself.
        self.assertEqual(self.names_listed(self.hobb), ["Warmed"])
        (waiting,) = self.conditions_listed(self.hobb, awaiting_consent="true")
        self.assertEqual(waiting["name"], "Charmed")
        self.assertEqual(waiting["nudge_source"], "technique")
        self.assertEqual(waiting["nudge_source_name"], "")
        # #5560: the prompt shows the long description, and a charm he has not answered
        # for has not landed, so its landing line is not told.
        self.assertEqual(waiting["description"], "<all about Charmed>")
        self.assertNotTold(self.hobb, "<Charmed lands>")

    def test_the_technique_page_describes_the_charm_it_offers(self) -> None:
        """#5560: a technique's effect summary shows a condition's long description."""
        response = self.api(self.account_of(self.ysmay)).get(
            f"/api/magic/techniques/{self.honeyed_words.pk}/"
        )

        self.assertEqual(response.status_code, 200, response.content)
        summary = response.json()["effect_summary"]
        described = {row["name"]: row["description"] for row in summary["applies"]}
        self.assertEqual(described["Charmed"], "<all about Charmed>")

    def test_accepting_over_the_api_lets_the_charm_take_hold(self) -> None:
        self.cast(self.hobb)

        with self.captureOnCommitCallbacks(execute=True):
            answer = self.answer_by_api(self.held_pk(self.charmed), accept=True)

        self.assertTrue(answer["success"], answer)
        self.assertEqual(answer["message"], "You accept Charmed. It takes hold of you.")
        self.assertEqual(self.row_of(self.hobb, self.charmed), (False, False))
        self.assertEqual(self.names_listed(self.hobb), ["Charmed", "Warmed"])
        # #5560: accepting is the moment it lands, so he is told its line then, once.
        self.assertEqual(self.mailbox(self.hobb).lines.count("<Charmed lands>"), 1)

    def test_a_charm_that_two_conditions_merge_into_waits_for_him_too(self) -> None:
        """Regression for #5854. What the merge took is gone, whatever he answers."""
        besotted = self.behaviour_changing("Besotted")
        wistful = ConditionTemplateFactory(name="Wistful")
        ConditionConditionInteractionFactory(
            condition=wistful,
            other_condition=self.charmed,
            trigger=ConditionInteractionTrigger.ON_OTHER_APPLIED,
            outcome=ConditionInteractionOutcome.MERGE,
            result_condition=besotted,
        )
        galen = self.player("Galen")
        ConditionInstanceFactory(
            target=self.hobb, condition=wistful, severity=5, source_character=galen
        )
        self.cast(self.hobb)

        self.assertEqual(self.row_of(self.hobb, besotted), (True, True))
        self.assertTold(self.hobb, "Honeyed Words reached you and offers Besotted.")
        (waiting,) = self.conditions_listed(self.hobb, awaiting_consent="true")
        self.assertEqual(
            (waiting["source_character_name"], waiting["source_technique_name"]),
            ("Ysmay", "Honeyed Words"),
        )
        self.assertEqual(waiting["nudge_source"], "technique")
        self.assertIsNone(self.row_of(self.hobb, self.charmed))
        self.assertIsNone(self.row_of(self.hobb, wistful))

        declined = self.telnet(self.hobb, "nudge decline Besotted")
        self.assertIn("You decline Besotted, and the rest of the cast stays.", declined)
        self.assertEqual(self.names_listed(self.hobb), ["Warmed"])

    def test_typing_nudge_decline_removes_only_the_charm(self) -> None:
        self.cast(self.hobb)

        listed = self.telnet(self.hobb, "nudge")
        declined = self.telnet(self.hobb, "nudge decline Charmed")

        self.assertIn("- Charmed", listed)
        self.assertIn("You decline Charmed, and the rest of the cast stays.", declined)
        self.assertIsNone(self.row_of(self.hobb, self.charmed))
        # #5560: a declined charm never landed.
        self.assertNotTold(self.hobb, "<Charmed lands>")
        self.assertEqual(self.row_of(self.hobb, self.warmed), (False, False))

    def test_a_charm_hobb_already_carries_is_never_held_or_removed(self) -> None:
        """A decline removes only a held row, never a condition he already carried."""
        ConditionInstanceFactory(target=self.hobb, condition=self.charmed, severity=1)

        self.cast(self.hobb)

        self.assertEqual(self.row_of(self.hobb, self.charmed), (False, False))
        self.assertIn(
            "That cannot be done now. Nothing is waiting for your answer.",
            self.telnet(self.hobb, "nudge"),
        )


class AThreadPerksCharmWaitsTheSameWay(_YsmayCharmsHobb):
    """Her Honeyed Words thread holds Wolf's Hunger, a perk carrying Hungry for Her."""

    def setUp(self) -> None:
        super().setUp()
        self.hungry = self.behaviour_changing("Hungry for Her")
        self.hold_perk(self.honeyed_words, name="Wolf's Hunger", charm=self.hungry)

    def test_the_cast_resolves_and_the_thread_perks_charm_waits(self) -> None:
        self.cast(self.hobb)

        self.assertEqual(self.request_status(), ActionRequestStatus.RESOLVED)
        self.assertEqual(self.row_of(self.hobb, self.warmed), (False, False))
        self.assertEqual(self.row_of(self.hobb, self.hungry), (True, True))
        self.assertTold(
            self.hobb,
            "Ysmay's Honeyed Words reached you. Their perk Wolf's Hunger also offers "
            "Hungry for Her.",
        )
        (waiting,) = self.conditions_listed(self.hobb, awaiting_consent="true")
        self.assertEqual(waiting["nudge_source"], "thread_perk")
        self.assertEqual(waiting["nudge_source_name"], "Wolf's Hunger")

    def test_declining_over_the_api_leaves_the_rest_of_the_cast(self) -> None:
        self.cast(self.hobb)

        answer = self.answer_by_api(self.held_pk(self.hungry), accept=False)

        self.assertEqual(
            answer["message"], "You decline Hungry for Her, and the rest of the cast stays."
        )
        self.assertIsNone(self.row_of(self.hobb, self.hungry))
        self.assertEqual(self.names_listed(self.hobb), ["Warmed"])


class ACharmOnAnNpcOrOnTheCasterLandsAtOnce(_YsmayCharmsHobb):
    """An NPC is a target, not a chooser, and a caster who charms herself already agreed."""

    def test_a_charm_on_an_npc_lands_at_once(self) -> None:
        self.row(self.honeyed_words, self.charmed, ConditionTargetKind.ALLY)
        vael = self.player("Captain Vael")
        vael.sheet_data.roster_entry.move_to_roster(RosterFactory(roster_type=RosterType.NPC))
        self.watch(vael)

        self.cast(vael)

        self.assertEqual(self.row_of(vael, self.charmed), (False, False))
        self.assertEqual(self.row_of(vael, self.warmed), (False, False))
        self.assertNotTold(vael, "offers")

    def test_a_charm_on_the_caster_herself_lands_at_once(self) -> None:
        """Steel My Heart lands Charmed on Ysmay herself: she cast it, so she agreed."""
        steel = TechniqueFactory(
            name="Steel My Heart",
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=self.action_template,
        )
        self.row(steel, self.charmed, ConditionTargetKind.SELF)
        grant_technique(self.ysmay.sheet_data.primary_persona, steel)

        self.cast(None, technique=steel)

        self.assertEqual(self.row_of(self.ysmay, self.charmed), (False, False))
        self.assertNotTold(self.ysmay, "offers")
        self.assertIsNone(self.row_of(self.hobb, self.charmed))


class ABuffCastOutsideAFightRunsOut(_YsmayCharmsHobb):
    """Warmed and Charmed last two rounds, and nobody in the Lantern is fighting (#5999)."""

    def setUp(self) -> None:
        super().setUp()
        for condition in (self.warmed, self.charmed):
            condition.default_duration_type = DurationType.ROUNDS
            condition.default_duration_value = 2
            condition.save()
        self.two_rounds = timedelta(seconds=2 * get_settle_config().settled_seconds_per_round)

    @staticmethod
    def at(moment: datetime):
        return patch("django.utils.timezone.now", return_value=moment)

    def test_the_buff_is_gone_once_its_rounds_have_passed(self) -> None:
        start = timezone.now()
        with self.at(start):
            self.cast(self.hobb)

        with self.at(start + self.two_rounds - timedelta(seconds=1)):
            settled_effects_tick()
            self.assertEqual(self.names_listed(self.hobb), ["Warmed"])
        with self.at(start + self.two_rounds + timedelta(seconds=1)):
            settled_effects_tick()
            self.assertEqual(self.names_listed(self.hobb), [])

    def test_a_second_cast_adds_its_rounds_when_stacks_add_duration(self) -> None:
        self.warmed.max_stacks = 3
        self.warmed.stack_behavior = StackBehavior.DURATION
        self.warmed.save()
        start = timezone.now()
        with self.at(start):
            self.cast(self.hobb)
        with self.at(start + timedelta(seconds=1)):
            self.cast(self.hobb)

        warmed = ConditionInstance.objects.get(target=self.hobb, condition=self.warmed)
        self.assertEqual(warmed.stacks, 2)
        self.assertEqual(warmed.expires_at, start + 2 * self.two_rounds)

    def test_an_offer_accepted_an_hour_late_lasts_its_full_time(self) -> None:
        self.row(self.honeyed_words, self.charmed, ConditionTargetKind.ALLY)
        self.cast(self.hobb)

        later = timezone.now() + timedelta(hours=1)
        with self.at(later):
            self.telnet(self.hobb, "nudge accept Charmed")
            settled_effects_tick()

        charm = ConditionInstance.objects.get(target=self.hobb, condition=self.charmed)
        self.assertEqual(charm.expires_at, later + self.two_rounds)

    def assert_warmed_keeps_its_rounds(self) -> None:
        self.cast(self.hobb)

        held = ConditionInstance.objects.get(target=self.hobb, condition=self.warmed)
        self.assertEqual(held.rounds_remaining, 2)
        self.assertIsNone(held.expires_at)
        with self.at(timezone.now() + 2 * self.two_rounds):
            settled_effects_tick()
            self.assertEqual(self.names_listed(self.hobb), ["Warmed"])

    def test_bleeding_out_keeps_counting_in_rounds(self) -> None:
        config = get_vitals_consequence_config()
        config.bleed_out_condition = self.warmed
        config.save()
        self.assert_warmed_keeps_its_rounds()

    def test_plummeting_keeps_counting_in_rounds(self) -> None:
        config = get_vitals_consequence_config()
        config.plummeting_condition = self.warmed
        config.save()
        self.assert_warmed_keeps_its_rounds()

    def test_a_hold_on_allegiance_keeps_counting_in_rounds(self) -> None:
        self.warmed.sets_allegiance = Allegiance.ALLY_OF_CASTER
        self.warmed.save()
        self.assert_warmed_keeps_its_rounds()


@tag("regression")
class ACharmOnAStaffHeldNpcWaitsLikeOnAPlayer(_YsmayCharmsHobb):
    """Galleron is a story NPC a staff member plays: his charm is held until that player answers."""

    def setUp(self) -> None:
        super().setUp()
        self.row(self.honeyed_words, self.charmed, ConditionTargetKind.ALLY)
        self.galleron = self.player("Galleron")
        self.galleron.sheet_data.roster_entry.move_to_roster(
            RosterFactory(roster_type=RosterType.NPC)
        )
        staff = self.account_of(self.galleron)
        staff.is_staff = True
        staff.save()
        self.watch(self.galleron)

    def test_the_cast_resolves_and_the_charm_waits_for_the_staff_member(self) -> None:
        """Regression for #5439. Held for Galleron's player, not landed at once as for an NPC."""
        self.cast(self.galleron)

        self.assertEqual(self.request_status(), ActionRequestStatus.RESOLVED)
        self.assertEqual(self.row_of(self.galleron, self.warmed), (False, False))
        self.assertEqual(self.row_of(self.galleron, self.charmed), (True, True))
        self.assertTold(self.galleron, "Ysmay's Honeyed Words reached you and offers Charmed.")
        self.assertIn("- Charmed", self.telnet(self.galleron, "nudge"))

    def test_the_staff_member_declines_and_only_the_charm_is_removed(self) -> None:
        """Regression for #5439. The staff member answers as a player does."""
        self.cast(self.galleron)

        declined = self.telnet(self.galleron, "nudge decline Charmed")

        self.assertIn("You decline Charmed, and the rest of the cast stays.", declined)
        self.assertIsNone(self.row_of(self.galleron, self.charmed))
        self.assertEqual(self.row_of(self.galleron, self.warmed), (False, False))
