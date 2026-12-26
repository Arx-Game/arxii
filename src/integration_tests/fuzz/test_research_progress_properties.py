"""Fuzz: the progress of a research project, as properties (#5697, group D).

The rules, from the docstrings of ``world.clues.research``:

    "A successful roll adds progress scaled by the outcome; a failed roll adds nothing and
    never detracts (floored at 0), so helping is always weakly positive and no one is punished
    for being let in to help."

    "Shave research progress by a bad-luck setback, floored at 0. Returns the amount actually
    removed (0 if already at the floor). This is the only source of negative progress."

    The weekly sweep "deals a bad-luck setback to ACTIVE research projects" and "returns the
    number of projects actually set back".
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.clues.factories import ClueFactory
from world.clues.research import (
    apply_research_setback,
    apply_research_setbacks,
    contribute_research,
    start_research_project,
)
from world.projects.models import Project
from world.roster.factories import RosterEntryFactory
from world.traits.factories import CheckOutcomeFactory

#: ("roll", success level) is a contribution, ("setback", amount) a stroke of bad luck.
steps = st.lists(
    st.one_of(
        st.tuples(st.just("roll"), st.integers(-4, 6)),
        st.tuples(st.just("setback"), st.integers(1, 8)),
    ),
    max_size=8,
)


class ResearchProgress(HypothesisTestCase):
    def open_project(self) -> tuple[Project, object]:
        persona = RosterEntryFactory().character_sheet.primary_persona
        return start_research_project(ClueFactory(), persona, threshold_target=1000), persona

    @given(steps=steps)
    @example(steps=[("roll", 3), ("roll", -3)])
    @example(steps=[("roll", 2), ("setback", 5)])
    @settings(max_examples=25, deadline=None)
    def test_only_bad_luck_takes_progress_and_never_below_nothing(self, steps) -> None:
        project, persona = self.open_project()
        self.assertEqual(project.threshold_target, 1000)  # what its opener asked for
        held = 0
        for kind, size in steps:
            if kind == "roll":
                # One point a level is a placeholder the tests this replaced pinned too.
                gained = max(0, size)
                outcome = CheckOutcomeFactory(name=f"<level {size}>", success_level=size)
                self.assertEqual(contribute_research(project, persona, outcome), gained)
                held += gained
            else:
                lost = min(size, held)
                self.assertEqual(apply_research_setback(project, size), lost)
                held -= lost
            project.refresh_from_db()
            self.assertEqual(project.current_progress, held)

    @given(progress=st.lists(st.integers(0, 5), max_size=4), amount=st.integers(1, 3))
    @example(progress=[3], amount=1)
    @example(progress=[0, 2, 5], amount=3)
    @settings(max_examples=25, deadline=None)
    def test_the_weekly_sweep_counts_the_projects_it_set_back(self, progress, amount) -> None:
        projects = []
        for level in progress:
            project, persona = self.open_project()
            contribute_research(
                project, persona, CheckOutcomeFactory(name=f"<level {level}>", success_level=level)
            )
            projects.append(project)

        self.assertEqual(apply_research_setbacks(amount=amount), sum(p > 0 for p in progress))

        for project, before in zip(projects, progress, strict=True):
            project.refresh_from_db()
            self.assertEqual(project.current_progress, max(before - amount, 0))
