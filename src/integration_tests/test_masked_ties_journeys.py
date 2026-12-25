"""A tie is between faces (#5403).

The shared scene of ``test_masked_naming_journeys``: Rook is the Stag, Wren types, Ash
watches. What Wren records about the Stag stays about the Stag, and what Wren holds toward
Rook does not count for the Stag, until Wren learns the two are one person.
"""

from types import SimpleNamespace

from django.test import override_settings, tag

from integration_tests.test_masked_naming_journeys import _StagCase
from world.character_sheets.group_writer import remove_persona
from world.dreams.services import has_dream_bond
from world.forms.services.identification import identification_difficulty
from world.magic.constants import TargetKind
from world.magic.factories import (
    AffinityFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterThreadWeavingUnlockFactory,
    ResonanceFactory,
    ThreadFactory,
    ThreadWeavingUnlockFactory,
    WeavingCeremonyFactory,
    set_aura_split,
    wire_soul_tether_content,
)
from world.magic.models import PendingRitualEffect
from world.magic.models.sessions import RitualSession
from world.magic.services.pull_modulation_relationship import holds_relationship_thread_toward
from world.progression.services.random_scene import _get_relationship_persona_ids
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipTypeFactory,
    deepen_side_to_tier,
)
from world.relationships.services import bond_bonus, bond_depth
from world.scenes.action_constants import DifficultyChoice
from world.scenes.factories import SceneFactory
from world.scenes.services import record_persona_discovery
from world.scenes.social_difficulty import resolved_difficulty_word

TIES_URL = "/api/relationships/relationships/"


@tag("regression")
class MaskedTieJourneyTests(_StagCase):
    """Regression for #5403. A tie with the Stag is a tie with the Stag."""

    def setUp(self) -> None:
        super().setUp()
        RelationshipTypeFactory(name="Friend")
        self.wren_sheet = self.wren.sheet_data
        self.own_face = self.rook_sheet.primary_persona

    def web_ties(self) -> list[dict]:
        data = self.api(self.account_of(self.wren)).get(TIES_URL).data
        return data["results"] if isinstance(data, dict) else data

    def sheet_ties(self, viewer, subject_sheet) -> list[dict]:
        response = self.api(self.account_of(viewer)).get(
            f"/api/character-sheets/{subject_sheet.pk}/"
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response.data["ties"]

    def unmask(self) -> None:
        self.web(self.rook, "set_active_persona", persona_id=self.own_face.pk)

    def assertStagAlone(self, row: dict) -> None:  # noqa: N802
        self.assertEqual(row["target_name"], "Stag")
        self.assertEqual(
            (row["target"], row["other_sheet_id"], row["other_entry_id"]), (None, None, None)
        )

    def test_every_view_of_the_tie_names_the_mask_alone(self) -> None:
        declared = self.told("relationship declare Stag=Friend")
        self.assertIn("Stag", declared)
        self.assertNotIn("Rook", declared)
        for line in ("relationship", "relationship show Stag", "sheet/relationships"):
            told = self.told(line)
            self.assertIn("Stag: Friend", told, line)
            self.assertNotIn("Rook", told, line)
        [row] = self.web_ties()
        self.assertStagAlone(row)
        [card] = self.sheet_ties(self.wren, self.wren_sheet)
        self.assertEqual(
            (card["other_name"], card["other_sheet_id"], card["other_entry_id"]),
            ("Stag", None, None),
        )

    def test_the_stag_and_rook_are_two_ties(self) -> None:
        self.told("relationship declare Stag=Friend")
        self.unmask()
        self.told("relationship declare Rook=Friend")
        self.assertEqual(sorted(row["target_name"] for row in self.web_ties()), ["Rook", "Stag"])
        # The mask's tie is still found by the name it was made under.
        self.assertIn("toward Stag.", self.told("relationship ap Stag=1"))

    def test_a_bond_with_rook_counts_for_the_stag_only_once_wren_knows(self) -> None:
        side = CharacterRelationshipFactory(source=self.wren_sheet, target=self.rook_sheet)
        deepen_side_to_tier(side, 3)
        self.assertEqual(bond_bonus(self.wren, self.rook), 0)
        self.assertEqual(bond_depth(self.wren_sheet, self.rook_sheet), 0)
        record_persona_discovery(self.stag, self.own_face, self.wren_sheet)
        self.assertEqual(bond_bonus(self.wren, self.rook), 3)
        self.assertEqual(bond_depth(self.wren_sheet, self.rook_sheet), 300)

    def test_a_shared_scene_ties_wren_to_the_stag(self) -> None:
        scene = SceneFactory(room=self.room)
        self.telnet(self.rook, "pose waves.")
        self.telnet(self.wren, "pose nods.")
        scene.finish_scene()
        [row] = self.web_ties()
        self.assertStagAlone(row)

    def test_a_bump_on_the_stags_pose_ties_wren_to_the_stag(self) -> None:
        SceneFactory(room=self.room)
        self.telnet(self.rook, "pose waves.")
        self.told("relationship plus Stag")
        [row] = self.web_ties()
        self.assertStagAlone(row)

    def test_a_public_tie_the_stag_holds_never_shows_on_rooks_sheet(self) -> None:
        said = self.telnet(self.rook, "relationship declare Wren=Friend awareness=public")
        self.assertIn("Friend declared toward Wren.", said)
        [card] = self.sheet_ties(self.rook, self.rook_sheet)
        self.assertEqual(card["other_name"], "Wren")
        # The mask comes off: what the Stag said in public is not Rook's to be read.
        self.unmask()
        self.assertEqual(self.sheet_ties(self.ash, self.rook_sheet), [])

    def test_removing_the_mask_keeps_the_tie_under_its_name(self) -> None:
        self.told("relationship declare Stag=Friend")
        self.told("relationship summary Stag=Antlers at the door.")
        self.unmask()
        remove_persona(self.stag)
        [row] = self.web_ties()
        self.assertStagAlone(row)
        self.assertEqual(row["summary"], "Antlers at the door.")

    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_a_tether_does_not_form_with_a_face_whose_owner_is_unknown(self) -> None:
        wire_soul_tether_content()
        ruin = ResonanceFactory(name="Ruin", affinity=AffinityFactory(name="Abyssal"))
        CharacterResonanceFactory(character_sheet=self.rook_sheet, resonance=ruin)
        set_aura_split(
            CharacterAuraFactory(character=self.rook_sheet),
            celestial="0",
            primal="20",
            abyssal="80",
        )
        unlock = ThreadWeavingUnlockFactory(
            target_kind=TargetKind.RELATIONSHIP_TRACK,
            unlock_type=RelationshipTypeFactory(),
            unlock_trait=None,
        )
        CharacterThreadWeavingUnlockFactory(character=self.rook_sheet, unlock=unlock)

        invited = self.told("tether bear Stag resonance=Ruin")
        self.assertIn("Stag", invited)
        self.assertNotIn("Rook", invited)
        pk = RitualSession.objects.get().pk
        self.telnet(self.rook, f"ritual join {pk} role=sinner")
        told = self.told(f"ritual fire {pk}")
        self.assertIn("Soul Tether formation failed.", told)
        self.assertNotIn("Rook", told)
        self.assertEqual(self.web_ties(), [])
        # Once Wren knows the Stag is Rook, an invitation by his own name binds them.
        record_persona_discovery(self.stag, self.own_face, self.wren_sheet)
        self.told("tether bear Rook resonance=Ruin")
        pk = RitualSession.objects.latest("pk").pk
        self.telnet(self.rook, f"ritual join {pk} role=sinner")
        self.assertIn("has been fired", self.told(f"ritual fire {pk}"))

    def test_the_weekly_scene_list_does_not_learn_rook_from_a_tie_with_the_stag(self) -> None:
        self.told("relationship declare Stag=Friend")
        own = [self.wren_sheet.primary_persona.pk]
        self.assertNotIn(self.own_face.pk, _get_relationship_persona_ids(own))

    def test_a_thread_on_a_tie_with_rook_is_quiet_before_the_stag(self) -> None:
        side = CharacterRelationshipFactory(source=self.wren_sheet, target=self.rook_sheet)
        ThreadFactory(
            owner=self.wren_sheet,
            target_kind=TargetKind.RELATIONSHIP_TRACK,
            target_relationship=side,
            target_trait=None,
        )
        self.assertFalse(holds_relationship_thread_toward(self.wren_sheet, self.rook_sheet))
        self.assertFalse(has_dream_bond(self.wren_sheet, self.rook_sheet))
        record_persona_discovery(self.stag, self.own_face, self.wren_sheet)
        self.assertTrue(holds_relationship_thread_toward(self.wren_sheet, self.rook_sheet))
        self.assertTrue(has_dream_bond(self.wren_sheet, self.rook_sheet))

    def test_what_wren_feels_for_rook_does_not_soften_the_stags_asking(self) -> None:
        CharacterRelationshipFactory(source=self.wren_sheet, target=self.rook_sheet, affection=5000)
        asking = SimpleNamespace(
            action_template=SimpleNamespace(category="social", difficulty_tier_modifier=0),
            initiator_persona=self.stag,
        )

        def word() -> DifficultyChoice:
            return resolved_difficulty_word(
                action_request=asking,
                difficulty_choice=DifficultyChoice.NORMAL,
                target_sheet=self.wren_sheet,
            )

        self.assertEqual(word(), DifficultyChoice.NORMAL)
        record_persona_discovery(self.stag, self.own_face, self.wren_sheet)
        self.assertEqual(word(), DifficultyChoice.TRIVIAL)

    def test_a_tie_with_the_stag_does_not_help_to_see_through_it(self) -> None:
        before = identification_difficulty(self.wren_sheet, self.rook)
        self.told("relationship declare Stag=Friend")
        self.assertEqual(identification_difficulty(self.wren_sheet, self.rook), before)

    def test_a_thread_is_not_woven_on_rooks_tie_by_naming_the_stag(self) -> None:
        ResonanceFactory(name="Ruin")
        # The rite is waiting, so the line is read for its anchor and not refused before it.
        PendingRitualEffect.objects.create(
            character=self.wren_sheet, ritual=WeavingCeremonyFactory()
        )
        self.unmask()
        self.told("relationship declare Rook=Friend")
        self.web(self.rook, "set_active_persona", persona_id=self.stag.pk)
        told = self.told("thread weave resonance=Ruin track=Stag:Friend")
        self.assertIn(
            "That is not a valid target. Stag is not someone you hold a Friend tie with.", told
        )
