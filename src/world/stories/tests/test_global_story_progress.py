from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from evennia.utils.test_resources import EvenniaTestCase

from world.stories.constants import StoryOwner
from world.stories.factories import GlobalStoryProgressFactory, StoryFactory


class GlobalStoryProgressModelTests(EvenniaTestCase):
    """Unit tests for GlobalStoryProgress GLOBAL-owned singleton progress model."""

    def test_progress_links_to_story(self) -> None:
        """GlobalStoryProgress correctly stores the OneToOne story FK."""
        progress = GlobalStoryProgressFactory()
        self.assertIsNotNone(progress.story)
        self.assertTrue(progress.is_active)
        self.assertEqual(progress.story.owner, StoryOwner.GLOBAL)
        # OneToOne reverse accessor works.
        self.assertEqual(progress.story.global_progress, progress)

    def test_global_scope_required(self) -> None:
        """GlobalStoryProgress with a non-GLOBAL-owned story raises ValidationError."""
        for owner in (StoryOwner.CHARACTER, StoryOwner.GROUP):
            with self.subTest(owner=owner):
                story = StoryFactory(owner=owner)
                with self.assertRaises(ValidationError) as ctx:
                    GlobalStoryProgressFactory(story=story)
                self.assertIn("story", ctx.exception.message_dict)

    def test_frontier_state(self) -> None:
        """current_episode=None is valid (story at frontier / not started)."""
        progress = GlobalStoryProgressFactory(current_episode=None)
        self.assertIsNone(progress.current_episode)

    def test_str_with_frontier(self) -> None:
        """__str__ shows '(frontier)' when current_episode is None."""
        progress = GlobalStoryProgressFactory(current_episode=None)
        result = str(progress)
        self.assertIn(progress.story.title, result)
        self.assertIn("(frontier)", result)


class GlobalStoryProgressUniqueConstraintTests(EvenniaTestCase):
    """DB-level unique-violation tests. Atomic savepoint isolates the aborted
    transaction so the outer TestCase rollback (and parallel runner) survives.
    """

    def test_only_one_per_story(self) -> None:
        """OneToOne on story prevents creating a second GlobalStoryProgress for the same story."""
        story = StoryFactory(owner=StoryOwner.GLOBAL)
        GlobalStoryProgressFactory(story=story)
        with transaction.atomic(), self.assertRaises(IntegrityError):
            GlobalStoryProgressFactory(story=story)
