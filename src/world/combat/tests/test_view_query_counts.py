"""Query-count regression tests for ``CombatEncounterViewSet``.

Locks in the query budgets for the combat hot path. The encounter list /
detail / action endpoints rely on a ``participants_cached`` +
``opponents_cached`` prefetch chain plus a pre-computed serializer context
(``viewer_character_ids`` + ``is_gm``). Once warmed, subsequent requests
should run a small constant number of queries — no per-row filters, no
re-walks of the roster join chain.

If the counts here climb, the prefetch discipline has been broken
somewhere — likely a new ``.filter()`` / ``.get()`` /  ``.values()``
call that should have walked a cached relation instead. Pin the count,
document each query, and only relax it if the new query is genuinely
necessary.

Mirrors the sibling ``world.items.tests.test_item_view_query_counts``.
"""

from __future__ import annotations

from django.test import TestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.constants import ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.roster.factories import RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.factories import SceneFactory, SceneParticipationFactory


class _SharedSetupMixin:
    """Common setup: GM account, two player participants, two opponents.

    Multiple participants + opponents ensures any per-row query would
    multiply.
    """

    @classmethod
    def setUpTestData(cls) -> None:  # type: ignore[misc]
        cls.gm_account = AccountFactory(username="qc_gm")
        cls.gm_character = CharacterFactory(db_key="QCGmChar")
        cls.gm_sheet = CharacterSheetFactory(character=cls.gm_character)
        cls.gm_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.gm_character,
            player_data__account=cls.gm_account,
        )

        cls.player_account = AccountFactory(username="qc_player")
        cls.player_character = CharacterFactory(db_key="QCPlayerChar")
        cls.player_sheet = CharacterSheetFactory(character=cls.player_character)
        cls.player_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.player_character,
            player_data__account=cls.player_account,
        )
        # Logged in: the character is chosen, so a request with no tab header acts as them.
        set_selected_entry(cls.player_tenure.player_data, cls.player_tenure.roster_entry)

        # Second player participant — proves participants prefetch holds.
        cls.player2_account = AccountFactory(username="qc_player2")
        cls.player2_character = CharacterFactory(db_key="QCPlayer2Char")
        cls.player2_sheet = CharacterSheetFactory(character=cls.player2_character)
        cls.player2_tenure = RosterTenureFactory(
            roster_entry__character_sheet__character=cls.player2_character,
            player_data__account=cls.player2_account,
        )

        cls.scene = SceneFactory()
        SceneParticipationFactory(scene=cls.scene, account=cls.gm_account, is_gm=True)

    def setUp(self) -> None:
        # Fresh encounter per test (avoids CombatNPC identity-map contamination
        # — same reason GMLifecycleTest does this).
        self.encounter = CombatEncounterFactory(scene=self.scene)
        self.participant = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.player_sheet,
            status=ParticipantStatus.ACTIVE,
        )
        self.participant2 = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.player2_sheet,
            status=ParticipantStatus.ACTIVE,
        )
        CombatOpponentFactory(encounter=self.encounter)
        CombatOpponentFactory(encounter=self.encounter)
        self.client = APIClient()
        self.client.force_authenticate(user=self.player_account)


class EncounterListQueryCountTests(_SharedSetupMixin, TestCase):
    """``GET /api/combat/`` — list endpoint."""

    def test_warm_list_query_count(self) -> None:
        url = "/api/combat/"
        self.client.get(url)  # warm-up
        # 1 session + 1 encounters queryset + 1 prefetch chain (participants
        # + opponents land in a single batched prefetch path).
        with self.assertNumQueries(3):
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)


class EncounterRetrieveQueryCountTests(_SharedSetupMixin, TestCase):
    """``GET /api/combat/<pk>/`` — detail endpoint."""

    def test_warm_retrieve_query_count(self) -> None:
        url = f"/api/combat/{self.encounter.pk}/"
        self.client.get(url)  # warm-up
        # 18 queries on the warm call:
        #   1. session + 2. encounter + 3. the lone remaining roster lookup
        #      the permission classes need (served by the account-level
        #      ``played_character_sheet_ids`` cached_property after warm-up).
        #   4. Bleeding-Out EXISTS + 5. awareness CapabilityType lookup —
        #      both fired by ``derive_character_status`` (#595), which now
        #      computes the participant's coarse life status at read time
        #      from life_state + active conditions + agency instead of
        #      reading the removed persisted ``CharacterVitals.status``
        #      field. These two queries are bounded per request (only the
        #      viewer's own participant is vitals-visible — others return
        #      None before any lookup), so they do NOT scale with the
        #      participant count. The richer status surface is #521/#522.
        #   6. DramaticSurgeRecord lookup for ``surge_beats`` (#2013) —
        #      one query for this round's surge records, same per-request
        #      shape as ``current_round_actions`` (query 5 above). Bounded
        #      per request (filters on encounter + round_number); does not
        #      scale with participant count.
        #   7. ObjectProperty lookup for ``volatile_objects`` (#2210) — one
        #      flat query for detonatable objects in the encounter room
        #      (select_related through the position link). Bounded per
        #      request (filters on room + property__detonation__isnull);
        #      does not scale with participant count.
        #   8. PendingOpponentAttack lookup for ``pending_attacks`` (#3572) - one
        #      flat query for this encounter's pending wind-ups (select_related
        #      opponent + target sheet character). Bounded per request (filters
        #      on encounter); does not scale with participant count.
        #   9. Standoff EXISTS check for ``standoff`` (round 0 only; a round
        #      in progress short-circuits on ``round_number`` with no query).
        #  10. Turn-order conditions for ``resolution_order`` (#4572) - one flat
        #      query over every combatant's active turn-order conditions.
        #  11. CombatMark lookup for marks (#4603) - one flat query for this round's marks.
        #  12. Holder names for ``held_positions`` (#4670) - one flat query naming the
        #      ready enemies who hold a place, per encounter, not per place.
        #  13. Active conditions for every participant and opponent - one flat query
        #      per request, handed to the serializers in context (not left on the
        #      idmapper-shared ObjectDB, which went stale; ADR-0263).
        # The participants/opponents prefetches do not fire on the warm
        # call — they ran during warm-up and the identity-mapped encounter
        # retains the attribute. The specialist-selection, sustained-action,
        # and protection-commitment surfaces add three bounded queries.
        # The viewer's own dodge plan (#4676, #5066) adds two: the applications that are
        # about moving (her capability sources are read only when there is one) and her
        # Phase Step ward. Her technique pick is read only when a technique of hers can
        # dodge. Only her own row computes it, so it does not scale with the participant
        # count.
        # The viewer's own Strike weapons (#4858) add one: the strike skills the attack
        # check types weight, read once for her own row only.
        # The steady plan's movement-config read (#4802) is gone since #5347 folded
        # Steadying into the one Rally action, so the viewer's own compulsion adds none.
        # The roster's persona names (#4802) add two: the sheets' worn personas and the
        # persona rows, read once for every participant.
        # The viewer's own fatigue capacities (#5093) add two, read once for all three
        # categories: the fatigue level bonus lane's baselines, and the FatigueConfig row
        # (a database that has no row re-reads it; a seeded one, like every test database,
        # serves it from the idmapper cache, so only the baselines are counted). Own row only,
        # so it does not scale with the participant count.
        # The capacity levers (#5381, "a card may raise capacity") add one more to that own
        # row: the three pools' capacity targets, found in one query that returns nothing
        # while staff have authored none.
        # The viewer's own declared set-off (#4154) adds one: their challenge declaration for
        # the round, read only when the viewer has a participant here.
        # The VitalsConsequenceConfig row is no longer read on the warm call: the singleton
        # is kept once read, and a save or bulk create of the row clears it (#5403).
        # Each opponent's morale state (#5495) reads its morale meter: the state row, the
        # definition catalog and the published rules are kept after the first read, so the
        # warm call adds none.
        # Who is ready, for every participant, comes from lists the fight and its participants
        # keep until somebody declares, so the warm call adds none. The commitments the page
        # shows come from the same lists.
        # The suggested escalation curve (#6175) adds two while no GM picked one: the curves
        # suggested for a kind of fight, and the stakes row's default. It is worked out from
        # what the fight is now, once per request, whoever is in it.
        with self.assertNumQueries(24):
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)


class MyActionQueryCountTests(_SharedSetupMixin, TestCase):
    """``GET /api/combat/<pk>/my_action/`` — current-round action lookup."""

    def test_warm_my_action_query_count(self) -> None:
        url = f"/api/combat/{self.encounter.pk}/my_action/"
        self.client.get(url)  # warm-up
        # 3 queries observed on the second call (captured via
        # ``CaptureQueriesContext``):
        #   1. DRF session lookup
        #   2. CombatEncounter SELECT (``get_object`` re-evaluates the
        #      queryset; SharedMemoryModel returns the same Python
        #      instance for the row)
        #   3. CombatRoundAction filter for this participant/round
        # Notably absent from the warm call:
        #   - participants/opponents prefetches (fired during warm-up;
        #     identity-mapped encounter retains the attribute)
        #   - the RosterEntry character_ids query (now served by
        #     ``Account.played_character_sheet_ids`` — a cached_property
        #     filled on warm-up and read directly from the in-memory
        #     Account instance thereafter)
        # This assertion is a regression guard: if a new query slips into
        # the hot path (a new ``.filter`` / ``.get`` / ``.values``), this
        # test will catch it.
        with self.assertNumQueries(3):
            response = self.client.get(url)
        # 200 with None body when no action declared yet.
        self.assertEqual(response.status_code, 200)
