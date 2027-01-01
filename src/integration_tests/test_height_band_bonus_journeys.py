"""Journey: a taller height band card opens a band on the Appearance stage (#5315).

A player without the card is offered Average and Tall and refused Towering. Holding the
card ("+1 height band", one band taller than the normal maximum, the production card's
shape) the draft API offers Towering too, a save of Towering at 80 inches keeps it, and
Giant, two bands up, is still refused. Dropping the card leaves the stage asking for
another height. The expected bands come from the card's own effect and the issue's rule,
not from the code under test.
"""

from __future__ import annotations

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_creation.factories import CharacterDraftFactory
from world.character_sheets.factories import GenderFactory
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import DistinctionEffect
from world.forms.factories import HeightBandFactory
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory


class ATallerHeightBandCard(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.average = HeightBandFactory(
            name="jb_average", min_inches=60, max_inches=71, is_cg_selectable=True, sort_order=1
        )
        self.tall = HeightBandFactory(
            name="jb_tall", min_inches=72, max_inches=77, is_cg_selectable=True, sort_order=2
        )
        self.towering = HeightBandFactory(
            name="jb_towering",
            display_name="Towering",
            min_inches=78,
            max_inches=84,
            is_cg_selectable=False,
            sort_order=3,
        )
        self.giant = HeightBandFactory(
            name="jb_giant", min_inches=85, max_inches=120, is_cg_selectable=False, sort_order=4
        )
        target = ModifierTargetFactory(
            name="max_height_band_bonus", category=ModifierCategoryFactory(name="height_band")
        )
        self.card = DistinctionFactory(name="Jb Giant's Blood", max_rank=1)
        DistinctionEffect.objects.create(distinction=self.card, target=target, value_per_rank=1)
        account = AccountFactory()
        self.draft = CharacterDraftFactory(account=account)
        self.client = self.api(account)
        self.url = f"/api/character-creation/drafts/{self.draft.pk}/"

    def _offered(self) -> list[int]:
        return [band["id"] for band in self.client.get(self.url).json()["height_bands"]]

    def _hold_the_card(self, *, held: bool) -> None:
        self.draft.refresh_from_db()
        self.draft.draft_data["distinctions"] = (
            [{"distinction_id": self.card.pk, "rank": 1, "cost": 0}] if held else []
        )
        self.draft.save()

    def test_the_card_opens_one_taller_band_and_dropping_it_asks_again(self) -> None:
        self.assertEqual(self._offered(), [self.average.pk, self.tall.pk])
        refused = self.client.patch(self.url, {"height_band_id": self.towering.pk}, format="json")
        self.assertEqual(refused.status_code, 400, refused.content)

        self._hold_the_card(held=True)
        self.assertEqual(self._offered(), [self.average.pk, self.tall.pk, self.towering.pk])
        saved = self.client.patch(
            self.url, {"height_band_id": self.towering.pk, "height_inches": 80}, format="json"
        )
        self.assertEqual(saved.status_code, 200, saved.content)
        self.assertEqual(saved.json()["height_band"]["id"], self.towering.pk)
        self.assertEqual(saved.json()["height_inches"], 80)
        too_far = self.client.patch(self.url, {"height_band_id": self.giant.pk}, format="json")
        self.assertEqual(too_far.status_code, 400, too_far.content)

        self._hold_the_card(held=False)
        errors = self.client.get(self.url).json()["stage_errors"]
        self.assertIn("Towering is not open to you; pick another height", json_values(errors))


class AnAverageWoman(JourneyCase):
    """Average is a woman's average for a woman, and a man's for a man.

    The heights come from the CDC's tables (2015-2018): the middle half of adult women is
    61.6 to 65.3 inches, and of adult men 67.0 to 71.0.
    """

    def setUp(self) -> None:
        super().setUp()
        self.average = HeightBandFactory(
            name="aw_average",
            display_name="Average",
            min_inches=68,
            max_inches=71,
            is_cg_selectable=True,
            sort_order=1,
        )
        HeightBandFactory(
            name="aw_tall",
            display_name="Tall",
            min_inches=72,
            max_inches=76,
            is_cg_selectable=True,
            sort_order=2,
        )
        self.woman = GenderFactory(key="female", height_shift_inches=-6)
        self.man = GenderFactory(key="male", height_shift_inches=0)
        account = AccountFactory()
        self.draft = CharacterDraftFactory(account=account, selected_gender=self.woman)
        self.client = self.api(account)
        self.url = f"/api/character-creation/drafts/{self.draft.pk}/"

    def _save(self, **data: int):
        return self.client.patch(self.url, data, format="json")

    def _shown(self) -> tuple[str, int, int, int]:
        """The band the page shows, its range and the draft's inches."""
        draft = self.client.get(self.url).json()
        band = draft["height_band"]
        return (
            band["display_name"],
            band["min_inches"],
            band["max_inches"],
            draft["height_inches"],
        )

    def test_average_is_five_two_to_five_five(self) -> None:
        offered = self.client.get(self.url).json()["height_bands"]
        self.assertEqual(
            [(b["min_inches"], b["max_inches"]) for b in offered], [(62, 65), (66, 70)]
        )
        picked = self._save(height_band_id=self.average.pk, height_inches=63)
        self.assertEqual(picked.status_code, 200, picked.content)
        self.assertEqual(self._shown(), ("Average", 62, 65, 63))
        refused = self._save(height_inches=69)
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertIn("Must be between 62 and 65 for Average.", refused.content.decode())

    def test_a_height_already_chosen_stays_and_the_word_follows_it(self) -> None:
        self._save(selected_gender_id=self.man.pk)
        self._save(height_band_id=self.average.pk, height_inches=69)
        self.assertEqual(self._shown(), ("Average", 68, 71, 69))

        self._save(selected_gender_id=self.woman.pk)
        self.assertEqual(self._shown(), ("Tall", 66, 70, 69))
        # The range she is shown is the range a save takes.
        self.assertEqual(self._save(height_inches=66).status_code, 200)
        self.assertEqual(self._shown(), ("Tall", 66, 70, 66))
        self.assertEqual(self._save(height_inches=65).status_code, 400)

        self._save(height_inches=69)
        errors = json_values(self.client.get(self.url).json()["stage_errors"])
        self.assertEqual([error for error in errors if "eight" in error], [])


def json_values(errors: dict) -> list[str]:
    """Every message in the draft's ``stage_errors``, whichever stage key it is under."""
    return [message for messages in errors.values() for message in messages]
