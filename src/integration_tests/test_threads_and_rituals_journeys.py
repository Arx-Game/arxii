"""Journeys: threads are woven and rituals say what they did (#5827).

One situation for every test. Ysmay performs, Corvin takes part and Wren looks on, all three
in one room with a live scene. Each test changes one piece of it.

Names and numbers are placeholders.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.test import tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.character_creation.factories import LifeBeatFactory
from world.checks import services as check_services
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import (
    CharacterClassFactory,
    CharacterClassLevelFactory,
    PathFactory,
)
from world.classes.models import PathStage
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.models import ItemInstance
from world.magic.constants import RitualExecutionKind, TargetKind
from world.magic.factories import (
    AnimaRitualResonanceAwardFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterThreadWeavingUnlockFactory,
    ImbuingRitualFactory,
    ResonanceFactory,
    RitualCheckConfigFactory,
    RitualComponentRequirementFactory,
    RitualFactory,
    RitualOfTheDuranceFactory,
    SoulfrayConfigFactory,
    ThreadWeavingUnlockFactory,
    WeavingCeremonyFactory,
    ensure_conversion_pairs,
    set_aura_split,
)
from world.magic.models import CharacterAnima, PendingRitualEffect, Resonance, Ritual, Thread
from world.magic.models.sessions import RitualSession
from world.magic.models.soulfray import AnimaRitualBudgetAward
from world.progression.models import (
    CharacterPathHistory,
    CharacterUnlock,
    ClassLevelAdvancement,
    ClassLevelUnlock,
)
from world.scenes.factories import SceneFactory
from world.scenes.interaction_services import invalidate_active_scene_cache
from world.scenes.models import Interaction, Scene
from world.seeds.character_creation import ensure_durance_registration_ritual
from world.seeds.default_rows import create_missing_default_rows, default_specs
from world.skills.factories import CharacterSpecializationValueFactory, SpecializationFactory
from world.societies.factories import OrganizationFactory
from world.traits.factories import (
    PointConversionRangeFactory,
    TraitFactory,
    ensure_level_ladder,
)
from world.traits.models import Trait
from world.traits.services import ensure_canonical_check_outcome

THREADS_URL = "/api/magic/threads/"
RITUALS_URL = "/api/magic/rituals/"
PERFORM_URL = "/api/magic/rituals/perform/"
SESSIONS_URL = "/api/magic/rituals/sessions/"
REGISTRATION = "Ritual of the Durance: Registration"
WEAVING = "Rite of Weaving"
IMBUING = "Rite of Imbuing"
TAKEN = "You already have a thread on that. Imbue it instead."
RAN_OUT = "This ritual invitation has run out."
ALREADY_REGISTERED = "Corvin is already registered for the Durance."
TESTAMENT = "I came up from the river and I will not go back."


@tag("regression")
class ThreadsAndRitualsCase(JourneyCase):
    """Regression for #5827. Ysmay, Corvin and Wren in the Lantern's live scene."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = cls.make_room("The Lantern")
        ysmay, corvin, wren = (
            cls.make_player(name, room=room) for name in ("Ysmay", "Corvin", "Wren")
        )
        for character in (ysmay, corvin):
            set_aura_split(
                CharacterAuraFactory(character=character.sheet_data),
                celestial="10",
                primal="80",
                abyssal="10",
            )
        resonance = ResonanceFactory(name="Embers")
        trait = TraitFactory()
        CharacterThreadWeavingUnlockFactory(
            character=ysmay.sheet_data,
            unlock=ThreadWeavingUnlockFactory(target_kind=TargetKind.TRAIT, unlock_trait=trait),
            xp_spent=100,
        )
        scene = SceneFactory(location=RoomProfileFactory(objectdb=room), is_active=True)
        cls.room_pk, cls.scene_pk = room.pk, scene.pk
        cls.ysmay_pk, cls.corvin_pk, cls.wren_pk = ysmay.pk, corvin.pk, wren.pk
        cls.resonance_pk, cls.trait_pk = resonance.pk, trait.pk
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        invalidate_active_scene_cache(self.room)

    # -- the scenario's pieces -------------------------------------------------

    @property
    def room(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.room_pk)

    @property
    def ysmay(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @property
    def corvin(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.corvin_pk)

    @property
    def wren(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wren_pk)

    @property
    def resonance(self) -> Resonance:
        return Resonance.objects.get(pk=self.resonance_pk)

    @property
    def trait(self) -> Trait:
        return Trait.objects.get(pk=self.trait_pk)

    def typed(self, character: ObjectDB, line: str) -> str:
        """A typed line with its after-commit sends run, without color codes."""
        with self.captureOnCommitCallbacks(execute=True):
            return strip_ansi(self.telnet(character, line))

    def weave_on_the_web(self) -> Any:
        return self.api_as(self.ysmay).post(
            THREADS_URL,
            {"target_kind": "TRAIT", "target_id": self.trait_pk, "resonance": self.resonance_pk},
            format="json",
        )

    def threads(self) -> int:
        return Thread.objects.filter(owner_id=self.ysmay_pk).count()

    def asked_of(self, character: ObjectDB, session: int) -> list[str]:
        """The choices the invitation's form asks this character for."""
        response = self.api_as(character).get(f"{SESSIONS_URL}{session}/")
        self.assertEqual(response.status_code, 200, response.content)
        return [field["name"] for field in response.json()["participant_fields"]]

    def pending(self) -> bool:
        return PendingRitualEffect.objects.filter(character_id=self.ysmay_pk).exists()


class WeavingAThread(ThreadsAndRitualsCase):
    """Regression for #5827."""

    def test_the_default_rows_give_a_server_the_two_thread_rites(self) -> None:
        """Regression for #5827."""
        create_missing_default_rows({spec.group for spec in default_specs()})

        self.assertIn(f"You begin {WEAVING}.", self.typed(self.ysmay, f"ritual {WEAVING}"))
        self.typed(self.ysmay, f"thread weave resonance=Embers trait={self.trait_pk}")
        self.assertEqual(self.threads(), 1)
        self.assertIn(f"You begin {IMBUING}.", self.typed(self.ysmay, f"ritual {IMBUING}"))

    def test_the_web_performs_the_rite_as_it_weaves(self) -> None:
        """Regression for #5827."""
        WeavingCeremonyFactory()

        response = self.weave_on_the_web()

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.threads(), 1)
        self.assertFalse(self.pending())

    def test_a_refused_weave_on_the_web_leaves_nothing_pending_and_nothing_spent(self) -> None:
        """Regression for #5827."""
        template = ItemTemplateFactory(name="A spool of thread")
        RitualComponentRequirementFactory(ritual=WeavingCeremonyFactory(), item_template=template)
        item = ItemInstanceFactory(
            template=template,
            holder_character_sheet=self.ysmay.sheet_data,
            game_object=ObjectDBFactory(db_key="a spool", location=self.ysmay),
        )
        other = TraitFactory()

        refused = self.api_as(self.ysmay).post(
            THREADS_URL,
            {"target_kind": "TRAIT", "target_id": other.pk, "resonance": self.resonance_pk},
            format="json",
        )

        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertNotIn("first", str(refused.json()))
        self.assertFalse(self.pending())
        self.assertTrue(ItemInstance.objects.filter(pk=item.pk).exists())
        # The item still pays the rite of the weave that follows.
        self.assertEqual(self.weave_on_the_web().status_code, 201)
        self.assertFalse(ItemInstance.objects.filter(pk=item.pk).exists())

    def test_the_web_finishes_a_rite_begun_at_the_command_line(self) -> None:
        """Regression for #5827. The web's weave was told the rite was already in progress."""
        WeavingCeremonyFactory()
        self.typed(self.ysmay, f"ritual {WEAVING}")
        self.assertTrue(self.pending())

        response = self.weave_on_the_web()

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.threads(), 1)
        self.assertFalse(self.pending())

    def test_a_refused_imbue_keeps_the_component_and_the_anima(self) -> None:
        """Regression for #5827. The rite was paid for before the imbue was refused."""
        WeavingCeremonyFactory()
        self.assertEqual(self.weave_on_the_web().status_code, 201)
        CharacterResonanceFactory(
            character_sheet=self.ysmay.sheet_data, resonance=self.resonance, balance=3
        )
        anima = CharacterAnimaFactory(character=self.ysmay.sheet_data, current=10, maximum=10)
        template = ItemTemplateFactory(name="A drop of amber")
        rite = ImbuingRitualFactory(anima_requirement=4)
        RitualComponentRequirementFactory(ritual=rite, item_template=template)
        item = ItemInstanceFactory(
            template=template,
            holder_character_sheet=self.ysmay.sheet_data,
            game_object=ObjectDBFactory(db_key="a drop", location=self.ysmay),
        )

        refused = self.api_as(self.ysmay).post(
            f"{PERFORM_URL}?character_sheet={self.ysmay_pk}",
            {
                "ritual_id": rite.pk,
                "components": [item.pk],
                "kwargs": {"thread_id": Thread.objects.get().pk, "amount": 500},
            },
            format="json",
        )

        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertIn("This thread cannot grow", refused.json()["detail"])
        flush_cache()
        amber_left = ItemInstance.objects.filter(pk=item.pk).exists()
        anima_left = CharacterAnima.objects.get(pk=anima.pk).current
        self.assertEqual((self.pending(), amber_left, anima_left), (False, True, 10))

    def test_a_second_thread_on_the_same_thing_is_refused_in_words(self) -> None:
        """Regression for #5827."""
        WeavingCeremonyFactory()
        line = f"thread weave resonance=Embers trait={self.trait_pk}"
        self.typed(self.ysmay, f"ritual {WEAVING}")
        self.typed(self.ysmay, line)
        self.typed(self.ysmay, f"ritual {WEAVING}")

        self.assertIn(TAKEN, self.typed(self.ysmay, line))
        self.assertEqual(self.threads(), 1)


class TheAnimaRitualRoll(ThreadsAndRitualsCase):
    """Regression for #5827."""

    def test_the_chosen_specialization_counts_in_the_roll(self) -> None:
        """Regression for #5827."""
        ensure_level_ladder()
        self.seed_social_engagement()
        _celestial, primal, abyssal = ensure_conversion_pairs()
        hollow = ResonanceFactory(name="Hollow", affinity=primal)
        ruin = ResonanceFactory(name="Ruin", affinity=abyssal)
        success = ensure_canonical_check_outcome("Success")
        AnimaRitualResonanceAwardFactory(outcome_tier=success, amount=6)
        AnimaRitualBudgetAward.objects.create(outcome_tier=success, budget=60)
        SoulfrayConfigFactory(ritual_severity_cost_per_point=1)
        sheet = self.ysmay.sheet_data
        CharacterAnimaFactory(character=sheet, current=2, maximum=10)
        for held in (hollow, ruin):
            CharacterResonanceFactory(character_sheet=sheet, resonance=held)
        ritual = RitualFactory(
            execution_kind=RitualExecutionKind.SCENE_ACTION,
            service_function_path="",
            flow=None,
            author_account=self.account_of(self.ysmay),
            known_by=sheet,
            hedge_accessible=True,
        )
        RitualCheckConfigFactory(
            ritual=ritual,
            primal_resonance=hollow,
            outward_resonance=ruin,
            check_type=CheckTypeFactory(),
            target_difficulty_level=2,
        )
        specialization = SpecializationFactory(name="Night singing")
        PointConversionRangeFactory()
        CharacterSpecializationValueFactory(
            character=sheet, specialization=specialization, value=20
        )
        picked = self.api_as(self.ysmay).patch(
            f"{RITUALS_URL}{ritual.pk}/",
            {"check_config": {"specialization_id": specialization.pk}},
            format="json",
        )
        self.assertEqual(picked.status_code, 200, picked.content)
        rolled: list[Any] = []
        roll = check_services.perform_check_with_modifiers

        def keep(*args: Any, **kwargs: Any) -> Any:
            rolled.append(roll(*args, **kwargs))
            return rolled[-1]

        self.typed(self.ysmay, "ritual anima Corvin")
        with patch.object(check_services, "perform_check_with_modifiers", keep):
            with force_check_outcome(success):
                self.typed(self.corvin, "accept")

        self.assertGreater(rolled[0].specialization_points, 0)


class TheRitualsPage(ThreadsAndRitualsCase):
    """Regression for #5827."""

    def test_the_answer_carries_the_line_telnet_prints(self) -> None:
        """Regression for #5827."""
        rite = WeavingCeremonyFactory()

        response = self.api_as(self.ysmay).post(
            f"{PERFORM_URL}?character_sheet={self.ysmay_pk}",
            {"ritual_id": rite.pk, "kwargs": {}},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json().get("message"), f"You begin {WEAVING}.")


class _Registration(ThreadsAndRitualsCase):
    """Ysmay has invited Corvin to the registration; Wren looks on."""

    def setUp(self) -> None:
        super().setUp()
        ensure_durance_registration_ritual()
        OrganizationFactory(name="Shroudwatch Academy")

    def invite(self, *others: Any) -> int:
        ritual = Ritual.objects.get(name=REGISTRATION)
        response = self.api_as(self.ysmay).post(
            SESSIONS_URL,
            {
                "ritual_id": ritual.pk,
                "invitee_persona_ids": [
                    invited.sheet_data.primary_persona.pk for invited in (self.corvin, *others)
                ],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def accept(self, session: int, testament: str = TESTAMENT) -> Any:
        return self.api_as(self.corvin).post(
            f"{SESSIONS_URL}{session}/accept/",
            {"participant_kwargs": {"testament": testament}, "references": []},
            format="json",
        )

    def fire(self, session: int) -> Any:
        with self.captureOnCommitCallbacks(execute=True):
            return self.api_as(self.ysmay).post(f"{SESSIONS_URL}{session}/fire/", format="json")

    def let_run_out(self, session: int) -> None:
        row = RitualSession.objects.get(pk=session)
        row.expires_at = timezone.now() - timedelta(days=3)
        row.save()


class AnInvitationThatRanOut(_Registration):
    """Regression for #5827."""

    def test_it_cannot_be_accepted_on_the_web(self) -> None:
        """Regression for #5827."""
        session = self.invite()
        self.let_run_out(session)

        refused = self.accept(session)

        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json()["detail"], RAN_OUT)

    def test_it_cannot_be_joined_on_telnet(self) -> None:
        """Regression for #5827."""
        session = self.invite()
        self.let_run_out(session)

        self.assertIn(RAN_OUT, self.typed(self.corvin, f"ritual join {session}"))

    def test_it_cannot_be_fired(self) -> None:
        """Regression for #5827."""
        session = self.invite()
        self.assertEqual(self.accept(session).status_code, 200)
        self.let_run_out(session)

        refused = self.fire(session)

        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json()["detail"], RAN_OUT)
        self.assertIsNone(self.corvin.sheet_data.durance_entered_at)

    def test_neither_list_shows_it(self) -> None:
        """Regression for #5827."""
        session = self.invite()
        self.let_run_out(session)

        listed = self.api_as(self.corvin).get(SESSIONS_URL)

        self.assertEqual(listed.json(), [])
        told = self.typed(self.corvin, "ritual sessions")
        self.assertIn("You have no pending ritual sessions.", told)


class TheRegistration(_Registration):
    """Regression for #5827."""

    def joined(self) -> int:
        session = self.invite()
        self.assertEqual(self.accept(session).status_code, 200)
        return session

    def test_the_room_lists_the_rites_of_the_character_in_it(self) -> None:
        """Both who lead and who are invited read the one rite; an onlooker reads none.

        Nor does anyone read whether a character who is not theirs is in it.
        """
        session = self.invite()
        for reader, character, listed in (
            (self.ysmay, self.ysmay, [session]),
            (self.corvin, self.corvin, [session]),
            (self.wren, self.wren, []),
            (self.corvin, self.ysmay, []),
        ):
            with self.subTest(reader=reader.key, character=character.key):
                rows = self.api_as(reader).get(SESSIONS_URL, {"character": character.pk}).json()
                self.assertEqual([row["id"] for row in rows], listed)

    def test_a_rite_she_declined_leaves_her_list(self) -> None:
        session = self.invite(self.wren)
        declined = self.api_as(self.wren).post(f"{SESSIONS_URL}{session}/decline/")
        self.assertEqual(declined.status_code, 200)

        for character, listed in ((self.wren, []), (self.corvin, [session])):
            with self.subTest(character.key):
                rows = self.api_as(character).get(SESSIONS_URL, {"character": character.pk}).json()
                self.assertEqual([row["id"] for row in rows], listed)

    def test_a_fired_session_is_named_by_its_ritual(self) -> None:
        """Regression for #5827."""
        session = self.joined()

        told = self.typed(self.ysmay, f"ritual fire {session}")

        self.assertIn(f"{REGISTRATION} is complete.", told)
        self.assertNotIn("None", told)

    def test_the_room_reads_no_code_word(self) -> None:
        """Regression for #5827."""
        session = self.joined()
        self.watch(self.wren)

        self.assertEqual(self.fire(session).status_code, 200)

        self.assertNotIn("durance_antiphon", self.said(self.wren))

    def test_a_second_registration_says_so(self) -> None:
        """Regression for #5827."""
        self.assertEqual(self.fire(self.joined()).status_code, 200)

        refused = self.fire(self.joined())

        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json()["detail"], ALREADY_REGISTERED)

    def test_the_room_hears_the_testament(self) -> None:
        """Regression for #5827."""
        session = self.joined()
        self.watch(self.wren)
        self.connect_telnet(self.wren)

        self.assertEqual(self.fire(session).status_code, 200)

        self.assertShownRow(self.wren, TESTAMENT)
        self.assertTold(self.wren, f"{self.corvin.key}: {TESTAMENT}")

    def test_no_testament_says_only_the_name(self) -> None:
        """Regression for #6262. The private Glimpse and life answers stay private."""
        sheet = self.corvin.sheet_data
        sheet.aura.glimpse_story = "The river spoke and I drowned my brother."
        sheet.aura.save()
        sheet.origin_slots.create(beat=LifeBeatFactory(), value="Nobody knows I was there.")
        session = self.invite()
        self.assertEqual(self.accept(session, testament="").status_code, 200)
        self.watch(self.wren)

        self.assertEqual(self.fire(session).status_code, 200)

        posed = Interaction.objects.get(persona=sheet.primary_persona)
        self.assertEqual(posed.content, f"I am {self.corvin.key}.")
        self.assertShownRow(self.wren, posed.content)

    def test_the_invited_is_asked_for_a_testament(self) -> None:
        """Regression for #6264."""
        self.assertEqual(self.asked_of(self.corvin, self.invite()), ["testament"])

    def test_a_testament_typed_on_telnet_is_heard(self) -> None:
        """Regression for #6264."""
        session = self.invite()
        self.typed(self.corvin, f"ritual join {session} testament={TESTAMENT}")
        self.watch(self.wren)

        self.assertEqual(self.fire(session).status_code, 200)

        self.assertShownRow(self.wren, TESTAMENT)

    def test_a_testament_is_heard_where_no_scene_runs(self) -> None:
        """Regression for #6264."""
        scene = Scene.objects.get(pk=self.scene_pk)
        scene.is_active = False
        scene.save()
        invalidate_active_scene_cache(self.room)
        session = self.joined()
        self.watch(self.wren)
        self.connect_telnet(self.wren)

        self.assertEqual(self.fire(session).status_code, 200)

        self.assertShownRow(self.wren, TESTAMENT)
        self.assertTold(self.wren, f"{self.corvin.key}: {TESTAMENT}")


class TheDurance(ThreadsAndRitualsCase):
    """Regression for #5827."""

    def test_the_room_hears_the_testament(self) -> None:
        """Regression for #5827."""
        rite = RitualOfTheDuranceFactory()
        character_class = CharacterClassFactory()
        path = PathFactory(stage=PathStage.PROSPECT)
        for character, level in ((self.ysmay, 10), (self.corvin, 1)):
            CharacterClassLevelFactory(
                character=character.sheet_data,
                character_class=character_class,
                level=level,
                is_primary=True,
            )
            CharacterPathHistory.objects.create(character=character.sheet_data, path=path)
        ClassLevelUnlock.objects.create(character_class=character_class, target_level=2)
        CharacterUnlock.objects.create(
            character=self.corvin.sheet_data, character_class=character_class, target_level=2
        )
        drafted = self.api_as(self.ysmay).post(
            SESSIONS_URL,
            {
                "ritual_id": rite.pk,
                "invitee_persona_ids": [self.corvin.sheet_data.primary_persona.pk],
            },
            format="json",
        )
        self.assertEqual(drafted.status_code, 201, drafted.content)
        session = drafted.json()["id"]
        self.assertEqual(self.asked_of(self.corvin, session), ["testament"])
        accepted = self.api_as(self.corvin).post(
            f"{SESSIONS_URL}{session}/accept/",
            {"participant_kwargs": {"testament": TESTAMENT}, "references": []},
            format="json",
        )
        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.watch(self.wren)
        self.connect_telnet(self.wren)

        with (
            patch(
                "world.progression.services.spends.check_requirements_for_unlock",
                return_value=(True, []),
            ),
            self.captureOnCommitCallbacks(execute=True),
        ):
            fired = self.api_as(self.ysmay).post(f"{SESSIONS_URL}{session}/fire/", format="json")

        self.assertEqual(fired.status_code, 200, fired.content)
        self.assertTrue(ClassLevelAdvancement.objects.exists())
        self.assertShownRow(self.wren, TESTAMENT)
        self.assertTold(self.wren, f"{self.corvin.key}: {TESTAMENT}")
