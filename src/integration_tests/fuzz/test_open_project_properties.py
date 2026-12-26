"""Fuzz: a project that ``open_project`` opens can always be funded and always finishes (#5685).

The expected values come from the issue and from ``CompletionMode``'s documented rule:

    "``open_project`` creates every project that players can fund. It sets the status, the
    start time and the end time, so the code that asks for a project cannot leave one of
    them out." (#5685)

    "SINGLE_THRESHOLD: completes on (progress >= threshold) OR (now >= time_limit).
    TIERED_PERIOD: completes only when now >= time_limit."

Each example opens a project, funds it, moves the clock to a moment near its end date and runs
the scheduled job. The property states what the job makes of it at that moment. A funded target
is a success and a lapsed one is a failure (#4325); a TIERED_PERIOD project here always ends in
the success its test resolver gives, and half of them have no target at all. A
SINGLE_THRESHOLD project with no target could never finish, so it is refused
(``Project.clean``: "SINGLE_THRESHOLD projects require threshold_target.").

The kind decides which rule applies, so the examples vary the kind. The kinds graded at their
end date are typed out here from the docs of each kind (``docs/systems/``), never read from
the code under test. A pledge is the one funded kind that waits for its end date (#4333).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.projects.constants import ContributionKind, ProjectKind, ProjectStatus
from world.projects.models import Project
from world.projects.services import (
    add_contribution,
    clear_kind_handlers,
    clear_tiered_resolvers,
    open_project,
    register_kind_handler,
    register_tiered_resolver,
    resolve_project,
    restore_registries,
    scan_active_projects,
    snapshot_registries,
)
from world.scenes.factories import PersonaFactory
from world.traits.factories import CheckOutcomeFactory

_OPENED_AT = datetime(2026, 6, 1, 12, tzinfo=UTC)


_GRADED_AT_THE_END = (
    ProjectKind.CITY_DEFENSE,
    ProjectKind.CLEANUP,
    ProjectKind.GANG_TURF,
    ProjectKind.PACT_PERIOD,
    ProjectKind.WAR_FUNDING,
)


def _expected(kind: str, *, met: bool, ended: bool) -> str:
    """The status the job leaves behind, from ``CompletionMode``'s rule."""
    if kind in _GRADED_AT_THE_END:
        return ProjectStatus.COMPLETED if ended else ProjectStatus.ACTIVE
    if kind == ProjectKind.PLEDGE and not ended:
        return ProjectStatus.ACTIVE
    if met:
        return ProjectStatus.COMPLETED
    return ProjectStatus.FAILED if ended else ProjectStatus.ACTIVE


def _each_graded_kind(test: Callable) -> Callable:
    """Pin a moment just before the end date, with the target met, for each graded kind."""
    for kind in _GRADED_AT_THE_END:
        test = example(
            kind=kind,
            lasts=timedelta(days=30),
            target=100,
            met=True,
            no_target=False,
            from_the_end=timedelta(microseconds=-1),
        )(test)
    return test


class AnOpenedProjectIsFundedAndFinishes(HypothesisTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(restore_registries, snapshot_registries())
        clear_kind_handlers()
        clear_tiered_resolvers()
        for kind in ProjectKind.values:
            register_kind_handler(kind, lambda _project, _tier: None)

    @settings(max_examples=25, deadline=None)
    @given(
        kind=st.sampled_from(_GRADED_AT_THE_END) | st.sampled_from(ProjectKind.values),
        lasts=st.timedeltas(min_value=timedelta(hours=1), max_value=timedelta(days=3650)),
        target=st.integers(2, 10_000),
        met=st.booleans(),
        no_target=st.booleans(),
        from_the_end=st.timedeltas(min_value=timedelta(hours=-1), max_value=timedelta(hours=1)),
    )
    @example(
        kind=ProjectKind.TEST_KIND,
        lasts=timedelta(days=30),
        target=100,
        met=False,
        no_target=False,
        from_the_end=timedelta(0),
    )
    @example(
        kind=ProjectKind.GANG_TURF,
        lasts=timedelta(days=30),
        target=100,
        met=True,
        no_target=True,
        from_the_end=timedelta(microseconds=-1),
    )
    @_each_graded_kind
    def test_the_job_finishes_it_when_it_should(  # noqa: PLR0913 - one argument per fact drawn
        self,
        kind: str,
        lasts: timedelta,
        target: int,
        met: bool,
        no_target: bool,
        from_the_end: timedelta,
    ) -> None:
        flush_cache()
        success = CheckOutcomeFactory(name="Success", success_level=1)
        CheckOutcomeFactory(name="Failure", success_level=-1)
        for graded in _GRADED_AT_THE_END:
            register_tiered_resolver(
                graded, lambda project: resolve_project(project, outcome_tier=success)
            )
        persona = PersonaFactory()

        asked = {
            "kind": kind,
            "owner_persona": persona,
            "lasts": lasts,
            "threshold_target": None if no_target else target,
        }
        if no_target and kind not in _GRADED_AT_THE_END:
            with self.assertRaises(ValidationError):
                open_project(**asked)
            self.assertFalse(Project.objects.exists())
            return

        with patch("django.utils.timezone.now", return_value=_OPENED_AT):
            project = open_project(**asked)
            # A project that is not ACTIVE refuses this.
            add_contribution(
                project=project,
                contributor_persona=persona,
                kind=ContributionKind.AP,
                ap_amount=target if met else target - 1,
            )

        with patch("django.utils.timezone.now", return_value=_OPENED_AT + lasts + from_the_end):
            scan_active_projects()

        opened = Project.objects.values("status", "started_at", "time_limit").get(pk=project.pk)
        self.assertEqual(
            opened,
            {
                "status": _expected(kind, met=met, ended=from_the_end >= timedelta(0)),
                "started_at": _OPENED_AT,
                "time_limit": _OPENED_AT + lasts,
            },
        )
