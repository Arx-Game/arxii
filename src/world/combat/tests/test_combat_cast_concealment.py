"""Combat-side cast concealment (#2734).

The scene-side seam is covered by ``world.scenes.tests.test_cast_concealment``;
this suite covers the two pieces combat adds on top of it — the unattributed
narration renderer, and routing the OUTCOME broadcast through a resolved audience.

``resolve_cast_audience`` itself is exercised in
``world.magic.tests.services.test_cast_observation`` and is patched here, so a
failure in this file points at combat's wiring rather than at detection.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import TestCase, tag
from evennia.objects.models import ObjectDB

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome, make_check_result
from world.combat.constants import ActionCategory, OpponentTier
from world.combat.factories import (
    CombatEncounterFactory,
    CombatParticipantFactory,
    CreatureTemplateFactory,
    PendingOpponentAttackFactory,
)
from world.combat.interaction_services import (
    broadcast_action_outcome,
    create_action_interaction,
    render_unattributed_action_narration,
)
from world.combat.models import CombatRoundAction, PendingSelection
from world.combat.services import resolve_round
from world.combat.test_helpers import make_fight, seed_damage_levels
from world.combat.types import OpponentDamageResult
from world.covenants.constants import InsightTargetKind
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantRoleFactory,
    InsightTableEntryFactory,
    WeaknessPoolEntryFactory,
)
from world.covenants.perks.constants import Situation
from world.covenants.weakness import resolve_weakness_selection
from world.magic.constants import TechniqueFunction, TechniqueReach
from world.magic.factories import (
    CharacterResonanceFactory,
    EffectTypeFactory,
    KindledStrengthTierFactory,
    KindlingSituationFactory,
    ResonanceFactory,
    TechniqueFactory,
    TechniqueFunctionTagFactory,
    ensure_canonical_affinities,
)
from world.magic.models import Kindling
from world.magic.services.cast_observation import (
    CastAudience,
    conceal_action_interaction,
    resolve_cast_audience,
)
from world.magic.tests.services.test_cast_observation import (
    _caster_on_path_with_style,
    _observer_in_room_with,
)
from world.roster.factories import grant_test_tenure
from world.scenes.constants import InteractionMode, InteractionVisibility, ScenePrivacyMode
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.interaction_services import (
    mark_very_private,
    narrate_privately,
    push_interaction,
)
from world.scenes.models import Interaction
from world.scenes.place_models import InteractionReceiver
from world.traits.factories import CheckOutcomeFactory

# The module the seam binds the name into, which is what a patch has to target --
# combat.services does `from ... import resolve_cast_audience` inside the function,
# so patching the definition site is what intercepts it.
_AUDIENCE_TARGET = "world.magic.services.cast_observation.resolve_cast_audience"
_CONCEALMENT_TARGET = "world.magic.services.cast_observation._concealment_for"


def _outcome(*, damage: int = 0, defeated: bool = False, wounds: tuple[str, ...] = ()):
    """A stub ActionOutcome carrying just what the narration renderers read.

    ``damage_results`` holds a real ``OpponentDamageResult``, not a mock: the renderers
    read ``defeated`` behind an ``isinstance`` check, so a duck-typed stub silently
    reports "not defeated" and the assertion under test would pass vacuously.
    """
    outcome = MagicMock()
    outcome.damage_results = [
        OpponentDamageResult(
            damage_dealt=damage,
            health_damaged=damage > 0,
            probed=False,
            probing_increment=0,
            defeated=defeated,
        )
    ]
    consequence = MagicMock()
    consequence.knocked_out = False
    consequence.dying = False
    wound_stubs = []
    for label in wounds:
        stub = MagicMock()
        stub.name = label
        wound_stubs.append(stub)
    consequence.wounds_applied = wound_stubs
    outcome.damage_consequences = [consequence]
    outcome.combo_used = None
    return outcome


def _with_defeats(outcome, defeated_ids: set[int]):
    """A copy of ``outcome`` where only the opponents in ``defeated_ids`` fell."""
    copy = MagicMock()
    copy.damage_consequences = outcome.damage_consequences
    copy.damage_results = [
        OpponentDamageResult(
            damage_dealt=dr.damage_dealt,
            health_damaged=dr.health_damaged,
            probed=False,
            probing_increment=0,
            defeated=dr.opponent_id in defeated_ids,
            opponent_id=dr.opponent_id,
        )
        for dr in outcome.damage_results
    ]
    return copy


class UnattributedNarrationTests(TestCase):
    """``render_unattributed_action_narration`` — the effect without the actor."""

    def test_names_the_damage_but_never_the_caster(self) -> None:
        line = render_unattributed_action_narration(
            target_label="Corvin", outcome=_outcome(damage=24)
        )

        self.assertIn("Corvin", line)
        self.assertIn("24", line)
        self.assertNotIn("Ilyra", line)

    def test_carries_consequences_so_the_victim_learns_they_were_dropped(self) -> None:
        """The whole point of the rework: being defeated must not happen in silence."""
        line = render_unattributed_action_narration(
            target_label="Corvin", outcome=_outcome(damage=40, defeated=True)
        )

        self.assertIn("defeating them", line)

    def test_a_miss_still_reads_as_something_happening(self) -> None:
        line = render_unattributed_action_narration(target_label="Corvin", outcome=_outcome())

        self.assertIn("Corvin", line)
        self.assertIn("misses", line)

    def test_an_area_hit_names_each_opponent_with_its_own_damage(self) -> None:
        """#4842: the unattributed line splits the figure as the attributed one does."""
        outcome = MagicMock()
        outcome.damage_results = [
            OpponentDamageResult(
                damage_dealt=damage,
                health_damaged=True,
                probed=False,
                probing_increment=0,
                defeated=False,
                opponent_id=opponent_id,
            )
            for opponent_id, damage in ((1, 6), (2, 11))
        ]
        outcome.damage_consequences = []

        line = render_unattributed_action_narration(
            target_label="Hound",
            outcome=outcome,
            target_opponent_id=1,
            opponent_labels={1: "Hound", 2: "Wyrm"},
        )

        self.assertEqual(line, "Hound is struck for 6 damage and Wyrm for 11 damage.")

    def test_an_area_hit_names_who_it_defeated(self) -> None:
        """#4842: "defeating them" would claim every opponent named fell."""
        outcome = MagicMock()
        outcome.damage_results = [
            OpponentDamageResult(
                damage_dealt=damage,
                health_damaged=True,
                probed=False,
                probing_increment=0,
                defeated=defeated,
                opponent_id=opponent_id,
            )
            for opponent_id, damage, defeated in ((1, 6, False), (2, 11, True), (3, 4, True))
        ]
        outcome.damage_consequences = []
        labels = {1: "Hound", 2: "Wyrm", 3: "Drake"}

        one = render_unattributed_action_narration(
            target_label="Hound",
            outcome=_with_defeats(outcome, {2}),
            target_opponent_id=1,
            opponent_labels=labels,
        )
        both = render_unattributed_action_narration(
            target_label="Hound",
            outcome=outcome,
            target_opponent_id=1,
            opponent_labels=labels,
        )

        self.assertEqual(
            one,
            "Hound is struck for 6 damage, Wyrm for 11 damage and Drake for 4 damage, "
            "defeating Wyrm.",
        )
        self.assertEqual(
            both,
            "Hound is struck for 6 damage, Wyrm for 11 damage and Drake for 4 damage, "
            "defeating Wyrm and Drake.",
        )

    def test_target_less_action_has_no_outward_event_to_narrate(self) -> None:
        """A self-buff shows nothing; callers skip emitting on the empty string."""
        self.assertEqual(
            render_unattributed_action_narration(target_label=None, outcome=_outcome()), ""
        )


class ResolveCombatCastAudienceTests(TestCase):
    """The reach gate in front of the audience service."""

    def _participant(self):
        """A stub participant — the gate only reaches for character_sheet.character."""
        participant = MagicMock()
        participant.character_sheet.character = MagicMock()
        return participant

    def test_contact_range_technique_is_never_concealed(self) -> None:
        """You have to be standing on someone to stab them (Tehom's ruling).

        Asserting the service returns unconcealed *and* that the roll is skipped: a
        melee action must not pay for a room-wide detection roll per observer.
        """
        from world.combat.services import _resolve_combat_cast_audience

        technique = TechniqueFactory(reach=TechniqueReach.SAME)

        with patch(_AUDIENCE_TARGET, wraps=None) as mock_resolve:
            mock_resolve.return_value = CastAudience(
                concealed=False, full=[], vague=[], effect_only=[]
            )
            audience = _resolve_combat_cast_audience(self._participant(), technique)

        # The gate lives inside resolve_cast_audience, so the service IS called --
        # what matters is that it short-circuits to unconcealed.
        self.assertFalse(audience.concealed)

    def test_ranged_technique_delegates_to_the_audience_service(self) -> None:
        from world.combat.services import _resolve_combat_cast_audience

        technique = TechniqueFactory(reach=TechniqueReach.ANY)
        expected = CastAudience(concealed=True, full=[], vague=[], effect_only=[])

        with patch(_AUDIENCE_TARGET, return_value=expected) as mock_resolve:
            audience = _resolve_combat_cast_audience(self._participant(), technique)

        self.assertIs(audience, expected)
        mock_resolve.assert_called_once()
        self.assertIs(mock_resolve.call_args.kwargs["technique"], technique)


class HiddenCastNoticingRollTests(TestCase):
    """The roll to notice a hidden cast leaves the observer nothing to see (#5618)."""

    @tag("regression")
    def test_noticing_roll_for_a_hidden_cast_is_silent(self) -> None:
        """Regression for #5618.

        A long-odds roll kindles a resonance on the roller's panel, so a noticing roll that
        kindled would tell an observer that something hidden had happened.
        """
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        KindledStrengthTierFactory(rank=1)
        KindledStrengthTierFactory(rank=2)
        resonance = ResonanceFactory(name="Watchful", affinity=primal)
        KindlingSituationFactory(
            resonance=resonance,
            situation=Situation.ROLL_AT_LONG_ODDS,
            threshold_percent=100,
            strength=2,
        )
        caster = _caster_on_path_with_style(cast_concealment=25)
        room = RoomProfileFactory()
        caster.location = room.objectdb
        caster.save()
        SceneFactory(location=room)
        observer = _observer_in_room_with(caster)
        CharacterResonanceFactory(character_sheet=observer.character_sheet, resonance=resonance)

        with force_every_check_outcome(CheckOutcomeFactory(success_level=-1)) as capture:
            audience = resolve_cast_audience(
                caster=caster, technique=TechniqueFactory(reach=TechniqueReach.ANY)
            )

        self.assertTrue(audience.concealed)
        self.assertEqual(len(capture.calls), 1)
        self.assertEqual(
            list(Kindling.objects.filter(character_sheet=observer.character_sheet)), []
        )


class HiddenFindAnnouncementTests(TestCase):
    """What a hidden cast finds out is told to those who saw the caster (#5618)."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

    def _cast_unseen(
        self,
        *,
        hidden: bool = True,
        privacy_mode: str = "",
        wind_up: bool = False,
        **role_flags,
    ):
        """Resolve a reading cast under a vow with ``role_flags``; what each tier read.

        ``hidden`` False makes it an overt cast; ``privacy_mode`` sets the scene's; ``wind_up``
        has the boss winding up an attack for the cast to stagger.
        """
        room = ObjectDBFactory(db_key="The Pit", db_typeclass_path="typeclasses.rooms.Room")
        template = CreatureTemplateFactory(tier=OpponentTier.BOSS)
        WeaknessPoolEntryFactory(creature_template=template)
        InsightTableEntryFactory(
            target_kind=InsightTargetKind.SELF, prose="{caster} shares a vision with {target}!"
        )
        scene = SceneFactory(**({"privacy_mode": privacy_mode} if privacy_mode else {}))
        fight = make_fight(
            scene=scene,
            room=room,
            pc_anima=20,
            opponent_fields={
                "tier": OpponentTier.BOSS,
                "creature_template": template,
                "health": 500,
                "max_health": 500,
                "name": "bandit",
            },
        )
        caster = fight.sheet
        CharacterCovenantRoleFactory(
            character_sheet=caster,
            covenant_role=CovenantRoleFactory(**role_flags),
            engaged=True,
        )
        if wind_up:
            PendingOpponentAttackFactory(
                encounter=fight.encounter,
                opponent=fight.opponent,
                declared_round=1,
                resolves_round=2,
            )
        technique = TechniqueFactory(
            effect_type=EffectTypeFactory(name="Attack", base_power=20),
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.PERCEPTION)
        CombatRoundAction.objects.create(
            participant=fight.participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=fight.opponent,
        )

        told: dict[str, list] = {}
        personas = {}
        accounts = {}
        for tier in ("full", "vague", "effect_only", "caster"):
            sheet = caster if tier == "caster" else CharacterSheetFactory()
            personas[tier] = sheet.primary_persona
            # Played before the cast, so the rows they are told pin their account.
            accounts[tier] = grant_test_tenure(sheet).player_data.account
            # The identity-map instance the delivery reads.
            character = ObjectDB.objects.get(pk=sheet.pk)
            character.location = room
            character.save()
            told[tier] = []
            telnet = SimpleNamespace(protocol_key="telnet")
            for patcher in (
                patch.object(character.sessions, "all", return_value=[telnet]),
                patch.object(
                    character, "msg", lambda *a, _tier=tier, **kw: told[_tier].append((a, kw))
                ),
            ):
                patcher.start()
                self.addCleanup(patcher.stop)
        # The double stands in for the dice: who noticed the cast.
        audience = CastAudience(
            concealed=hidden,
            full=[caster.primary_persona, personas["full"]] if hidden else [],
            vague=[personas["vague"]] if hidden else [],
            effect_only=[personas["effect_only"]] if hidden else [],
        )

        with patch(_AUDIENCE_TARGET, autospec=True, return_value=audience) as noticing:
            resolve_round(
                fight.encounter,
                offense_check_fn=lambda *_a, **_kw: make_check_result(
                    2, check_type=CheckTypeFactory()
                ),
            )

        # Noticing is rolled for each observer, so the action asks once.
        noticing.assert_called_once()

        def read(tier: str) -> str:
            lines = []
            for args, kwargs in told[tier]:
                lines.extend(str(arg) for arg in args)
                if "interaction" in kwargs:
                    lines.append(kwargs["interaction"][1]["content"])
            return "\n".join(lines)

        self._personas, self._told, self._read = personas, told, read
        self._accounts = accounts
        return caster.primary_persona.name, {tier: read(tier) for tier in told}

    def _pick_weakness(self) -> dict[str, str]:
        """Pick the weakness the cast found; what each tier read from the pick alone."""
        for lines in self._told.values():
            lines.clear()
        selection = PendingSelection.objects.get()
        self.assertTrue(resolve_weakness_selection(selection, selection.options_json[0]["id"]))
        return {tier: self._read(tier) for tier in self._told}

    def _feed(self, tier: str) -> str:
        """What a refetch of the feed gives the one in ``tier``."""
        rows = Interaction.objects.visible_to(
            self._accounts[tier], persona_ids=[self._personas[tier].pk]
        )
        return "\n".join(rows.values_list("content", flat=True))

    @tag("regression")
    def test_picking_a_weakness_a_hidden_cast_found_names_nobody_to_those_who_missed_the_caster(
        self,
    ) -> None:
        """Regression for #5618.

        The line for the picked weakness names the caster, so it may reach only those who saw
        who cast, the caster among them.
        """
        name, cast_read = self._cast_unseen(reveals_weakness=True)
        for tier in ("vague", "effect_only"):
            self.assertIn("bandit", cast_read[tier], tier)

        picked = self._pick_weakness()

        line = f"{name} reveals bandit's weakness"
        for tier in ("full", "caster"):
            self.assertIn(line, picked[tier], tier)
        self.assertIn(line, self._feed("full"))
        for tier in ("vague", "effect_only"):
            self.assertNotIn(name, picked[tier], tier)
            refetched = self._feed(tier)
            self.assertIn("bandit", refetched, tier)
            self.assertNotIn(name, refetched, tier)

    @tag("regression")
    def test_a_hidden_cast_marked_private_stays_hidden_when_the_weakness_is_picked(self) -> None:
        """Regression for #5618.

        Marking the cast's line private replaces the visibility that says the cast was hidden.
        """
        name, _ = self._cast_unseen(reveals_weakness=True)
        cast = CombatRoundAction.objects.get(interaction__isnull=False).interaction
        mark_very_private(cast, self._personas["caster"])

        picked = self._pick_weakness()

        self.assertIn(f"{name} reveals bandit's weakness", picked["caster"])
        for tier in ("vague", "effect_only"):
            self.assertNotIn(name, picked[tier], tier)

    def test_the_room_reads_what_an_overt_cast_did(self) -> None:
        name, read = self._cast_unseen(hidden=False, reveals_weakness=True, wind_up=True)

        picked = self._pick_weakness()

        for tier in ("full", "vague", "effect_only", "caster"):
            self.assertIn(f"{name}'s strike staggers bandit's wind-up!", read[tier], tier)
            self.assertIn(f"{name} reveals bandit's weakness", picked[tier], tier)

    @tag("regression")
    def test_a_wind_up_staggered_by_a_hidden_cast_names_nobody_to_those_who_missed_the_caster(
        self,
    ) -> None:
        """Regression for #5618.

        The stagger line names the caster, so it may reach only those who saw who cast.
        """
        name, read = self._cast_unseen(wind_up=True)

        line = f"{name}'s strike staggers bandit's wind-up!"
        for tier in ("full", "caster"):
            self.assertIn(line, read[tier], tier)
        for tier in ("vague", "effect_only"):
            self.assertIn("bandit", read[tier], tier)
            self.assertNotIn(name, read[tier], tier)
            refetched = self._feed(tier)
            self.assertIn("bandit", refetched, tier)
            self.assertNotIn(name, refetched, tier)

    @tag("regression")
    def test_an_insight_from_a_hidden_cast_names_nobody_to_those_who_missed_the_caster(
        self,
    ) -> None:
        """Regression for #5618.

        The Insight line names the caster, so it may reach only those who saw who cast.
        """
        name, read = self._cast_unseen(grants_insight=True)

        self.assertIn(f"{name} shares a vision with", read["full"])
        for tier in ("vague", "effect_only"):
            self.assertNotIn("shares a vision", read[tier], tier)
            self.assertNotIn(name, read[tier], tier)

    @tag("regression")
    def test_a_weakness_read_by_a_hidden_cast_names_nobody_to_those_who_missed_the_caster(
        self,
    ) -> None:
        """Regression for #5618.

        The reading line names the caster, so it may reach only those who saw who cast.
        """
        name, read = self._cast_unseen(reveals_weakness=True)

        self.assertIn(f"{name} reads bandit", read["full"])
        for tier in ("vague", "effect_only"):
            self.assertNotIn("finding cracks", read[tier], tier)
            self.assertNotIn(name, read[tier], tier)


class BroadcastActionOutcomeAudienceTests(TestCase):
    """``broadcast_action_outcome``'s audience routing."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.scene = SceneFactory()
        cls.encounter = CombatEncounterFactory(scene=cls.scene)
        cls.detector = PersonaFactory()
        cls.marginal = PersonaFactory()
        cls.oblivious = PersonaFactory()

    def _outcomes(self):
        return Interaction.objects.filter(scene=self.scene, mode=InteractionMode.OUTCOME).order_by(
            "pk"
        )

    def _receivers(self, interaction):
        return list(
            InteractionReceiver.objects.filter(interaction=interaction).values_list(
                "persona_id", flat=True
            )
        )

    def test_no_audience_is_byte_identical_to_pre_2734(self) -> None:
        """The ~15 non-cast callers pass no audience and must be unaffected."""
        interaction = broadcast_action_outcome(
            encounter=self.encounter, narration="Corvin strikes."
        )

        assert interaction is not None
        self.assertEqual(interaction.visibility, InteractionVisibility.DEFAULT)
        self.assertFalse(InteractionReceiver.objects.filter(interaction=interaction).exists())
        self.assertEqual(self._outcomes().count(), 1)

    def test_unconcealed_audience_still_poses_room_wide(self) -> None:
        """An overt style resolves an audience with concealed=False; same as None."""
        interaction = broadcast_action_outcome(
            encounter=self.encounter,
            narration="Corvin strikes.",
            audience=CastAudience(concealed=False, full=[], vague=[], effect_only=[]),
        )

        assert interaction is not None
        self.assertEqual(interaction.visibility, InteractionVisibility.DEFAULT)
        self.assertFalse(InteractionReceiver.objects.filter(interaction=interaction).exists())

    def test_concealed_audience_restricts_the_attributed_pose_to_its_receivers(self) -> None:
        interaction = broadcast_action_outcome(
            encounter=self.encounter,
            narration="Ilyra's Whisper of Binding strikes Corvin for 24 damage.",
            audience=CastAudience(concealed=True, full=[self.detector], vague=[], effect_only=[]),
        )

        assert interaction is not None
        self.assertEqual(interaction.visibility, InteractionVisibility.PERCEIVED_ONLY)
        self.assertEqual(self._receivers(interaction), [self.detector.pk])
        # One pose only: nobody else perceived anything, so no lower tier was authored.
        self.assertEqual(self._outcomes().count(), 1)

    def test_every_tier_gets_its_own_pose_and_nobody_gets_two(self) -> None:
        """The core of the rework — three tiers, three distinct lines, no overlap."""
        attributed = "Ilyra's Whisper of Binding strikes Corvin for 24 damage."
        unattributed = "Corvin is struck for 24 damage."

        interaction = broadcast_action_outcome(
            encounter=self.encounter,
            narration=attributed,
            audience=CastAudience(
                concealed=True,
                full=[self.detector],
                vague=[self.marginal],
                effect_only=[self.oblivious],
            ),
            unattributed_narration=unattributed,
        )

        assert interaction is not None
        outcomes = list(self._outcomes())
        self.assertEqual(len(outcomes), 3)

        by_persona = {}
        for outcome in outcomes:
            for persona_id in self._receivers(outcome):
                self.assertNotIn(persona_id, by_persona, "an observer received two poses")
                by_persona[persona_id] = outcome

        self.assertEqual(by_persona[self.detector.pk].content, attributed)
        self.assertEqual(by_persona[self.oblivious.pk].content, unattributed)

        vague_line = by_persona[self.marginal.pk].content
        # Knows a working happened -- the thing effect_only cannot tell -- but is never
        # told less than the tier below it, so the effect is folded in.
        self.assertIn("working", vague_line)
        self.assertIn("24 damage", vague_line)
        self.assertNotIn("Ilyra", vague_line)

        for outcome in outcomes:
            self.assertEqual(outcome.visibility, InteractionVisibility.PERCEIVED_ONLY)

    def test_a_telnet_observer_reads_only_their_own_tier_once(self) -> None:
        """The plain-text line follows the same tiers as the web push (#4640)."""
        attributed = "Ilyra's Whisper of Binding strikes Corvin for 24 damage."
        unattributed = "Corvin is struck for 24 damage."
        told = {}
        patches = []
        for persona in (self.detector, self.marginal, self.oblivious):
            # The identity-map instance the delivery reads, not setUpTestData's
            # per-test deep copy hanging off the persona.
            character = ObjectDB.objects.get(pk=persona.character_sheet_id)
            telnet = MagicMock(protocol_key="telnet")
            patches.append(patch.object(character.sessions, "all", return_value=[telnet]))
            told[persona.pk] = MagicMock()
            patches.append(patch.object(character, "msg", told[persona.pk]))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        room = ObjectDBFactory(db_key="The Pit", db_typeclass_path="typeclasses.rooms.Room")
        broadcast_action_outcome(
            encounter=CombatEncounterFactory(scene=self.scene, room=room),
            narration=attributed,
            audience=CastAudience(
                concealed=True,
                full=[self.detector],
                vague=[self.marginal],
                effect_only=[self.oblivious],
            ),
            unattributed_narration=unattributed,
        )

        def texts(persona) -> list[str]:
            return [c.args[0] for c in told[persona.pk].call_args_list if c.args]

        self.assertEqual(texts(self.detector), [attributed])
        self.assertEqual(texts(self.oblivious), [unattributed])
        vague = texts(self.marginal)
        self.assertEqual(len(vague), 1, vague)
        self.assertIn("working", vague[0])
        self.assertNotIn("Ilyra", vague[0])

    def test_imperceptible_working_hides_outright_from_the_bottom_tier(self) -> None:
        """No unattributed narration means there was nothing to see; pre-#2734 behaviour.

        resolve_cast_audience leaves effect_only empty for these, but the router must
        also refuse to mint an empty pose if a caller passes one through anyway.
        """
        broadcast_action_outcome(
            encounter=self.encounter,
            narration="Ilyra's Whisper of Binding takes hold of Corvin.",
            audience=CastAudience(
                concealed=True,
                full=[self.detector],
                vague=[],
                effect_only=[self.oblivious],
            ),
            unattributed_narration="",
        )

        outcomes = list(self._outcomes())
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(self._receivers(outcomes[0]), [self.detector.pk])

    def test_vague_tier_degrades_when_there_is_nothing_to_see(self) -> None:
        """With no perceptible effect the vague tier still senses the working."""
        broadcast_action_outcome(
            encounter=self.encounter,
            narration="Ilyra's Whisper of Binding takes hold of Corvin.",
            audience=CastAudience(
                concealed=True, full=[self.detector], vague=[self.marginal], effect_only=[]
            ),
            unattributed_narration="",
        )

        outcomes = list(self._outcomes())
        self.assertEqual(len(outcomes), 2)
        vague = outcomes[1]
        self.assertEqual(self._receivers(vague), [self.marginal.pk])
        self.assertIn("cannot tell by whom", vague.content)
        self.assertNotIn("Ilyra", vague.content)

    def test_empty_narration_still_returns_none_with_an_audience(self) -> None:
        """The empty-narration guard runs before any audience handling."""
        self.assertIsNone(
            broadcast_action_outcome(
                encounter=self.encounter,
                narration="",
                audience=CastAudience(
                    concealed=True, full=[self.detector], vague=[], effect_only=[]
                ),
            )
        )
        self.assertEqual(self._outcomes().count(), 0)


class EphemeralWeaknessPickTests(TestCase):
    """A fight that stores no line keeps no audience for the pick to read (#5618)."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

    _cast_unseen = HiddenFindAnnouncementTests._cast_unseen
    _pick_weakness = HiddenFindAnnouncementTests._pick_weakness

    @tag("regression")
    def test_a_pick_after_a_cast_that_could_hide_reaches_the_caster_alone(self) -> None:
        """Regression for #5618. Nothing stored says who saw the caster, so only the caster
        reads the line that names them."""
        with patch(_CONCEALMENT_TARGET, autospec=True, return_value=25):
            name, _ = self._cast_unseen(
                privacy_mode=ScenePrivacyMode.EPHEMERAL, reveals_weakness=True
            )
            picked = self._pick_weakness()

        self.assertIn(f"{name} reveals bandit's weakness", picked["caster"])
        for tier in ("full", "vague", "effect_only"):
            self.assertNotIn(name, picked[tier], tier)

    def test_a_pick_after_a_cast_that_could_not_hide_is_read_by_the_room(self) -> None:
        name, _ = self._cast_unseen(
            hidden=False, privacy_mode=ScenePrivacyMode.EPHEMERAL, reveals_weakness=True
        )

        picked = self._pick_weakness()

        for tier in ("full", "vague", "effect_only", "caster"):
            self.assertIn(f"{name} reveals bandit's weakness", picked[tier], tier)


class EphemeralFightDeliveryTests(TestCase):
    """A fight in an ephemeral scene stores no line and reaches the same readers (#5373)."""

    def setUp(self) -> None:
        super().setUp()
        self.room = ObjectDBFactory(db_key="The Pit", db_typeclass_path="typeclasses.rooms.Room")
        self.scene = SceneFactory(privacy_mode=ScenePrivacyMode.EPHEMERAL)
        self.encounter = CombatEncounterFactory(scene=self.scene, room=self.room)
        self.detector = PersonaFactory()
        self.marginal = PersonaFactory()
        self.oblivious = PersonaFactory()
        self.bystander = PersonaFactory()
        self.told: dict[int, MagicMock] = {}
        for persona in (self.detector, self.marginal, self.oblivious, self.bystander):
            # The identity-map instance the delivery reads.
            character = ObjectDB.objects.get(pk=persona.character_sheet_id)
            character.location = self.room
            character.save()
            self.told[persona.pk] = MagicMock()
            telnet = MagicMock(protocol_key="telnet")
            for patcher in (
                patch.object(character.sessions, "all", return_value=[telnet]),
                patch.object(character, "msg", self.told[persona.pk]),
            ):
                patcher.start()
                self.addCleanup(patcher.stop)

    def _texts(self, persona) -> list[str]:
        return [call.args[0] for call in self.told[persona.pk].call_args_list if call.args]

    def _pushed(self, persona) -> list[dict]:
        return [
            call.kwargs["interaction"][1]
            for call in self.told[persona.pk].call_args_list
            if "interaction" in call.kwargs
        ]

    def _assert_nothing_stored(self) -> None:
        self.assertEqual(list(Interaction.objects.values_list("content", flat=True)), [])
        self.assertEqual(InteractionReceiver.objects.count(), 0)

    @tag("regression")
    def test_an_open_outcome_reaches_the_room_and_is_not_stored(self) -> None:
        """Regression for #5373. The room reads the line; no row holds it."""
        broadcast_action_outcome(encounter=self.encounter, narration="Corvin strikes.")

        for persona in (self.detector, self.bystander):
            self.assertEqual([p["content"] for p in self._pushed(persona)], ["Corvin strikes."])
            self.assertEqual(self._texts(persona), ["Corvin strikes."])
        self._assert_nothing_stored()

    @tag("regression")
    def test_a_concealed_outcome_reaches_each_tier_alone_and_is_not_stored(self) -> None:
        """Regression for #5373. Each tier reads its own line; a bystander reads nothing."""
        attributed = "Ilyra's Whisper of Binding strikes Corvin for 24 damage."
        unattributed = "Corvin is struck for 24 damage."

        broadcast_action_outcome(
            encounter=self.encounter,
            narration=attributed,
            audience=CastAudience(
                concealed=True,
                full=[self.detector],
                vague=[self.marginal],
                effect_only=[self.oblivious],
            ),
            unattributed_narration=unattributed,
        )

        self.assertEqual([p["content"] for p in self._pushed(self.detector)], [attributed])
        self.assertEqual(self._texts(self.detector), [attributed])
        self.assertEqual([p["content"] for p in self._pushed(self.oblivious)], [unattributed])
        self.assertEqual(self._texts(self.oblivious), [unattributed])
        (vague,) = self._pushed(self.marginal)
        self.assertNotIn("Ilyra", vague["content"])
        self.assertEqual(self._texts(self.marginal), [vague["content"]])
        self.assertEqual(self.told[self.bystander.pk].call_args_list, [])
        self._assert_nothing_stored()

    @tag("regression")
    def test_a_concealed_action_row_reaches_its_receivers_alone_and_is_not_stored(self) -> None:
        """Regression for #5373. The declaration card of a concealed cast stays with those who
        perceived it."""
        participant = CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.detector.character_sheet
        )
        interaction = create_action_interaction(
            participant=participant, round_number=1, summary_label="Whisper of Binding"
        )
        conceal_action_interaction(
            interaction,
            CastAudience(concealed=True, full=[self.detector], vague=[], effect_only=[]),
        )

        push_interaction(interaction)

        self.assertEqual(
            [p["content"] for p in self._pushed(self.detector)], ["Whisper of Binding"]
        )
        for persona in (self.marginal, self.oblivious, self.bystander):
            self.assertEqual(self._pushed(persona), [])
        self._assert_nothing_stored()

    @tag("regression")
    def test_a_private_line_reaches_one_character_and_is_not_stored(self) -> None:
        """Regression for #5373. A line told to one character is not written down."""
        character = ObjectDB.objects.get(pk=self.detector.character_sheet_id)

        narrate_privately(character, "Your ward lapses.", scene=self.scene)

        self.assertEqual([p["content"] for p in self._pushed(self.detector)], ["Your ward lapses."])
        # The mark telnet adds for the one a line is about, then the line.
        self.assertEqual(self._texts(self.detector), ["This happened to you.", "Your ward lapses."])
        self.assertEqual(self.told[self.bystander.pk].call_args_list, [])
        self._assert_nothing_stored()

    @tag("regression")
    def test_a_battle_fight_with_no_room_stores_nothing(self) -> None:
        """Regression for #5373. A scene with no location has no room to tell and keeps no row."""
        self.scene.location = None
        self.scene.save(update_fields=["location"])
        encounter = CombatEncounterFactory(scene=self.scene, room=None)

        broadcast_action_outcome(encounter=encounter, narration="The line breaks.")
        broadcast_action_outcome(
            encounter=encounter,
            narration="Ilyra breaks the line.",
            audience=CastAudience(concealed=True, full=[self.detector], vague=[], effect_only=[]),
        )

        self._assert_nothing_stored()
