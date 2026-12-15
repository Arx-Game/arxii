"""Journeys for which threads are offered which perks, and when a held perk works (#4458).

A perk is offered to a thread by its fit fields, not by anything the player picks. Each journey
below changes one thing a perk's fit reads and checks the list a player is shown
(``GET /api/magic/thread-perks/?thread=<id>``, and ``threads perks <thread>`` where a typed line
is the natural check):

* An achievement requirement. The perk is hidden until she holds the achievement, and a buy that
  names the hidden perk is refused with the same line any hidden perk gets.
* A relationship type. A perk made for ``<mentor>`` is offered on the thread of a tie that
  carries an open ``<mentor>`` label and not on the thread of a tie that carries ``<rival>``.
* A Soul Tether role. A perk made for the Sineater is offered on the Sineater's thread and not
  on the Sinner's.
* A former relationship type. A perk made for a tie that was ``<friend>`` and is now ``<rival>``
  is offered on the tie that changed and not on a second tie that is ``<rival>`` and never was
  ``<friend>``.
* The resonance share. A held perk that needs 8 points of ``<warmth>`` stops working when a
  retune leaves the thread too few of them, and works again when a retune brings them back.
* A sub-role. The perks of a sub-role are offered once the vow thread reaches the sub-role's
  unlock level.

Every thread here is at level 10, and the perk points table gives a level 10 thread 12 points, so
points never stand in the way of a perk. The numbers are worked by hand from that table. These
journeys run on the Postgres tier, so CI runs them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.test import override_settings
from django.utils import timezone

from integration_tests import test_thread_resonance_journeys as retune_journeys
from integration_tests.harness import JourneyCase
from world.achievements.factories import AchievementFactory
from world.achievements.services import grant_achievement
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierLevelBaseline
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.covenants.constants import CovenantType
from world.covenants.factories import (
    CovenantFactory,
    CovenantRoleFactory,
    SubroleCovenantRoleFactory,
    engage_vow_with_thread,
)
from world.magic.constants import SoulTetherRole, TargetKind
from world.magic.factories import (
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterThreadWeavingUnlockFactory,
    ResonanceFactory,
    ThreadFactory,
    ThreadPerkFactory,
    ThreadWeavingUnlockFactory,
    ensure_conversion_pairs,
    set_aura_split,
    wire_soul_tether_content,
)
from world.magic.models import Affinity, AffinityInteraction, Thread
from world.magic.models.perks import ThreadPerkHolding
from world.magic.services.soul_tether import accept_soul_tether
from world.magic.types.soul_tether import SoulTetherRole as TetherRoleArgument
from world.progression.models import AchievementRequirement
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipLabelFactory,
    RelationshipTypeFactory,
)
from world.seeds.modifier_values import seed_pool_and_cap_lanes

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.relationships.models import CharacterRelationship

LIST_URL = "/api/magic/thread-perks/"
BUY_URL = "/api/magic/thread-perks/buy/"
POINTS_AT_LEVEL_TEN = 12
HIDDEN_PERK_LINE = "'{}' not found."


def write_perk_points() -> None:
    """The perk points table: a thread at level 10 or above earns 12 points."""
    ModifierLevelBaseline.objects.update_or_create(
        lane=ModifierLane.THREAD_PERK_POINTS, level=10, defaults={"baseline": POINTS_AT_LEVEL_TEN}
    )


def read_list(case: JourneyCase, character: ObjectDB, thread: Thread) -> dict:
    """The perk screen of ``thread`` as the web client reads it for ``character``."""
    response = case.api(case.account_of(character)).get(
        LIST_URL, {"thread": thread.pk}, HTTP_X_CHARACTER_ID=str(character.pk)
    )
    case.assertEqual(response.status_code, 200, response.content)
    return response.json()


def offered(listed: dict) -> set[str]:
    """The staff names of the perks the list offers."""
    return {row["staff_name"] for row in listed["available"]}


def tie_thread(sheet: CharacterSheet, side: CharacterRelationship, name: str) -> Thread:
    """A level 10 relationship thread on the weaver's own side of a tie."""
    return ThreadFactory(
        owner=sheet,
        resonance=ResonanceFactory(),
        target_kind=TargetKind.RELATIONSHIP_TRACK,
        target_trait=None,
        target_relationship=side,
        level=10,
        name=name,
    )


class AnAchievementPerkIsHiddenUntilSheHoldsTheAchievementTests(JourneyCase):
    """Ysmay's thread is offered "<achievement perk>" only after she holds the achievement."""

    def setUp(self) -> None:
        super().setUp()
        write_perk_points()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        self.thread = ThreadFactory(
            owner=self.sheet, resonance=ResonanceFactory(), level=10, name="Strand"
        )
        self.open_perk = ThreadPerkFactory(name="<open perk>", min_thread_level=10)
        self.gated_perk = ThreadPerkFactory(name="<achievement perk>", min_thread_level=10)
        self.achievement = AchievementFactory(name="<achievement>")
        AchievementRequirement.objects.create(
            achievement=self.achievement, thread_perk=self.gated_perk
        )

    def test_the_perk_is_listed_only_after_the_achievement_and_a_hidden_buy_is_refused(
        self,
    ) -> None:
        self.assertEqual(offered(read_list(self, self.ysmay, self.thread)), {"<open perk>"})
        self.assertNotIn("<achievement perk>", self.telnet(self.ysmay, "threads perks Strand"))

        refused = self.api(self.account_of(self.ysmay)).post(
            BUY_URL,
            {"thread": self.thread.pk, "perk": self.gated_perk.pk},
            format="json",
            HTTP_X_CHARACTER_ID=str(self.ysmay.pk),
        )
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.json(), {"detail": HIDDEN_PERK_LINE.format(self.gated_perk.pk)})
        self.assertFalse(ThreadPerkHolding.objects.filter(thread=self.thread).exists())

        grant_achievement(self.achievement, [self.sheet])

        self.assertEqual(
            offered(read_list(self, self.ysmay, self.thread)), {"<open perk>", "<achievement perk>"}
        )
        self.assertIn("<achievement perk>", self.telnet(self.ysmay, "threads perks Strand"))
        bought = self.web(
            self.ysmay, "buy_thread_perk", thread_id=self.thread.pk, perk_id=self.gated_perk.pk
        ).detail
        self.assertTrue(bought.success, bought.message)


class ARelationshipTypePerkFitsOnlyTiesWithThatLabelTests(JourneyCase):
    """Ysmay has a tie to Hobb labelled "<mentor>" and a tie to Corvin labelled "<rival>"."""

    def setUp(self) -> None:
        super().setUp()
        write_perk_points()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        mentor = RelationshipTypeFactory(name="<mentor>")
        rival = RelationshipTypeFactory(name="<rival>")
        to_hobb = CharacterRelationshipFactory(source=self.sheet, target=CharacterSheetFactory())
        to_corvin = CharacterRelationshipFactory(source=self.sheet, target=CharacterSheetFactory())
        RelationshipLabelFactory(relationship=to_hobb, type=mentor)
        RelationshipLabelFactory(relationship=to_corvin, type=rival)
        self.hobb_thread = tie_thread(self.sheet, to_hobb, "Bond to Hobb")
        self.corvin_thread = tie_thread(self.sheet, to_corvin, "Bond to Corvin")
        ThreadPerkFactory(
            name="<mentor perk>",
            target_kind=TargetKind.RELATIONSHIP_TRACK,
            target_relationship_type=mentor,
            min_thread_level=10,
        )

    def test_the_perk_is_offered_on_the_mentor_tie_and_not_on_the_rival_tie(self) -> None:
        self.assertEqual(offered(read_list(self, self.ysmay, self.hobb_thread)), {"<mentor perk>"})
        self.assertEqual(offered(read_list(self, self.ysmay, self.corvin_thread)), set())


@override_settings(SEED_SAMPLE_CONTENT=True)
class ASineaterPerkIsOfferedOnlyOnTheSineatersThreadTests(JourneyCase):
    """Ysmay is a Sinner, Corvin is her Sineater, and a perk is made for the Sineater's role."""

    def setUp(self) -> None:
        super().setUp()
        seed_pool_and_cap_lanes()
        write_perk_points()
        wire_soul_tether_content()
        Affinity.objects.clear_cache()
        AffinityInteraction.objects.clear_cache()
        _celestial, primal_affinity, abyssal = ensure_conversion_pairs()
        self.ruin = ResonanceFactory(name="<ruin>", affinity=abyssal)
        self.tide = ResonanceFactory(name="<tide>", affinity=primal_affinity)
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.corvin = self.make_player("Corvin", room=self.room)
        for character, shares in (
            (self.ysmay, {"celestial": "10", "primal": "10", "abyssal": "80"}),
            (self.corvin, {"celestial": "10", "primal": "80", "abyssal": "10"}),
        ):
            set_aura_split(CharacterAuraFactory(character=character.sheet_data), **shares)
        CharacterResonanceFactory(character_sheet=self.ysmay.sheet_data, resonance=self.ruin)
        CharacterResonanceFactory(character_sheet=self.corvin.sheet_data, resonance=self.tide)
        self.form_the_tether()
        self.sinner_thread = self.capstone_thread_of(self.ysmay)
        self.sineater_thread = self.capstone_thread_of(self.corvin)
        ThreadPerkFactory(
            name="<sineater perk>",
            target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
            soul_tether_role=SoulTetherRole.SINEATER,
            min_thread_level=10,
        )

    def form_the_tether(self) -> None:
        """Bind Ysmay to Corvin through the formation service, as the Sineating journeys do."""
        unlock = ThreadWeavingUnlockFactory(
            target_kind=TargetKind.RELATIONSHIP_TRACK,
            unlock_type=RelationshipTypeFactory(name="<bond>"),
            unlock_trait=None,
        )
        CharacterThreadWeavingUnlockFactory(character=self.ysmay.sheet_data, unlock=unlock)
        CharacterRelationshipFactory(source=self.ysmay.sheet_data, target=self.corvin.sheet_data)
        CharacterRelationshipFactory(source=self.corvin.sheet_data, target=self.ysmay.sheet_data)
        accept_soul_tether(
            initiator_sheet=self.ysmay.sheet_data,
            partner_sheet=self.corvin.sheet_data,
            sinner_role=TetherRoleArgument.SINNER,
            resonance=self.ruin,
            ritual_components=[],
            sineater_resonance=self.tide,
        )

    @staticmethod
    def capstone_thread_of(character: ObjectDB) -> Thread:
        """The character's one live tether thread, raised to level 10."""
        thread = Thread.objects.get(
            owner=character.sheet_data,
            target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
            retired_at__isnull=True,
        )
        thread.level = 10
        thread.save(update_fields=["level"])
        return thread

    def test_the_perk_is_offered_on_the_sineaters_thread_and_not_on_the_sinners(self) -> None:
        self.assertEqual(
            offered(read_list(self, self.corvin, self.sineater_thread)), {"<sineater perk>"}
        )
        self.assertEqual(offered(read_list(self, self.ysmay, self.sinner_thread)), set())


class AFormerLabelPerkFitsOnlyTiesThatChangedTests(JourneyCase):
    """Ysmay's tie to Hobb was "<friend>" and is "<rival>" now; her tie to Corvin always was."""

    def setUp(self) -> None:
        super().setUp()
        write_perk_points()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        friend = RelationshipTypeFactory(name="<friend>")
        rival = RelationshipTypeFactory(name="<rival>")
        to_hobb = CharacterRelationshipFactory(source=self.sheet, target=CharacterSheetFactory())
        to_corvin = CharacterRelationshipFactory(source=self.sheet, target=CharacterSheetFactory())
        ended = RelationshipLabelFactory(relationship=to_hobb, type=friend, ended_at=timezone.now())
        RelationshipLabelFactory(relationship=to_hobb, type=rival, replaced=ended)
        RelationshipLabelFactory(relationship=to_corvin, type=rival)
        self.hobb_thread = tie_thread(self.sheet, to_hobb, "Bond to Hobb")
        self.corvin_thread = tie_thread(self.sheet, to_corvin, "Bond to Corvin")
        ThreadPerkFactory(
            name="<turned rival perk>",
            target_kind=TargetKind.RELATIONSHIP_TRACK,
            target_relationship_type=rival,
            former_relationship_type=friend,
            min_thread_level=10,
        )

    def test_the_perk_is_offered_on_the_tie_that_changed_and_not_on_the_other(self) -> None:
        self.assertEqual(
            offered(read_list(self, self.ysmay, self.hobb_thread)), {"<turned rival perk>"}
        )
        self.assertEqual(offered(read_list(self, self.ysmay, self.corvin_thread)), set())


class AHeldPerkGoesInactiveWhenTheResonanceMovesAwayTests(retune_journeys.ThreadRetuneCase):
    """Ysmay's level 10 thread holds 40 of "<warmth>" and holds a perk that needs 8 points of it.

    The thread earns 12 points, shared by its resonance amounts. All 40 in "<warmth>" is 12
    points of it. A retune of 30 into "<chill>" leaves 10 of 40, so 12 x 10 / 40 = 3 points of
    "<warmth>", below the 8 the perk needs. A retune of the 30 back leaves 40 of 40 and 12 again.
    """

    def setUp(self) -> None:
        super().setUp()
        for resonance, name in ((self.bene, "<warmth>"), (self.lumen, "<chill>")):
            resonance.name = name
            resonance.save(update_fields=["name"])
        write_perk_points()
        self.thread.level = 10
        self.thread.save(update_fields=["level"])
        self.ysmay.threads.invalidate()
        self.glow = ConditionTemplateFactory(name="<warmth glow>")
        self.perk = ThreadPerkFactory(
            name="<warmth perk>",
            resonance=self.bene,
            required_resonance_points=8,
            condition_template=self.glow,
            min_thread_level=10,
        )
        bought = self.web(
            self.ysmay, "buy_thread_perk", thread_id=self.thread.pk, perk_id=self.perk.pk
        ).detail
        self.assertTrue(bought.success, bought.message)

    def glow_is_suppressed(self) -> bool:
        return ConditionInstance.objects.get(target=self.ysmay, condition=self.glow).is_suppressed

    def test_a_retune_away_makes_the_perk_inactive_and_a_retune_back_makes_it_active(self) -> None:
        [owned] = read_list(self, self.ysmay, self.thread)["owned"]
        self.assertTrue(owned["active"])
        self.assertEqual(owned["inactive_reason"], "")
        self.assertFalse(self.glow_is_suppressed())

        self.carry(self.ysmay, self.lumen, "<chill candle>")
        away = self.retune(self.thread, self.lumen, source=self.bene, amount=30)
        self.assertIn("30 <warmth> into <chill>", away)

        [owned] = read_list(self, self.ysmay, self.thread)["owned"]
        self.assertEqual(owned["staff_name"], "<warmth perk>")
        self.assertFalse(owned["active"])
        self.assertEqual(
            owned["inactive_reason"],
            "This perk needs 8 points of <warmth>. This thread has 3 points.",
        )
        self.assertTrue(self.glow_is_suppressed())

        self.carry(self.ysmay, self.bene, "<warmth lamp>")
        self.retune(self.thread, self.bene, source=self.lumen, amount=30)

        [owned] = read_list(self, self.ysmay, self.thread)["owned"]
        self.assertTrue(owned["active"])
        self.assertEqual(owned["inactive_reason"], "")
        self.assertFalse(self.glow_is_suppressed())


class ASubRolePerkOpensWhenTheVowThreadReachesTheSubRoleTests(JourneyCase):
    """Ysmay's vow thread is at level 10, and the sub-role "<sub-role>" unlocks at level 20."""

    def setUp(self) -> None:
        super().setUp()
        write_perk_points()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.warmth = ResonanceFactory(name="<warmth>")
        self.vow = CovenantRoleFactory(name="<vow>", covenant_type=CovenantType.DURANCE)
        self.sub_role = SubroleCovenantRoleFactory(
            name="<sub-role>", parent_role=self.vow, resonance=self.warmth, unlock_thread_level=20
        )
        engage_vow_with_thread(
            self.ysmay.sheet_data,
            self.vow,
            covenant=CovenantFactory(covenant_type=CovenantType.DURANCE),
            thread_level=10,
            resonance=self.warmth,
        )
        self.thread = Thread.objects.get(
            owner=self.ysmay.sheet_data,
            target_kind=TargetKind.COVENANT_ROLE,
            target_covenant_role=self.vow,
        )
        ThreadPerkFactory(
            name="<vow perk>",
            target_kind=TargetKind.COVENANT_ROLE,
            target_covenant_role=self.vow,
            min_thread_level=10,
        )
        ThreadPerkFactory(
            name="<sub-role perk>",
            target_kind=TargetKind.COVENANT_ROLE,
            target_covenant_role=self.sub_role,
            min_thread_level=10,
        )

    def test_the_sub_roles_perk_is_offered_once_the_thread_reaches_its_unlock_level(self) -> None:
        self.assertEqual(offered(read_list(self, self.ysmay, self.thread)), {"<vow perk>"})

        self.thread.level = 20
        self.thread.save(update_fields=["level"])
        self.ysmay.threads.invalidate()

        self.assertEqual(
            offered(read_list(self, self.ysmay, self.thread)), {"<vow perk>", "<sub-role perk>"}
        )
