"""Tests for the public-reaction tidings feed service (#1450)."""

from django.test import TestCase
from django.utils import timezone

from world.character_sheets.factories import CharacterSheetFactory
from world.justice.constants import CaseStatus, SentenceKind, Verdict
from world.justice.models import JusticeCase
from world.justice.tests.test_services import JusticeFixtureMixin
from world.secrets.factories import SecretFactory
from world.societies.factories import (
    LegendEntryFactory,
    SocietyFactory,
    SocietyReputationFactory,
)
from world.tidings.constants import FeedItemKind
from world.tidings.services import (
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
