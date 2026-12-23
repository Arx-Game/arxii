"""Fuzz: a project that ``open_project`` opens can always be funded and always finishes (#5685).

The expected values come from the issue and from ``CompletionMode``'s documented rule:

    "``open_project`` creates every project that players can fund. It sets the status, the
    start time and the end time, so the code that asks for a project cannot leave one of
    them out." (#5685)

    "SINGLE_THRESHOLD: completes on (progress >= threshold) OR (now >= time_limit).
    TIERED_PERIOD: completes only when now >= time_limit."

Each example opens a project, funds it, moves the clock to a moment near its end date and runs
the scheduled job. The property states whether the job finishes it at that moment.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.projects.constants import CompletionMode, ContributionKind, ProjectKind, ProjectStatus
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
_FINISHED = {ProjectStatus.COMPLETED, ProjectStatus.FAILED}


class AnOpenedProjectIsFundedAndFinishes(HypothesisTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(restore_registries, snapshot_registries())
        clear_kind_handlers()
        clear_tiered_resolvers()
        register_kind_handler(ProjectKind.TEST_KIND, lambda _project, _tier: None)

    @settings(max_examples=25, deadline=None)
    @given(
        mode=st.sampled_from(CompletionMode.values),
        lasts=st.timedeltas(min_value=timedelta(hours=1), max_value=timedelta(days=3650)),
        target=st.integers(2, 10_000),
        met=st.booleans(),
        from_the_end=st.timedeltas(min_value=timedelta(hours=-1), max_value=timedelta(hours=1)),
    )
    @example(
        mode=CompletionMode.SINGLE_THRESHOLD,
        lasts=timedelta(days=30),
        target=100,
        met=False,
        from_the_end=timedelta(0),
    )
    @example(
        mode=CompletionMode.TIERED_PERIOD,
        lasts=timedelta(days=30),
        target=100,
        met=True,
        from_the_end=timedelta(microseconds=-1),
    )
    def test_the_job_finishes_it_when_it_should(
        self, mode: str, lasts: timedelta, target: int, met: bool, from_the_end: timedelta
    ) -> None:
        flush_cache()
        success = CheckOutcomeFactory(name="Success", success_level=1)
        CheckOutcomeFactory(name="Failure", success_level=-1)
        register_tiered_resolver(
            ProjectKind.TEST_KIND, lambda project: resolve_project(project, outcome_tier=success)
        )
        persona = PersonaFactory()

        with patch("django.utils.timezone.now", return_value=_OPENED_AT):
            project = open_project(
                kind=ProjectKind.TEST_KIND,
                completion_mode=mode,
                owner_persona=persona,
                lasts=lasts,
                threshold_target=target,
            )
            # A project that is not ACTIVE refuses this.
            add_contribution(
                project=project,
                contributor_persona=persona,
                kind=ContributionKind.AP,
                ap_amount=target if met else target - 1,
            )

        with patch("django.utils.timezone.now", return_value=_OPENED_AT + lasts + from_the_end):
            scan_active_projects()

        ended = from_the_end >= timedelta(0)
        funded = met and mode == CompletionMode.SINGLE_THRESHOLD
        status = Project.objects.values_list("status", flat=True).get(pk=project.pk)
        self.assertEqual(status in _FINISHED, ended or funded)
