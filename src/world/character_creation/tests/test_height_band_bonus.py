"""A card's taller height band bonus opens bands on the Appearance stage (#5315).

One card in production gives ``max_height_band_bonus`` in the ``height_band`` category:
"+1 height band", one band taller than players may normally pick. These go through the
draft API as the Appearance stage does: the bands it lists, a save of a band and the
stage's own errors.
"""

from django.test import TestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_creation.factories import CharacterDraftFactory
from world.character_creation.validators import get_appearance_errors
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import DistinctionEffect
from world.forms.factories import HeightBandFactory
from world.forms.services import get_cg_height_bands
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory


class TallerHeightBandTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory()
        cls.average = HeightBandFactory(
            name="hb_average", min_inches=60, max_inches=71, is_cg_selectable=True, sort_order=1
        )
        cls.tall = HeightBandFactory(
            name="hb_tall", min_inches=72, max_inches=77, is_cg_selectable=True, sort_order=2
        )
        cls.towering = HeightBandFactory(
            name="hb_towering",
            display_name="Towering",
            min_inches=78,
            max_inches=84,
            is_cg_selectable=False,
            sort_order=3,
        )
        cls.giant = HeightBandFactory(
            name="hb_giant", min_inches=85, max_inches=120, is_cg_selectable=False, sort_order=4
        )
        target = ModifierTargetFactory(
            name="max_height_band_bonus",  # the production target's name
            category=ModifierCategoryFactory(name="height_band"),
        )
        cls.giants_blood = DistinctionFactory(name="Hb Giant's Blood", max_rank=1)
        DistinctionEffect.objects.create(
            distinction=cls.giants_blood, target=target, value_per_rank=1
        )

    def setUp(self) -> None:
        self.draft = CharacterDraftFactory(account=self.account)
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)

    def _hold_the_card(self) -> None:
        self.draft.draft_data["distinctions"] = [
            {"distinction_id": self.giants_blood.pk, "rank": 1, "cost": 0}
        ]
        self.draft.save()

    def _url(self) -> str:
        return f"/api/character-creation/drafts/{self.draft.pk}/"

    def _offered(self) -> list[int]:
        return [band["id"] for band in self.client.get(self._url()).json()["height_bands"]]

    def test_without_the_card_only_the_selectable_bands_are_offered(self) -> None:
        self.assertEqual(self._offered(), [self.average.pk, self.tall.pk])
        response = self.client.patch(
            self._url(), {"height_band_id": self.towering.pk}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("Towering is not open to you.", response.content.decode())

    def test_the_card_opens_the_next_taller_band_and_a_save_keeps_it(self) -> None:
        self._hold_the_card()
        self.assertEqual(self._offered(), [self.average.pk, self.tall.pk, self.towering.pk])
        response = self.client.patch(
            self._url(), {"height_band_id": self.towering.pk, "height_inches": 80}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.height_band, self.towering)
        self.assertEqual(self.draft.height_inches, 80)
        self.assertNotIn(
            "Towering is not open to you; pick another height", get_appearance_errors(self.draft)
        )
        # One band, not two: Giant stays closed.
        response = self.client.patch(self._url(), {"height_band_id": self.giant.pk}, format="json")
        self.assertEqual(response.status_code, 400, response.content)

    def test_dropping_the_card_leaves_the_stage_asking_for_another_height(self) -> None:
        self._hold_the_card()
        self.draft.height_band = self.towering
        self.draft.height_inches = 80
        self.draft.save()
        self.draft.draft_data["distinctions"] = []
        self.draft.save()
        self.assertIn(
            "Towering is not open to you; pick another height", get_appearance_errors(self.draft)
        )

    def test_a_bonus_never_opens_a_band_below_the_tallest_selectable_one(self) -> None:
        short = HeightBandFactory(
            name="hb_short", min_inches=40, max_inches=59, is_cg_selectable=False, sort_order=0
        )
        offered = set(get_cg_height_bands(2).values_list("pk", flat=True))
        self.assertEqual(offered, {self.average.pk, self.tall.pk, self.towering.pk, self.giant.pk})
        self.assertNotIn(short.pk, offered)


class StaffHeightBandsTest(TallerHeightBandTest):
    """Staff are listed only the selectable bands, the same as a player: a save takes
    only an offered band, so any other band on the list could not be picked (#5315)."""

    def test_staff_read_only_selectable_bands_and_save_only_an_offered_one(self) -> None:
        staff = AccountFactory(is_staff=True)
        self.client.force_authenticate(user=staff)
        listed = self.client.get("/api/forms/height-bands/")
        self.assertEqual(
            [band["id"] for band in listed.json()],
            [self.average.pk, self.tall.pk],
        )
        draft = CharacterDraftFactory(account=staff)
        url = f"/api/character-creation/drafts/{draft.pk}/"
        refused = self.client.patch(url, {"height_band_id": self.towering.pk}, format="json")
        self.assertEqual(refused.status_code, 400)
        saved = self.client.patch(url, {"height_band_id": self.tall.pk}, format="json")
        self.assertEqual(saved.status_code, 200)
