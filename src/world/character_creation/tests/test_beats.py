"""The Backgrounds beat library at character creation (#4124, #4395).

A beat is a prompt over priced distinction offers, pooled per life stage for every
Beginning that does not exclude it or strike its stage out; its answers are open while
it is in the pool; a one-of beat refuses a second answer and an age-scaled beat allows
one more per decade; a Sleeper-style Beginning keeps one beat.
"""

from django.test import TestCase, tag
from evennia.accounts.models import AccountDB
from rest_framework import serializers
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_creation.constants import (
    BACKGROUND_MAX_LENGTH,
    BeatAudience,
    BeatSelection,
    LifeStage,
    OfferArrival,
    OfferChapter,
)
from world.character_creation.factories import (
    BeginningsFactory,
    CharacterDraftFactory,
    DistinctionOfferFactory,
    LifeBeatExclusionFactory,
    LifeBeatFactory,
)
from world.character_creation.models import CharacterOriginSlot
from world.character_creation.offers import (
    BeatConflict,
    age_pick_allowance,
    beat_marks,
    beat_pick_conflicts,
    beat_pool,
    beats_for,
    offers_for,
    reconcile_offer_picks,
    visible_offers,
    youngest_age_for_points,
)
from world.character_creation.serializers import CharacterDraftSerializer
from world.character_creation.services import assemble_origin_prose, finalize_character
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.factories import CharacterSheetFactory
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import CharacterDistinction
from world.progression.services.maturation import available_points, next_milestone_year
from world.roster.factories import RosterEntryFactory
from world.secrets.factories import SecretFactory
from world.secrets.services import grant_secret_knowledge


def _answer(beat, name, cost):
    return DistinctionOfferFactory(
        chapter=OfferChapter.BACKGROUNDS,
        beat=beat,
        appearance_section=None,
        prompt="",
        distinction=DistinctionFactory(name=name, cost_per_rank=cost, max_rank=1),
    )


class BeatPoolTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.beginning = BeginningsFactory(name="Nobility")
        cls.other = BeginningsFactory(name="Underworld")
        cls.household = LifeBeatFactory(name="The household", sort_order=1)
        cls.work = LifeBeatFactory(
            name="The work", life_stage=LifeStage.ADULTHOOD, selection=BeatSelection.ANY
        )
        cls.court = LifeBeatFactory(name="The court", sort_order=2)
        LifeBeatExclusionFactory(beat=cls.court, beginning=cls.other)
        LifeBeatFactory(name="Retired", is_active=False)

    def test_pool_is_the_library_minus_this_beginnings_exclusions_in_life_order(self):
        draft = CharacterDraftFactory(selected_beginnings=self.other)
        self.assertEqual([b.name for b in beat_pool(draft)], ["The household", "The work"])
        noble = CharacterDraftFactory(selected_beginnings=self.beginning)
        self.assertEqual(
            [b.name for b in beat_pool(noble)], ["The household", "The court", "The work"]
        )

    def test_no_beginning_no_pool(self):
        self.assertEqual(beat_pool(CharacterDraftFactory()), [])

    def test_an_only_these_beat_reaches_the_listed_beginnings_alone(self):
        """#4978: the beat's list is read as its ``offered_to`` says. Under "Only these"
        the listed Beginning meets the beat, an unlisted one does not, and a Beginning
        added later is unlisted by construction."""
        tree = LifeBeatFactory(
            name="How the Tree's children are raised",
            sort_order=3,
            offered_to=BeatAudience.ONLY_LISTED,
        )
        LifeBeatExclusionFactory(beat=tree, beginning=self.other)
        newcomer = BeginningsFactory(name="Newcomer")
        names = lambda beginning: [  # noqa: E731 - a one-line local reader
            b.name for b in beat_pool(CharacterDraftFactory(selected_beginnings=beginning))
        ]
        self.assertEqual(
            names(self.other), ["The household", "How the Tree's children are raised", "The work"]
        )
        self.assertEqual(names(self.beginning), ["The household", "The court", "The work"])
        self.assertEqual(names(newcomer), ["The household", "The court", "The work"])
        # The default meaning is untouched: the same row on an every-but-listed beat
        # keeps that Beginning out.
        tree.offered_to = BeatAudience.EVERY_BUT_LISTED
        tree.save(update_fields=["offered_to"])
        self.assertEqual(names(self.other), ["The household", "The work"])
        self.assertEqual(
            names(newcomer),
            ["The household", "The court", "How the Tree's children are raised", "The work"],
        )

    def test_a_struck_stage_is_absent_from_the_pool(self):
        """The Sleeper strikes the stages before the Glimpse (#4395): absent, not greyed."""
        sleeper = BeginningsFactory(name="Sleeper", strikes_childhood=True, strikes_youth=True)
        draft = CharacterDraftFactory(selected_beginnings=sleeper)
        self.assertEqual([b.name for b in beat_pool(draft)], ["The work"])
        self.assertEqual(sleeper.struck_stages(), {LifeStage.CHILDHOOD, LifeStage.YOUTH})

    def test_beats_for_reads_the_drafts_state(self):
        draft = CharacterDraftFactory(
            selected_beginnings=self.beginning,
            draft_data={
                "beats": {
                    str(self.household.pk): {"taken": True, "line": "A line."},
                    str(self.court.pk): {"taken": True, "unknown": True},
                }
            },
        )
        by_name = {e.name: e for e in beats_for(draft)}
        self.assertTrue(by_name["The household"].taken)
        self.assertEqual(by_name["The household"].line, "A line.")
        self.assertFalse(by_name["The household"].unknown)
        self.assertTrue(by_name["The court"].unknown)
        self.assertFalse(by_name["The work"].taken)
        self.assertEqual(by_name["The work"].selection, BeatSelection.ANY)
        # A one-of beat allows one answer, an any-that-apply beat any number (#4395).
        self.assertEqual(by_name["The household"].allowance, 1)
        self.assertIsNone(by_name["The work"].allowance)

    def test_a_pick_under_a_beat_takes_it(self):
        """The grids never ask the player to add a beat first (#4395): a pick takes it."""
        answer = _answer(self.household, "Spoiled", -10)
        draft = CharacterDraftFactory(
            selected_beginnings=self.beginning,
            draft_data={
                "distinctions": [
                    {
                        "distinction_id": answer.distinction_id,
                        "distinction_name": "Spoiled",
                        "rank": 1,
                        "cost": -10,
                        "offer_ids": [answer.pk],
                        "sources": ["The household"],
                        "arrivals": [OfferArrival.CHOICE],
                    }
                ]
            },
        )
        by_name = {e.name: e for e in beats_for(draft)}
        self.assertTrue(by_name["The household"].taken)
        self.assertFalse(by_name["The court"].taken)

    def test_an_age_scaled_beat_allows_one_career_point_every_five_years(self):
        """One point at nineteen, one more every five years, no more past fifty-nine
        (#4395, re-ruled #4829): fifty is seven, sixty-five is nine like fifty-nine."""
        self.assertEqual(
            [age_pick_allowance(a) for a in (None, 18, 19, 23, 24, 29, 50, 59, 65)],
            [1, 1, 1, 1, 2, 3, 7, 9, 9],
        )
        self.assertEqual(
            [youngest_age_for_points(p) for p in (0, 1, 2, 7, 9, 12)], [19, 19, 24, 49, 59, 59]
        )
        known_for = LifeBeatFactory(
            name="Known for",
            life_stage=LifeStage.ADULTHOOD,
            selection=BeatSelection.ANY,
            picks_scale_with_age=True,
        )
        # The beat allows the points of the oldest age the draft may reach, so the age
        # entered on Appearance changes nothing (#5202); an eternal-youth species tops
        # out at twenty-nine, three points.
        from world.species.factories import SpeciesFactory

        young = CharacterDraftFactory(selected_beginnings=self.beginning, age=19)
        old = CharacterDraftFactory(selected_beginnings=self.beginning, age=50)
        elf = CharacterDraftFactory(
            selected_beginnings=self.beginning,
            selected_species=SpeciesFactory(name="Elf", eternal_youth=True),
        )
        self.assertEqual({e.name: e.allowance for e in beats_for(young)}["Known for"], 9)
        self.assertEqual({e.name: e.allowance for e in beats_for(old)}["Known for"], 9)
        self.assertEqual({e.name: e.allowance for e in beats_for(elf)}["Known for"], 3)
        self.assertTrue({e.name: e.allowance_is_points for e in beats_for(old)}["Known for"])
        spied = _answer(known_for, "Spied for a house", 3)
        killed = _answer(known_for, "Killed for coin", 3)
        self.assertEqual(
            beat_pick_conflicts([spied, killed], age=19), [BeatConflict("Known for", 1, True)]
        )
        self.assertEqual(beat_pick_conflicts([spied, killed], age=50), [])

    def test_a_career_point_beat_counts_ranks_not_cards(self):
        """A rank-four Sailor and a rank-three Soldier spend seven points: fine at fifty
        (seven), one too many at forty-four (six); a one-of beat still counts cards (#4829)."""
        careers = LifeBeatFactory(
            name="Past Careers",
            life_stage=LifeStage.ADULTHOOD,
            selection=BeatSelection.ANY,
            picks_scale_with_age=True,
        )
        sailor = _answer(careers, "Sailor", 0)
        soldier = _answer(careers, "Soldier", 0)
        ranks = {sailor.distinction_id: 4, soldier.distinction_id: 3}
        self.assertEqual(beat_pick_conflicts([sailor, soldier], age=50, ranks=ranks), [])
        self.assertEqual(
            beat_pick_conflicts([sailor, soldier], age=44, ranks=ranks),
            [BeatConflict("Past Careers", 6, True)],
        )
        patient = _answer(self.household, "Patient (points)", 10)
        spoiled = _answer(self.household, "Spoiled (points)", -10)
        self.assertEqual(
            beat_pick_conflicts([patient, spoiled], age=50, ranks={patient.distinction_id: 3}),
            [BeatConflict("The household", 1, False)],
        )


class BeatAnswerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.beginning = BeginningsFactory(name="Nobility")
        cls.household = LifeBeatFactory(name="The household")
        cls.spoiled = _answer(cls.household, "Spoiled", -10)
        cls.patient = _answer(cls.household, "Patient", 10)
        cls.work = LifeBeatFactory(
            name="The work", life_stage=LifeStage.ADULTHOOD, selection=BeatSelection.ANY
        )
        cls.efficient = _answer(cls.work, "Efficient", 10)
        cls.secretive = _answer(cls.work, "Secretive", 25)

    def test_a_beats_answers_are_open_while_it_is_in_the_pool(self):
        """A grid is open as soon as the Beginning offers it (#4395); no "add" first."""
        draft = CharacterDraftFactory(selected_beginnings=self.beginning)
        names = [o.name for o in offers_for(draft, OfferChapter.BACKGROUNDS)]
        self.assertEqual(names, ["Spoiled", "Patient", "Efficient", "Secretive"])
        self.assertEqual(
            [o.distinction_name for o in offers_for(draft, OfferChapter.BACKGROUNDS)][:2],
            ["Spoiled", "Patient"],
        )
        struck = BeginningsFactory(name="Sleeper", strikes_childhood=True)
        draft.selected_beginnings = struck
        draft.save()
        names = [o.name for o in offers_for(draft, OfferChapter.BACKGROUNDS)]
        self.assertEqual(names, ["Efficient", "Secretive"])
        draft.selected_beginnings = self.beginning
        draft.save()
        household = [
            o
            for o in offers_for(draft, OfferChapter.BACKGROUNDS)
            if o.opener_key == f"beat:{self.household.pk}"
        ]
        self.assertEqual([o.name for o in household], ["Spoiled", "Patient"])
        self.assertTrue(all(o.arrives_as == OfferArrival.CHOICE for o in household))

    def test_an_unknown_beat_opens_nothing(self):
        draft = CharacterDraftFactory(
            selected_beginnings=self.beginning,
            draft_data={"beats": {str(self.household.pk): {"taken": True, "unknown": True}}},
        )
        names = [o.name for o in offers_for(draft, OfferChapter.BACKGROUNDS)]
        self.assertEqual(names, ["Efficient", "Secretive"])

    def test_answers_group_by_beat_in_pool_order(self):
        draft = CharacterDraftFactory(selected_beginnings=self.beginning)
        keys = [o.opener_key for o in offers_for(draft, OfferChapter.BACKGROUNDS)]
        self.assertEqual(
            keys,
            [f"beat:{self.household.pk}"] * 2 + [f"beat:{self.work.pk}"] * 2,
        )

    def test_marking_a_beat_unknown_drops_its_picks(self):
        draft = CharacterDraftFactory(
            selected_beginnings=self.beginning,
            draft_data={
                "distinctions": [
                    {
                        "distinction_id": self.patient.distinction_id,
                        "distinction_name": "Patient",
                        "rank": 1,
                        "cost": 10,
                        "offer_ids": [self.patient.pk],
                        "sources": ["The household"],
                        "arrivals": [OfferArrival.CHOICE],
                    }
                ],
            },
        )
        self.assertIn(self.patient.pk, visible_offers(draft))
        draft.draft_data["beats"] = {str(self.household.pk): {"unknown": True}}
        draft.save()
        dropped = reconcile_offer_picks(draft)
        self.assertEqual(dropped, ["Patient"])
        self.assertEqual(draft.draft_data["distinctions"], [])

    def test_one_of_conflicts_name_the_beat_and_its_allowance(self):
        self.assertEqual(
            beat_pick_conflicts([self.spoiled, self.patient], age=None),
            [BeatConflict("The household", 1, False)],
        )
        self.assertEqual(beat_pick_conflicts([self.efficient, self.secretive], age=None), [])
        self.assertEqual(beat_pick_conflicts([self.spoiled, self.efficient], age=None), [])


class BeatsEndpointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory()
        cls.beginning = BeginningsFactory(name="Nobility")
        cls.household = LifeBeatFactory(name="The household")
        cls.patient = _answer(cls.household, "Patient", 10)
        cls.spoiled = _answer(cls.household, "Spoiled", -10)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)
        self.draft = CharacterDraftFactory(account=self.account, selected_beginnings=self.beginning)

    def test_the_pool_endpoint_lists_the_beats_with_their_answers(self):
        resp = self.client.get(f"/api/character-creation/drafts/{self.draft.id}/beats/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            [
                {
                    "beat_id": self.household.pk,
                    "name": "The household",
                    "prompt": self.household.prompt,
                    "life_stage": "childhood",
                    "selection": "one_of",
                    "taken": False,
                    "unknown": False,
                    "line": "",
                    "answer_offer_ids": [self.patient.pk, self.spoiled.pk],
                    "allowance": 1,
                    "allowance_is_points": False,
                }
            ],
        )

    def test_a_backgrounds_offer_carries_its_distinctions_description(self):
        # The life page's card reads this, not the offer's player_line (#5099).
        dist = self.patient.distinction
        dist.description = "You learned to wait out every storm."
        dist.save(update_fields=["description"])
        resp = self.client.get(
            f"/api/character-creation/drafts/{self.draft.id}/offers/?chapter=backgrounds"
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        by_id = {o["offer_id"]: o for o in resp.json()["offers"]}
        self.assertEqual(
            by_id[self.patient.pk]["distinction_description"],
            "You learned to wait out every storm.",
        )

    def test_taking_a_beat_is_a_draft_patch_and_the_sync_refuses_two_answers_on_one_of(self):
        resp = self.client.patch(
            f"/api/character-creation/drafts/{self.draft.id}/",
            {"draft_data": {"beats": {str(self.household.pk): {"taken": True, "line": "x"}}}},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        both = {
            "distinctions": [
                {"id": self.patient.distinction_id, "rank": 1, "offer_id": self.patient.pk},
                {"id": self.spoiled.distinction_id, "rank": 1, "offer_id": self.spoiled.pk},
            ]
        }
        resp = self.client.put(
            f"/api/distinctions/drafts/{self.draft.id}/distinctions/sync/", both, format="json"
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("one answer on The household", resp.json()["detail"])
        one = {"distinctions": both["distinctions"][:1]}
        resp = self.client.put(
            f"/api/distinctions/drafts/{self.draft.id}/distinctions/sync/", one, format="json"
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        (entry,) = resp.json()["distinctions"]
        self.assertEqual(entry["distinction_name"], "Patient")
        # Priced at the distinction's own cost, on the purse like any chapter's pick.
        self.assertEqual(entry["cost"], 10)
        self.draft.refresh_from_db()
        lines = [
            e for e in self.draft.calculate_cg_points_breakdown() if e["category"] == "distinction"
        ]
        self.assertEqual(lines, [{"category": "distinction", "item": "Patient", "cost": 10}])

    def test_the_sync_holds_an_age_scaled_beat_to_the_oldest_age_the_draft_may_reach(self):
        """Two careers at rank one fit at nineteen (#5202: the age is no cap); ten points
        are over the nine the oldest age holds and are refused."""
        known_for = LifeBeatFactory(
            name="Known for",
            life_stage=LifeStage.ADULTHOOD,
            selection=BeatSelection.ANY,
            picks_scale_with_age=True,
        )
        spied = DistinctionOfferFactory(
            chapter=OfferChapter.BACKGROUNDS,
            beat=known_for,
            appearance_section=None,
            prompt="",
            distinction=DistinctionFactory(name="Spied for a house", cost_per_rank=3, max_rank=10),
        )
        killed = _answer(known_for, "Killed for coin", 3)
        url = f"/api/distinctions/drafts/{self.draft.id}/distinctions/sync/"
        self.draft.age = 19
        self.draft.save(update_fields=["age"])
        both = {
            "distinctions": [
                {"id": spied.distinction_id, "rank": 1, "offer_id": spied.pk},
                {"id": killed.distinction_id, "rank": 1, "offer_id": killed.pk},
            ]
        }
        resp = self.client.put(url, both, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(len(resp.json()["distinctions"]), 2)
        too_many = {
            "distinctions": [
                {"id": spied.distinction_id, "rank": 9, "offer_id": spied.pk},
                {"id": killed.distinction_id, "rank": 1, "offer_id": killed.pk},
            ]
        }
        resp = self.client.put(url, too_many, format="json")
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("9 career points on Known for", resp.json()["detail"])

    def test_a_save_costs_the_same_however_many_cards_are_held(self):
        """One read of the draft's offers and one of the species' innate list per save
        (#5134). The save used to make both once per card in the payload, so every
        click was slower than the last as a life filled in."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from world.species.factories import SpeciesFactory

        self.draft.selected_species = SpeciesFactory()
        self.draft.save(update_fields=["selected_species"])
        open_beat = LifeBeatFactory(
            name="What you carry",
            life_stage=LifeStage.SINCE_THE_GLIMPSE,
            selection=BeatSelection.ANY,
        )
        cards = [_answer(open_beat, f"Card {index}", 1) for index in range(12)]
        url = f"/api/distinctions/drafts/{self.draft.id}/distinctions/sync/"

        def save(held) -> int:
            body = {
                "distinctions": [
                    {"id": card.distinction_id, "rank": 1, "offer_id": card.pk} for card in held
                ]
            }
            with CaptureQueriesContext(connection) as ctx:
                resp = self.client.put(url, body, format="json")
            self.assertEqual(resp.status_code, 200, resp.content)
            self.assertEqual(len(resp.json()["distinctions"]), len(held))
            return len(ctx.captured_queries)

        # Each size is saved twice and the second is counted, so both are the same
        # save of an unchanged draft and differ only in how many cards it holds.
        save(cards[:2])
        two = save(cards[:2])
        save(cards)
        twelve = save(cards)
        self.assertEqual(two, twelve)

    def test_the_background_is_text_of_a_bounded_length(self):
        """The one Background text (#5178): up to the limit saves, over it is refused
        naming the limit, null clears it, and the two keys it replaced are refused."""
        url = f"/api/character-creation/drafts/{self.draft.id}/"
        resp = self.client.patch(
            url,
            {"draft_data": {"background": "A ship went down with my name on it."}},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(
            resp.json()["draft_data"]["background"], "A ship went down with my name on it."
        )
        resp = self.client.patch(
            url,
            {"draft_data": {"background": "x" * (BACKGROUND_MAX_LENGTH + 1)}},
            format="json",
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn(str(BACKGROUND_MAX_LENGTH), str(resp.json()))
        resp = self.client.patch(url, {"draft_data": {"background": None}}, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["draft_data"]["background"], "")
        for retired in (
            {"recent_history": "Last winter."},
            {"stage_descriptions": {"childhood": "Soft hands."}},
        ):
            resp = self.client.patch(url, {"draft_data": retired}, format="json")
            self.assertEqual(resp.status_code, 400, (retired, resp.content))

    def test_ranks_spend_career_points_and_the_age_cannot_drop_under_them(self):
        """Sailor at four and Soldier at three spend seven points at any age (#5202), a
        fourth rank on Soldier makes eight and is accepted too (nine is the most); the age
        set at fifty-five refuses to drop to thirty-three and names forty-nine, the youngest
        age with seven points (#4829)."""
        careers = LifeBeatFactory(
            name="Past Careers",
            life_stage=LifeStage.ADULTHOOD,
            selection=BeatSelection.ANY,
            picks_scale_with_age=True,
        )
        sailor = DistinctionOfferFactory(
            chapter=OfferChapter.BACKGROUNDS,
            beat=careers,
            appearance_section=None,
            prompt="",
            distinction=DistinctionFactory(name="Sailor", cost_per_rank=0, max_rank=6),
        )
        soldier = DistinctionOfferFactory(
            chapter=OfferChapter.BACKGROUNDS,
            beat=careers,
            appearance_section=None,
            prompt="",
            distinction=DistinctionFactory(name="Soldier", cost_per_rank=0, max_rank=6),
        )
        self.draft.age = 55
        self.draft.save(update_fields=["age"])
        url = f"/api/distinctions/drafts/{self.draft.id}/distinctions/sync/"
        seven = {
            "distinctions": [
                {"id": sailor.distinction_id, "rank": 4, "offer_id": sailor.pk},
                {"id": soldier.distinction_id, "rank": 3, "offer_id": soldier.pk},
            ]
        }
        resp = self.client.put(url, seven, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(
            sorted((e["distinction_name"], e["rank"]) for e in resp.json()["distinctions"]),
            [("Sailor", 4), ("Soldier", 3)],
        )
        ten = {"distinctions": [seven["distinctions"][0], {**seven["distinctions"][1], "rank": 6}]}
        resp = self.client.put(url, ten, format="json")
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("9 career points on Past Careers", resp.json()["detail"])
        resp = self.client.put(url, seven, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)

        draft_url = f"/api/character-creation/drafts/{self.draft.id}/"
        resp = self.client.patch(draft_url, {"age": 33}, format="json")
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("the youngest age with 7 is 49", str(resp.json()))
        self.assertIn("Sailor at rank 4 and Soldier at rank 3", str(resp.json()))
        resp = self.client.patch(draft_url, {"age": 49}, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["age"], 49)

    def test_a_malformed_beats_map_is_refused(self):
        resp = self.client.patch(
            f"/api/character-creation/drafts/{self.draft.id}/",
            {"draft_data": {"beats": {"x": {"taken": True}}}},
            format="json",
        )
        self.assertEqual(resp.status_code, 400)


class CareerMinimumAgeTests(TestCase):
    """Careers set the minimum age; the age no longer caps the picks (#5202)."""

    @classmethod
    def setUpTestData(cls):
        from world.species.factories import SpeciesFactory

        cls.account = AccountFactory()
        cls.beginning = BeginningsFactory(name="Nobility")
        cls.elf = SpeciesFactory(name="Elf", eternal_youth=True)
        cls.careers = LifeBeatFactory(
            name="Past Careers",
            life_stage=LifeStage.ADULTHOOD,
            selection=BeatSelection.ANY,
            picks_scale_with_age=True,
        )
        cls.sailor = cls._career("Sailor")
        cls.soldier = cls._career("Soldier")

    @classmethod
    def _career(cls, name):
        return DistinctionOfferFactory(
            chapter=OfferChapter.BACKGROUNDS,
            beat=cls.careers,
            appearance_section=None,
            prompt="",
            distinction=DistinctionFactory(name=name, cost_per_rank=0, max_rank=9),
        )

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)
        self.draft = CharacterDraftFactory(account=self.account, selected_beginnings=self.beginning)
        self.draft_url = f"/api/character-creation/drafts/{self.draft.id}/"
        self.sync_url = f"/api/distinctions/drafts/{self.draft.id}/distinctions/sync/"

    def _sync(self, sailor=0, soldier=0):
        picks = [
            {"id": offer.distinction_id, "rank": rank, "offer_id": offer.pk}
            for offer, rank in ((self.sailor, sailor), (self.soldier, soldier))
            if rank
        ]
        return self.client.put(self.sync_url, {"distinctions": picks}, format="json")

    def _draft(self):
        resp = self.client.get(self.draft_url)
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()

    @tag("regression")
    def test_the_age_does_not_cap_the_career_points(self):
        """Regression for #5202. A nineteen-year-old draft may take two ranks: the beat
        allows the points of the oldest age the draft may reach, and the career raises the
        age rather than the age refusing the career."""
        self.draft.age = 19
        self.draft.save(update_fields=["age"])
        resp = self._sync(sailor=1, soldier=1)
        self.assertEqual(resp.status_code, 200, resp.content)
        draft = self._draft()
        self.assertEqual(draft["age_min"], 24)
        self.assertEqual(draft["age"], 24)

    @tag("regression")
    def test_seven_points_make_the_minimum_age_forty_nine_and_raise_a_set_age(self):
        """Regression for #5202. Seven points set the minimum to 49, the age already set
        rises to it, an age under it is refused naming the careers, and 49 is accepted."""
        self.draft.age = 22
        self.draft.save(update_fields=["age"])
        resp = self._sync(sailor=4, soldier=3)
        self.assertEqual(resp.status_code, 200, resp.content)
        draft = self._draft()
        self.assertEqual((draft["age_min"], draft["age"]), (49, 49))
        resp = self.client.patch(self.draft_url, {"age": 33}, format="json")
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("the youngest age with 7 is 49", str(resp.json()))
        self.assertIn("Sailor at rank 4 and Soldier at rank 3", str(resp.json()))
        resp = self.client.patch(self.draft_url, {"age": 60}, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["age"], 60)

    @tag("regression")
    def test_one_point_leaves_the_minimum_at_eighteen(self):
        """Regression for #5202. One career point leaves the minimum at 18 and refuses
        no age; two make it 24."""
        resp = self._sync(sailor=1)
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(self._draft()["age_min"], 18)
        resp = self.client.patch(self.draft_url, {"age": 18}, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(self._sync(sailor=2).status_code, 200)
        self.assertEqual(self._draft()["age_min"], 24)

    @tag("regression")
    def test_an_eternal_youth_heritage_allows_three_points(self):
        """Regression for #5202. The oldest age an eternal-youth species may reach is 29,
        which holds three points; a fourth is refused naming three."""
        self.draft.selected_species = self.elf
        self.draft.save(update_fields=["selected_species"])
        self.assertEqual(self._sync(sailor=2, soldier=1).status_code, 200)
        resp = self._sync(sailor=2, soldier=2)
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("3 career points on Past Careers", resp.json()["detail"])

    @tag("regression")
    def test_the_draft_reports_the_career_points_the_age_holds_but_unspent(self):
        """Regression for #5202. At 34 (four points) with none spent, four are unspent;
        one spent leaves three, four leaves none; a draft with no age reports none."""
        self.assertEqual(self._draft()["career_points_unspent"], 0)
        self.draft.age = 34
        self.draft.save(update_fields=["age"])
        self.assertEqual(self._draft()["career_points_unspent"], 4)
        self.assertEqual(self._sync(sailor=1).status_code, 200)
        self.assertEqual(self._draft()["career_points_unspent"], 3)
        self.assertEqual(self._sync(sailor=4).status_code, 200)
        self.assertEqual(self._draft()["career_points_unspent"], 0)

    def test_the_suggested_life_takes_one_career_whatever_the_age(self):
        """A draft of 34 loads one career point from the suggested life, as an unset age
        does: the allowance is the oldest age's, so age is not what limits the load."""
        from world.character_creation.models import OfferFirstLook
        from world.character_creation.offers import load_default_life

        for offer in (self.sailor, self.soldier):
            OfferFirstLook.objects.create(offer=offer, beginning=self.beginning, preselected=True)
        self.draft.age = 34
        self.draft.save(update_fields=["age"])
        entries = load_default_life(self.draft)
        self.assertEqual([e["distinction_name"] for e in entries], ["Sailor"])


class FinalizeBeatsTest(FinalizationTestMixin, TestCase):
    """A finalized draft carries its beats onto the sheet (#4124)."""

    def setUp(self) -> None:
        self._flush_common_caches()
        self.account = AccountDB.objects.create(username="beats_finalize")
        self._setup_finalization_base(self, prefix="Beats", height_min=700, height_max=800)
        self.household = LifeBeatFactory(name="The household")
        self.patient = _answer(self.household, "Patient", 10)
        self.work = LifeBeatFactory(
            name="The work", life_stage=LifeStage.ADULTHOOD, selection=BeatSelection.ANY
        )
        self.youth = LifeBeatFactory(name="The first rule", life_stage=LifeStage.YOUTH)

    def test_taken_beats_become_rows_and_write_nothing_into_the_background(self) -> None:
        draft = self._create_base_draft()
        draft.draft_data["beats"] = {
            str(self.household.pk): {"taken": True, "line": "A line about the house."},
            str(self.youth.pk): {"taken": True, "unknown": True},
        }
        draft.draft_data["distinctions"] = [
            {
                "distinction_id": self.patient.distinction_id,
                "distinction_name": "Patient",
                "rank": 1,
                "cost": 10,
                "offer_ids": [self.patient.pk],
                "sources": ["The household"],
                "arrivals": [OfferArrival.CHOICE],
            }
        ]
        draft.save()

        character = finalize_character(draft, add_to_roster=True)
        sheet = character.sheet_data

        rows = {row.beat_id: row for row in CharacterOriginSlot.objects.filter(sheet=sheet)}
        self.assertEqual(set(rows), {self.household.pk, self.youth.pk})
        self.assertEqual(rows[self.household.pk].value, "A line about the house.")
        self.assertFalse(rows[self.household.pk].unknown)
        self.assertTrue(rows[self.youth.pk].unknown)
        self.assertIsNone(rows[self.household.pk].slot_id)
        held = CharacterDistinction.objects.get(
            character=sheet, distinction=self.patient.distinction
        )
        self.assertEqual(held.source_description, "The household")
        # The Background is the player's own text (#5178); none was written here.
        self.assertEqual(sheet.true_profile.background, "")
        # The composed lines are still what the Durance testament reads.
        told = assemble_origin_prose(sheet)
        self.assertIn("Childhood: The household", told)
        self.assertIn("A line about the house.", told)
        self.assertNotIn("The first rule", told)
        # Age is experience through beats, not banked points (#4124).
        self.assertEqual(sheet.maturation_floor, 25)
        self.assertEqual(available_points(sheet), 0)

    def test_the_background_is_the_text_written_and_nothing_else(self) -> None:
        """The Background is the one text the player wrote, word for word (#5178, ruled
        2026-11-17): the sections taken add nothing to it."""
        draft = self._create_base_draft()
        draft.draft_data["beats"] = {str(self.household.pk): {"taken": True, "line": "A line."}}
        draft.draft_data["background"] = (
            "  Last winter I came back from the dead.\n\nNobody asked.  "
        )
        draft.save()
        character = finalize_character(draft, add_to_roster=True)
        self.assertEqual(
            character.sheet_data.true_profile.background,
            "Last winter I came back from the dead.\n\nNobody asked.",
        )

    def test_an_untaken_pool_writes_nothing(self) -> None:
        draft = self._create_base_draft()
        draft.save()
        character = finalize_character(draft, add_to_roster=True)
        self.assertFalse(CharacterOriginSlot.objects.filter(sheet=character.sheet_data).exists())


class MaturationFloorTest(TestCase):
    """Milestones at or below the creation age never bank (#4124)."""

    def test_a_character_made_at_forty_five_starts_at_zero_and_earns_at_forty_seven(self):
        sheet = CharacterSheetFactory(matured_years=45, maturation_floor=45)
        self.assertEqual(available_points(sheet), 0)
        self.assertEqual(next_milestone_year(sheet.matured_years), 47)
        sheet.matured_years = 47
        sheet.save(update_fields=["matured_years"])
        self.assertEqual(available_points(sheet), 1)

    def test_a_character_made_before_the_rule_keeps_its_bank(self):
        sheet = CharacterSheetFactory(matured_years=45, maturation_floor=0)
        self.assertGreater(available_points(sheet), 0)


class SpeciesPriceTest(TestCase):
    """An eternal-youth species prices its long life into the purse (#4124)."""

    def test_the_species_own_cost_rides_the_species_line(self):
        from world.species.factories import SpeciesFactory

        species = SpeciesFactory(name="Elf", eternal_youth=True, cg_point_cost=12)
        draft = CharacterDraftFactory(selected_species=species)
        lines = [e for e in draft.calculate_cg_points_breakdown() if e["category"] == "species"]
        self.assertEqual(lines, [{"category": "species", "item": "Elf", "cost": 12}])


class SecretResolvesBeatTest(TestCase):
    """A secret naming an unknown beat fills it in when the subject learns it (#4124)."""

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        cls.entry = RosterEntryFactory(character_sheet=cls.sheet)
        cls.beat = LifeBeatFactory(name="The work", life_stage=LifeStage.ADULTHOOD)
        cls.row = CharacterOriginSlot.objects.create(
            sheet=cls.sheet, beat=cls.beat, unknown=True, value=""
        )
        cls.secret = SecretFactory(subject_sheet=cls.sheet, resolves_beat=cls.row)

    def test_the_subject_learning_it_resolves_the_beat(self):
        grant_secret_knowledge(roster_entry=self.entry, secret=self.secret)
        self.row.refresh_from_db()
        self.assertFalse(self.row.unknown)

    def test_someone_else_learning_it_does_not(self):
        other = RosterEntryFactory()
        grant_secret_knowledge(roster_entry=other, secret=self.secret)
        self.row.refresh_from_db()
        self.assertTrue(self.row.unknown)


class LifeBeatAdminTest(TestCase):
    """The beat library admin (#4124): answers save as Backgrounds choices on the beat."""

    @classmethod
    def setUpTestData(cls):
        from evennia_extensions.factories import AccountFactory as _AccountFactory

        cls.staff = _AccountFactory(is_staff=True, is_superuser=True)
        cls.distinction = DistinctionFactory(name="Patient", cost_per_rank=10, max_rank=1)
        cls.beginning = BeginningsFactory(name="Sleeper")

    def test_adding_a_beat_with_an_answer_and_an_exclusion(self):
        from django.urls import reverse

        self.client.force_login(self.staff)
        offers_prefix = "distinction_offers"
        exclusions_prefix = "exclusions"
        data = {
            "name": "The household",
            "life_stage": LifeStage.CHILDHOOD,
            "prompt": "Placeholder prompt.",
            "selection": BeatSelection.ONE_OF,
            "offered_to": BeatAudience.ONLY_LISTED,
            "sort_order": 1,
            "is_active": "on",
            f"{offers_prefix}-TOTAL_FORMS": "1",
            f"{offers_prefix}-INITIAL_FORMS": "0",
            f"{offers_prefix}-MIN_NUM_FORMS": "0",
            f"{offers_prefix}-MAX_NUM_FORMS": "1000",
            f"{offers_prefix}-0-distinction": self.distinction.pk,
            f"{offers_prefix}-0-name": "",
            f"{offers_prefix}-0-player_line": "Placeholder gloss.",
            f"{offers_prefix}-0-sort_order": "0",
            f"{offers_prefix}-0-is_active": "on",
            f"{exclusions_prefix}-TOTAL_FORMS": "1",
            f"{exclusions_prefix}-INITIAL_FORMS": "0",
            f"{exclusions_prefix}-MIN_NUM_FORMS": "0",
            f"{exclusions_prefix}-MAX_NUM_FORMS": "1000",
            f"{exclusions_prefix}-0-beginning": self.beginning.pk,
            f"{exclusions_prefix}-0-reason": "Starts blank.",
        }
        response = self.client.post(reverse("admin:arxii_lifebeat_add"), data, follow=True)
        self.assertEqual(response.status_code, 200)
        from world.character_creation.models import LifeBeat

        beat = LifeBeat.objects.get(name="The household")
        (offer,) = beat.distinction_offers.all()
        self.assertEqual(offer.chapter, OfferChapter.BACKGROUNDS)
        self.assertEqual(offer.arrives_as, OfferArrival.CHOICE)
        self.assertEqual(offer.name, "Patient")
        self.assertEqual([e.beginning_id for e in beat.exclusions.all()], [self.beginning.pk])
        self.assertEqual(beat.offered_to, BeatAudience.ONLY_LISTED)


class BeatDraftValidationTests(TestCase):
    """Draft beat data remains safe to read after validation."""

    def test_valid_marks_are_preserved_and_normalized_when_read(self):
        data = {
            "beats": {
                "12": {
                    "taken": True,
                    "line": "A memory",
                    "secret_offer_ids": [3],
                    "cover_offer_id": 4,
                    "figures": {"5": "  A friend  "},
                }
            }
        }
        validated = CharacterDraftSerializer().validate_draft_data(data)
        draft = CharacterDraftFactory(draft_data=validated)
        marks = beat_marks(draft)
        self.assertEqual(marks.secret, {12: {3}})
        self.assertEqual(marks.cover, {12: 4})
        self.assertEqual(marks.figures, {5: "A friend"})

    def test_malformed_beat_shapes_are_rejected(self):
        for beats in (
            {"bad": {}},
            {"12": []},
            {"12": {"taken": "yes"}},
            {"12": {"figures": {"bad": "Name"}}},
        ):
            with self.subTest(beats=beats), self.assertRaises(serializers.ValidationError):
                CharacterDraftSerializer().validate_draft_data({"beats": beats})
