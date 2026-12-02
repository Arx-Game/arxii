"""Journeys: careers set the minimum age and buy careers and ranks (#4829, #5202).

Slice 3 of #4813, re-ruled by #5202.

Maelis starts at twenty-two. She picks Sailor at rank one: one career point, so the
minimum age stays at eighteen and the draft reports no minimum above it. She takes Sailor
at rank two: two points, minimum age twenty-four, and her age rises from twenty-two to
meet it. She then syncs Sailor at four and Soldier at three, seven points: the minimum is
forty-nine and so is her age. She cannot be thirty-three, and the refusal names the
careers and forty-nine; forty-nine is accepted, and a rank past the nine points the oldest
age holds is refused by name. Finalized, she holds Sailor at four and Soldier at three.
The draft reports the career points its age holds but its picks leave unspent. The
expected numbers come from the rulings of 2026-11-18 and the card pass ruling of
2026-10-29: one point at nineteen, one more every five years, capped at fifty-nine, a point
per career or rank; the careers set the age, not the age the careers.
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.character_creation.constants import BeatSelection, LifeStage, OfferChapter
from world.character_creation.factories import DistinctionOfferFactory, LifeBeatFactory
from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import CharacterDistinction


class CareerPointsComeWithAge(FinalizationTestMixin, JourneyCase):
    """Maelis and the Past Careers row."""

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.harbor = self.make_room("The Harbor")
        self.player = self.make_player("Maelis", room=self.harbor)
        self.account = self.account_of(self.player)
        # The finalization base: a realm, an area, a species, a beginning, a path, a
        # tradition, the rows a draft needs to finalize for real.
        self._setup_finalization_base(self, prefix="Careers", height_min=700, height_max=800)
        self.careers = LifeBeatFactory(
            name="Past Careers",
            life_stage=LifeStage.ADULTHOOD,
            selection=BeatSelection.ANY,
            picks_scale_with_age=True,
        )
        self.sailor = self._career("Sailor")
        self.soldier = self._career("Soldier")
        self.draft = self._create_base_draft(first_name="Maelis")
        self.draft.age = 22
        self.draft.save(update_fields=["age"])
        self.client = self.api(self.account)

    def _career(self, name: str):
        return DistinctionOfferFactory(
            chapter=OfferChapter.BACKGROUNDS,
            beat=self.careers,
            appearance_section=None,
            prompt="",
            distinction=DistinctionFactory(
                name=name, slug=name.lower(), cost_per_rank=0, max_rank=6
            ),
        )

    def sync(self, *picks: tuple[object, int]):
        return self.client.put(
            f"/api/distinctions/drafts/{self.draft.id}/distinctions/sync/",
            {
                "distinctions": [
                    {"id": offer.distinction_id, "rank": rank, "offer_id": offer.pk}
                    for offer, rank in picks
                ]
            },
            format="json",
        )

    def _draft(self) -> dict:
        response = self.client.get(f"/api/character-creation/drafts/{self.draft.id}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_careers_raise_the_minimum_age_and_the_age_with_it(self) -> None:
        self.assertEqual(self.sync((self.sailor, 1)).status_code, 200)
        draft = self._draft()
        self.assertEqual((draft["age_min"], draft["age"]), (18, 22))
        # Twenty-two holds one point and it is spent.
        self.assertEqual(draft["career_points_unspent"], 0)

        self.assertEqual(self.sync((self.sailor, 2)).status_code, 200)
        draft = self._draft()
        self.assertEqual((draft["age_min"], draft["age"]), (24, 24))
        self.assertEqual(draft["career_points_unspent"], 0)

        ok = self.sync((self.sailor, 4), (self.soldier, 3))
        self.assertEqual(ok.status_code, 200, ok.content)
        draft = self._draft()
        self.assertEqual((draft["age_min"], draft["age"]), (49, 49))
        self.assertEqual(draft["career_points_unspent"], 0)

        too_many = self.sync((self.sailor, 4), (self.soldier, 6))
        self.assertEqual(too_many.status_code, 400, too_many.content)
        self.assertIn("9 career points on Past Careers", too_many.json()["detail"])

        draft_url = f"/api/character-creation/drafts/{self.draft.id}/"
        younger = self.client.patch(draft_url, {"age": 33}, format="json")
        self.assertEqual(younger.status_code, 400, younger.content)
        self.assertIn("the youngest age with 7 is 49", str(younger.json()))
        self.assertIn("Sailor at rank 4 and Soldier at rank 3", str(younger.json()))
        fits = self.client.patch(draft_url, {"age": 49}, format="json")
        self.assertEqual(fits.status_code, 200, fits.content)
        older = self.client.patch(draft_url, {"age": 59}, format="json")
        self.assertEqual(older.status_code, 200, older.content)
        # Fifty-nine holds nine points; seven are spent, so two are unspent.
        self.assertEqual(self._draft()["career_points_unspent"], 2)

        self.draft.refresh_from_db()
        character = finalize_character(self.draft, add_to_roster=True)
        held = {
            row.distinction.name: row.rank
            for row in CharacterDistinction.objects.filter(character=character.sheet_data)
        }
        self.assertEqual((held["Sailor"], held["Soldier"]), (4, 3))

    def test_the_beat_allows_the_oldest_age_points_whatever_the_age(self) -> None:
        self.draft.age = 19
        self.draft.save(update_fields=["age"])
        beats = self.client.get(f"/api/character-creation/drafts/{self.draft.id}/beats/").json()
        (row,) = [b for b in beats if b["name"] == "Past Careers"]
        self.assertEqual((row["allowance"], row["allowance_is_points"]), (9, True))
