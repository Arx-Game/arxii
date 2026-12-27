"""Journeys for a rite with several people, and for a book or a rite that teaches a technique.

Ysmay begins the rites. Corvin, Odalys and Sable belong to one player, who has each open in a tab
of its own, so an answer must come from the character of the tab that sent it. Every number and
name here is a placeholder.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.test import tag
from django.utils import timezone
from evennia.utils.ansi import strip_ansi

from actions.constants import TargetKind as UseTargetKind
from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_a_fight_goes_on_journeys import _AFightWithAGm
from world.achievements.constants import AccessChangeSource
from world.checks.factories import (
    CheckTypeFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.combat.constants import CONCENTRATION_CHECK_TYPE_NAME, SustainedKind
from world.combat.models import SustainedAction
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.models import ItemInstance
from world.magic.constants import (
    GiftKind,
    ParticipantState,
    ParticipationRule,
    TargetKind,
)
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterGiftFactory,
    CharacterTechniqueFactory,
    GiftFactory,
    ResonanceFactory,
    RitualCheckConfigFactory,
    RitualComponentRequirementFactory,
    RitualFactory,
    TechniqueFactory,
    ThreadFactory,
)
from world.magic.models import (
    CharacterAnima,
    CharacterTechnique,
    TechniqueGrant,
    TechniqueProgress,
)
from world.magic.models.sessions import RitualSession
from world.magic.services.sessions import draft_session
from world.roster.models import RosterTenure
from world.scenes.constants import RoundStatus
from world.seeds.modifier_values import seed_level_seam_tables, seed_pool_and_cap_lanes

SESSIONS_URL = "/api/magic/rituals/sessions/"
PERFORM_URL = "/api/magic/rituals/perform/"
TEACHING_SERVICE = "world.magic.services.technique_acquisition.learn_technique_from_ritual"
#: A gift with a new thread holds this many techniques (the seeded TECHNIQUES_PER_GIFT lane).
FULL = 3
NO_GIFT = "You do not know that gift."
GIFT_FULL = "You have reached the maximum techniques for this gift at your current thread level."


class _TwoTabs(JourneyCase):
    """Ysmay's rite, to which both characters of one other player are invited."""

    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Lantern")
        self.ysmay, self.corvin, self.odalys, self.sable = (
            self.make_player(name, room=room) for name in ("Ysmay", "Corvin", "Odalys", "Sable")
        )
        player_data = RosterTenure.objects.get(
            roster_entry__character_sheet=self.corvin.sheet_data
        ).player_data
        for other in (self.odalys, self.sable):
            tenure = RosterTenure.objects.get(roster_entry__character_sheet=other.sheet_data)
            tenure.player_data = player_data
            tenure.save()
        self.player = self.account_of(self.corvin)

    def _drafted(self, *invited: Any, by: Any = None) -> RitualSession:
        return draft_session(
            ritual=RitualFactory(participation_rule=ParticipationRule.INDUCTION),
            initiator=(by or self.ysmay).sheet_data,
            proposed_terms="",
            session_kwargs={},
            invitee_sheets=[each.sheet_data for each in invited],
            session_references=[],
            initiator_participant_kwargs={},
            initiator_references=[],
            expires_at=timezone.now() + timedelta(hours=24),
        )

    def _send(self, tab: Any, session: RitualSession, answer: str, body: dict | None = None) -> Any:
        """What the tab playing ``tab`` sends for the rite."""
        client = self.api(self.player)
        client.credentials(HTTP_X_CHARACTER_ID=str(tab.sheet_data.pk))
        return client.post(f"{SESSIONS_URL}{session.pk}/{answer}/", body or {}, format="json")

    def _states(self, session: RitualSession) -> dict[str, str]:
        return {
            row.character_sheet.character.key: row.state
            for row in session.participants.exclude(character_sheet=self.ysmay.sheet_data)
        }


@tag("regression")
class TheTabsCharacterAnswersTheRite(_TwoTabs):
    """Regression for an invitation answered by the player's other character."""

    def test_each_tab_answers_for_its_own_character(self) -> None:
        """Regression for an invitation answered by the player's other character."""
        for answer, state in (
            ("accept", ParticipantState.ACCEPTED),
            ("decline", ParticipantState.DECLINED),
        ):
            for tab, other in ((self.odalys, self.corvin), (self.corvin, self.odalys)):
                with self.subTest(answer=answer, tab=tab.key):
                    session = self._drafted(self.corvin, self.odalys)
                    response = self._send(tab, session, answer)
                    self.assertEqual(response.status_code, 200, response.content)
                    self.assertEqual(
                        self._states(session),
                        {tab.key: state, other.key: ParticipantState.INVITED},
                    )

    def test_a_tab_whose_character_has_answered_does_not_answer_for_the_other(self) -> None:
        """Regression for a second click that joined the player's other character."""
        session = self._drafted(self.corvin, self.odalys)
        self.assertEqual(self._send(self.odalys, session, "accept").status_code, 200)
        again = self._send(self.odalys, session, "accept")
        self.assertEqual(again.status_code, 400, again.content)
        self.assertEqual(self._states(session)["Corvin"], ParticipantState.INVITED)

    def test_an_invitation_is_not_answered_in_another_characters_tab(self) -> None:
        """Regression for an invitation answered by the player's other character."""
        for answer in ("accept", "decline"):
            with self.subTest(answer):
                session = self._drafted(self.corvin)
                response = self._send(self.odalys, session, answer)
                self.assertEqual(response.status_code, 403, response.content)
                self.assertEqual(self._states(session), {"Corvin": ParticipantState.INVITED})
                self.assertLess(self._send(self.corvin, session, answer).status_code, 300)

    def test_a_tab_that_was_not_invited_does_not_pick_between_two_who_were(self) -> None:
        """Regression for a third tab that answered for whichever character came first."""
        for answer in ("accept", "decline"):
            with self.subTest(answer):
                session = self._drafted(self.corvin, self.odalys)
                response = self._send(self.sable, session, answer)
                self.assertEqual(response.status_code, 403, response.content)
                self.assertEqual(
                    self._states(session),
                    {"Corvin": ParticipantState.INVITED, "Odalys": ParticipantState.INVITED},
                )


@tag("regression")
class ABookOrARiteThatTeaches(JourneyCase):
    """Regression for a grant that was spent, or crashed, and taught nothing."""

    ANIMA = 20

    def setUp(self) -> None:
        super().setUp()
        seed_pool_and_cap_lanes()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Lantern"))
        self.sheet = self.ysmay.sheet_data
        CharacterAuraFactory(character=self.sheet)
        resonance = ResonanceFactory()
        self.gift = GiftFactory(name="Emberwork", kind=GiftKind.MINOR)
        self.gift.resonances.add(resonance)
        CharacterGiftFactory(character=self.sheet, gift=self.gift)
        ThreadFactory(
            owner=self.sheet,
            resonance=resonance,
            target_trait=None,
            target_kind=TargetKind.GIFT,
            target_gift=self.gift,
            level=0,
        )
        self.lance = TechniqueFactory(gift=self.gift, name="Ember Lance")
        self.stranger = TechniqueFactory(
            gift=GiftFactory(name="Tidework", kind=GiftKind.MINOR), name="Tide Call"
        )

    def _known(self, technique: Any) -> None:
        CharacterTechniqueFactory(character=self.sheet, technique=technique)

    def _in_training(self) -> None:
        TechniqueProgress.objects.create(
            character_sheet=self.sheet,
            technique=self.lance,
            total_required=10,
            points_accumulated=6,
            source=AccessChangeSource.TECHNIQUE_GRANT,
        )

    def _full(self) -> None:
        for number in range(FULL):
            self._known(TechniqueFactory(gift=self.gift, name=f"Cinder {number}"))

    def _book(self, technique: Any, *, ap_cost: int = 0) -> ItemInstance:
        """A book with one use, which also glows when it is read."""
        name = f"Primer {TechniqueGrant.objects.count()}"
        pool = ConsequencePoolFactory()
        consequence = ConsequenceFactory(label=f"{name} effect")
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type="apply_condition",
            target="self",
            condition_template=ConditionTemplateFactory(name=f"{name} glow"),
        )
        obj = ObjectDBFactory(db_key=name, location=self.ysmay)
        self.ysmay.carried_items.invalidate()
        template = ItemTemplateFactory(
            name=name,
            is_consumable=True,
            max_charges=1,
            on_use_pool=pool,
            on_use_check_type=None,
        )
        TechniqueGrant.objects.create(
            technique=technique, item_template=template, acquisition_ap_cost=ap_cost
        )
        return ItemInstanceFactory(
            template=template, game_object=obj, holder_character_sheet=self.sheet, charges=1
        )

    def _refused_book(self, book: ItemInstance, words: str) -> None:
        self.assertEqual(strip_ansi(self.telnet(self.ysmay, f"use {book.display_name}")), words)
        response = self._use_button(book)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json(), {"non_field_errors": [words]})
        kept = ItemInstance.objects.in_play().filter(pk=book.pk).values_list("charges", flat=True)
        self.assertEqual(list(kept), [1], "the book is not used up")
        self.assertEqual(self._glows(), [], "no effect of a refused book lands")

    def _use_button(self, book: ItemInstance) -> Any:
        """What the Use button of the web inventory sends."""
        url = f"/api/items/inventory/{book.pk}/use/"
        return self.api_as(self.ysmay).post(url, {}, format="json")

    def _glows(self) -> list[str]:
        rows = ConditionInstance.objects.filter(target=self.ysmay, condition__name__endswith="glow")
        return list(rows.values_list("condition__name", flat=True))

    def _refused_rite(self, technique: Any, words: str, *, ap_cost: int = 0) -> None:
        """A rite that costs anima and a candle refuses, and takes neither."""
        rite = RitualFactory(service_function_path=TEACHING_SERVICE, anima_requirement=3)
        TechniqueGrant.objects.create(technique=technique, ritual=rite, acquisition_ap_cost=ap_cost)
        name = f"Candle {rite.pk}"
        obj = ObjectDBFactory(db_key=name, location=self.ysmay)
        self.ysmay.carried_items.invalidate()
        candle = ItemInstanceFactory(
            template=ItemTemplateFactory(name=name),
            game_object=obj,
            holder_character_sheet=self.sheet,
        )
        RitualComponentRequirementFactory(ritual=rite, item_template=candle.template)
        anima = CharacterAnima.objects.filter(character=self.sheet)
        points = anima.values_list("current", flat=True)
        held = ItemInstance.objects.in_play().filter(pk=candle.pk)
        self.assertEqual((list(points.all()), held.count()), ([self.ANIMA], 1), "before")

        response = self.api_as(self.ysmay).post(
            f"{PERFORM_URL}?character_sheet={self.sheet.pk}",
            {"ritual_id": rite.pk, "kwargs": {}, "components": [candle.pk]},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json(), {"detail": words})
        self.assertEqual(strip_ansi(self.telnet(self.ysmay, f"ritual {rite.name}")), words)
        self.assertEqual((list(points.all()), held.count()), ([self.ANIMA], 1), "after")

    def test_the_use_button_teaches_from_a_book_that_can(self) -> None:
        """Regression for a web Use button that used up a teaching book and taught nothing."""
        response = self._use_button(self._book(self.lance))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["destroyed"])
        self.assertTrue(
            CharacterTechnique.objects.filter(character=self.sheet, technique=self.lance).exists()
        )
        self.assertEqual(self._glows(), ["Primer 0 glow"])

    def test_the_use_button_uses_on_her_what_could_be_used_on_somebody_else(self) -> None:
        """Regression for a web Use button that refused a potion meant for any character."""
        potion = self._book(self.lance)
        potion.template.on_use_target_kind = UseTargetKind.CHARACTER
        potion.template.save()
        response = self._use_button(potion)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self._glows(), ["Primer 0 glow"])

    def test_a_book_that_cannot_teach_her_is_not_used_up(self) -> None:
        """Regression for a book used up without teaching when the gift was missing or full."""
        with self.subTest("a gift she does not hold"):
            self._refused_book(self._book(self.stranger), NO_GIFT)
        self._full()
        with self.subTest("a gift that is full"):
            self._refused_book(self._book(self.lance), GIFT_FULL)
        self.assertFalse(
            CharacterTechnique.objects.filter(
                character=self.sheet, technique__in=[self.lance, self.stranger]
            ).exists()
        )

    def test_a_book_for_a_technique_she_has_already_is_refused_in_words(self) -> None:
        """Regression for a crash on a technique already known or in training."""
        with self.subTest("in training"):
            self._in_training()
            self._refused_book(
                self._book(self.lance, ap_cost=10), "You are already training Ember Lance."
            )
            self.assertEqual(TechniqueProgress.objects.get().points_accumulated, 6)
        with self.subTest("known"):
            self._known(self.lance)
            self._refused_book(self._book(self.lance), "You already know Ember Lance.")

    def test_a_rite_that_cannot_teach_her_is_refused_in_words(self) -> None:
        """Regression for a crash of a teaching rite, on the web and at the command line."""
        CharacterAnimaFactory(character=self.sheet, current=self.ANIMA, maximum=self.ANIMA)
        with self.subTest("a gift she does not hold"):
            self._refused_rite(self.stranger, NO_GIFT)
        with self.subTest("in training"):
            self._in_training()
            self._refused_rite(self.lance, "You are already training Ember Lance.", ap_cost=10)
        with self.subTest("known"):
            self._known(self.lance)
            self._refused_rite(self.lance, "You already know Ember Lance.")


@tag("regression")
class ATeachingRiteHeldThroughAFight(_AFightWithAGm):
    """Regression for a held teaching rite that stopped the round when it could not teach."""

    def test_the_round_resolves_and_the_rite_fizzles(self) -> None:
        """Regression for a round that could not resolve once the technique was known."""
        seed_pool_and_cap_lanes()
        seed_level_seam_tables()
        CheckTypeFactory(name=CONCENTRATION_CHECK_TYPE_NAME)
        sheet = self.tobias.sheet_data
        CharacterAuraFactory(character=sheet)
        resonance = ResonanceFactory()
        gift = GiftFactory(name="Emberwork", kind=GiftKind.MINOR)
        gift.resonances.add(resonance)
        CharacterGiftFactory(character=sheet, gift=gift)
        ThreadFactory(
            owner=sheet,
            resonance=resonance,
            target_trait=None,
            target_kind=TargetKind.GIFT,
            target_gift=gift,
            level=0,
        )
        lance = TechniqueFactory(gift=gift, name="Ember Lance")
        rite = RitualFactory(service_function_path=TEACHING_SERVICE)
        TechniqueGrant.objects.create(technique=lance, ritual=rite)
        RitualCheckConfigFactory(ritual=rite, sustained_rounds=1)
        self.begin()
        begun = self.telnet(self.tobias, f"ritual {rite.name}")
        self.assertIn("holding it together", begun)
        self.assertEqual(SustainedAction.objects.get().sustained_kind, SustainedKind.RITUAL)
        with self.commits():
            self.telnet(self.orla, "encounter resolve")
        self.begin()
        # A rite performed while another is held is done at once.
        self.telnet(self.tobias, f"ritual {rite.name}")
        self.assertTrue(CharacterTechnique.objects.filter(character=sheet, technique=lance))

        with self.commits():
            told = self.telnet(self.orla, "encounter resolve")

        self.assertIn("The round resolves.", told)
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)
        self.assertFalse(SustainedAction.objects.exists())
