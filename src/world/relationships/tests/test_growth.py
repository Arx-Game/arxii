"""What crediting a scene costs (#3957). The rules are in ``test_keeping_ties_journeys``."""

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from world.character_sheets.factories import CharacterSheetFactory
from world.relationships.services import (
    credit_scene_depth,
)
from world.scenes.factories import InteractionFactory, SceneFactory


class SceneCreditQueryCountTests(TestCase):
    """Query-count evidence for the batched credit_scene_depth fan-out (#3957 review)."""

    @classmethod
    def setUpTestData(cls):
        cls.sheets = [CharacterSheetFactory() for _ in range(4)]
        cls.scene = SceneFactory()
        for sheet in cls.sheets:
            persona = sheet.personas.first() or sheet.personas.create(name=sheet.character.db_key)
            InteractionFactory(scene=cls.scene, persona=persona)

    def test_four_poser_scene_query_count(self):
        """Query count for a 4-poser scene (#3957 review): 225 before this fix, 166 after.

        The drop comes from three per-side costs collapsed to once-per-call: the
        already-credited check (was one ``.exists()`` per side, now one upfront
        ``values_list``), ``get_current_game_week()`` (was called inside
        ``_award_depth`` on every award), and the post-award ``refresh_from_db()``
        (skipped entirely in this batch path -- ``flush_from_cache`` alone keeps the
        identity map honest). Asserts a ceiling with headroom under the measured 166
        rather than the exact number, so it still catches a real regression without
        being brittle to an unrelated query shifting by one.
        """
        with CaptureQueriesContext(connection) as ctx:
            credited = credit_scene_depth(self.scene)
        # C(4, 2) = 6 posed-together pairs, each opens both directed sides.
        self.assertEqual(credited, 12)
        self.assertLess(len(ctx.captured_queries), 200)
