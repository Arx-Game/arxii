"""Journeys for the magic check that rolls the Path's stat and skill (#5394).

Wren makes a character on the Path of Steel, whose stat staff set to Stamina and whose
casting style names Manifestation. She reads both on the Path card, picks the Path, and
her Magic stage is complete though she was never asked for an Anima Check. She places
Stamina at 40 and spends no magical training. Staff approve her. Her sheet reads Stamina
and Manifestation for her magic check, Manifestation stands at 10, and she has no anima
ritual. Her first cast, through ``dispatch_player_action`` on ``cast_technique`` as the web
client casts, rolls the shared Magic Check with Manifestation and Stamina as its two terms.

Corin makes the same choices on the Path of the Voice (Charm and Fascination) and his cast
rolls those two instead.

Numbers are worked out by hand: the conversion table authored here is one check point per
rating point, so Stamina 40 plus Manifestation 10 is 50 trait points, and Corin's Charm 30
plus Fascination 10 is 40. The expected shape is the issue's success signal: "A new
character on the Path of Steel finishes creation with no Anima Check. Her sheet reads
Stamina plus Manifestation, Manifestation stands at 10, and her first magic check rolls
those two. A character on another Path rolls that Path's own stat and skill."
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from evennia.objects.models import ObjectDB

from evennia_extensions.factories import AccountFactory, EmailAddressFactory
from integration_tests.harness import JourneyCase
from world.character_creation.models import CharacterDraft
from world.character_creation.tests.finalization_fixtures import (
    DEFAULT_STATS,
    FinalizationTestMixin,
)
from world.checks.services import perform_check
from world.checks.test_helpers import force_check_outcome
from world.checks.types import CheckResult
from world.classes.factories import PathFactory
from world.classes.models import PathStage
from world.magic.factories import PathGiftGrantFactory, TechniqueStyleFactory
from world.magic.models import CharacterAnima, CharacterRitualKnowledge
from world.magic.seeds_cast import MAGIC_CHECK_TYPE_NAME, get_magic_check_type
from world.roster.factories import PlayerDataFactory
from world.roster.models import RosterTenure
from world.scenes.factories import SceneFactory
from world.skills.factories import MagicSkillFactory, SkillPointBudgetFactory
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome, PointConversionRange, Trait, TraitType
from world.vitals.models import CharacterVitals

PATHS_URL = "/api/character-creation/paths/"
# Twelve stats that add up to the creation budget, 350, with Stamina at 40.
WRENS_STATS = {**DEFAULT_STATS, "stamina": 40, "strength": 20}


class _TwoPaths(FinalizationTestMixin, JourneyCase):
    """The Path of Steel (Stamina, Manifestation) and the Path of the Voice (Charm,
    Fascination), staff who approve applications, and a room with a scene to cast in."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls._setup_finalization_base(cls, prefix="Steel", height_min=700, height_max=800)
        CheckSystemSetupFactory.create()
        # One check point per rating point, for stats and for skills.
        for trait_type in (TraitType.STAT, TraitType.SKILL):
            PointConversionRange.objects.get_or_create(
                trait_type=trait_type,
                min_value=1,
                defaults={"max_value": 100, "points_per_level": 1},
            )
        SkillPointBudgetFactory(pk=1)
        cls.stamina = Trait.objects.get(name="stamina")
        cls.charm = Trait.objects.get(name="charm")
        cls.manifestation = MagicSkillFactory(name="Manifestation")
        cls.fascination = MagicSkillFactory(name="Fascination")
        cls.steel = cls._starting_path("Path of Steel", cls.stamina, cls.manifestation)
        cls.voice = cls._starting_path("Path of the Voice", cls.charm, cls.fascination)
        cls.staff = AccountFactory(is_staff=True)
        PlayerDataFactory(account=cls.staff)

    @classmethod
    def _starting_path(cls, name: str, stat: Trait, skill):
        """A starting Path as staff author it: its stat, and a casting style naming its
        skill. The shared Gift offers its one technique on it."""
        path = PathFactory(
            name=name,
            stage=PathStage.PROSPECT,
            minimum_level=1,
            style=TechniqueStyleFactory(name=f"{skill.name} style", skill=skill),
            stats=[stat],
        )
        PathGiftGrantFactory(path=path, gift=cls.gift).starter_techniques.set([cls.technique])
        return path

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.lantern = self.make_room("The Lantern")
        SceneFactory(room=self.lantern)

    def new_player(self, name: str):
        """A player with a verified email, who may make a character."""
        account = AccountFactory(username=name)
        PlayerDataFactory(account=account)
        EmailAddressFactory(user=account, email=account.email, verified=True, primary=True)
        return account

    def start_draft(self, account, first_name: str, stats: dict[str, int]) -> CharacterDraft:
        """A draft with everything but its Path settled, on the mixin's own Path until the
        player picks one. It names no Anima Check stat, skill or ritual."""
        self.account = account
        return self._create_base_draft(first_name=first_name, stats=stats)

    def approved(self, account, draft: CharacterDraft) -> ObjectDB:
        """The player submits, staff claim and approve; the new character, in the Lantern
        with anima to cast with."""
        submitted = self.api(account).post(
            f"/api/character-creation/drafts/{draft.pk}/submit/", {}, format="json"
        )
        self.assertEqual(submitted.status_code, 201, submitted.content)
        staff = self.api(self.staff)
        for step in ("claim", "approve"):
            response = staff.post(
                f"/api/character-creation/applications/{submitted.json()['id']}/{step}/",
                {},
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.content)
        tenure = RosterTenure.objects.get(player_data=account.player_data)
        character = ObjectDB.objects.get(pk=tenure.roster_entry.character_sheet_id)
        character.location = self.lantern
        character.db_account = account
        character.save()
        sheet = character.sheet_data
        CharacterAnima.objects.update_or_create(
            character=sheet, defaults={"current": 20, "maximum": 30}
        )
        CharacterVitals.objects.update_or_create(
            character_sheet=sheet,
            defaults={"health": 50, "max_health": 50, "base_max_health": 50},
        )
        return character

    def cast_and_read_the_roll(self, character: ObjectDB) -> CheckResult:
        """Cast the starting technique on the web seam and return the one roll it made."""
        rolled: list[CheckResult] = []

        def spy(*args, **kwargs) -> CheckResult:
            result = perform_check(*args, **kwargs)
            rolled.append(result)
            return result

        with (
            force_check_outcome(CheckOutcome.objects.get(name="Success")) as capture,
            patch("actions.services.perform_check", side_effect=spy),
        ):
            outcome = self.web(character, "cast_technique", technique_id=self.technique.pk)
        self.assertTrue(outcome.detail.success, outcome.detail.message)
        self.assertEqual(len(rolled), 1)
        self.terms = [(term.trait.name, term.weight) for term in capture.extra_traits]
        return rolled[0]


class WrenOnThePathOfSteel(_TwoPaths):
    def test_she_is_asked_for_no_anima_check_and_her_cast_rolls_stamina_and_manifestation(
        self,
    ) -> None:
        wren = self.new_player("wren_player")
        client = self.api(wren)
        draft = self.start_draft(wren, "Wren", WRENS_STATS)
        draft_url = f"/api/character-creation/drafts/{draft.pk}/"

        # The Path card names the stat and the skill before she picks.
        cards = {row["name"]: row for row in client.get(PATHS_URL).json()}
        self.assertEqual(
            cards["Path of Steel"]["stats"], [{"id": self.stamina.pk, "name": "stamina"}]
        )
        self.assertEqual(
            cards["Path of Steel"]["skill"],
            {"id": self.manifestation.pk, "name": "Manifestation"},
        )

        picked = client.patch(draft_url, {"selected_path_id": self.steel.pk}, format="json")
        self.assertEqual(picked.status_code, 200, picked.content)
        body = client.get(draft_url).json()

        # The Magic stage is complete and nothing anywhere asks for an Anima Check.
        self.assertEqual(body["stage_errors"][str(CharacterDraft.Stage.GIFT)], [])
        asked = [error for errors in body["stage_errors"].values() for error in errors]
        self.assertFalse([error for error in asked if "anima" in error.lower()], asked)
        for key in ("anima_check_stat_id", "anima_check_skill_id", "anima_ritual_name"):
            self.assertNotIn(key, body["draft_data"])
        # The Path's skill reads 10 before any training is spent on it.
        training = {skill["name"]: skill for skill in body["magic_training"]["skills"]}
        self.assertEqual(
            (training["Manifestation"]["base"], training["Manifestation"]["value"]), (10, 0)
        )
        self.assertEqual(training["Fascination"]["base"], 0)

        character = self.approved(wren, draft)

        sheet = client.get(f"/api/character-sheets/{character.pk}/")
        self.assertEqual(sheet.status_code, 200, sheet.content)
        payload = sheet.json()
        self.assertEqual(
            payload["magic"]["magic_check"],
            {
                "stats": [{"id": self.stamina.pk, "name": "stamina"}],
                "skill": {"id": self.manifestation.pk, "name": "Manifestation"},
            },
        )
        self.assertIsNone(payload["magic"]["anima_ritual"])
        held = {row["skill"]["name"]: row["value"] for row in payload["skills"]}
        self.assertEqual(held["Manifestation"], 10)
        self.assertNotIn("Fascination", held)
        self.assertFalse(
            CharacterRitualKnowledge.objects.filter(
                roster_entry=character.sheet_data.roster_entry
            ).exists()
        )

        roll = self.cast_and_read_the_roll(character)

        self.assertEqual(roll.check_type, get_magic_check_type())
        self.assertEqual(roll.check_type.name, MAGIC_CHECK_TYPE_NAME)
        self.assertEqual(
            self.terms, [("Manifestation", Decimal("1.00")), ("stamina", Decimal("1.00"))]
        )
        # Stamina 40 plus Manifestation 10.
        self.assertEqual(roll.trait_points, 50)
        self.assertEqual(roll.aspect_bonus, 0)


class CorinOnThePathOfTheVoice(_TwoPaths):
    def test_another_path_rolls_its_own_stat_and_skill(self) -> None:
        corin = self.new_player("corin_player")
        client = self.api(corin)
        draft = self.start_draft(corin, "Corin", WRENS_STATS)
        picked = client.patch(
            f"/api/character-creation/drafts/{draft.pk}/",
            {"selected_path_id": self.voice.pk},
            format="json",
        )
        self.assertEqual(picked.status_code, 200, picked.content)

        character = self.approved(corin, draft)

        payload = client.get(f"/api/character-sheets/{character.pk}/").json()
        self.assertEqual(
            payload["magic"]["magic_check"],
            {
                "stats": [{"id": self.charm.pk, "name": "charm"}],
                "skill": {"id": self.fascination.pk, "name": "Fascination"},
            },
        )
        held = {row["skill"]["name"]: row["value"] for row in payload["skills"]}
        self.assertEqual(held["Fascination"], 10)

        roll = self.cast_and_read_the_roll(character)

        self.assertEqual(roll.check_type, get_magic_check_type())
        self.assertEqual(self.terms, [("Fascination", Decimal("1.00")), ("charm", Decimal("1.00"))])
        # Charm 30 plus Fascination 10; his Stamina of 40 is not in it.
        self.assertEqual(roll.trait_points, 40)
