"""Journeys for the tradition slate: the standard lines every Beginning shares, and one slate.

The Hold offers two traditions, the Vigil with living masters and the Metallic Order whose
teachers are gone. All six standard lines are written. Self-taught carries a drawback worth 75
and teachers-gone one worth 50; the first two schooling ranks past zero grant Tradition Training,
which costs 10 a rank and trains 20 points at its first rank and 50 at its second.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.test import tag
from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from integration_tests.builder_pages import BuilderPageCase, ReviewedPageRules, StaffPage
from world.character_creation.constants import (
    CG_MODIFIER_CATEGORY,
    MAGIC_TRAINING_POINTS_TARGET,
    OfferArrival,
    OfferChapter,
    TraditionState,
)
from world.character_creation.factories import (
    BeginningsFactory,
    BeginningTraditionFactory,
    DistinctionOfferFactory,
    SchoolingLineFactory,
    TraditionStateLineFactory,
)
from world.character_creation.models import (
    BeginningTradition,
    DistinctionOffer,
    SchoolingLine,
    TraditionStateLine,
)
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.distinctions.models import Distinction
from world.magic.factories import TraditionFactory
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory

if TYPE_CHECKING:
    from django.db.models import QuerySet


class TraditionSlate(ReviewedPageRules, BuilderPageCase):
    tables = (TraditionStateLine, SchoolingLine, BeginningTradition, DistinctionOffer)

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        training = DistinctionFactory(name="Tradition Training", cost_per_rank=10, max_rank=2)
        DistinctionEffectFactory(
            distinction=training,
            target=ModifierTargetFactory(
                name=MAGIC_TRAINING_POINTS_TARGET,
                category=ModifierCategoryFactory(name=CG_MODIFIER_CATEGORY),
            ),
            scaling_values=[20, 50],
        )
        drawbacks = {
            TraditionState.SELF_TAUGHT: DistinctionFactory(name="Unbound", cost_per_rank=-75),
            TraditionState.TEACHERS_GONE: DistinctionFactory(name="Orphaned", cost_per_rank=-50),
        }
        for state in TraditionState.values:
            TraditionStateLineFactory(
                state=state, entry_line=f"The {state} words", carries=drawbacks.get(state)
            )
        for rank in range(3):
            line = SchoolingLineFactory(
                rank=rank,
                name=f"Schooling {rank}",
                player_line=f"Schooled {rank} years.",
                grants=training if rank else None,
            )
            if rank:
                DistinctionOfferFactory(
                    chapter=OfferChapter.TRADITION_STEP,
                    arrives_as=OfferArrival.CHOICE,
                    schooling_line=line,
                    distinction=training,
                    name=line.name,
                    player_line=line.player_line,
                )
        hold = BeginningsFactory(name="The Hold")
        BeginningTraditionFactory(
            beginning=hold,
            tradition=TraditionFactory(name="The Vigil"),
            state=TraditionState.LIVING_MASTERS,
            sort_order=1,
        )
        BeginningTraditionFactory(
            beginning=hold,
            tradition=TraditionFactory(name="Metallic Order"),
            state=TraditionState.TEACHERS_GONE,
            own_wording="Its books outlived its people.",
            sort_order=2,
        )
        cls.hold_pk, cls.training_pk = hold.pk, training.pk
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("admin_tradition_slate", args=[self.hold_pk])
        self.review_url = reverse("admin_tradition_slate_review", args=[self.hold_pk])

    def edited_page(self) -> StaffPage:
        page = self.open(self.url)
        return page.fill(page.row_of("schooling", "rank", 1), player_line="Born to it.")

    def reviewed_rows(self) -> list[QuerySet]:
        return [TraditionStateLine.objects.all(), SchoolingLine.objects.all()]

    def rank_one_offer(self) -> DistinctionOffer:
        return DistinctionOffer.objects.get(schooling_line__rank=1)

    def test_one_save_writes_the_shared_lines_and_the_slate_and_credits_them(self) -> None:
        untrained = DistinctionFactory(name="Untrained", cost_per_rank=-10)
        wanderers = TraditionFactory(name="The Wanderers")
        page = self.edited_page()
        page.fill(
            page.row_of("state", "state", TraditionState.SELF_TAUGHT),
            entry_line="Self-taught, alone",
            carries=untrained.pk,
        )
        page.fill(page.row_of("slate", "sort_order", 1), DELETE="on")
        page.add_row(
            "slate",
            tradition=wanderers.pk,
            state=TraditionState.SELF_TAUGHT,
            own_wording="They teach nobody.",
            sort_order=3,
        )

        saved = self.save(page)

        self.assertIn("Saved and credited to you.", saved.text)
        self.assertIn("Refunds 10 read from Untrained's price", saved.text)
        slate = BeginningTradition.objects.filter(beginning=self.hold_pk).order_by("sort_order")
        self.assertEqual(
            list(slate.values_list("tradition__name", "state", "own_wording", "written_by")),
            [
                (
                    "Metallic Order",
                    TraditionState.TEACHERS_GONE,
                    "Its books outlived its people.",
                    None,
                ),
                (
                    "The Wanderers",
                    TraditionState.SELF_TAUGHT,
                    "They teach nobody.",
                    self.writer.pk,
                ),
            ],
        )
        # Only the lines this save changed are the staff member's.
        ours = {"written_by": self.writer, "written_on__isnull": False}
        self.assertEqual(slate.filter(**ours).count(), 1)
        (self_taught,) = TraditionStateLine.objects.filter(**ours)
        self.assertEqual(self_taught.entry_line, "Self-taught, alone")
        (rank_one,) = SchoolingLine.objects.filter(**ours)
        self.assertEqual((rank_one.rank, rank_one.player_line), (1, "Born to it."))

    @tag("regression")
    def test_a_saved_slate_is_what_character_creation_offers_next(self) -> None:
        """Regression for #6012. Creation keeps a Beginning's list in memory, and a save on this
        page left the old list there until the server restarted."""

        def offered() -> list[str]:
            url = reverse("character_creation:tradition-list")
            response = self.client.get(url, {"beginning_id": self.hold_pk})
            return [row["name"] for row in response.json()]

        self.assertEqual(offered(), ["The Vigil", "Metallic Order"])
        wanderers = TraditionFactory(name="The Wanderers")

        # ``submit``, not ``save``: ``save`` empties the memory this journey is about.
        page = self.open(self.url)
        self.submit(page.add_row("slate", tradition=wanderers.pk, sort_order=3))
        self.assertEqual(offered(), ["The Vigil", "Metallic Order", "The Wanderers"])

        page = self.open(self.url)
        self.submit(page.fill(page.row_of("slate", "sort_order", 1), DELETE="on"))
        self.assertEqual(offered(), ["Metallic Order", "The Wanderers"])

    def test_a_line_nobody_has_written_is_offered_and_saved_only_once_written(self) -> None:
        """Opening the page never writes: it used to make all six rows to have six to show
        (#3675)."""
        for model in (DistinctionOffer, TraditionStateLine, SchoolingLine):
            for row in model.objects.all():
                row.delete()

        page = self.open(self.url)

        for label in ("Self-taught", "Teachers gone", "Living masters"):
            self.assertIn(label, page.text)
        blank = [page.row_of("state", "state", state) for state in TraditionState.values]
        blank += [page.row_of("schooling", "rank", rank) for rank in range(3)]
        self.assertEqual(len(set(blank)), 6)
        self.assertFalse(TraditionStateLine.objects.exists() or SchoolingLine.objects.exists())

        page.fill(
            page.row_of("state", "state", TraditionState.TEACHERS_GONE), entry_line="All gone"
        )
        page.fill(page.row_of("schooling", "rank", 2), name="Long schooled", player_line="Years.")
        self.save(page)

        (state,) = TraditionStateLine.objects.all()
        self.assertEqual(
            (state.state, state.entry_line, state.written_by),
            (TraditionState.TEACHERS_GONE, "All gone", self.writer),
        )
        (schooling,) = SchoolingLine.objects.all()
        self.assertEqual(
            (schooling.rank, schooling.name, schooling.written_by),
            (2, "Long schooled", self.writer),
        )

    def test_what_a_schooling_line_grants_is_offered_for_as_long_as_it_grants_it(self) -> None:
        def grant(rank: int, distinction_pk: int | str) -> DistinctionOffer:
            page = self.open(self.url)
            self.save(page.fill(page.row_of("schooling", "rank", rank), grants=distinction_pk))
            return DistinctionOffer.objects.get(schooling_line__rank=rank)

        offer = grant(0, self.training_pk)

        self.assertEqual(
            (offer.chapter, offer.distinction_id, offer.is_active, offer.written_by),
            (OfferChapter.TRADITION_STEP, self.training_pk, True, self.writer),
        )
        self.assertIsNotNone(offer.written_on)
        self.assertEqual((offer.name, offer.player_line), ("Schooling 0", "Schooled 0 years."))
        offer.written_by = None
        offer.save()
        # A cleared grant used to leave its offer open to players forever (#3675).
        closed = grant(0, "")
        self.assertEqual((closed.is_active, closed.written_by), (False, self.writer))
        self.assertTrue(grant(0, self.training_pk).is_active)

    def test_prices_and_training_are_read_back_from_the_distinction(self) -> None:
        shown = self.open(self.url).text

        for line in (
            "Refunds 75 read from Unbound's price; edit it on its Builder page",
            "20 Tradition Training's per-rank price × 2",
            "grants 20 magical training points.",
            "grants 50 magical training points.",
            "Rank 0 trains none.",
        ):
            self.assertIn(line, shown)

        for effect in Distinction.objects.get(pk=self.training_pk).effects.all():
            effect.delete()
        self.assertEqual(self.open(self.url).text.count("grants no magical training points."), 2)

    def test_the_preview_shows_a_tradition_whose_teachers_are_gone_first(self) -> None:
        """A state the player never chooses says more than self-taught, wherever it is sorted."""
        BeginningTraditionFactory(
            beginning_id=self.hold_pk,
            tradition=TraditionFactory(name="No Teacher"),
            state=TraditionState.SELF_TAUGHT,
            sort_order=0,
        )

        preview = self.open(self.url).text.split("+ Add a tradition to this slate")[1]

        self.assertIn("Refunds 50 Metallic Order", preview)
        self.assertIn("Its books outlived its people.", preview)
        self.assertNotIn("No Teacher", preview)

    def test_a_correction_after_a_refused_save_is_written(self) -> None:
        """The refused words used to stay on the shared row, so the corrected save saw no change
        and reported success without writing it (#4457)."""
        page = self.edited_page()
        zero = page.row_of("schooling", "rank", 0)

        self.assert_refused(page.fill(zero, name=""), "This field is required.")

        self.save(page.fill(zero, name="Schooling 0"))
        self.assertEqual(SchoolingLine.objects.get(rank=1).player_line, "Born to it.")
        self.assertEqual(self.rank_one_offer().player_line, "Born to it.")
