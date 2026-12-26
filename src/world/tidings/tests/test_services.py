"""Tests for the public-reaction tidings feed service (#1450)."""

from django.test import TestCase, tag
from django.utils import timezone

from actions.definitions.tidings import _format
from world.character_sheets.factories import CharacterSheetFactory
from world.justice.constants import CaseStatus, SentenceKind, Verdict
from world.justice.models import JusticeCase
from world.justice.tests.test_services import JusticeFixtureMixin
from world.predators.constants import MenaceStage
from world.predators.factories import PredatorBandFactory
from world.predators.models import MenaceEvent
from world.secrets.factories import SecretFactory
from world.societies.factories import (
    LegendEntryFactory,
    OrganizationFactory,
    SocietyFactory,
    SocietyReputationFactory,
)
from world.societies.houses.constants import StatureShiftCause
from world.societies.houses.models import StatureShift
from world.tidings.constants import FeedItemKind
from world.tidings.services import (
    PublicFeedItem,
    hub_feed_for_room,
    public_feed_for,
    public_feed_for_societies,
)


class PublicFeedTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.persona = cls.sheet.primary_persona
        cls.society = SocietyFactory(name="The Compact")
        SocietyReputationFactory(persona=cls.persona, society=cls.society, value=300)

    def test_events_outside_the_viewer_societies_are_excluded(self) -> None:
        other_society = SocietyFactory(name="The Hollow")
        deed = LegendEntryFactory(title="unheard deed")
        deed.societies_aware.add(other_society)
        scandal = SecretFactory(content="unheard scandal")
        scandal.societies_exposed.add(other_society)

        headlines = {item.headline for item in public_feed_for(self.persona)}

        assert "unheard deed" not in headlines
        assert "unheard scandal" not in headlines

    def test_hub_feed_for_missing_room_is_empty(self) -> None:
        assert hub_feed_for_room(None) == []


class VerdictFeedTests(JusticeFixtureMixin, TestCase):
    """Sentenced verdicts surface as VERDICT feed rows (#2378 Task 5)."""

    def _tried_case(self, *, sentence_kind):
        return JusticeCase.objects.create(
            persona=self.persona,
            area=self.kingdom,
            society=self.crown,
            prosecution_weight=10,
            status=CaseStatus.TRIED,
            verdict=Verdict.FULL,
            sentence_kind=sentence_kind,
            resolved_at=timezone.now(),
        )

    def test_humiliation_headline_never_narrates_the_humiliation(self) -> None:
        """Neutral procedural wording only — never what the humiliation was."""
        self._tried_case(sentence_kind=SentenceKind.HUMILIATION)

        items = public_feed_for_societies([self.crown.pk])

        verdict = next(item for item in items if item.kind == FeedItemKind.VERDICT)
        self.assertIn(self.persona.name, verdict.headline)
        self.assertIn("sentenced", verdict.headline)
        self.assertIn("Public Humiliation", verdict.headline)


@tag("regression")
class NoCodeWordsInTheFeedTests(TestCase):
    """Regression for #5746. The label of a public event is a word, not a stored value."""

    def test_a_repriced_house_and_a_growing_menace_are_labelled_in_words(self) -> None:
        house = OrganizationFactory(name="Katta")
        StatureShift.objects.create(organization=house, cause=StatureShiftCause.BAND_CHANGE)
        band = PredatorBandFactory()
        MenaceEvent.objects.create(band=band, stage=MenaceStage.RUMORS, headline="Lights")
        society = SocietyFactory()

        lines = [_format(item) for item in public_feed_for_societies([society.pk])]

        repriced = next(line for line in lines if "Katta" in line)
        menace = next(line for line in lines if "Lights" in line)
        self.assertIn(f"[|r{StatureShiftCause.BAND_CHANGE.label}|n] Katta", repriced)
        self.assertIn(f"[|r{MenaceStage.RUMORS.label}|n]", menace)

    def test_a_kind_with_no_label_of_its_own_reads_as_its_kind(self) -> None:
        line = _format(
            PublicFeedItem(
                kind=FeedItemKind.VERDICT,
                headline="sentenced",
                subject="Ysmay",
                occurred_at=timezone.now(),
                category=None,
            )
        )

        self.assertIn("[|rVERDICT|n] Ysmay", line)
