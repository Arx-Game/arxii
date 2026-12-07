"""A look and a glance read the face they show once (#5403)."""

from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext

from actions.registry import get_action
from evennia_extensions.factories import ObjectDBFactory
from world.checks.factories import CheckTypeFactory
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_every_check_outcome
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.forms.models import DetailsBox, HiddenFeature, LookOutcomeAward
from world.magic.factories import MagicalAlterationTemplateFactory
from world.roster.factories import RosterEntryFactory
from world.scenes.factories import SceneFactory
from world.scenes.services import create_mask
from world.traits.factories import CheckSystemSetupFactory, ensure_level_ladder
from world.traits.models import CheckOutcome

#: The most queries a second look or glance at this masked character may cost, measured on
#: the SQLite test database. Main has no glance and no details box, so this scene cannot be
#: measured there. The nearest scene main can hold (a mask with no details box, one scar,
#: three garments) costs a second look 34 queries on main and 39 on this branch.
LOOK_QUERIES = 36
GLANCE_QUERIES = 27


class MaskedTargetQueryTests(TestCase):
    """Wren has already looked at Rook, whose mask hides a Mage Scar; the look found it."""

    def setUp(self) -> None:
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        success = CheckOutcome.objects.get(name="Success")
        LookOutcomeAward.objects.create(outcome_tier=success, detail_chance_percent=100)
        room = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
        self.viewer = RosterEntryFactory().character_sheet.character
        self.viewer.move_to(room, quiet=True)
        sheet = RosterEntryFactory().character_sheet
        rook = sheet.character
        rook.move_to(room, quiet=True)
        condition = ConditionTemplateFactory(observer_description="{name} <scar>")
        scar = MagicalAlterationTemplateFactory(condition_template=condition)
        ConditionInstanceFactory(target=rook, condition=condition)
        self.mask = create_mask(sheet, name="Stag Mask")
        box = DetailsBox.objects.create(persona=self.mask)
        HiddenFeature.objects.create(box=box, scar_template=scar, how="<how>")
        SceneFactory(room=room)
        with force_every_check_outcome(success):
            first = self._run("look")
        self.assertEqual(
            [odd["revealed"] for odd in first.data["character_look"]["oddities"]], [True]
        )

    def _run(self, key: str):
        return get_action(key).run(self.viewer, target_persona_id=self.mask.pk)

    def _queries(self, key: str) -> list[str]:
        with CaptureQueriesContext(connection) as ctx:
            result = self._run(key)
        self.assertTrue(result.success, result.message)
        self.assertTrue(result.data["character_look"]["oddities"])
        return [query["sql"].lower() for query in ctx.captured_queries]

    def _assert_one_read(self, key: str, most: int) -> None:
        sql = self._queries(key)
        scars = [q for q in sql if 'from "arxii_magicalalterationtemplate"' in q]
        rows = [q for q in sql if 'from "arxii_personatraitdescriptor"' in q]
        self.assertEqual(len(scars), 1, "the scars are read once")
        # The mask's rows and, to compare with, the true face's.
        self.assertLessEqual(len(rows), 2, "the face is read once")
        self.assertLessEqual(len(sql), most, "\n".join(sql))

    @tag("regression")
    def test_a_look_reads_the_face_once(self) -> None:
        """Regression for #5403. A look composed the same face again for each part of it."""
        self._assert_one_read("look", LOOK_QUERIES)

    @tag("regression")
    def test_a_glance_reads_the_face_once(self) -> None:
        """Regression for #5403. A glance composed the same face twice."""
        self._assert_one_read("glance", GLANCE_QUERIES)
