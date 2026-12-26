"""Journeys: a Soul Tether forms only when the partner has agreed (#5479).

Ysmay can be a Sinner (80 Abyssal, holds Ruin, has the weaving unlock); Corvin is
Primal-primary and can be her Sineater. Both are played, in one room.
"""

from __future__ import annotations

from django.test import override_settings, tag
from rest_framework import status

from evennia_extensions.factories import AccountFactory, CharacterFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.constants import SoulTetherRole, TargetKind
from world.magic.factories import (
    AffinityFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterThreadWeavingUnlockFactory,
    ResonanceFactory,
    ThreadWeavingUnlockFactory,
    set_aura_split,
    wire_soul_tether_content,
)
from world.magic.models.sessions import RitualSession
from world.relationships.factories import RelationshipTypeFactory
from world.relationships.models import CharacterRelationship
from world.roster.constants import NPCLoanStatus
from world.roster.factories import NPCLoanFactory, RosterEntryFactory
from world.scenes.services import create_mask

SESSIONS_URL = "/api/magic/rituals/sessions/"
OLD_ACCEPT_URL = "/api/magic/soul-tether/accept/"
NO_UNLOCK = "Sinner has not unlocked Relationship Capstone thread weaving yet."
REFUSED = "Soul Tether formation failed."
RITE = "Rite of the Soul Tether"


@override_settings(SEED_SAMPLE_CONTENT=True)
class _TwoWillingSouls(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        wire_soul_tether_content()
        self.ruin = ResonanceFactory(name="Ruin", affinity=AffinityFactory(name="Abyssal"))
        room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.corvin = self.make_player("Corvin", room=room)
        self.sinner = self.ysmay.sheet_data
        self.sineater = self.corvin.sheet_data
        for sheet, primal, abyssal in ((self.sinner, "10", "80"), (self.sineater, "80", "10")):
            set_aura_split(
                CharacterAuraFactory(character=sheet),
                celestial="10",
                primal=primal,
                abyssal=abyssal,
            )
        CharacterResonanceFactory(character_sheet=self.sinner, resonance=self.ruin)
        self.unlock = CharacterThreadWeavingUnlockFactory(
            character=self.sinner,
            unlock=ThreadWeavingUnlockFactory(
                target_kind=TargetKind.RELATIONSHIP_TRACK,
                unlock_type=RelationshipTypeFactory(),
                unlock_trait=None,
            ),
        )
        self.ysmay_web = self.api(self.account_of(self.ysmay))
        self.corvin_web = self.api(self.account_of(self.corvin))

    def assertNoBond(self) -> None:  # noqa: N802 - unittest style
        self.assertFalse(CharacterRelationship.objects.filter(is_soul_tether=True).exists())

    def assertBonded(self) -> None:  # noqa: N802 - unittest style
        roles = dict(
            CharacterRelationship.objects.filter(is_soul_tether=True).values_list(
                "source_id", "soul_tether_role"
            )
        )
        self.assertEqual(
            roles,
            {self.sinner.pk: SoulTetherRole.SINNER, self.sineater.pk: SoulTetherRole.SINEATER},
        )

    def session_pk(self) -> int:
        return RitualSession.objects.get(ritual__name="accept_soul_tether").pk


@tag("regression")
class OnePlayerAloneFormsNothing(_TwoWillingSouls):
    """Regression for #5479."""

    def _typed_alone(self, who, line: str) -> None:
        told = self.telnet(who, line)
        self.assertNoBond()
        pk = self.session_pk()
        self.assertIn(f"Ritual session #{pk} drafted: {RITE}.", told)
        self.assertIn(f"Session #{pk} cannot fire yet", self.telnet(who, f"ritual fire {pk}"))
        self.assertNoBond()

    def test_tether_burden_only_invites(self) -> None:
        self._typed_alone(self.ysmay, "tether burden Corvin resonance=Ruin")
        self.assertIn(RITE, self.telnet(self.corvin, "ritual sessions"))

    def test_tether_bear_only_invites(self) -> None:
        self._typed_alone(self.corvin, "tether bear Ysmay resonance=Ruin")
        self.assertIn(RITE, self.telnet(self.ysmay, "ritual sessions"))

    def test_the_old_web_address_is_gone(self) -> None:
        response = self.ysmay_web.post(
            OLD_ACCEPT_URL,
            {
                "actor_sheet_id": self.sinner.pk,
                "partner_sheet_id": self.sineater.pk,
                "sinner_role": "SINNER",
                "resonance_id": self.ruin.pk,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertNoBond()


@tag("regression")
class ThePartnerAcceptsAndTheBondForms(_TwoWillingSouls):
    """Regression for #5479."""

    def test_burden_join_fire(self) -> None:
        self.telnet(self.ysmay, "tether burden Corvin resonance=Ruin")
        pk = self.session_pk()
        self.assertIn(
            "You have joined", self.telnet(self.corvin, f"ritual join {pk} role=sineater")
        )
        self.assertNoBond()

        self.assertIn("is complete.", self.telnet(self.ysmay, f"ritual fire {pk}"))
        self.assertBonded()

    def test_bear_join_fire(self) -> None:
        self.telnet(self.corvin, "tether bear Ysmay resonance=Ruin")
        pk = self.session_pk()
        self.telnet(self.ysmay, f"ritual join {pk} role=sinner")
        self.telnet(self.corvin, f"ritual fire {pk}")

        self.assertBonded()

    def test_the_partner_accepts_on_the_web(self) -> None:
        self.telnet(self.ysmay, "tether burden Corvin resonance=Ruin")
        pk = self.session_pk()
        accepted = self.corvin_web.post(
            f"{SESSIONS_URL}{pk}/accept/",
            {"participant_kwargs": {"soul_tether_role": "SINEATER"}},
            format="json",
        )
        self.assertEqual(accepted.status_code, status.HTTP_200_OK, accepted.content)
        fired = self.ysmay_web.post(f"{SESSIONS_URL}{pk}/fire/")

        self.assertEqual(fired.status_code, status.HTTP_200_OK, fired.content)
        self.assertBonded()


@tag("regression")
class EveryLineNamesTheRiteInWords(_TwoWillingSouls):
    """Regression for players reading ``accept_soul_tether`` as the name of the rite."""

    def test_telnet_and_web_name_the_rite(self) -> None:
        told = self.telnet(
            self.ysmay, "ritual draft accept_soul_tether invite=Corvin role=sinner resonance=Ruin"
        )
        pk = self.session_pk()
        self.assertIn(f"Ritual session #{pk} drafted: {RITE}.", told)
        self.assertIn(RITE, self.telnet(self.corvin, "ritual sessions"))
        for url in (SESSIONS_URL, f"{SESSIONS_URL}{pk}/"):
            body = self.corvin_web.get(url).content.decode()
            self.assertIn(RITE, body)
            self.assertNotIn('"accept_soul_tether"', body)

        self.telnet(self.corvin, f"ritual join {pk} role=sineater")
        self.assertEqual(
            self.telnet(self.ysmay, f"ritual fire {pk}").strip(), f"{RITE} is complete."
        )

    def test_the_rituals_page_names_the_rite(self) -> None:
        response = self.ysmay_web.get("/api/magic/rituals/?page_size=100")

        names = [row["name"] for row in response.json()["results"]]
        self.assertIn(RITE, names)
        self.assertIn("Rite of Soul Tether Rescue", names)
        self.assertNotIn("accept_soul_tether", names)


@tag("regression")
class TheShownNameCanBeTyped(_TwoWillingSouls):
    """Regression for the two tether rites showing a name that typing was refused."""

    def test_the_shown_name_drafts_the_session(self) -> None:
        told = self.telnet(
            self.ysmay, f"ritual draft {RITE} invite=Corvin role=sinner resonance=Ruin"
        )

        self.assertIn(f"drafted: {RITE}.", told)

    def test_the_shown_name_performs_like_the_code_name(self) -> None:
        by_code_name = self.telnet(self.corvin, "ritual soul_tether_rescue")

        self.assertEqual(
            self.telnet(self.corvin, "ritual Rite of Soul Tether Rescue"), by_code_name
        )


@tag("regression")
class ARefusedBondSaysWhyWhenFired(_TwoWillingSouls):
    """Regression for #5479.

    The bond's own gates are read when the session fires, so firing has to answer with their
    sentence. Here Ysmay has no weaving unlock.
    """

    def setUp(self) -> None:
        super().setUp()
        self.unlock.delete()
        self.telnet(
            self.ysmay, "ritual draft accept_soul_tether invite=Corvin role=sinner resonance=Ruin"
        )
        self.pk = self.session_pk()
        self.telnet(self.corvin, f"ritual join {self.pk} role=sineater")

    def test_telnet_fire(self) -> None:
        self.assertIn(NO_UNLOCK, self.telnet(self.ysmay, f"ritual fire {self.pk}"))
        self.assertNoBond()

    def test_web_fire(self) -> None:
        response = self.ysmay_web.post(f"{SESSIONS_URL}{self.pk}/fire/")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"detail": NO_UNLOCK})
        self.assertNoBond()


@tag("regression")
class AMaskNeverEndsUpTethered(_TwoWillingSouls):
    """Regression for #5479.

    An invitation made to or from a face that is not the character's own never becomes a
    bond between the people, whether the mask stays on or comes off before the fire, and
    both are refused in the same words.
    """

    def _mask(self, character, name: str) -> None:
        create_mask(character.sheet_data, name=name)

    def _unmask(self, character) -> None:
        own = character.sheet_data.primary_persona.pk
        self.web(character, "set_active_persona", persona_id=own)

    def _invited_and_joined(self, partner_name: str) -> int:
        self.telnet(self.ysmay, f"tether burden {partner_name} resonance=Ruin")
        pk = self.session_pk()
        self.telnet(self.corvin, f"ritual join {pk} role=sineater")
        return pk

    def _assert_refused(self, pk: int) -> None:
        self.assertEqual(self.telnet(self.ysmay, f"ritual fire {pk}").strip(), REFUSED)
        self.assertNoBond()

    def test_the_invited_mask_stays_on(self) -> None:
        self._mask(self.corvin, "Stag")

        self._assert_refused(self._invited_and_joined("Stag"))

    def test_the_invited_mask_comes_off(self) -> None:
        self._mask(self.corvin, "Stag")
        pk = self._invited_and_joined("Stag")
        self._unmask(self.corvin)

        self._assert_refused(pk)

    def test_the_invited_mask_comes_off_before_a_web_fire(self) -> None:
        self._mask(self.corvin, "Stag")
        pk = self._invited_and_joined("Stag")
        self._unmask(self.corvin)

        response = self.ysmay_web.post(f"{SESSIONS_URL}{pk}/fire/")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertEqual(response.json(), {"detail": REFUSED})
        self.assertNoBond()

    def test_the_inviter_stays_masked(self) -> None:
        self._mask(self.ysmay, "Fox")

        self._assert_refused(self._invited_and_joined("Corvin"))

    def test_the_inviter_unmasks_before_firing(self) -> None:
        self._mask(self.ysmay, "Fox")
        pk = self._invited_and_joined("Corvin")
        self._unmask(self.ysmay)

        self._assert_refused(pk)


@tag("regression")
class ATetherWithAnNpcNeedsThePlayerBehindIt(_TwoWillingSouls):
    """Regression for #5479.

    Vael is a story character on the roster with no tenure, so no account plays her. Only a
    player behind her can type or send the join, so with nobody behind her the invitation
    stays unanswered and the bond cannot form. A player who borrows her joins for her by telnet.
    """

    def setUp(self) -> None:
        super().setUp()
        self.vael = CharacterFactory(db_key="Vael", location=self.ysmay.location)
        sheet = CharacterSheetFactory(character=self.vael)
        self.vael_entry = RosterEntryFactory(character_sheet=sheet)
        set_aura_split(
            CharacterAuraFactory(character=sheet), celestial="10", primal="80", abyssal="10"
        )
        self.telnet(self.ysmay, "tether burden Vael resonance=Ruin")
        self.pk = self.session_pk()

    def _borrowed_by(self) -> None:
        borrower = AccountFactory()
        NPCLoanFactory(
            roster_entry=self.vael_entry,
            borrower=borrower,
            offered_by=AccountFactory(),
            status=NPCLoanStatus.ACTIVE,
        )
        self.vael.db_account = borrower
        self.vael.save()

    def test_nobody_playing_her_leaves_the_invitation_unanswered(self) -> None:
        # Corvin's account is a stranger to Vael: the session is not even visible to it.
        refused = self.corvin_web.post(
            f"{SESSIONS_URL}{self.pk}/accept/",
            {"participant_kwargs": {"soul_tether_role": "SINEATER"}},
            format="json",
        )
        self.assertEqual(refused.status_code, status.HTTP_404_NOT_FOUND, refused.content)

        self.assertIn(
            f"Session #{self.pk} cannot fire yet", self.telnet(self.ysmay, f"ritual fire {self.pk}")
        )
        fired = self.ysmay_web.post(f"{SESSIONS_URL}{self.pk}/fire/")
        self.assertEqual(fired.status_code, status.HTTP_400_BAD_REQUEST, fired.content)
        self.assertNoBond()

    def test_her_borrower_joins_by_telnet(self) -> None:
        self._borrowed_by()

        self.assertIn(
            "You have joined", self.telnet(self.vael, f"ritual join {self.pk} role=sineater")
        )
        self.assertIn("is complete.", self.telnet(self.ysmay, f"ritual fire {self.pk}"))

        roles = dict(
            CharacterRelationship.objects.filter(is_soul_tether=True).values_list(
                "source_id", "soul_tether_role"
            )
        )
        self.assertEqual(
            roles,
            {
                self.sinner.pk: SoulTetherRole.SINNER,
                self.vael.sheet_data.pk: SoulTetherRole.SINEATER,
            },
        )
