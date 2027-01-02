"""Unit tests: CmdRitual draft/join kwarg parsing for soul-tether sessions (#1449).

Covers the fiddly parse/error paths the journey E2E samples but doesn't
exhaust. Cheap branch coverage; the E2E (test_soul_tether_telnet_journey_e2e)
proves the happy path end-to-end.
"""

from __future__ import annotations

from django.test import TestCase

from actions.definitions.ritual_sessions import (
    DraftRitualSessionAction,
    JoinRitualSessionAction,
)
from actions.types import PersonInput
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.covenants.factories import CovenantFactory
from world.magic.factories import (
    AcceptSoulTetherRitualFactory,
    AffinityFactory,
    RenewTheOathRitualFactory,
    ResonanceFactory,
    wire_soul_tether_content,
)
from world.magic.models.sessions import RitualSession
from world.scenes.services import active_persona_for_sheet


def _draft_session(initiator, ritual, partner, **words) -> str:
    """Draft ``ritual`` from ``initiator`` inviting ``partner``, as the form hands it over."""
    invited = PersonInput(partner, active_persona_for_sheet(partner.sheet_data))
    result = DraftRitualSessionAction().run(
        actor=initiator, ritual=ritual, invite=[invited], **words
    )
    return result.message or ""


class RitualDraftKwargsParseTests(TestCase):
    def setUp(self) -> None:
        wire_soul_tether_content()
        self.ritual = AcceptSoulTetherRitualFactory()
        self.abyssal = AffinityFactory(name="Abyssal")
        self.resonance = ResonanceFactory(affinity=self.abyssal)
        self.room = ObjectDBFactory(db_key="RitualHall", db_typeclass_path="typeclasses.rooms.Room")
        self.initiator = CharacterFactory(db_key="DraftInit", location=self.room)
        self.initiator_sheet = CharacterSheetFactory(character=self.initiator)
        self.partner = CharacterFactory(db_key="DraftPartner", location=self.room)
        self.partner_sheet = CharacterSheetFactory(character=self.partner)

    def _draft(self, **words: str) -> str:
        return _draft_session(self.initiator, self.ritual, self.partner, **words)

    def test_unknown_role_sends_error(self) -> None:
        out = self._draft(role="wizard", resonance=self.resonance.name)
        self.assertIn("Unknown role", out)

    def test_unknown_resonance_name_sends_error(self) -> None:
        out = self._draft(role="sinner", resonance="NopeNoSuchResonance")
        self.assertIn("No resonance named", out)

    def test_role_without_resonance_still_drafts(self) -> None:
        # role without resonance: role is stored, resonance_id absent from session_kwargs.
        # (The fire handler raises RequiredReferenceMissingError at fire time — that's the
        # service's job, not the command's. The command should still draft successfully.)
        out = self._draft(role="sinner")
        self.assertIn("drafted", out.lower())
        session = RitualSession.objects.get(ritual=self.ritual)
        self.assertEqual(
            session.participants.get(character_sheet=self.initiator_sheet).participant_kwargs[
                "soul_tether_role"
            ],
            "SINNER",
        )
        self.assertNotIn("resonance_id", session.session_kwargs)

    def test_draft_without_role_still_drafts(self) -> None:
        # Missing role= token: initiator gets empty participant kwargs, but resonance=
        # is still parsed into session-level kwargs.
        out = self._draft(resonance=self.resonance.name)
        self.assertIn("drafted", out.lower())
        session = RitualSession.objects.get(ritual=self.ritual)
        initiator_participant = session.participants.get(character_sheet=self.initiator_sheet)
        self.assertNotIn("soul_tether_role", initiator_participant.participant_kwargs)
        self.assertEqual(session.session_kwargs.get("resonance_id"), self.resonance.pk)


class NonSoulTetherKwargsTests(TestCase):
    def setUp(self) -> None:
        self.ritual = RenewTheOathRitualFactory()
        self.abyssal = AffinityFactory(name="Abyssal")
        self.resonance = ResonanceFactory(affinity=self.abyssal)
        self.room = ObjectDBFactory(db_key="RitualHall", db_typeclass_path="typeclasses.rooms.Room")
        self.initiator = CharacterFactory(db_key="RenewInit", location=self.room)
        self.initiator_sheet = CharacterSheetFactory(character=self.initiator)
        self.partner = CharacterFactory(db_key="RenewPartner", location=self.room)
        self.partner_sheet = CharacterSheetFactory(character=self.partner)

    def test_non_soul_tether_ritual_ignores_kwargs(self) -> None:
        # Non-soul-tether rituals should not reject drafts just because the caller
        # passes role=/resonance= tokens; the command passes them through generically.
        out = _draft_session(
            self.initiator,
            self.ritual,
            self.partner,
            role="sinner",
            resonance=self.resonance.name,
            covenant=CovenantFactory(name="The Hall Oath").name,
        )
        self.assertIn("drafted", out.lower())
        session = RitualSession.objects.get(ritual=self.ritual)
        self.assertIsNotNone(session)


class RitualJoinKwargsParseTests(TestCase):
    def setUp(self) -> None:
        wire_soul_tether_content()
        self.ritual = AcceptSoulTetherRitualFactory()
        self.abyssal = AffinityFactory(name="Abyssal")
        self.resonance = ResonanceFactory(affinity=self.abyssal)
        self.room = ObjectDBFactory(db_key="RitualHall", db_typeclass_path="typeclasses.rooms.Room")
        self.initiator = CharacterFactory(db_key="JoinInit", location=self.room)
        self.initiator_sheet = CharacterSheetFactory(character=self.initiator)
        self.partner = CharacterFactory(db_key="JoinPartner", location=self.room)
        self.partner_sheet = CharacterSheetFactory(character=self.partner)
        # Draft a session the partner is invited to.
        _draft_session(
            self.initiator,
            self.ritual,
            self.partner,
            role="sinner",
            resonance=self.resonance.name,
        )
        self.session = RitualSession.objects.get(ritual=self.ritual)

    def _join(self, **words: str) -> str:
        result = JoinRitualSessionAction().run(actor=self.partner, session=self.session, **words)
        return result.message or ""

    def test_join_with_unknown_role_sends_error(self) -> None:
        out = self._join(role="wizard")
        self.assertIn("Unknown role", out)

    def test_join_without_role_still_accepts(self) -> None:
        out = self._join()
        self.assertIn("joined", out.lower())
