"""The Rite of Honors ritual row + dispatch (#3466 Task 8).

Covers: the seeded ``Ritual`` row (idempotent, ``CONTENT_MODELS``-safe),
``PerformRitualAction`` dispatching a real ``honor_deed`` call end to end, a
refusal surfacing as a failure ``ActionResult`` rather than an unhandled
exception (the ``HonorRefused`` catch added to
``actions/definitions/ritual.py`` alongside this), and the telnet grammar
(the ``ritual`` forms and ``PerformNamedRitualAction``).
"""

from __future__ import annotations

from django.test import TestCase, override_settings

from actions.definitions.ritual import PerformRitualAction
from actions.errors import InputRefused
from commands.ritual import CmdRitual
from commands.syntax.forms import parse_line
from world.character_creation.constants import SHROUDWATCH_ACADEMY_NAME
from world.character_sheets.factories import CharacterSheetFactory
from world.currency.services import mint_favor_token
from world.magic.constants import ParticipationRule, RitualExecutionKind
from world.magic.factories import CharacterAuraFactory
from world.magic.models import Ritual
from world.scenes.factories import InteractionFactory, PersonaFactory, SceneFactory
from world.societies.constants import DeedKnowledgeSource
from world.societies.factories import (
    LegendEntryFactory,
    LegendEventFactory,
    LegendLevelCalibrationFactory,
    OrganizationFactory,
)
from world.societies.honors import HONORS_SERVICE_PATH
from world.societies.knowledge_services import grant_deed_knowledge
from world.societies.models import LegendEntry, LegendHonor
from world.societies.seeds import RITE_OF_HONORS_NAME, ensure_rite_of_honors_ritual


def _sheet_with_persona():
    """A fresh CharacterSheet plus its auto-created PRIMARY persona."""
    sheet = CharacterSheetFactory()
    return sheet, sheet.primary_persona


@override_settings(SEED_SAMPLE_CONTENT=True)
class EnsureRiteOfHonorsRitualTests(TestCase):
    """The seeder: idempotent, correct dispatch shape, hedge-accessible."""

    def test_seed_creates_expected_row(self) -> None:
        rite = ensure_rite_of_honors_ritual()
        assert rite is not None
        assert rite.name == RITE_OF_HONORS_NAME
        assert rite.execution_kind == RitualExecutionKind.SERVICE
        assert rite.service_function_path == HONORS_SERVICE_PATH
        assert rite.participation_rule == ParticipationRule.SINGLE_ACTOR
        # Ruling: this is a Gifted rite, deliberately — a Gifted voice's praise
        # is what gives the telling its weight. hedge_accessible=False closes it
        # to a character with no magical profile (ritual_visible_to).
        assert rite.hedge_accessible is False

    def test_seed_is_idempotent(self) -> None:
        first = ensure_rite_of_honors_ritual()
        second = ensure_rite_of_honors_ritual()
        assert first.pk == second.pk
        assert Ritual.objects.filter(name=RITE_OF_HONORS_NAME).count() == 1


class EnsureRiteOfHonorsRitualWithoutSampleContentTests(TestCase):
    """No ``SEED_SAMPLE_CONTENT`` here deliberately (real production default).

    ``magic.ritual`` is a ``CONTENT_MODELS`` entry, so an unauthored row must
    never be invented outside the sample-content escape hatch (#2698) — this
    is what keeps ``world.seeds.tests.test_no_content_slop`` green for this
    seeder, mirroring ``seed_canonical_rituals``'s own siblings.
    """

    def test_no_row_authored_without_sample_content(self) -> None:
        result = ensure_rite_of_honors_ritual()
        assert result is None
        assert not Ritual.objects.filter(name=RITE_OF_HONORS_NAME).exists()


@override_settings(SEED_SAMPLE_CONTENT=True)
class PerformRiteOfHonorsDispatchTests(TestCase):
    """``PerformRitualAction`` dispatching the seeded ritual to ``honor_deed``."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.rite = ensure_rite_of_honors_ritual()
        cls.academy = OrganizationFactory(name=SHROUDWATCH_ACADEMY_NAME)
        cls.calibration = LegendLevelCalibrationFactory(
            level=0, honor_hares_required=1, honor_value_added=10, deed_title_threshold=100
        )

    def setUp(self) -> None:
        self.honorer_sheet, self.honorer_persona = _sheet_with_persona()
        self.honoree_sheet, self.honoree_persona = _sheet_with_persona()
        # hedge_accessible=False (ruling): the performer needs a magical
        # profile or PerformRitualAction refuses the ritual outright, before
        # honor_deed ever runs.
        CharacterAuraFactory(character=self.honorer_sheet)
        self.scene = SceneFactory()
        self.event = LegendEventFactory(base_value=100, scene=self.scene)
        self.deed = LegendEntryFactory(
            persona=self.honoree_persona, event=self.event, base_value=20, earned_at_level=0
        )
        grant_deed_knowledge(
            deed=self.deed, personas=[self.honorer_persona], source=DeedKnowledgeSource.WITNESSED
        )
        mint_favor_token(self.academy, self.honorer_sheet, provenance_note="A deed done")

    def test_perform_ritual_action_creates_one_legend_honor(self) -> None:
        actor = self.honorer_sheet.character
        result = PerformRitualAction().run(
            actor,
            ritual=self.rite,
            honoree_persona=self.honoree_persona,
            deed=self.deed,
            journal_title="A Great Deed",
            journal_body="They fought bravely and won.",
        )
        assert result.success
        assert LegendHonor.objects.count() == 1
        honor = LegendHonor.objects.get()
        assert honor.deed_id == self.deed.pk
        assert honor.honorer_id == self.honorer_persona.pk

    def test_refusal_surfaces_as_failure_action_result_not_a_crash(self) -> None:
        """A ``HonorRefused`` (e.g. honoring the same deed twice) must not propagate.

        Proves the ``HonorRefused`` addition to ``actions/definitions/ritual.py``'s
        caught-exception tuple — without it this raises out of ``dispatch_ritual``
        uncaught, instead of the uniform user-safe failure every other ritual
        refusal gets.
        """
        actor = self.honorer_sheet.character
        first = PerformRitualAction().run(
            actor,
            ritual=self.rite,
            honoree_persona=self.honoree_persona,
            deed=self.deed,
            journal_title="A Great Deed",
            journal_body="They fought bravely and won.",
        )
        assert first.success

        second = PerformRitualAction().run(
            actor,
            ritual=self.rite,
            honoree_persona=self.honoree_persona,
            deed=self.deed,
            journal_title="A Great Deed, Again",
            journal_body="Retelling it.",
        )
        assert not second.success
        assert "already honored" in second.message.lower()
        # The refusal must not have minted a second LegendHonor.
        assert LegendHonor.objects.count() == 1


def _read(actor: object, args: str):
    """What the ``ritual`` forms make of a typed line."""
    return parse_line(actor, CmdRitual(), args, ())


def _perform(actor: object, args: str):
    """Type the line and run the action it reaches."""
    parsed = _read(actor, args)
    return parsed.action().run(actor=actor, **parsed.kwargs)


@override_settings(SEED_SAMPLE_CONTENT=True)
class RiteOfHonorsTelnetGrammarTests(TestCase):
    """Both telnet forms (#3466 Ruling 2):

    - amplify: ``ritual Rite of Honors honoree=<name> deed=<id> title=<text> body=<text>``
    - establish: ``ritual Rite of Honors honoree=<name> event=<id> deed_title=<text>
      title=<text> body=<text>``
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.rite = ensure_rite_of_honors_ritual()
        cls.academy = OrganizationFactory(name=SHROUDWATCH_ACADEMY_NAME)
        cls.calibration = LegendLevelCalibrationFactory(
            level=0, honor_hares_required=1, honor_value_added=10, deed_title_threshold=100
        )

    def setUp(self) -> None:
        self.honorer_sheet, self.honorer_persona = _sheet_with_persona()
        self.honoree_sheet, self.honoree_persona = _sheet_with_persona()
        # hedge_accessible=False (ruling): the performer needs a magical
        # profile or PerformRitualAction refuses the ritual outright.
        CharacterAuraFactory(character=self.honorer_sheet)
        self.scene = SceneFactory()
        self.event = LegendEventFactory(base_value=100, scene=self.scene)
        self.deed = LegendEntryFactory(
            persona=self.honoree_persona, event=self.event, base_value=20, earned_at_level=0
        )
        grant_deed_knowledge(
            deed=self.deed, personas=[self.honorer_persona], source=DeedKnowledgeSource.WITNESSED
        )
        # A SEPARATE event for the establish-path tests: self.event already
        # anchors self.honoree_persona (via self.deed), which
        # HonoreeAlreadyAnchoredError would trip. This one has someone else's
        # deed (proving it minted something) but nothing yet for the honoree,
        # and the honorer witnessed its scene (NotPresentToEstablishError
        # otherwise) — mirrors HonorDeedSuccessTests' fixture in test_honors.py.
        self.establish_event = LegendEventFactory(base_value=100, scene=self.scene)
        LegendEntryFactory(
            persona=PersonaFactory(), event=self.establish_event, base_value=10, earned_at_level=0
        )
        InteractionFactory(persona=self.honorer_persona, scene=self.scene)
        # The HONOREE must also have witnessed the anchoring event (#3466
        # whole-branch-review C2) -- HonoreeNotPresentToEstablishError otherwise.
        InteractionFactory(persona=self.honoree_persona, scene=self.scene)
        mint_favor_token(self.academy, self.honorer_sheet, provenance_note="A deed done")
        self.character = self.honorer_sheet.character

    def test_resolves_honoree_and_deed_from_flat_tokens(self) -> None:
        args = (
            f"Rite of Honors honoree={self.honoree_persona.name} deed={self.deed.pk} "
            "title=A Great Deed body=They fought bravely and won"
        )
        parsed = _read(self.character, args)
        assert parsed.kwargs["ritual"] == self.rite
        assert parsed.kwargs["honoree"] == self.honoree_persona
        assert parsed.kwargs["deed"] == self.deed
        assert parsed.kwargs["title"] == "A Great Deed"
        assert parsed.kwargs["body"] == "They fought bravely and won"
        assert "event" not in parsed.kwargs
        assert "deed_title" not in parsed.kwargs

    def test_end_to_end_creates_legend_honor(self) -> None:
        args = (
            f"Rite of Honors honoree={self.honoree_persona.name} deed={self.deed.pk} "
            "title=A Great Deed body=They fought bravely and won"
        )
        result = _perform(self.character, args)
        assert result.success, result.message
        assert LegendHonor.objects.count() == 1

    def test_unknown_honoree_name_is_refused(self) -> None:
        args = f"Rite of Honors honoree=NoSuchPersonAtAll deed={self.deed.pk} title=T body=B"
        with self.assertRaisesMessage(InputRefused, "'NoSuchPersonAtAll' not found."):
            _read(self.character, args)

    def test_ambiguous_honoree_name_is_refused(self) -> None:
        """#3466 whole-branch-review I3: Persona names are not globally unique.

        ``unique_persona_name_per_character`` is per-CHARACTER, so two different
        characters can share a persona name — a paid, irreversible rite must
        refuse rather than silently pick the first match.
        """
        _, other_persona = _sheet_with_persona()
        other_persona.name = self.honoree_persona.name
        other_persona.save(update_fields=["name"])
        args = (
            f"Rite of Honors honoree={self.honoree_persona.name} deed={self.deed.pk} title=T body=B"
        )
        with self.assertRaises(InputRefused):
            _read(self.character, args)

    def test_amplify_honoree_mismatched_with_deed_is_refused(self) -> None:
        """#3466 whole-branch-review I3: amplify ignores honoree_persona entirely.

        ``honor_deed``'s amplify branch honors whoever ``deed.persona`` is, not
        whoever ``honoree=`` names — a mismatch must be a refused error, not a
        silently-dropped no-op that costs Hares to honor the wrong person.
        """
        _other_sheet, other_persona = _sheet_with_persona()
        args = f"Rite of Honors honoree={other_persona.name} deed={self.deed.pk} title=T body=B"
        result = _perform(self.character, args)
        assert not result.success
        assert "honoree= must name the deed's own persona" in result.message
        assert LegendHonor.objects.count() == 0

    def test_non_numeric_deed_is_refused(self) -> None:
        args = f"Rite of Honors honoree={self.honoree_persona.name} deed=notanumber title=T body=B"
        with self.assertRaises(InputRefused):
            _read(self.character, args)

    def test_missing_body_gives_the_usage(self) -> None:
        args = f"Rite of Honors honoree={self.honoree_persona.name} deed={self.deed.pk} title=T"
        result = _perform(self.character, args)
        assert not result.success
        assert result.message.startswith("Usage: ritual Rite of Honors")
        assert LegendHonor.objects.count() == 0

    def test_resolves_honoree_and_event_for_establish(self) -> None:
        args = (
            f"Rite of Honors honoree={self.honoree_persona.name} event={self.establish_event.pk} "
            "deed_title=He Held the Door title=A Great Deed "
            "body=They fought bravely and won"
        )
        parsed = _read(self.character, args)
        assert parsed.kwargs["ritual"] == self.rite
        assert parsed.kwargs["honoree"] == self.honoree_persona
        assert parsed.kwargs["event"] == self.establish_event
        assert parsed.kwargs["deed_title"] == "He Held the Door"
        assert parsed.kwargs["title"] == "A Great Deed"
        assert parsed.kwargs["body"] == "They fought bravely and won"
        assert "deed" not in parsed.kwargs

    def test_end_to_end_establish_creates_solo_deed_and_honor(self) -> None:
        deeds_before = LegendEntry.objects.count()
        args = (
            f"Rite of Honors honoree={self.honoree_persona.name} event={self.establish_event.pk} "
            "deed_title=He Held the Door title=A Great Deed "
            "body=They fought bravely and won"
        )
        result = _perform(self.character, args)
        assert result.success, result.message
        assert LegendHonor.objects.count() == 1
        assert LegendEntry.objects.count() == deeds_before + 1
        honor = LegendHonor.objects.get()
        assert honor.established_deed is True
        new_deed = LegendEntry.objects.get(pk=honor.deed_id)
        assert new_deed.title == "He Held the Door"
        assert new_deed.persona_id == self.honoree_persona.pk

    def test_giving_both_deed_and_event_is_refused(self) -> None:
        args = (
            f"Rite of Honors honoree={self.honoree_persona.name} deed={self.deed.pk} "
            f"event={self.establish_event.pk} deed_title=T title=T body=B"
        )
        result = _perform(self.character, args)
        assert not result.success
        assert "not both" in result.message

    def test_giving_neither_deed_nor_event_is_refused(self) -> None:
        args = f"Rite of Honors honoree={self.honoree_persona.name} title=T body=B"
        result = _perform(self.character, args)
        assert not result.success
        assert "Give either deed=" in result.message

    def test_deed_title_without_event_is_refused(self) -> None:
        args = (
            f"Rite of Honors honoree={self.honoree_persona.name} deed={self.deed.pk} "
            "deed_title=T title=T body=B"
        )
        result = _perform(self.character, args)
        assert not result.success
        assert "deed_title=" in result.message
