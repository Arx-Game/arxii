"""Journeys for a caster who works magic in secret and is named by no later line (#5659).

Brenna casts in a style that is hard to notice. Ilse, watching in the Yard, sees who cast.
Cassian, who fights beside Brenna, and Dara, who watches, do not. The line of the cast itself
has kept Brenna's name from them since #2710. These journeys follow what comes after it: the
bonus her vow adds, the magic she pushes into a clash, the ward she lays on Cassian and the
guard that answers a blow for him.

The rule is the owner's (2026-12-22): vow bonuses, a push in a clash, and wards and guards
name a hidden caster, or the bearer of her hidden ward, only to those who noticed her cast.
Brenna always reads her own lines, and an open cast reads as it always has.

The dice of noticing are the one thing scripted: Ilse sees the caster, Dara sees that magic was
worked but not by whom, and Cassian sees only what happened. The script also counts the rolls,
because who noticed is rolled once for each cast, and a ward that goes off rounds later uses
that same answer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from django.test import override_settings, tag

from actions.constants import ActionBackend
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from evennia_extensions.factories import AccountFactory
from integration_tests.test_reactive_moment_narration_journeys import BRUTE, _TheYardWatched
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome, make_check_result
from world.combat.constants import ActionCategory, ClashActionSlot, CombatManeuver
from world.combat.factories import ClashConfigFactory, ClashFactory
from world.combat.interpose_content import ensure_interpose_content
from world.combat.models import CombatRoundAction
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import ConditionTemplateFactory, DamageTypeFactory
from world.covenants.constants import CovenantType
from world.covenants.factories import (
    CovenantFactory,
    CovenantRoleFactory,
    VowSituationalPerkFactory,
    engage_vow_with_thread,
)
from world.covenants.perks.constants import PerkBeneficiary, PerkEffectKind
from world.fatigue.constants import EffortLevel
from world.magic.constants import DETECT_CAST_CHECK_NAME, TechniqueReach
from world.magic.effect_palette_content import REFLECT_TECHNIQUE_NAME, ensure_reflect_content
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
)
from world.magic.models import Technique, TechniqueStyle
from world.magic.models.anima import CharacterAnima

# Imported here, not first inside a test. The module copies the check function when it is
# imported, so a first import while another test has that function patched keeps the mock.
from world.magic.services import cast_observation
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import SceneGMParticipationFactory, SceneParticipationFactory
from world.traits.models import CheckOutcome

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from world.combat.models import Clash
    from world.conditions.models import ConditionTemplate

INTERACTIONS = "/api/interactions/"
ENCOUNTER = "/api/combat/{pk}/"
CAST = "/api/action-requests/cast/"
#: A roll that names the caster, one that sees magic but not whose, and one that sees neither.
SEES_THE_CASTER = 3
SEES_MAGIC = 1
SEES_NOTHING = 0
VAGUE = "Something is being worked here"
TURNED_ASIDE = "The blow turns aside"
POWER_LINE = "Nightfall Oath: Brenna's vow feeds the working."
ROLL_LINE = "Steady Oath: Brenna's vow steadies her hand."


class _TheHiddenCaster(_TheYardWatched):
    """The Yard with Ilse watching too, and Brenna's techniques cast in a hidden style."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        CheckTypeFactory(name=DETECT_CAST_CHECK_NAME)
        self.ilse = self.make_player("Ilse", room=self.yard)
        self.watch(self.ilse)
        for reader in (self.brenna, self.cassian, self.dara, self.ilse):
            self.connect_telnet(reader)
        self.style = TechniqueStyleFactory(name="Subtle", cast_concealment=5)
        self.gift = GiftFactory(name="Umbramancy", style=self.style)
        self.whisper = self.hidden_technique("Whispered Knife")
        self.rolled_to_notice: list[str] = []
        noticing = patch.object(
            cast_observation,
            "perform_check_with_modifiers",
            autospec=True,
            side_effect=self._notices,
        )
        noticing.start()
        self.addCleanup(noticing.stop)

    def _notices(self, observer: ObjectDB, *_args: object, **_kwargs: object):
        self.rolled_to_notice.append(observer.key)
        seen = {"Ilse": SEES_THE_CASTER, "Dara": SEES_MAGIC}
        return make_check_result(seen.get(observer.key, SEES_NOTHING))

    def hidden_technique(self, name: str) -> Technique:
        """A technique Brenna knows, worked from afar in her hidden style."""
        technique = TechniqueFactory(
            name=name,
            gift=self.gift,
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            reach=TechniqueReach.ANY,
            action_category=ActionCategory.SOCIAL,
            action_template=ActionTemplateFactory(check_type=self.technique_check_type),
            clash_capable=True,
        )
        CharacterTechniqueFactory(character=self.brenna.sheet_data, technique=technique)
        return technique

    def keep_no_log(self) -> None:
        """The fight's scene is ephemeral, in an unlisted room: nothing in it is stored."""
        profile = self.yard.room_profile
        profile.is_public = False
        profile.save(update_fields=["is_public"])
        scene = self.encounter.scene
        scene.privacy_mode = ScenePrivacyMode.EPHEMERAL
        scene.save(update_fields=["privacy_mode"])
        for player in (self.brenna, self.ilse, self.cassian, self.dara):
            SceneParticipationFactory(scene=scene, account=self.account_of(player))

    def cast_openly(self) -> None:
        """Staff's edit of the style: it is no longer hard to notice."""
        style = TechniqueStyle.objects.get(pk=self.style.pk)
        style.cast_concealment = 0
        style.save(update_fields=["cast_concealment"])

    # -- who read what ----------------------------------------------------------

    def scene_log(self, reader: ObjectDB) -> list[str]:
        """The fight's scene log as ``reader``'s own player loads it on the web."""
        response = self.api(self.account_of(reader)).get(
            INTERACTIONS, {"scene": self.encounter.scene_id, "page_size": 200}
        )
        self.assertEqual(response.status_code, 200, response.content)
        return [row["content"] for row in response.json()["results"]]

    def assertReads(self, reader: ObjectDB, line: str) -> None:  # noqa: N802
        """``reader`` is told ``line`` live on the web and on telnet, and finds it in the log."""
        self.assertShownRow(reader, line)
        self.assertTold(reader, line)
        self.assertTrue(any(line in row for row in self.scene_log(reader)), line)

    def assertNeverReads(self, reader: ObjectDB, *needles: str) -> None:  # noqa: N802
        """No line ``reader`` gets, live or in the log, holds one of ``needles``.

        "Brenna holds back." is left out: it tells of a round in which she did nothing.
        """
        lines = [
            *self.mailbox(reader).rows,
            *self.said(reader).splitlines(),
            *self.scene_log(reader),
        ]
        lines = [line.replace("Brenna holds back.", "") for line in lines]
        for needle in needles:
            found = [line for line in lines if needle in line]
            self.assertFalse(found, f"{reader.key} read {needle!r}")

    def swear_her_vow(self) -> None:
        """Brenna's vow adds power to her cast and a bonus to a roll that reads her vow."""
        role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)
        engage_vow_with_thread(
            self.brenna.sheet_data,
            role,
            covenant=CovenantFactory(covenant_type=CovenantType.DURANCE),
            thread_level=30,
        )
        for name, kind, line in (
            ("Nightfall Oath", PerkEffectKind.POWER_BONUS, "{holder}'s vow feeds the working."),
            ("Steady Oath", PerkEffectKind.CHECK_BONUS, "{holder}'s vow steadies her hand."),
        ):
            VowSituationalPerkFactory(
                name=name,
                covenant_role=role,
                beneficiary=PerkBeneficiary.SELF,
                effect_kind=kind,
                magnitude_tenths=10,
                announce_template=line,
            )

    def empty_brennas_anima(self) -> None:
        pool = CharacterAnima.objects.get(character=self.brenna.sheet_data)
        pool.current = 0
        pool.save(update_fields=["current"])

    def assertRolledOnce(self) -> None:  # noqa: N802
        """Each of the three who might have noticed rolled one time."""
        self.assertEqual(sorted(self.rolled_to_notice), ["Cassian", "Dara", "Ilse"])

    def play_the_round(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            self._round()


@override_settings(SEED_SAMPLE_CONTENT=True)
class AVowBonusOnAHiddenCast(_TheHiddenCaster):
    """Brenna's vow adds power whenever she casts."""

    def setUp(self) -> None:
        super().setUp()
        self.swear_her_vow()

    @tag("regression")
    def test_in_a_fight_only_those_who_noticed_the_cast_read_it(self) -> None:
        """Regression for #5659."""
        self._brenna_declares(self.whisper)
        self.play_the_round()

        for reader in (self.brenna, self.ilse):
            self.assertReads(reader, POWER_LINE)
        for reader in (self.cassian, self.dara):
            self.assertNeverReads(reader, "Brenna", "Nightfall Oath")
        self.assertRolledOnce()

    @tag("regression")
    def test_a_covenant_mates_vow_that_helps_her_keeps_her_name_too(self) -> None:
        """Regression for #5659. The vow is Cassian's, and its line says whom it helps."""
        role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)
        engage_vow_with_thread(
            self.cassian.sheet_data,
            role,
            covenant=self.brenna.covenant_roles.active_memberships[0].covenant,
            thread_level=30,
        )
        VowSituationalPerkFactory(
            name="Lantern Oath",
            covenant_role=role,
            beneficiary=PerkBeneficiary.COVENANT_ALLIES,
            effect_kind=PerkEffectKind.POWER_BONUS,
            magnitude_tenths=10,
            announce_template="{holder}'s vow lends {subject} its light.",
        )

        self._brenna_declares(self.whisper)
        self.play_the_round()

        for reader in (self.brenna, self.ilse):
            self.assertReads(reader, "Lantern Oath: Cassian's vow lends Brenna its light.")
        for reader in (self.cassian, self.dara):
            self.assertNeverReads(reader, "Brenna", "Lantern Oath")
        self.assertRolledOnce()

    def test_an_open_cast_in_a_fight_reads_to_everyone(self) -> None:
        self.cast_openly()

        self._brenna_declares(self.whisper)
        self.play_the_round()

        for reader in (self.brenna, self.ilse, self.cassian, self.dara):
            self.assertReads(reader, POWER_LINE)
        self.assertEqual(self.rolled_to_notice, [])

    def _cast_in_the_scene(self, *, openly: bool) -> None:
        """Brenna casts at Dara outside her turn, from the web's cast panel."""
        TechniqueAppliedConditionFactory(
            technique=self.whisper, target_kind="ally", minimum_success_level=1
        )
        with (
            force_every_check_outcome(CheckOutcome.objects.get(name="Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.api(self.account_of(self.brenna)).post(
                CAST,
                {
                    "scene": self.encounter.scene_id,
                    "initiator_persona": self.brenna.sheet_data.primary_persona.pk,
                    "technique_id": self.whisper.pk,
                    "target_persona": self.dara.sheet_data.primary_persona.pk,
                    "cast_openly": openly,
                },
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.content)

    def test_a_cast_she_chooses_to_make_openly_reads_to_everyone(self) -> None:
        self._cast_in_the_scene(openly=True)

        for reader in (self.brenna, self.ilse, self.cassian, self.dara):
            self.assertReads(reader, POWER_LINE)
        self.assertEqual(self.rolled_to_notice, [])

    @tag("regression")
    def test_in_a_scene_only_those_who_noticed_the_cast_read_it(self) -> None:
        """Regression for #5659."""
        self._cast_in_the_scene(openly=False)

        for reader in (self.brenna, self.ilse):
            self.assertReads(reader, POWER_LINE)
        for reader in (self.cassian, self.dara):
            self.assertNeverReads(reader, "Brenna", "Nightfall Oath")
        self.assertRolledOnce()


@override_settings(SEED_SAMPLE_CONTENT=True)
class AHiddenPushInAClash(_TheHiddenCaster):
    """Brenna pushes magic into a clash with the brute."""

    def setUp(self) -> None:
        super().setUp()
        ClashConfigFactory()
        self.clash: Clash = ClashFactory(
            encounter=self.encounter, npc_opponent=self.brute, pc_win_threshold=90
        )

    def push(self) -> None:
        declared = dispatch_player_action(
            self.brenna,
            ActionRef(
                backend=ActionBackend.COMBAT,
                clash_id=self.clash.pk,
                clash_action_slot=ClashActionSlot.FOCUSED.value,
            ),
            {"technique_id": self.whisper.pk},
        )
        self.assertTrue(declared.deferred, declared)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            self.play_the_round()

    def contributors(self, reader: ObjectDB) -> list[tuple[str, bool]]:
        """The clash panel as ``reader``'s player sees it: each name, and whether the row
        points at a fighter."""
        return self.contributors_for(self.account_of(reader))

    def contributors_for(self, account: AccountDB) -> list[tuple[str, bool]]:
        response = self.api(account).get(ENCOUNTER.format(pk=self.encounter.pk))
        self.assertEqual(response.status_code, 200, response.content)
        (clash,) = response.json()["clashes"]
        return [
            (row["character_name"], row["participant_id"] is not None)
            for row in clash["contributors"]
        ]

    @tag("regression")
    def test_only_those_who_noticed_read_whose_magic_it_is(self) -> None:
        """Regression for #5659."""
        self.swear_her_vow()
        self.push()

        for reader in (self.brenna, self.ilse):
            self.assertReads(reader, POWER_LINE)
            self.assertReads(reader, ROLL_LINE)
            self.assertShownRow(reader, "Whispered Knife")
            self.assertTrue(any("Whispered Knife" in row for row in self.scene_log(reader)))
            self.assertEqual(self.contributors(reader), [("Brenna", True)])
        for reader in (self.cassian, self.dara):
            self.assertNeverReads(reader, "Brenna", "Whispered Knife", "Oath")
            self.assertEqual(self.contributors(reader), [("Someone", False)])
        self.assertRolledOnce()

    def test_a_push_with_no_log_kept_is_named_to_her_alone(self) -> None:
        """Nothing records who noticed, so the panel tells no other player. The GM and staff see."""
        self.keep_no_log()

        self.push()

        self.assertEqual(self.contributors(self.brenna), [("Brenna", True)])
        for reader in (self.ilse, self.cassian, self.dara):
            self.assertEqual(self.contributors(reader), [("Someone", False)])
        scene_gm = AccountFactory()
        SceneGMParticipationFactory(scene=self.encounter.scene, account=scene_gm)
        for account in (scene_gm, AccountFactory(is_staff=True)):
            self.assertEqual(self.contributors_for(account), [("Brenna", True)])

    def test_an_open_push_reads_to_everyone(self) -> None:
        self.cast_openly()

        self.push()

        for reader in (self.brenna, self.ilse, self.cassian, self.dara):
            self.assertShownRow(reader, "Whispered Knife")
            self.assertEqual(self.contributors(reader), [("Brenna", True)])


@override_settings(SEED_SAMPLE_CONTENT=True)
class AHiddenWardGoesOff(_TheHiddenCaster):
    """Brenna lays a ward on Cassian in secret, and rounds later it goes off."""

    def setUp(self) -> None:
        super().setUp()
        # Only a bearer with an anima pool is asked what her wards cost each round.
        CharacterAnimaFactory(character=self.cassian.sheet_data, current=10, maximum=10)
        self.brenna_seat.dodge_into_soulfray = False
        self.brenna_seat.save(update_fields=["dodge_into_soulfray"])

    def lay(self, *, with_her_soul: bool = False, **ward: object) -> ConditionTemplate:
        """Brenna casts the ward on Cassian in the first round.

        ``with_her_soul`` is her answer to the Soulfray check-in: keep it up past her anima.
        """
        template = ConditionTemplateFactory(name="Thorn Ward", **ward)
        TechniqueAppliedConditionFactory(
            technique=self.whisper, condition=template, target_kind="ally"
        )
        declared = dispatch_player_action(
            self.brenna,
            ActionRef(
                backend=ActionBackend.COMBAT, technique_id=self.whisper.pk, action_slot="focused"
            ),
            {
                "effort_level": EffortLevel.MEDIUM,
                "focused_ally_target_id": self.cassian_seat.pk,
                "confirm_soulfray_risk": with_her_soul,
            },
        )
        self.assertTrue(declared.deferred, declared)
        self.play_the_round()
        self.assertTrue(self._has(self.cassian, template))
        self._next_round()
        return template

    @tag("regression")
    def test_a_ward_that_strikes_back_names_its_bearer_only_to_those_who_noticed(self) -> None:
        """Regression for #5659."""
        self.lay(
            retaliation_damage=5,
            retaliation_damage_type=DamageTypeFactory(name="Thorn"),
            retaliation_narration="Thorns lash from {bearer} at {attacker}, as {source} willed.",
        )
        self.play_the_round()

        line = f"Thorns lash from Cassian at {BRUTE}, as Brenna willed."
        for reader in (self.brenna, self.ilse):
            self.assertReads(reader, line)
        # Cassian is told his ward struck, in the plain words that name nobody else.
        self.assertReads(self.cassian, f"Cassian's Thorn Ward strikes {BRUTE} back.")
        self.assertNeverReads(self.cassian, "Brenna")
        self.assertNeverReads(self.dara, "Brenna", "Thorn")
        self.assertRolledOnce()

    @tag("regression")
    def test_a_ward_that_lapses_names_its_bearer_only_to_those_who_noticed(self) -> None:
        """Regression for #5659."""
        self.lay(upkeep_anima_per_round=2)
        self.empty_brennas_anima()
        self.play_the_round()

        for reader in (self.brenna, self.ilse):
            self.assertReads(reader, "The Thorn Ward over Cassian gutters out.")
        self.assertReads(self.brenna, "You cannot sustain Thorn Ward on Cassian; it lapses.")
        self.assertReads(self.cassian, "The Thorn Ward over you lapses.")
        self.assertNeverReads(self.cassian, "Brenna")
        self.assertNeverReads(self.dara, "Brenna", "Thorn Ward")
        self.assertRolledOnce()

    @tag("regression")
    def test_a_ward_that_cannot_be_paid_names_its_bearer_only_to_those_who_noticed(self) -> None:
        """Regression for #5659."""
        self.lay(
            retaliation_damage=5,
            retaliation_damage_type=DamageTypeFactory(name="Thorn"),
            reactive_anima_cost=2,
        )
        self.empty_brennas_anima()
        self.play_the_round()

        for reader in (self.brenna, self.ilse):
            self.assertReads(reader, "The Thorn Ward over Cassian flickers and fails.")
        self.assertReads(self.cassian, "The Thorn Ward over you does not block the blow.")
        self.assertNeverReads(self.cassian, "Brenna")
        self.assertNeverReads(self.dara, "Brenna", "Thorn Ward")

    @tag("regression")
    def test_a_ward_kept_up_with_her_soul_names_her_only_to_those_who_noticed(self) -> None:
        """Regression for #5659. The others saw nothing happen, so they are told nothing."""
        self.lay(with_her_soul=True, upkeep_anima_per_round=2)
        self.empty_brennas_anima()
        self.play_the_round()

        for reader in (self.brenna, self.ilse):
            self.assertReads(reader, "Brenna bleeds soul to keep the ward on Cassian.")
        for reader in (self.cassian, self.dara):
            self.assertNeverReads(reader, "Brenna")
        self.assertRolledOnce()

    def test_an_open_ward_reads_to_everyone(self) -> None:
        self.cast_openly()
        self.lay(upkeep_anima_per_round=2)
        self.empty_brennas_anima()
        self.play_the_round()

        for reader in (self.brenna, self.ilse, self.cassian, self.dara):
            self.assertReads(reader, "The Thorn Ward over Cassian gutters out.")
        self.assertReads(self.cassian, "Brenna's Thorn Ward over you lapses.")

    def test_a_ward_with_no_log_kept_is_told_to_her_alone(self) -> None:
        """Nothing records who noticed, so nobody else is told whose ward it was."""
        self.keep_no_log()
        self.lay(upkeep_anima_per_round=2)
        self.empty_brennas_anima()
        self.play_the_round()

        self.assertShownRow(self.brenna, "The Thorn Ward over Cassian gutters out.")
        for reader in (self.ilse, self.dara):
            self.assertNotShownRow(reader, "gutters out")

    @tag("regression")
    def test_a_passive_ward_is_told_to_her_alone(self) -> None:
        """Regression for #5659. No cast laid it, so nobody could have noticed one."""
        thorns = ConditionTemplateFactory(
            name="Thorn Ward",
            retaliation_damage=5,
            retaliation_damage_type=DamageTypeFactory(name="Thorn"),
            retaliation_narration="Thorns lash from {bearer} at {attacker}, as {source} willed.",
        )
        TechniqueAppliedConditionFactory(
            technique=self.whisper, condition=thorns, target_kind="ally"
        )
        CombatRoundAction.objects.create(
            participant=self.brenna_seat,
            round_number=self.encounter.round_number,
            social_passive=self.whisper,
            is_ready=True,
        )
        self.play_the_round()
        self._next_round()
        self.play_the_round()

        line = f"Thorns lash from Cassian at {BRUTE}, as Brenna willed."
        self.assertReads(self.brenna, line)
        self.assertReads(self.cassian, f"Cassian's Thorn Ward strikes {BRUTE} back.")
        self.assertNeverReads(self.cassian, "Brenna")
        for reader in (self.ilse, self.dara):
            self.assertNeverReads(reader, "Brenna", "Thorn")
        self.assertEqual(self.rolled_to_notice, [])

    def test_someone_who_noticed_and_left_is_not_told_of_a_later_round(self) -> None:
        self.lay(upkeep_anima_per_round=2)
        self.ilse.location = self.make_room("The Lane")
        self.empty_brennas_anima()
        self.play_the_round()

        self.assertReads(self.brenna, "The Thorn Ward over Cassian gutters out.")
        self.assertNotShownRow(self.ilse, "gutters out")
        self.assertNotTold(self.ilse, "gutters out")


@override_settings(SEED_SAMPLE_CONTENT=True)
class AHiddenGuardAnswersABlow(_TheHiddenCaster):
    """Brenna guards Cassian with a mirror ward, and the brute swings at him."""

    def setUp(self) -> None:
        super().setUp()
        ensure_interpose_content()
        ensure_reflect_content()
        mirror = Technique.objects.get(name=REFLECT_TECHNIQUE_NAME)
        mirror.gift = self.gift
        mirror.reach = TechniqueReach.ANY
        mirror.save()
        CharacterTechniqueFactory(character=self.brenna.sheet_data, technique=mirror)
        self.mirror = mirror

    def guard(self, *, success_level: int = 2, **destination: object) -> None:
        CombatRoundAction.objects.create(
            participant=self.brenna_seat,
            round_number=self.encounter.round_number,
            maneuver=CombatManeuver.INTERPOSE,
            focused_ally_target=self.cassian_seat,
            focused_action=self.mirror,
            is_ready=True,
            **destination,
        )
        with patch(
            "world.combat.services.perform_check",
            side_effect=lambda *_a, **_k: make_check_result(success_level),
        ):
            self.play_the_round()

    @tag("regression")
    def test_a_blow_turned_aside_names_the_guardian_only_to_those_who_noticed(self) -> None:
        """Regression for #5659."""
        self.guard()

        for reader in (self.brenna, self.ilse):
            self.assertReads(reader, "Brenna turns the blow aside.")
        for reader in (self.cassian, self.dara):
            self.assertReads(reader, TURNED_ASIDE)
            self.assertNeverReads(reader, "Brenna")
        self.assertRolledOnce()

    @tag("regression")
    def test_a_blow_hurled_back_names_the_guardian_only_to_those_who_noticed(self) -> None:
        """Regression for #5659."""
        self.guard(redirect_opponent_target=self.brute)

        for reader in (self.brenna, self.ilse):
            self.assertReads(
                reader, f"Brenna hurls the blow back \N{EM DASH} it slams into {BRUTE}!"
            )
        for reader in (self.cassian, self.dara):
            self.assertReads(reader, f"The blow turns back and slams into {BRUTE}")
            self.assertNeverReads(reader, "Brenna")
        self.assertRolledOnce()

    @tag("regression")
    def test_a_guard_she_cannot_pay_for_names_her_only_to_those_who_noticed(self) -> None:
        """Regression for #5659. The others saw nothing happen, so they are told nothing."""
        self.empty_brennas_anima()

        self.guard()

        for reader in (self.brenna, self.ilse):
            self.assertReads(
                reader, "Brenna reaches to shield Cassian, and the working fails to catch."
            )
        for reader in (self.cassian, self.dara):
            self.assertNeverReads(reader, "Brenna")
        # Dara reads once, from the cast itself, that magic was worked. The failed guard adds
        # nothing.
        self.assertEqual(len(self.shown_rows(self.dara, VAGUE)), 1)

    @tag("regression")
    def test_a_guard_paid_with_her_soul_names_her_only_to_those_who_noticed(self) -> None:
        """Regression for #5659."""
        self.empty_brennas_anima()

        self.guard(confirm_soulfray_risk=True)

        for reader in (self.brenna, self.ilse):
            self.assertReads(
                reader, "Brenna tears at their own soul to hold the line over Cassian!"
            )
        for reader in (self.cassian, self.dara):
            self.assertReads(reader, TURNED_ASIDE)
            self.assertNeverReads(reader, "Brenna")
        self.assertRolledOnce()

    def test_an_open_guard_reads_to_everyone(self) -> None:
        self.cast_openly()

        self.guard()

        for reader in (self.brenna, self.ilse, self.cassian, self.dara):
            self.assertReads(reader, "Brenna turns the blow aside.")
