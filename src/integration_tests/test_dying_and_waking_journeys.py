"""What a player does around a death and a knockout (#2287, #4101, #3748).

Ysmay's cast makes her death certain in the middle of a scene a GM runs. Her player reads the
condolence, the GM is asked to narrate, the ones who shared the scene honor the death with
kudos, and she lets go. In the second half she is only knocked out: she perceives the dream
room, claws at waking, and is up by the deadline whatever she rolls.

The expected amounts are ``world.vitals.death_kudos``'s own rules worked by hand on 300 XP
spent: "the death scene's GM and staff each grant max(20, 50%) of the character's lifetime XP
spend; other scene participants max(1, 5%) ... aggregate-capped at 100% ... past the cap givers
land a deliberate trickle floor (1 per player, 20 per staff)".
"""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.errors import NOT_ABLE_MESSAGE
from integration_tests.harness import JourneyCase
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.conditions.constants import UNCONSCIOUS_CONDITION_NAME
from world.conditions.factories import (
    ConditionDamageOverTimeFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionTemplate
from world.conditions.services import SECONDS_PER_ROUND, remove_condition
from world.fatigue.services import apply_exhaustion_damage
from world.game_clock.tasks import auto_retire_dead_characters
from world.gm.constants import GMLevel, GMPromptKind
from world.gm.factories import GMProfileFactory
from world.magic.factories import ResonanceFactory, ThreadFactory
from world.magic.services import seed_thread_survivability_tuning
from world.progression.models import KudosPointsData
from world.progression.services.awards import award_xp
from world.progression.services.xp_ledger import spend_xp_for_character
from world.progression.types import ProgressionReason
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.traits.models import CheckOutcome
from world.vitals.constants import DERIVED_STATUS_DYING, DREAM_ROOM_KEY
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.harm.services import deal_harm
from world.vitals.harm.types import Harm, HarmResult
from world.vitals.models import CharacterVitals
from world.vitals.seeds import ensure_death_kudos_category, seed_survivability_content
from world.vitals.services import (
    defer_or_apply_certain_death,
    get_vitals_consequence_config,
    tick_round_for_targets,
    unconscious_instance,
)

CONDOLENCE = "Ysmay's story is told. Take the time you need."
AT_REST = "That character has been laid to rest."


class ADeathInAScene(JourneyCase):
    """The people of one scene, and what each may do once Ysmay is dead."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ensure_death_kudos_category()
        config = get_vitals_consequence_config()
        config.death_condolence_body = CONDOLENCE
        config.auto_retire_days = 14
        config.save()

        room = cls.make_room("The Broken Chapel")
        elsewhere = cls.make_room("The Long Road")
        scene = SceneFactory(room=room, name="The Last Candle")
        cls.scene_pk = scene.pk
        cls.pks = {}
        for name, place in (
            ("Ysmay", room),
            ("Ravenna", room),
            ("Hobb", room),
            ("Cade", room),
            ("Galleron", elsewhere),
            ("Wren", elsewhere),
            ("Ilsa", elsewhere),
            ("Osric", elsewhere),
        ):
            body = cls.make_player(name, room=place)
            CharacterVitalsFactory(character_sheet=body.sheet_data)
            cls.pks[name] = body.pk
            if place == room:
                SceneParticipationFactory(
                    scene=scene, account=cls.account_of(body), is_gm=name == "Ravenna"
                )
            if name == "Ravenna":
                GMProfileFactory(account=cls.account_of(body), level=GMLevel.JUNIOR)
            if name in {"Galleron", "Osric"}:
                account = cls.account_of(body)
                account.is_staff = True
                account.save()
        ysmay = ObjectDB.objects.get(pk=cls.pks["Ysmay"])
        # Ilsa is another character of the player who plays Ysmay.
        ilsa = ObjectDB.objects.get(pk=cls.pks["Ilsa"])
        ilsa.db_account = cls.account_of(ysmay)
        ilsa.save()
        award_xp(
            cls.account_of(ysmay),
            400,
            ProgressionReason.NOMINATION,
            "A season of good RP",
            character=ysmay.sheet_data,
        )
        spend_xp_for_character(ysmay.sheet_data, 300, "Unlocked something")
        flush_cache()

    def body(self, name: str) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.pks[name])

    def dies(self, name: str = "Ysmay") -> ObjectDB:
        """The one writer of a death, as a Soulfray cast reaches it."""
        body = self.body(name)
        self.watch(body)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertFalse(defer_or_apply_certain_death(body.sheet_data))
        return body

    def kudos_of(self, account: AccountDB) -> int:
        points = KudosPointsData.objects.filter(account=account).first()
        return points.total_earned if points else 0

    def may_play(self, name: str) -> tuple[bool, str]:
        body = self.body(name)
        return self.account_of(body).can_puppet_character(body)

    def honor(self, name: str) -> str:
        return self.telnet(self.body(name), "kudos/death Ysmay")

    def death_prompts(self) -> list[str]:
        """Whose deaths the GM's prompt queue asks her to narrate."""
        page = self.api(self.account_of(self.body("Ravenna"))).get(
            "/api/gm/prompts/", {"scene": self.scene_pk}
        )
        self.assertEqual(page.status_code, 200, page.content)
        return [
            row["subject_name"]
            for row in page.json()["results"]
            if row["kind"] == GMPromptKind.DEATH
        ]

    def test_her_player_is_told_and_the_scenes_gm_is_asked_to_narrate(self) -> None:
        self.assertEqual(self.death_prompts(), [])

        ysmay = self.dies()

        self.assertTold(ysmay, CONDOLENCE)
        self.assertEqual(self.death_prompts(), ["Ysmay"])

    def test_staff_who_wrote_no_condolence_send_none(self) -> None:
        config = get_vitals_consequence_config()
        config.death_condolence_body = ""
        config.save()

        ysmay = self.dies()

        # Nothing is sent in its place, a blank line included.
        self.assertEqual(self.mailbox(ysmay).lines, [])

    def test_those_who_shared_the_scene_honor_her_up_to_what_she_had_spent(self) -> None:
        player = self.account_of(self.body("Ysmay"))
        self.assertIn("Death kudos honors a death; that character is not dead.", self.honor("Hobb"))
        self.dies()

        # 300 spent: a GM gives half, a player a twentieth, and staff what is left of the 300.
        self.assertIn("You honor Ysmay's death with 150 kudos.", self.honor("Ravenna"))
        self.assertIn("You honor Ysmay's death with 15 kudos.", self.honor("Hobb"))
        self.assertIn("You honor Ysmay's death with 135 kudos.", self.honor("Galleron"))
        # Past the cap: 1 from a player, 20 from staff.
        self.assertIn("You honor Ysmay's death with 1 kudos.", self.honor("Cade"))
        self.assertIn("You honor Ysmay's death with 20 kudos.", self.honor("Osric"))
        self.assertEqual(self.kudos_of(player), 300 + 21)

        self.assertIn("You have already honored this death.", self.honor("Hobb"))
        self.assertIn("You cannot honor your own character's death.", self.honor("Ilsa"))
        self.assertIn("Only those who shared the death scene may honor it.", self.honor("Wren"))
        self.assertEqual(self.kudos_of(player), 300 + 21)

    def test_she_lets_go_and_the_window_closes(self) -> None:
        ysmay = self.body("Ysmay")
        self.assertIn("You can only retire a character who has died.", self.telnet(ysmay, "retire"))
        self.dies()

        told = self.telnet(ysmay, "retire")

        self.assertIn("You let go. This character is at rest. Thank you for their story.", told)
        self.assertEqual(self.may_play("Ysmay"), (False, AT_REST))
        self.assertIn(
            "That character has been laid to rest; the window has closed.", self.honor("Hobb")
        )
        self.assertEqual(self.kudos_of(self.account_of(ysmay)), 0)

    def test_only_staff_lay_another_players_character_to_rest(self) -> None:
        self.dies()
        for name in ("Hobb", "Ravenna"):
            with self.subTest(name):
                self.assertIn(NOT_ABLE_MESSAGE, self.telnet(self.body(name), "retire Ysmay"))
                self.assertNotEqual(self.may_play("Ysmay")[1], AT_REST)

        told = self.telnet(self.body("Galleron"), "retire Ysmay")

        self.assertIn("Ysmay has been laid to rest.", told)
        self.assertEqual(self.may_play("Ysmay"), (False, AT_REST))
        # A second time changes nothing: she has been at rest since the first.
        since = CharacterVitals.objects.get(character_sheet_id=self.pks["Ysmay"]).retired_at
        self.telnet(self.body("Osric"), "retire Ysmay")
        vitals = CharacterVitals.objects.get(character_sheet_id=self.pks["Ysmay"])
        vitals.refresh_from_db()
        self.assertEqual(vitals.retired_at, since)

    def test_a_death_with_no_scene_is_for_staff_to_honor_and_prompts_nobody(self) -> None:
        self.dies("Wren")

        self.assertEqual(self.death_prompts(), [])
        self.assertIn(
            "That death happened offscreen; only staff may honor it.",
            self.telnet(self.body("Hobb"), "kudos/death Wren"),
        )
        # Wren had spent nothing, so staff give the least they can.
        self.assertIn(
            "You honor Wren's death with 20 kudos.",
            self.telnet(self.body("Galleron"), "kudos/death Wren"),
        )

    def test_the_game_lets_go_for_a_player_who_never_does(self) -> None:
        """Staff set the days a dead character waits before the game retires them: 14 here."""
        for name, days_ago in (("Ysmay", 15), ("Cade", 13)):
            self.dies(name)
            vitals = CharacterVitals.objects.get(character_sheet_id=self.pks[name])
            vitals.died_at = timezone.now() - timedelta(days=days_ago)
            vitals.save(update_fields=["died_at"])

        auto_retire_dead_characters()

        self.assertEqual(self.may_play("Ysmay"), (False, AT_REST))
        self.assertNotEqual(self.may_play("Cade")[1], AT_REST)
        self.assertNotEqual(self.may_play("Hobb")[1], AT_REST)


@override_settings(SEED_SAMPLE_CONTENT=True)
class KnockedOutAndWaking(JourneyCase):
    """Ysmay is at a tenth of her health when a blow knocks her out."""

    GUARANTEED_ROUNDS = 30

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_survivability_content()
        config = get_vitals_consequence_config()
        config.wake_guaranteed_rounds = cls.GUARANTEED_ROUNDS
        config.save()
        ysmay = cls.make_player("Ysmay", room=cls.make_room("The Sickroom"))
        CharacterVitalsFactory(character_sheet=ysmay.sheet_data, health=10, max_health=100)
        cls.ysmay_pk = ysmay.pk
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.ysmay = ObjectDB.objects.get(pk=self.ysmay_pk)

    def blow(self, outcome: str = "Failure") -> HarmResult:
        """A small one, and the checks it calls for.

        It leaves her health where it is now, unless she is at 0 or below: then it goes past 0
        and calls for a death check.
        """
        health = CharacterVitals.objects.get(character_sheet=self.ysmay.sheet_data).health
        if health > 0:
            self.at_health(health + 5)
        with force_every_check_outcome(CheckOutcome.objects.get(name=outcome)) as rolled:
            result = deal_harm(self.ysmay.sheet_data, Harm(amount=5, damage_type=None, cause=None))
        self.helped_by = [call.extra_modifiers for call in rolled.calls]
        return result

    def vitals_page(self) -> dict:
        page = self.api(self.account_of(self.ysmay)).get(f"/api/vitals/{self.ysmay.pk}/")
        self.assertEqual(page.status_code, 200, page.content)
        return page.json()

    def at_health(self, health: int) -> None:
        vitals = CharacterVitals.objects.get(character_sheet=self.ysmay.sheet_data)
        vitals.health = health
        vitals.save(update_fields=["health"])

    def knocked_out(self) -> datetime:
        """The blow that takes her down. Returns when she went down."""
        self.assertTrue(self.blow().knocked_out)
        return unconscious_instance(self.ysmay.sheet_data).applied_at

    def wake_at(self, moment: datetime, outcome: str) -> tuple[str, int]:
        """She types ``wake`` at ``moment``: what she is told, and how many rolls were made."""
        with (
            patch.object(timezone, "now", return_value=moment),
            force_check_outcome(CheckOutcome.objects.get(name=outcome)) as rolled,
        ):
            told = self.telnet(self.ysmay, "wake")
        return told, len(rolled.calls)

    def test_she_dreams_and_claws_her_way_back_one_try_at_a_time(self) -> None:
        self.assertIn("You are already awake.", self.telnet(self.ysmay, "wake"))
        self.assertIn("The Sickroom", self.telnet(self.ysmay, "look"))

        down = self.knocked_out()

        dreaming = self.telnet(self.ysmay, "look")
        self.assertIn(DREAM_ROOM_KEY, dreaming)
        self.assertIn("A shoreless gray hush", dreaming)
        self.assertNotIn("The Sickroom", dreaming)

        first_try = down + timedelta(seconds=SECONDS_PER_ROUND)
        told, rolls = self.wake_at(first_try, "Failure")
        self.assertIn("You try to wake and fail.", told)
        self.assertEqual(rolls, 1)
        # Straight away again: no second roll, however lucky it would have been.
        told, rolls = self.wake_at(first_try + timedelta(seconds=1), "Success")
        self.assertIn("It is too soon to try to wake again.", told)
        self.assertEqual(rolls, 0)

        told, rolls = self.wake_at(first_try + timedelta(minutes=2), "Success")
        self.assertIn("You claw your way back to consciousness.", told)
        self.assertEqual(rolls, 1)
        self.assertIn("The Sickroom", self.telnet(self.ysmay, "look"))

    def test_she_wakes_at_the_deadline_with_no_roll_and_another_blow_never_moves_it(self) -> None:
        """Staff set the rounds until an unconscious character is sure to wake: 30 here."""
        down = self.knocked_out()
        deadline = down + timedelta(seconds=self.GUARANTEED_ROUNDS * SECONDS_PER_ROUND)
        with patch.object(timezone, "now", return_value=down + timedelta(seconds=60)):
            self.blow()

        told, rolls = self.wake_at(deadline - timedelta(seconds=2), "Failure")
        self.assertIn("You try to wake and fail.", told)
        self.assertEqual(rolls, 1)

        told, rolls = self.wake_at(deadline + timedelta(seconds=2), "Failure")
        self.assertIn("You claw your way back to consciousness.", told)
        self.assertEqual(rolls, 0)

    def test_a_passed_check_keeps_her_up_and_the_dead_are_asked_for_none(self) -> None:
        self.assertFalse(self.blow("Success").knocked_out)
        self.assertEqual(len(self.helped_by), 1)
        self.assertIn("The Sickroom", self.telnet(self.ysmay, "look"))

        defer_or_apply_certain_death(self.ysmay.sheet_data)

        result = self.blow()
        self.assertFalse(result.knocked_out or result.dying)
        self.assertEqual(self.helped_by, [])

    def test_her_threads_help_her_stay_up_and_stay_alive(self) -> None:
        """Threads add to the saves, and nothing is added "for a lone wolf" (#1250)."""
        self.at_health(0)
        self.blow("Success")
        alone = self.helped_by
        seed_thread_survivability_tuning()
        for _ in range(3):
            ThreadFactory(owner=self.ysmay.sheet_data, resonance=ResonanceFactory(), level=10)
        flush_cache()
        self.ysmay = ObjectDB.objects.get(pk=self.ysmay_pk)

        self.blow("Success")

        # One roll to stay alive and one to stay up.
        self.assertEqual(alone, [0, 0])
        self.assertEqual(len(self.helped_by), 2)
        self.assertGreater(min(self.helped_by), 0)

    def test_poison_and_strain_take_her_down_as_a_blow_does(self) -> None:
        """From 25 of 100 each takes her into the last fifth, where a knockout is rolled.

        No round is running and nobody shelters her, so the poison lands whole: half of it
        would leave her standing. Strain is a cost she pays, so toughness takes nothing off it.
        """
        poison = ConditionTemplateFactory(name="Slow Venom", is_negative=True)
        ConditionDamageOverTimeFactory(
            condition=poison, damage_type=DamageTypeFactory(name="Slow Venom"), base_damage=10
        )
        ConditionInstanceFactory(target=self.ysmay, condition=poison)
        harms = {
            "poison": lambda: tick_round_for_targets([self.ysmay]),
            "strain": lambda: apply_exhaustion_damage(self.ysmay.sheet_data, 15),
        }
        for name, harm in harms.items():
            with self.subTest(name):
                self.at_health(25)
                self.assertIn("The Sickroom", self.telnet(self.ysmay, "look"))
                with force_check_outcome(CheckOutcome.objects.get(name="Failure")):
                    harm()
                self.assertIn(DREAM_ROOM_KEY, self.telnet(self.ysmay, "look"))
                if name == "strain":
                    self.assertEqual(self.vitals_page()["health"], 10)
                remove_condition(
                    self.ysmay, ConditionTemplate.objects.get(name=UNCONSCIOUS_CONDITION_NAME)
                )

    def test_strain_past_the_last_of_her_health_leaves_her_dying(self) -> None:
        self.at_health(5)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Failure")):
            apply_exhaustion_damage(self.ysmay.sheet_data, 10)

        page = self.vitals_page()
        self.assertEqual(page["health"], -5)
        self.assertEqual(page["status"], DERIVED_STATUS_DYING)

    def test_the_dying_cannot_wake(self) -> None:
        down = self.knocked_out()
        ConditionInstanceFactory(
            target=self.ysmay,
            condition=ConditionTemplate.objects.get(
                pk=get_vitals_consequence_config().bleed_out_condition_id
            ),
        )

        told, rolls = self.wake_at(down + timedelta(seconds=SECONDS_PER_ROUND), "Success")

        self.assertIn("You are dying. You cannot wake yet.", told)
        self.assertEqual(rolls, 0)
