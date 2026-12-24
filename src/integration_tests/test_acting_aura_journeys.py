"""Journeys for the aura a character ACTS with while wearing an alternate self (#4731).

Ysmay's true aura is Celestial 80 / Abyssal 20; she can shift into "the Ashen Ysmay",
an alternate self whose resonance is Abyssal. She shifts by typing ``form shift``.
What she casts and what a place of power reads follow the alternate self (100%
Abyssal); who she IS (Fall threshold, Soul Tether gate, the sheet's aura display)
keeps reading the true aura. Her own gift's techniques work in the affinity she acts
with, as her techniques' variants already do, so a Celestial gift cast in the Abyssal
self keeps the full alignment term. An alternate self with no resonance changes
nothing.

Expected numbers come from the ruled split and the affinity-alignment bonus of 100:
bonus x percent / 100. Names are invented.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse
from rest_framework import status

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_academy_skill_course_journeys import _AcademyCourseCase
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.factories import CombatOpponentFactory
from world.conditions.capability_content import AT_WILL_SHIFTING
from world.conditions.factories import CapabilityTypeFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.covenants.perks.constants import Situation
from world.covenants.perks.context import SituationContext, SituationParams
from world.covenants.perks.evaluators import SITUATION_EVALUATORS
from world.forms.factories import (
    AlternateSelfFactory,
    CharacterFormFactory,
    CharacterFormStateFactory,
)
from world.forms.models import ActiveAlternateSelf, FormType
from world.locations.services import effective_value
from world.magic.constants import (
    AffinityInteractionAggressor,
    AffinityInteractionKind,
    ResonanceValence,
    RitualExecutionKind,
    TargetKind,
)
from world.magic.factories import (
    AcceptSoulTetherRitualFactory,
    AffinityInteractionFactory,
    AuraPowerConfigFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterGiftFactory,
    CharacterResonanceFactory,
    CharacterThreadWeavingUnlockFactory,
    GiftFactory,
    ResonanceFactory,
    RitualFactory,
    ThreadWeavingUnlockFactory,
    TraditionFactory,
    TraditionGiftGrantFactory,
    ensure_canonical_affinities,
    ensure_conversion_pairs,
    set_aura_split,
    wire_soul_tether_content,
)
from world.magic.models import Affinity, FallRedemptionRecord
from world.magic.models.resonance_environment import ResonanceAlignmentBoonTier
from world.magic.services.acting_aura import acting_aura
from world.magic.services.gain import tag_room_resonance
from world.magic.tests._cache_isolation import ResonanceCacheIsolationMixin
from world.mechanics.factories import ModifierCategoryFactory, ModifierSourceFactory
from world.mechanics.models import CharacterModifier, ModifierTarget
from world.relationships.factories import RelationshipTypeFactory
from world.relationships.models import CharacterRelationship
from world.scenes.factories import SceneFactory
from world.scenes.tests.cast_test_helpers import grant_technique, make_benign_castable_technique
from world.traits.factories import CheckSystemSetupFactory, ensure_level_ladder
from world.vitals.models import CharacterVitals

ALIGNMENT_BONUS = 100
ASHEN = "the Ashen Ysmay"
_FALL_PATH = "world.magic.services.fall_redemption.perform_fall"


def _true_aura(
    sheet, *, celestial: str = "80.00", primal: str = "0.00", abyssal: str = "20.00"
) -> None:
    """Celestial 80 / Abyssal 20 unless told otherwise."""
    CharacterAuraFactory(
        character=sheet,
        celestial=Decimal(celestial),
        primal=Decimal(primal),
        abyssal=Decimal(abyssal),
    )


def _grant_at_will_shifting(sheet) -> None:
    """The at-will shifting capability, so ``form shift`` needs no other grant.

    The grant's points are read as a level on the check ladder, so the ladder is written too.
    """
    ensure_level_ladder()
    capability = CapabilityTypeFactory(name=AT_WILL_SHIFTING, innate_level_tenths=0)
    target = ModifierTarget.objects.get_or_create(
        name=f"capability_{capability.pk}",
        defaults={
            "category": ModifierCategoryFactory(name="capability"),
            "target_capability": capability,
        },
    )[0]
    CharacterModifier.objects.create(
        character=sheet, target=target, source=ModifierSourceFactory(), value=1
    )


class _AShifter(ResonanceCacheIsolationMixin, JourneyCase):
    """A played character who may shift at will into an alternate self."""

    def setUp(self) -> None:
        super().setUp()
        Affinity.objects.clear_cache()
        self.celestial, self.primal, self.abyssal = ensure_canonical_affinities()
        self.room = self.make_room("The Lantern")

    def make_shifter(self, name: str, *, room, mask_affinity, **aura) -> tuple:
        """A player with the true aura, a true form, the at-will shift capability and
        one alternate self, ``ASHEN``, resonant with ``mask_affinity``."""
        character = self.make_player(name, room=room)
        sheet = character.sheet_data
        _true_aura(sheet, **aura)
        true_form = CharacterFormFactory(character=sheet, name="True", form_type=FormType.TRUE)
        CharacterFormStateFactory(character=sheet, active_form=true_form)
        _grant_at_will_shifting(sheet)
        alt = AlternateSelfFactory(
            character=sheet,
            display_name=ASHEN,
            resonance=ResonanceFactory(affinity=mask_affinity),
        )
        return character, sheet, alt

    def shift(self, character) -> None:
        self.assertIn(f"You assume {ASHEN}.", self.telnet(character, f"form shift {ASHEN}"))

    def revert(self, character) -> None:
        self.assertIn("You revert to your true self.", self.telnet(character, "form revert"))


class _ACaster(_AShifter):
    """A shifter who casts through the web cast endpoint."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        from world.magic.factories import _make_resist_corruption_check_type

        _make_resist_corruption_check_type()
        self.ysmay, self.sheet, self.alt = self.make_shifter(
            "Ysmay", room=self.room, mask_affinity=self.abyssal
        )
        self.scene = SceneFactory(room=self.room)
        CharacterAnimaFactory(character=self.sheet, current=30, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=50, max_health=50, base_max_health=50
        )
        AuraPowerConfigFactory(affinity_alignment_bonus=ALIGNMENT_BONUS)
        # Kudos accrual reads game-week rows this journey does not build.
        accrue = patch("world.scenes.action_services.accrue")
        accrue.start()
        self.addCleanup(accrue.stop)

    def technique_of(self, affinity):
        """A benign technique of a gift whose one resonance has ``affinity``."""
        gift = GiftFactory()
        gift.resonances.add(ResonanceFactory(affinity=affinity))
        technique = make_benign_castable_technique()
        technique.gift = gift
        technique.save()
        grant_technique(self.sheet.primary_persona, technique)
        return technique

    def cast(self, technique) -> dict:
        """Cast ``technique`` through the web endpoint; the response body."""
        response = self.api(self.account_of(self.ysmay)).post(
            reverse("sceneactionrequest-cast"),
            {
                "scene": self.scene.pk,
                "initiator_persona": self.sheet.primary_persona.pk,
                "technique_id": technique.pk,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        return response.json()


class AlignmentFollowsTheAlternateSelfOnACast(_ACaster):
    """She casts through the web cast endpoint, as herself and as the Ashen Ysmay."""

    def alignment_term(self, technique) -> int:
        """The "aura power" line of the power ledger the cast endpoint returns."""
        body = self.cast(technique)
        entries = [
            entry
            for entry in body["result"]["power_ledger"]["entries"]
            if entry["source_label"] == "aura power"
        ]
        self.assertEqual(len(entries), 1, body)
        return entries[0]["amount"]

    def test_an_abyssal_cast_reads_the_alternate_selfs_aura_while_worn(self) -> None:
        # Her Abyssal streak is not part of who she is (settled 0), so as herself the cast
        # reads her current 20%; a settled share would give the full bonus (#5123).
        share = self.sheet.aura.shares.get(affinity=self.abyssal)
        share.settled_percent = Decimal(0)
        share.save()
        technique = self.technique_of(self.abyssal)
        self.assertEqual(self.alignment_term(technique), 20)  # true aura: 20% Abyssal
        self.shift(self.ysmay)
        self.assertEqual(self.alignment_term(technique), 100)  # the Ashen Ysmay: 100%
        self.revert(self.ysmay)
        self.assertEqual(self.alignment_term(technique), 20)

    def test_a_settled_minor_affinity_casts_at_full_alignment_as_herself(self) -> None:
        """Her Abyssal 20 is part of who she is, so it casts at full strength (ruling 26)."""
        technique = self.technique_of(self.abyssal)
        self.assertEqual(self.alignment_term(technique), 100)  # settled 20%: the full bonus

    def test_her_own_celestial_gift_cast_in_the_abyssal_self_keeps_full_alignment(self) -> None:
        """The worn self's resonance replaces the gift's, as it does for variants."""
        technique = self.technique_of(self.celestial)
        self.assertEqual(self.alignment_term(technique), 100)  # settled Celestial: the full bonus
        self.shift(self.ysmay)
        self.assertEqual(self.alignment_term(technique), 100)  # works in Abyssal, 100%


class DefilementReadsTheWornSelf(_ACaster):
    """An Abyssal cast defiles a Celestial place only while she is the Ashen Ysmay.

    Defilement fires when the caster's strength (alignment x 100 x the 0.5 power scalar)
    beats the place's magnitude by more than the balanced band of 10. The place holds 20
    Celestial. As herself she is 20% Abyssal: strength 10, so 10 - 20 is inside the band
    and nothing is defiled. In the Ashen Ysmay she is 100% Abyssal: strength 50, so
    50 - 20 = 30 beats the band and the cast degrades the place by the default 6 and
    spreads 6 of the gift's Abyssal resonance onto the room. The interaction row is
    authored here with the seeded Abyssal-onto-Celestial defiling flag; its valence is
    aligned so the not-defiling cast skips the hallowed-ground backfire check the
    journey does not build.
    """

    def setUp(self) -> None:
        super().setUp()
        self.place = ResonanceFactory(affinity=self.celestial)
        mod = tag_room_resonance(RoomProfileFactory(objectdb=self.room), self.place)
        mod.value = 20
        mod.save(update_fields=["value"])
        AffinityInteractionFactory(
            source_affinity=self.abyssal,
            environment_affinity=self.celestial,
            valence=ResonanceValence.ALIGNED,
            kind=AffinityInteractionKind.CORRUPT,
            aggressor=AffinityInteractionAggressor.CASTER,
            severity_multiplier=Decimal("1.00"),
            caster_dominance_defiles=True,
        )
        self.technique = self.technique_of(self.abyssal)
        self.taint = self.technique.gift.resonances.get()

    def place_value(self) -> int:
        return effective_value(self.room, resonance=self.place)

    def test_the_place_is_defiled_only_by_the_cast_made_as_the_ashen_ysmay(self) -> None:
        self.cast(self.technique)
        self.assertEqual(self.place_value(), 20)  # as herself: 20% Abyssal, strength 10
        self.assertEqual(effective_value(self.room, resonance=self.taint), 0)

        self.shift(self.ysmay)
        self.cast(self.technique)
        self.assertEqual(self.place_value(), 14)  # as the Ashen Ysmay: strength 50, -6
        self.assertEqual(effective_value(self.room, resonance=self.taint), 6)

        self.revert(self.ysmay)
        self.cast(self.technique)
        self.assertEqual(self.place_value(), 14)  # herself again: no further defilement


def _tether_over_the_web(case, *, sinner, sineater, resonance):
    """``sinner`` invites, ``sineater`` accepts and ``sinner`` fires; the fire's response."""
    sinner_web = case.api(case.account_of(sinner))
    drafted = sinner_web.post(
        "/api/magic/rituals/sessions/",
        {
            "ritual_id": AcceptSoulTetherRitualFactory().pk,
            "invitee_ids": [sineater.sheet_data.pk],
            "session_kwargs": {"resonance_id": resonance.pk},
            "initiator_participant_kwargs": {"soul_tether_role": "SINNER"},
        },
        format="json",
    )
    case.assertEqual(drafted.status_code, status.HTTP_201_CREATED, drafted.content)
    url = f"/api/magic/rituals/sessions/{drafted.json()['id']}/"
    accepted = case.api(case.account_of(sineater)).post(
        f"{url}accept/", {"participant_kwargs": {"soul_tether_role": "SINEATER"}}, format="json"
    )
    case.assertEqual(accepted.status_code, status.HTTP_200_OK, accepted.content)
    return sinner_web.post(f"{url}fire/")


class TheTrueAuraStillAnswersWhoSheIs(_AShifter):
    """Fall threshold, the sheet's aura display and the Soul Tether gate ignore the mask."""

    def setUp(self) -> None:
        super().setUp()
        ensure_conversion_pairs()
        RitualFactory(
            name="Ritual of Falling",
            execution_kind=RitualExecutionKind.SERVICE,
            service_function_path=_FALL_PATH,
        )
        self.ysmay, self.sheet, self.alt = self.make_shifter(
            "Ysmay", room=self.room, mask_affinity=self.abyssal
        )
        self.shift(self.ysmay)

    def test_the_fall_threshold_reads_the_true_aura(self) -> None:
        told = self.telnet(self.ysmay, f"ritual Ritual of Falling affinity={self.abyssal.pk}")
        self.assertIn("only 20", told)
        self.assertFalse(FallRedemptionRecord.objects.filter(character_sheet=self.sheet).exists())

    def test_the_sheet_display_shows_the_true_aura(self) -> None:
        response = self.api(self.account_of(self.ysmay)).get(
            f"/api/magic/character-auras/?character={self.sheet.pk}"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        payload = response.json()[0]
        self.assertEqual(payload["dominant_affinity"], "Celestial")
        shares = {row["affinity_name"]: Decimal(row["percent"]) for row in payload["shares"]}
        self.assertEqual(shares, {"Celestial": Decimal(80), "Abyssal": Decimal(20)})

    def test_the_soul_tether_gate_reads_her_true_aura_not_the_mask(self) -> None:
        # Her mask is Abyssal, but her true aura holds no Abyss, so the gate refuses her.
        resonance = ResonanceFactory()
        CharacterResonanceFactory(character_sheet=self.sheet, resonance=resonance)
        set_aura_split(self.sheet.aura, celestial="100.00", primal="0.00", abyssal="0.00")
        corvin = self.make_player("Corvin", room=self.room)
        _true_aura(corvin.sheet_data, celestial="0.00", primal="80.00", abyssal="20.00")
        response = _tether_over_the_web(
            self, sinner=self.ysmay, sineater=corvin, resonance=resonance
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertIn(
            "A Sinner needs some Abyss in her aura or corruption on a resonance.",
            response.content.decode(),
        )


@override_settings(SEED_SAMPLE_CONTENT=True)
class ASinnerNeedsOnlySomeAbyss(_AShifter):
    """Verification 11: the Soul Tether gate follows corruption, not the main affinity.

    The maintainer's rule (2026-11-29): "that gate should go - if they have sufficient abyssal
    resonance in their aura to get abyssal corruption, they can be a Sinner for a Soultether
    bond. Basically whether they can have enough corruption to ever go into a Hollow". The
    spec's gate: a nonzero Abyssal share, or any corruption carried. Ysmay is Celestial-primary
    each time; her Sineater is Primal-primary.
    """

    def setUp(self) -> None:
        super().setUp()
        wire_soul_tether_content()
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        self.ruin = ResonanceFactory(name="Ruin", affinity=self.abyssal)
        self.ruin_row = CharacterResonanceFactory(character_sheet=self.sheet, resonance=self.ruin)
        unlock = ThreadWeavingUnlockFactory(
            target_kind=TargetKind.RELATIONSHIP_TRACK,
            unlock_type=RelationshipTypeFactory(),
            unlock_trait=None,
        )
        CharacterThreadWeavingUnlockFactory(character=self.sheet, unlock=unlock)
        self.corvin = self.make_player("Corvin", room=self.room)
        self.sineater = self.corvin.sheet_data
        _true_aura(self.sineater, celestial="0", primal="80", abyssal="20")

    def accept(self):
        return _tether_over_the_web(
            self, sinner=self.ysmay, sineater=self.corvin, resonance=self.ruin
        )

    def assertBonded(self, response) -> None:  # noqa: N802 - unittest style
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertTrue(
            CharacterRelationship.objects.filter(
                source=self.sheet, target=self.sineater, is_soul_tether=True
            ).exists()
        )

    def test_a_celestial_primary_with_ten_percent_abyssal_can_be_a_sinner(self) -> None:
        _true_aura(self.sheet, celestial="90", primal="0", abyssal="10")

        self.assertBonded(self.accept())

    def test_a_celestial_primary_with_corruption_and_no_abyssal_share_can_be_a_sinner(
        self,
    ) -> None:
        _true_aura(self.sheet, celestial="100", primal="0", abyssal="0")
        self.ruin_row.corruption_current = 5
        self.ruin_row.save(update_fields=["corruption_current"])

        self.assertBonded(self.accept())

    def test_one_with_no_abyss_and_no_corruption_cannot(self) -> None:
        _true_aura(self.sheet, celestial="100", primal="0", abyssal="0")

        response = self.accept()

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertIn(
            "A Sinner needs some Abyss in her aura or corruption on a resonance.",
            response.content.decode(),
        )
        self.assertFalse(
            CharacterRelationship.objects.filter(source=self.sheet, is_soul_tether=True).exists()
        )


class APlaceOfPowerFollowsTheAlternateSelf(_AShifter):
    """Walking into a Celestial place grants its alignment boon only to the mask."""

    def setUp(self) -> None:
        super().setUp()
        self.shrine = self.make_room("The Bright Shrine")
        for name, here, there in (("in", self.room, self.shrine), ("out", self.shrine, self.room)):
            exit_obj = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.exits.Exit")
            exit_obj.location = here
            exit_obj.destination = there
            exit_obj.save()
        mod = tag_room_resonance(
            RoomProfileFactory(objectdb=self.shrine), ResonanceFactory(affinity=self.celestial)
        )
        mod.value = 1
        mod.save(update_fields=["value"])
        interaction = AffinityInteractionFactory(
            source_affinity=self.celestial,
            environment_affinity=self.celestial,
            valence=ResonanceValence.ALIGNED,
            kind=AffinityInteractionKind.AMPLIFY,
            aggressor=AffinityInteractionAggressor.ENVIRONMENT,
            severity_multiplier=Decimal("1.00"),
        )
        self.boon = ConditionTemplateFactory(name="Celestial Warmth")
        ResonanceAlignmentBoonTier.objects.create(
            affinity_interaction=interaction, min_magnitude=1, condition_template=self.boon
        )
        # Abyssal-dominant: a Celestial place has no authored reaction to her own aura.
        self.hobb, self.sheet, _alt = self.make_shifter(
            "Hobb", room=self.room, mask_affinity=self.celestial, celestial="20.00", abyssal="80.00"
        )

    def warmed(self) -> bool:
        return ConditionInstance.objects.filter(target=self.hobb, condition=self.boon).exists()

    def walk(self, exit_name: str, *, to) -> None:
        self.telnet(self.hobb, exit_name)
        self.assertEqual(self.hobb.location, to)

    def test_only_the_celestial_mask_is_warmed_by_the_shrine(self) -> None:
        """A walk through an exit tells a telnet player no text (the room reaches the
        web client as state) and the boon carries no message of its own, so the
        journey asserts where she stands and what she holds."""
        self.walk("in", to=self.shrine)
        self.assertFalse(self.warmed())

        self.walk("out", to=self.room)
        self.shift(self.hobb)
        self.walk("in", to=self.shrine)
        self.assertTrue(self.warmed())


class TheCovenantAttackerAffinityFollowsTheAlternateSelf(_AShifter):
    """A unit on the registered ATTACKER_AFFINITY evaluator, kept because no journey
    reaches the read. The evaluator runs only on a defense-side resolution with a
    ``CombatOpponent`` attacker whose persona belongs to a character who shifts; an
    opponent is an NPC target and a player character is a participant, never an
    opponent, so no combat a player can run puts a shifter in that seat."""

    def test_the_evaluator_reads_the_attackers_acting_aura(self) -> None:
        ysmay, sheet, _alt = self.make_shifter("Ysmay", room=self.room, mask_affinity=self.abyssal)
        opponent = CombatOpponentFactory(persona=sheet.primary_persona)
        params = SituationParams(affinity=self.abyssal)
        ctx = SituationContext(
            holder=CharacterSheetFactory(),
            subject=CharacterSheetFactory(),
            target=None,
            resolution=None,
            attacker=opponent,
        )
        self.assertFalse(SITUATION_EVALUATORS[Situation.ATTACKER_AFFINITY](ctx, params))
        self.shift(ysmay)
        self.assertTrue(SITUATION_EVALUATORS[Situation.ATTACKER_AFFINITY](ctx, params))


class AnAlternateSelfWithoutAResonance(JourneyCase):
    """A unit on ``acting_aura``: every reader of it is covered by a journey above, and a
    resonance-less self only shows there as the absence of a change."""

    def test_the_acting_aura_is_the_true_aura(self) -> None:
        celestial, _primal, abyssal = ensure_canonical_affinities()
        sheet = CharacterSheetFactory()
        _true_aura(sheet)
        ActiveAlternateSelf.objects.create(
            character=sheet, alternate_self=AlternateSelfFactory(character=sheet, resonance=None)
        )
        acting = acting_aura(sheet)
        self.assertFalse(acting.is_alternate_self)
        self.assertEqual(acting.percent_for(celestial), Decimal(80))
        self.assertEqual(acting.percent_for(abyssal), Decimal(20))
        self.assertEqual(acting.dominant_affinity, celestial)


class TeachingFitKeepsReadingTheTrueAura(_AcademyCourseCase):
    """The Academy fit line reads who she is, not the self she wears.

    Her true aura is 80% Primal and the House of Dawn favors Primal, so Magister Cadwen's
    menu says the course fits her Lantern Gift and its Primal affinity. She then shifts
    into the Ashen Ysmay, an Abyssal self, and the menu says the same.
    """

    FIT = "Fits your Lantern Gift and its Primal affinity. Sessions are easier for you."

    def setUp(self) -> None:
        super().setUp()
        Affinity.objects.clear_cache()
        _celestial, self.primal, self.abyssal = ensure_canonical_affinities()
        gift = GiftFactory(name="Lantern Gift")
        CharacterGiftFactory(character=self.sheet, gift=gift)
        tradition = TraditionFactory(name="House of Dawn")
        TraditionGiftGrantFactory(tradition=tradition, gift=gift)
        tradition.favored_affinities.add(self.primal)
        self.role.teaches_tradition = tradition
        self.role.save()
        _true_aura(self.sheet, celestial="0.00", primal="80.00", abyssal="20.00")
        true_form = CharacterFormFactory(character=self.sheet, name="True", form_type=FormType.TRUE)
        CharacterFormStateFactory(character=self.sheet, active_form=true_form)
        _grant_at_will_shifting(self.sheet)
        AlternateSelfFactory(
            character=self.sheet,
            display_name=ASHEN,
            resonance=ResonanceFactory(affinity=self.abyssal),
        )

    def fit_line(self) -> str:
        """The fit line the web client is sent for the Occult course when she starts."""
        client = self.api(self.account_of(self.ysmay))
        response = client.post(
            "/api/npc-services/interactions/start/", {"role_id": self.role.pk}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        client.post("/api/npc-services/interactions/end/", {}, format="json")
        offers = {offer["label"]: offer for offer in response.data["available_offers"]}
        return offers["Course: Occult"]["price"]["fit_line"]

    def test_the_fit_line_is_the_same_in_the_abyssal_self(self) -> None:
        self.assertEqual(self.fit_line(), self.FIT)
        self.assertIn(f"You assume {ASHEN}.", self.telnet(self.ysmay, f"form shift {ASHEN}"))
        self.assertEqual(self.fit_line(), self.FIT)
