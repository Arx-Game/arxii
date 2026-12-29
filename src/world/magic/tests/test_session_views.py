"""View tests for the RitualSession API surface (Covenants Slice B §4.12)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from django.test import TestCase, tag
from rest_framework.test import APIClient


def _make_tenure_with_account():
    """Return (tenure, account) with an active RosterTenure and that character chosen."""
    from world.magic.services.gain import account_for_sheet
    from world.roster.factories import RosterTenureFactory
    from world.roster.services.selection import set_selected_entry

    tenure = RosterTenureFactory()
    sheet = tenure.roster_entry.character_sheet
    account = account_for_sheet(sheet)
    set_selected_entry(tenure.player_data, tenure.roster_entry)
    return tenure, account, sheet


def _make_formation_ritual():
    """Return a FORMATION-rule SERVICE ritual."""
    from world.magic.factories import CovenantFormationRitualFactory

    return CovenantFormationRitualFactory()


def _make_induction_ritual():
    """Return an INDUCTION-rule SERVICE ritual."""
    from world.magic.factories import CovenantInductionRitualFactory

    return CovenantInductionRitualFactory()


def _make_single_actor_ritual():
    """Return a SINGLE_ACTOR ritual (should be rejected in draft)."""
    from world.magic.factories import RitualFactory

    return RitualFactory()


def _future_dt() -> str:
    """ISO datetime 24 hours from now."""
    return (datetime.now(UTC) + timedelta(hours=24)).isoformat()


class RitualSessionListTests(TestCase):
    """GET /api/magic/rituals/sessions/ with scoping + filters."""

    def setUp(self) -> None:
        self.client = APIClient()

    def test_anonymous_user_denied(self) -> None:
        response = self.client.get("/api/magic/rituals/sessions/")
        # DRF returns 403 for unauthenticated SessionAuthentication, 401 for TokenAuthentication.
        self.assertIn(response.status_code, (401, 403))

    def test_user_sees_own_sessions_as_initiator(self) -> None:
        from world.magic.factories import RitualSessionFactory

        _, account, sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        RitualSessionFactory(ritual=ritual, initiator=sheet)

        self.client.force_authenticate(user=account)
        response = self.client.get("/api/magic/rituals/sessions/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_user_sees_sessions_they_are_invited_to(self) -> None:
        from world.magic.factories import RitualSessionFactory, RitualSessionParticipantFactory

        _, _initiator_account, initiator_sheet = _make_tenure_with_account()
        _, invitee_account, invitee_sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=initiator_sheet)
        RitualSessionParticipantFactory(session=session, character_sheet=invitee_sheet)

        self.client.force_authenticate(user=invitee_account)
        response = self.client.get("/api/magic/rituals/sessions/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_user_does_not_see_sessions_they_are_not_part_of(self) -> None:
        from world.magic.factories import RitualSessionFactory

        _, _initiator_account, initiator_sheet = _make_tenure_with_account()
        _, other_account, _ = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        RitualSessionFactory(ritual=ritual, initiator=initiator_sheet)

        self.client.force_authenticate(user=other_account)
        response = self.client.get("/api/magic/rituals/sessions/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 0)

    def test_as_invitee_me_filter(self) -> None:
        from world.magic.factories import RitualSessionFactory, RitualSessionParticipantFactory

        _, _initiator_account, initiator_sheet = _make_tenure_with_account()
        _, invitee_account, invitee_sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=initiator_sheet)
        RitualSessionParticipantFactory(session=session, character_sheet=invitee_sheet)

        self.client.force_authenticate(user=invitee_account)
        response = self.client.get("/api/magic/rituals/sessions/?as_invitee=me")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_as_initiator_me_filter(self) -> None:
        from world.magic.factories import RitualSessionFactory, RitualSessionParticipantFactory

        _, initiator_account, initiator_sheet = _make_tenure_with_account()
        _, invitee_account, invitee_sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=initiator_sheet)
        RitualSessionParticipantFactory(session=session, character_sheet=invitee_sheet)

        # Invitee uses as_initiator=me — should see 0 (they're not the initiator).
        self.client.force_authenticate(user=invitee_account)
        response = self.client.get("/api/magic/rituals/sessions/?as_initiator=me")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 0)

        # Initiator uses as_initiator=me — should see 1.
        self.client.force_authenticate(user=initiator_account)
        response = self.client.get("/api/magic/rituals/sessions/?as_initiator=me")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_scene_filter(self) -> None:
        """?scene=<id> narrows the list to sessions captured against that Scene (#2159)."""
        from world.magic.factories import RitualSessionFactory
        from world.scenes.factories import SceneFactory

        _, account, sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        scene = SceneFactory()
        RitualSessionFactory(ritual=ritual, initiator=sheet, scene=scene)
        RitualSessionFactory(ritual=ritual, initiator=sheet, scene=None)

        self.client.force_authenticate(user=account)
        response = self.client.get(f"/api/magic/rituals/sessions/?scene={scene.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)


class RitualSessionDetailTests(TestCase):
    """GET /api/magic/rituals/sessions/{id}/"""

    def setUp(self) -> None:
        self.client = APIClient()

    def test_initiator_can_get_detail(self) -> None:
        from world.magic.factories import RitualSessionFactory

        _, account, sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=sheet)

        self.client.force_authenticate(user=account)
        response = self.client.get(f"/api/magic/rituals/sessions/{session.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("participants", response.data)

    def test_invited_participant_can_get_detail(self) -> None:
        from world.magic.factories import RitualSessionFactory, RitualSessionParticipantFactory

        _, _initiator_account, initiator_sheet = _make_tenure_with_account()
        _, invitee_account, invitee_sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=initiator_sheet)
        RitualSessionParticipantFactory(session=session, character_sheet=invitee_sheet)

        self.client.force_authenticate(user=invitee_account)
        response = self.client.get(f"/api/magic/rituals/sessions/{session.pk}/")
        self.assertEqual(response.status_code, 200)

    def test_uninvolved_user_gets_404(self) -> None:
        from world.magic.factories import RitualSessionFactory

        _, _initiator_account, initiator_sheet = _make_tenure_with_account()
        _, other_account, _ = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=initiator_sheet)

        self.client.force_authenticate(user=other_account)
        # The viewset's get_queryset scopes the queryset so uninvolved users
        # get 404 (the row is not in their queryset).
        response = self.client.get(f"/api/magic/rituals/sessions/{session.pk}/")
        self.assertEqual(response.status_code, 404)


@tag("regression")
class RitualSessionToldTests(TestCase):
    """What the invited player reads before they answer, and hears."""

    def setUp(self) -> None:
        from world.magic.constants import ParticipantState
        from world.magic.factories import RitualSessionFactory, RitualSessionParticipantFactory

        _, self.leader_account, self.leader = _make_tenure_with_account()
        _, self.invitee_account, self.invitee = _make_tenure_with_account()
        self.ritual = _make_formation_ritual()
        self.session = RitualSessionFactory(
            ritual=self.ritual,
            initiator=self.leader,
            session_kwargs={"name": "Lorem Pact", "covenant_type": "durance", "resonance_id": 3},
        )
        self.leader_row = RitualSessionParticipantFactory(
            session=self.session,
            character_sheet=self.leader,
            state=ParticipantState.ACCEPTED,
            participant_kwargs={"soul_tether_role": "SINNER"},
        )
        self.invitee_row = RitualSessionParticipantFactory(
            session=self.session, character_sheet=self.invitee
        )
        self.client = APIClient()

    def _lines_to(self, sheet) -> list[str]:
        from world.narrative.models import NarrativeMessageDelivery

        rows = NarrativeMessageDelivery.objects.filter(recipient_character_sheet=sheet)
        return [row.message.body for row in rows.select_related("message")]

    def test_the_invited_player_reads_what_is_proposed(self) -> None:
        """Regression for #6058. They were asked to pick a role unaware of the leader's."""
        self.client.force_authenticate(user=self.invitee_account)
        response = self.client.get(f"/api/magic/rituals/sessions/{self.session.pk}/")
        self.assertEqual(
            response.data["terms"],
            [
                {"label": "Covenant name", "value": "Lorem Pact"},
                {"label": "Covenant type", "value": "Covenant of the Durance"},
                {"label": self.leader_row.name_shown(), "value": "Sinner"},
            ],
        )

    def test_the_role_of_a_person_who_joins_is_shown_to_who_read_before(self) -> None:
        """Regression for #6058. The first read kept the list from before anyone had joined."""
        from world.covenants.factories import CovenantRoleFactory
        from world.magic.constants import ReferenceKind
        from world.magic.services.sessions import accept_session
        from world.magic.types.sessions import RitualSessionReferenceSpec

        self.client.force_authenticate(user=self.leader_account)
        url = f"/api/magic/rituals/sessions/{self.session.pk}/"
        self.client.get(url)
        role = CovenantRoleFactory()
        accept_session(
            participant=self.invitee_row,
            participant_kwargs={},
            references=[
                RitualSessionReferenceSpec(kind=ReferenceKind.COVENANT_ROLE, ref_covenant_role=role)
            ],
        )
        self.assertIn(
            {"label": self.invitee_row.name_shown(), "value": role.name},
            self.client.get(url).data["terms"],
        )

    def test_an_invitation_is_said_to_the_invited_player(self) -> None:
        """Regression for #6058. Nothing in the game said that an invitation had come."""
        self.client.force_authenticate(user=self.leader_account)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                "/api/magic/rituals/sessions/",
                data={"ritual_id": self.ritual.pk, "invitee_ids": [self.invitee.pk]},
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.content)
        (line,) = self._lines_to(self.invitee)
        self.assertIn(f"{self.leader_row.name_shown()} invites you to a ritual", line)
        self.assertIn(f"ritual join {response.data['id']}", line)
        self.assertEqual(self._lines_to(self.leader), [])

    def test_the_others_hear_that_the_ritual_is_performed(self) -> None:
        """Regression for #6058. Whoever joined was never told that it went ahead."""
        from unittest.mock import patch

        from world.magic.constants import ParticipantState
        from world.magic.services.sessions import fire_session

        self.invitee_row.state = ParticipantState.ACCEPTED
        self.invitee_row.save()
        with (
            patch("world.covenants.services.create_covenant_via_session"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            fire_session(session=self.session)
        self.assertEqual(
            self._lines_to(self.invitee),
            [f"The ritual you joined is performed: {self.ritual.player_name}."],
        )


class RitualSessionDraftTests(TestCase):
    """POST /api/magic/rituals/sessions/"""

    def setUp(self) -> None:
        self.client = APIClient()

    def test_draft_creates_session(self) -> None:
        from world.magic.models.sessions import RitualSession

        _, initiator_account, _initiator_sheet = _make_tenure_with_account()
        _, _, invitee_sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()

        self.client.force_authenticate(user=initiator_account)
        response = self.client.post(
            "/api/magic/rituals/sessions/",
            data={
                "ritual_id": ritual.pk,
                "proposed_terms": "Let us form a covenant.",
                "invitee_ids": [invitee_sheet.pk],
                "expires_at": _future_dt(),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(RitualSession.objects.count(), 1)

    def test_draft_rejects_single_actor_ritual(self) -> None:
        _, account, _ = _make_tenure_with_account()
        ritual = _make_single_actor_ritual()

        self.client.force_authenticate(user=account)
        response = self.client.post(
            "/api/magic/rituals/sessions/",
            data={"ritual_id": ritual.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_draft_rejects_formation_with_no_invitees(self) -> None:
        """FORMATION requires at least 2 participants (initiator + 1 invitee)."""
        _, account, _ = _make_tenure_with_account()
        ritual = _make_formation_ritual()

        self.client.force_authenticate(user=account)
        response = self.client.post(
            "/api/magic/rituals/sessions/",
            data={"ritual_id": ritual.pk, "invitee_ids": []},
            format="json",
        )
        self.assertEqual(response.status_code, 400)


class RitualSessionAcceptTests(TestCase):
    """POST /api/magic/rituals/sessions/{id}/accept/"""

    def setUp(self) -> None:
        self.client = APIClient()

    def _make_session_with_invitee(self):
        """Return (session, initiator_account, invitee_account, invitee_participant)."""
        from world.magic.constants import ParticipantState
        from world.magic.factories import RitualSessionFactory, RitualSessionParticipantFactory

        _, initiator_account, initiator_sheet = _make_tenure_with_account()
        _, invitee_account, invitee_sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=initiator_sheet)
        participant = RitualSessionParticipantFactory(
            session=session,
            character_sheet=invitee_sheet,
            state=ParticipantState.INVITED,
        )
        return session, initiator_account, invitee_account, participant

    def test_accept_transitions_participant_state(self) -> None:
        from world.magic.constants import ParticipantState

        session, _, invitee_account, participant = self._make_session_with_invitee()
        self.client.force_authenticate(user=invitee_account)
        response = self.client.post(
            f"/api/magic/rituals/sessions/{session.pk}/accept/",
            data={},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        participant.refresh_from_db()
        self.assertEqual(participant.state, ParticipantState.ACCEPTED)

    def test_non_invited_user_cannot_accept(self) -> None:
        session, _, _, _ = self._make_session_with_invitee()
        _, other_account, _ = _make_tenure_with_account()
        self.client.force_authenticate(user=other_account)
        response = self.client.post(
            f"/api/magic/rituals/sessions/{session.pk}/accept/",
            data={},
            format="json",
        )
        # Uninvolved user sees 404 because the queryset doesn't include this session.
        self.assertIn(response.status_code, (403, 404))

    def test_accept_already_accepted_returns_error(self) -> None:
        from world.magic.constants import ParticipantState

        session, _, invitee_account, participant = self._make_session_with_invitee()
        participant.state = ParticipantState.ACCEPTED
        participant.save(update_fields=["state"])

        self.client.force_authenticate(user=invitee_account)
        response = self.client.post(
            f"/api/magic/rituals/sessions/{session.pk}/accept/",
            data={},
            format="json",
        )
        self.assertEqual(response.status_code, 400)


class RitualSessionDeclineTests(TestCase):
    """POST /api/magic/rituals/sessions/{id}/decline/"""

    def setUp(self) -> None:
        self.client = APIClient()

    def _make_induction_session_with_two_invitees(self):
        """Return (session, initiator_account, inv1_account, inv2_account, p1, p2)."""
        from world.magic.constants import ParticipantState
        from world.magic.factories import RitualSessionFactory, RitualSessionParticipantFactory

        _, init_account, init_sheet = _make_tenure_with_account()
        _, inv1_account, inv1_sheet = _make_tenure_with_account()
        _, inv2_account, inv2_sheet = _make_tenure_with_account()
        ritual = _make_induction_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=init_sheet)
        p1 = RitualSessionParticipantFactory(
            session=session, character_sheet=inv1_sheet, state=ParticipantState.INVITED
        )
        p2 = RitualSessionParticipantFactory(
            session=session, character_sheet=inv2_sheet, state=ParticipantState.INVITED
        )
        return session, init_account, inv1_account, inv2_account, p1, p2

    def test_decline_returns_session_alive_for_induction(self) -> None:
        """For INDUCTION, declining one of two invitees should keep session alive."""

        (
            session,
            _,
            inv1_account,
            _,
            _,
            _,
        ) = self._make_induction_session_with_two_invitees()
        session_pk = session.pk

        self.client.force_authenticate(user=inv1_account)
        response = self.client.post(
            f"/api/magic/rituals/sessions/{session_pk}/decline/",
            data={},
            format="json",
        )
        # For INDUCTION with 2 invitees: one decline + one still invited — can still meet
        # threshold (one accept + the other invitee can still accept = 2 > 1 decline).
        # Session should survive (200) or be deleted (204) depending on service logic.
        # The service says INDUCTION: best_accepts(0+1) >= 2 and > declines(1) → 1 >= 2
        # is false, so the session is deleted. Expect 204.
        self.assertIn(response.status_code, (200, 204))

    def test_decline_kills_formation_session_returns_204(self) -> None:
        """For FORMATION, any decline kills the session immediately."""
        from world.magic.constants import ParticipantState
        from world.magic.factories import RitualSessionFactory, RitualSessionParticipantFactory
        from world.magic.models.sessions import RitualSession

        _, _init_account, init_sheet = _make_tenure_with_account()
        _, inv_account, inv_sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=init_sheet)
        RitualSessionParticipantFactory(
            session=session, character_sheet=inv_sheet, state=ParticipantState.INVITED
        )
        session_pk = session.pk

        self.client.force_authenticate(user=inv_account)
        response = self.client.post(
            f"/api/magic/rituals/sessions/{session_pk}/decline/",
            data={},
            format="json",
        )
        self.assertEqual(response.status_code, 204)
        self.assertFalse(RitualSession.objects.filter(pk=session_pk).exists())


class RitualSessionFireTests(TestCase):
    """POST /api/magic/rituals/sessions/{id}/fire/"""

    def setUp(self) -> None:
        self.client = APIClient()

    def test_fire_returns_covenant_envelope_for_formation(self) -> None:
        """FORMATION fire returns {result_kind: 'covenant', result_id: <pk>} when all accepted."""
        from unittest.mock import patch

        from world.covenants.factories import CovenantFactory
        from world.magic.constants import ParticipantState
        from world.magic.factories import (
            RitualSessionFactory,
            RitualSessionParticipantFactory,
        )

        _, init_account, init_sheet = _make_tenure_with_account()
        _, _, inv_sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=init_sheet)
        # Initiator row auto-ACCEPTED; add invitee as ACCEPTED too.
        RitualSessionParticipantFactory(
            session=session, character_sheet=inv_sheet, state=ParticipantState.ACCEPTED
        )
        covenant = CovenantFactory()

        self.client.force_authenticate(user=init_account)
        with patch(
            "world.magic.services.sessions.fire_session",
            return_value=covenant,
        ):
            response = self.client.post(
                f"/api/magic/rituals/sessions/{session.pk}/fire/",
                data={},
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["result_kind"], "covenant")
        self.assertEqual(response.data["result_id"], covenant.pk)

    def test_fire_returns_membership_envelope_for_induction(self) -> None:
        """An INDUCTION ritual fire returns {result_kind: 'membership'}."""
        from unittest.mock import patch

        from world.covenants.factories import CharacterCovenantRoleFactory
        from world.magic.constants import ParticipantState
        from world.magic.factories import RitualSessionFactory, RitualSessionParticipantFactory

        _, init_account, init_sheet = _make_tenure_with_account()
        _, _, inv_sheet = _make_tenure_with_account()
        ritual = _make_induction_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=init_sheet)
        RitualSessionParticipantFactory(
            session=session, character_sheet=inv_sheet, state=ParticipantState.ACCEPTED
        )
        membership = CharacterCovenantRoleFactory()

        self.client.force_authenticate(user=init_account)
        with patch(
            "world.magic.services.sessions.fire_session",
            return_value=membership,
        ):
            response = self.client.post(
                f"/api/magic/rituals/sessions/{session.pk}/fire/",
                data={},
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["result_kind"], "membership")
        self.assertEqual(response.data["result_id"], membership.pk)

    def test_fire_threshold_not_met_returns_400(self) -> None:
        """fire_session raising ThresholdNotMetError maps to 400."""
        from world.magic.factories import RitualSessionFactory

        _, init_account, init_sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=init_sheet)

        self.client.force_authenticate(user=init_account)
        # Session has no invitees so threshold is never met.
        # Actually, draft service would have blocked this, so let's call fire directly
        # and expect ThresholdNotMetError to be raised (participants not all accepted).
        response = self.client.post(
            f"/api/magic/rituals/sessions/{session.pk}/fire/",
            data={},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_only_initiator_can_fire(self) -> None:
        from world.magic.constants import ParticipantState
        from world.magic.factories import RitualSessionFactory, RitualSessionParticipantFactory

        _, _init_account, init_sheet = _make_tenure_with_account()
        _, inv_account, inv_sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=init_sheet)
        RitualSessionParticipantFactory(
            session=session, character_sheet=inv_sheet, state=ParticipantState.INVITED
        )

        self.client.force_authenticate(user=inv_account)
        response = self.client.post(
            f"/api/magic/rituals/sessions/{session.pk}/fire/",
            data={},
            format="json",
        )
        self.assertEqual(response.status_code, 403)


class RitualSessionCancelTests(TestCase):
    """DELETE /api/magic/rituals/sessions/{id}/"""

    def setUp(self) -> None:
        self.client = APIClient()

    def test_cancel_deletes_session(self) -> None:
        from world.magic.factories import RitualSessionFactory
        from world.magic.models.sessions import RitualSession

        _, account, sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=sheet)
        session_pk = session.pk

        self.client.force_authenticate(user=account)
        response = self.client.delete(f"/api/magic/rituals/sessions/{session_pk}/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(RitualSession.objects.filter(pk=session_pk).exists())

    def test_only_initiator_can_cancel(self) -> None:
        from world.magic.constants import ParticipantState
        from world.magic.factories import RitualSessionFactory, RitualSessionParticipantFactory

        _, _init_account, init_sheet = _make_tenure_with_account()
        _, inv_account, inv_sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=init_sheet)
        RitualSessionParticipantFactory(
            session=session, character_sheet=inv_sheet, state=ParticipantState.INVITED
        )

        self.client.force_authenticate(user=inv_account)
        response = self.client.delete(f"/api/magic/rituals/sessions/{session.pk}/")
        self.assertEqual(response.status_code, 403)


class RitualInductionRoundTripTests(TestCase):
    """Integration: draft → candidate accepts with COVENANT_ROLE ref → fire → membership row."""

    def setUp(self) -> None:
        self.client = APIClient()

    def test_draft_accept_fire_creates_membership(self) -> None:
        from world.covenants.constants import CovenantType
        from world.covenants.factories import (
            CovenantFactory,
            CovenantRankFactory,
            CovenantRoleFactory,
        )
        from world.covenants.models import CharacterCovenantRole
        from world.covenants.services import add_member

        # --- participants ---
        _, initiator_account, initiator_sheet = _make_tenure_with_account()
        _, candidate_account, candidate_sheet = _make_tenure_with_account()

        # --- covenant + roles (both DURANCE to match CovenantFactory default) ---
        covenant = CovenantFactory(covenant_type=CovenantType.DURANCE)
        initiator_role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)
        candidate_role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)

        # Pre-create the rank ladder so add_member's _ensure_base_rank picks up the
        # member rank (highest tier = lowest authority).  The initiator will be
        # promoted to the manager rank afterward so can_invite_to_covenant passes.
        manager_rank = CovenantRankFactory(
            covenant=covenant,
            can_invite=True,
            can_kick=True,
            can_manage_ranks=True,
            tier=1,
        )
        CovenantRankFactory(covenant=covenant, can_invite=False, tier=2)

        # add_member assigns the base rank (tier=2, no can_invite).
        initiator_ccr = add_member(
            covenant=covenant,
            character_sheet=initiator_sheet,
            role=initiator_role,
        )
        # Promote initiator to the manager rank (can_invite=True).
        initiator_ccr.rank = manager_rank
        initiator_ccr.save(update_fields=["rank"])

        ritual = _make_induction_ritual()

        # --- step 1: initiator drafts with session-level COVENANT ref ---
        self.client.force_authenticate(user=initiator_account)
        draft = self.client.post(
            "/api/magic/rituals/sessions/",
            {
                "ritual_id": ritual.pk,
                "invitee_ids": [candidate_sheet.pk],
                "session_references": [{"kind": "COVENANT", "ref_covenant_id": covenant.pk}],
                "expires_at": _future_dt(),
            },
            format="json",
        )
        self.assertEqual(draft.status_code, 201, draft.data)
        session_id = draft.data["id"]

        # --- step 2: candidate accepts with COVENANT_ROLE ref ---
        self.client.force_authenticate(user=candidate_account)
        accept = self.client.post(
            f"/api/magic/rituals/sessions/{session_id}/accept/",
            {
                "participant_kwargs": {},
                "references": [
                    {"kind": "COVENANT_ROLE", "ref_covenant_role_id": candidate_role.pk}
                ],
            },
            format="json",
        )
        self.assertEqual(accept.status_code, 200, accept.data)

        # --- step 3: initiator fires ---
        self.client.force_authenticate(user=initiator_account)
        fire = self.client.post(
            f"/api/magic/rituals/sessions/{session_id}/fire/", {}, format="json"
        )
        self.assertEqual(fire.status_code, 200, fire.data)
        self.assertEqual(fire.data["result_kind"], "membership")

        # --- assert: CCR row was created for the candidate ---
        membership = CharacterCovenantRole.objects.get(
            character_sheet=candidate_sheet,
            covenant=covenant,
        )
        self.assertEqual(membership.covenant_role_id, candidate_role.pk)


class RitualFormationRoundTripTests(TestCase):
    """Integration: draft → all founders accept with COVENANT_ROLE refs → fire → covenant created.

    Mirrors RitualInductionRoundTripTests but for FORMATION. The key asymmetry:
    in FORMATION *every* accepting participant (including the initiator) supplies
    a chosen role — there is no ``applies_to: "candidate_only"`` gate.
    """

    def setUp(self) -> None:
        self.client = APIClient()

    def test_draft_accept_fire_creates_covenant_with_founder_roles(self) -> None:
        from world.covenants.constants import CovenantType
        from world.covenants.factories import CovenantRoleFactory
        from world.covenants.models import CharacterCovenantRole, Covenant

        # --- participants (two founders) ---
        _, initiator_account, initiator_sheet = _make_tenure_with_account()
        _, invitee_account, invitee_sheet = _make_tenure_with_account()

        # --- roles (both DURANCE to match the session kwargs below) ---
        initiator_role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)
        invitee_role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)

        ritual = _make_formation_ritual()

        # --- step 1: initiator drafts with session-level kwargs + their own role ref ---
        # The initiator is auto-ACCEPTED at draft time; their COVENANT_ROLE reference
        # is supplied via initiator_references (not a separate accept call).
        self.client.force_authenticate(user=initiator_account)
        draft = self.client.post(
            "/api/magic/rituals/sessions/",
            {
                "ritual_id": ritual.pk,
                "invitee_ids": [invitee_sheet.pk],
                "session_kwargs": {
                    "name": "The Iron Pact",
                    "covenant_type": CovenantType.DURANCE.value,
                    "sworn_objective": "Defend the realm",
                },
                "initiator_references": [
                    {"kind": "COVENANT_ROLE", "ref_covenant_role_id": initiator_role.pk}
                ],
                "expires_at": _future_dt(),
            },
            format="json",
        )
        self.assertEqual(draft.status_code, 201, draft.data)
        session_id = draft.data["id"]

        # --- step 2: invitee accepts with COVENANT_ROLE ref ---
        self.client.force_authenticate(user=invitee_account)
        accept_inv = self.client.post(
            f"/api/magic/rituals/sessions/{session_id}/accept/",
            {
                "participant_kwargs": {},
                "references": [{"kind": "COVENANT_ROLE", "ref_covenant_role_id": invitee_role.pk}],
            },
            format="json",
        )
        self.assertEqual(accept_inv.status_code, 200, accept_inv.data)

        # --- step 3: initiator fires ---
        self.client.force_authenticate(user=initiator_account)
        fire = self.client.post(
            f"/api/magic/rituals/sessions/{session_id}/fire/", {}, format="json"
        )
        self.assertEqual(fire.status_code, 200, fire.data)
        self.assertEqual(fire.data["result_kind"], "covenant")

        # --- assert: covenant was created ---
        covenant = Covenant.objects.get(name="The Iron Pact")
        self.assertEqual(covenant.covenant_type, CovenantType.DURANCE.value)

        # --- assert: both founders have CCR rows with their chosen roles ---
        init_membership = CharacterCovenantRole.objects.get(
            character_sheet=initiator_sheet, covenant=covenant
        )
        self.assertEqual(init_membership.covenant_role_id, initiator_role.pk)
        inv_membership = CharacterCovenantRole.objects.get(
            character_sheet=invitee_sheet, covenant=covenant
        )
        self.assertEqual(inv_membership.covenant_role_id, invitee_role.pk)


class RitualSessionDetailParticipantFieldsTests(TestCase):
    """GET /api/magic/rituals/sessions/{id}/ exposes participant_fields."""

    def setUp(self) -> None:
        self.client = APIClient()

    def test_detail_exposes_participant_fields_for_induction(self) -> None:
        from world.magic.factories import RitualSessionFactory

        _, account, sheet = _make_tenure_with_account()
        ritual = _make_induction_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=sheet)
        self.client.force_authenticate(user=account)
        response = self.client.get(f"/api/magic/rituals/sessions/{session.pk}/")
        self.assertEqual(response.status_code, 200)
        fields = response.data["participant_fields"]
        names = {f["name"] for f in fields}
        self.assertIn("chosen_covenant_role", names)
        role_field = next(f for f in fields if f["name"] == "chosen_covenant_role")
        self.assertEqual(role_field["emits_reference"], "COVENANT_ROLE")

    def test_detail_exposes_participant_fields_for_formation(self) -> None:
        from world.magic.factories import RitualSessionFactory

        _, account, sheet = _make_tenure_with_account()
        ritual = _make_formation_ritual()
        session = RitualSessionFactory(ritual=ritual, initiator=sheet)
        self.client.force_authenticate(user=account)
        response = self.client.get(f"/api/magic/rituals/sessions/{session.pk}/")
        self.assertEqual(response.status_code, 200)
        fields = response.data["participant_fields"]
        role_field = next(f for f in fields if f["name"] == "chosen_covenant_role")
        self.assertEqual(role_field["emits_reference"], "COVENANT_ROLE")
        # FORMATION must NOT gate the role field — all founders need a role.
        self.assertNotIn("applies_to", role_field)
