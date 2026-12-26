"""Two leaders who move each other down at once leave one of them a leader (#5794).

Each request checks that somebody else can still manage the ranks. Two that both check
before either has written would each find the other leader, so the covenant's row is locked
first. These tests send two real requests on two Postgres connections and hold each one
between the check and the write.
"""

from __future__ import annotations

import contextlib
import threading
from unittest.mock import patch

from django.db import connection
from django.db.models import QuerySet
from django.test import TransactionTestCase, tag
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.covenants import services
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRankFactory,
)
from world.covenants.models import CharacterCovenantRole, Covenant
from world.roster.factories import RosterTenureFactory

# How long a request waits after its check for the other to get as far. With the lock in
# place the other is blocked on the covenant's row, so this wait runs out once.
_RENDEZVOUS_SECONDS = 1
KEEP_A_MANAGER = "The covenant must keep at least one member who can manage ranks."


@tag("postgres", "regression")
class TwoLeadersAtOnceTests(TransactionTestCase):
    """Regression for #5794. A covenant that Ysmay and Corvin lead from one rank."""

    def setUp(self) -> None:
        covenant = CovenantFactory()
        lead = CovenantRankFactory(covenant=covenant, tier=1, can_manage_ranks=True)
        self.member_rank_pk = CovenantRankFactory(
            covenant=covenant, tier=2, can_manage_ranks=False
        ).pk
        self.covenant_pk = covenant.pk
        self.leaders = []
        for _ in range(2):
            account = AccountFactory()
            vow = CharacterCovenantRoleFactory(covenant=covenant, rank=lead)
            RosterTenureFactory(
                roster_entry__character_sheet=vow.character_sheet, player_data__account=account
            )
            self.leaders.append((account, vow.character_sheet_id, vow.pk))

    def _race(self) -> tuple[list[tuple[int, str | None]], int]:
        """Each leader moves the other down; the two answers, and how many leaders are left."""
        rendezvous = threading.Barrier(2)
        original = services._assert_keeps_a_manager_excluding_membership
        answers: list[tuple[int, str | None]] = []
        failures: list[BaseException] = []

        def check_then_wait(covenant: Covenant, exclude_membership_pk: int) -> None:
            original(covenant, exclude_membership_pk)
            with contextlib.suppress(threading.BrokenBarrierError):
                rendezvous.wait(timeout=_RENDEZVOUS_SECONDS)

        def move_down(leader: tuple, other: tuple) -> None:
            try:
                client = APIClient()
                client.force_authenticate(user=leader[0])
                client.credentials(HTTP_X_CHARACTER_ID=str(leader[1]))
                answer = client.post(
                    f"/api/covenants/ranks/{self.member_rank_pk}/assign-member/",
                    {"membership": other[2]},
                    format="json",
                )
                answers.append((answer.status_code, answer.json().get("detail")))
            except BaseException as exc:  # noqa: BLE001 - re-raised on the test thread
                failures.append(exc)
            finally:
                connection.close()

        with patch.object(
            services, "_assert_keeps_a_manager_excluding_membership", check_then_wait
        ):
            pairs = (self.leaders, list(reversed(self.leaders)))
            threads = [threading.Thread(target=move_down, args=pair) for pair in pairs]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
        if failures:
            raise failures[0]
        left = CharacterCovenantRole.objects.filter(
            covenant_id=self.covenant_pk, left_at__isnull=True, rank__can_manage_ranks=True
        ).count()
        return sorted(answers), left

    def test_one_of_two_leaders_stays(self) -> None:
        """Regression for #5794. The second request waits, then finds no other leader."""
        self.assertEqual(self._race(), ([(200, None), (400, KEEP_A_MANAGER)], 1))

    def test_the_race_is_real_without_the_lock(self) -> None:
        """Control: with the covenant's lock taken out, both are accepted and nobody leads."""

        def unlocked(*_args: object, **_kwargs: object) -> QuerySet[Covenant]:
            return Covenant.objects.get_queryset()

        with patch.object(Covenant.objects, "select_for_update", unlocked):
            self.assertEqual(self._race(), ([(200, None), (200, None)], 0))
