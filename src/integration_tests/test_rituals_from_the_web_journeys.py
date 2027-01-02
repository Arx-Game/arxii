"""Journeys: every ritual the Rituals page lists is begun and finished from the web (#5765).

``ThePage`` fills in the form the server sends for a ritual, the way the Rituals page and its
two dialogs do, and refuses to send what no field asked for. A journey that passes shows that
the form alone is enough: nothing here knows a service's argument names.

Names and numbers are placeholders.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from http import HTTPStatus
from typing import Any
from unittest.mock import patch

from django.test import override_settings, tag
from evennia.utils.ansi import strip_ansi

from actions.definitions.soul_tether import BOUND_SINNER
from integration_tests.harness import JourneyCase
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import (
    CharacterClassFactory,
    CharacterClassLevelFactory,
    PathFactory,
)
from world.classes.models import PathStage
from world.combat.factories import CombatEncounterFactory
from world.covenants.constants import BattleBinding, CommandTier, CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRankFactory,
    CovenantRoleFactory,
)
from world.covenants.models import (
    CharacterCovenantRole,
    Covenant,
    CovenantRiteInstance,
    MentorBond,
)
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.magic.constants import (
    GainSource,
    ParticipationRule,
    RitualExecutionKind,
    SoulTetherRole,
    TargetKind,
)
from world.magic.factories import (
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterThreadWeavingUnlockFactory,
    CharacterTraditionFactory,
    ResonanceFactory,
    ResonanceTierFactory,
    RitualOfTheDuranceFactory,
    ThreadWeavingUnlockFactory,
    TraditionFactory,
    ensure_conversion_pairs,
    place_in_active_scene,
    set_aura_split,
    wire_covenant_lifecycle_rituals,
    wire_fall_redemption_content,
    wire_ghost_tutor_content,
    wire_soul_tether_content,
    with_corruption_at_stage,
)
from world.magic.models import (
    CharacterResonance,
    FallRedemptionRecord,
    GhostTutelage,
    ResonanceConversion,
    Ritual,
    SoulTetherRescue,
    Thread,
)
from world.magic.models.sessions import RitualSession
from world.magic.seeds_sanctum import ensure_sanctification_covenant_ritual
from world.magic.seeds_touchstones import ATTUNEMENT_RITUAL_NAME, ensure_attunement_ritual
from world.magic.services.resonance import grant_resonance
from world.magic.services.soul_tether import rescuable_sinners
from world.progression.models import (
    CharacterPathHistory,
    CharacterUnlock,
    ClassLevelAdvancement,
    ClassLevelUnlock,
)
from world.relationships.factories import RelationshipTypeFactory
from world.relationships.models import CharacterRelationship
from world.roster.models import RosterTenure
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory
from world.scenes.services import create_mask
from world.seeds.character_creation import ensure_durance_registration_ritual
from world.seeds.default_rows import create_missing_default_rows, default_specs
from world.seeds.tests.content_stub import stub_content_root
from world.seeds.tests.press_helpers import seed_dev_database_with_sample_topup
from world.societies.factories import OrganizationFactory
from world.societies.membership_services import (
    active_membership_for_persona,
    ensure_default_rank_ladder,
    join_organization,
)
from world.traits.factories import CheckOutcomeFactory

RITUALS_URL = "/api/magic/rituals/"
PERFORM_URL = "/api/magic/rituals/perform/"
SESSIONS_URL = "/api/magic/rituals/sessions/"
NOT_ALONE = (
    "That cannot be done now. This ritual takes more than one person. "
    "Invite someone to perform it with you."
)
ONE_NEW_MEMBER = (
    "An induction takes in one new member. Invite each of the others to an induction of their own."
)
NOT_IN_HER_AURA = (
    "The Sinner's half of the tether needs a resonance that is in the Sinner's aura. "
    "Cancel this ritual and begin again with one that is."
)
NO_CHOICE = "You have not made a choice that this ritual requires."
#: The field types the web client can draw (``frontend/src/rituals/components/fields/index.ts``).
DRAWN_TYPES = {
    "text",
    "textarea",
    "int",
    "select",
    "scene_picker",
    "resonance_picker",
    "covenant_picker",
    "covenant_role_picker",
    "soul_tether_role_picker",
}
#: The journey that begins and finishes each ritual, by the ritual's name (``finishes``).
FINISHED_BY: dict[str, str] = {}


def finishes(ritual_name: str) -> Callable[[Callable[..., None]], Callable[..., None]]:
    """Mark the journey that begins ``ritual_name`` on the page and finishes it.

    The journey fails unless the server answered 200 to finishing that very ritual, so
    ``FINISHED_BY`` names no journey that stopped short of it.
    """

    def mark(journey: Callable[..., None]) -> Callable[..., None]:
        FINISHED_BY[ritual_name] = journey.__qualname__

        @wraps(journey)
        def run(self: _PageCase) -> None:
            journey(self)
            self.assertIn(ritual_name, self.finished)

        return run

    return mark


REFERENCE_KEYS = {
    "COVENANT": "ref_covenant_id",
    "COVENANT_ROLE": "ref_covenant_role_id",
    "ORGANIZATION": "ref_organization_id",
}


class _PageCase(JourneyCase):
    """A journey that remembers which ritual each session was begun for, and which finished."""

    def setUp(self) -> None:
        super().setUp()
        self.begun: dict[int, str] = {}
        self.finished: set[str] = set()


class ThePage:
    """The Rituals page of one player: reads each form from the server and sends its answers."""

    def __init__(self, case: _PageCase, character: Any) -> None:
        self.case = case
        self.sheet = character.sheet_data
        self.client = case.api(case.account_of(character))
        self.client.credentials(HTTP_X_CHARACTER_ID=str(self.sheet.pk))

    def rituals(self) -> list[dict[str, Any]]:
        response = self.client.get(RITUALS_URL, {"page_size": 100})
        self.case.assertEqual(response.status_code, 200, response.content)
        return response.json()["results"]

    def ritual(self, name: str) -> dict[str, Any]:
        """The page's row for the ritual ``name``, found by number: a rite whose row has a
        code name is shown in words."""
        pk = Ritual.objects.get(name=name).pk
        return next(row for row in self.rituals() if row["id"] == pk)

    def _offered_role(self, field: dict[str, Any], known: dict[str, Any], role_id: int) -> None:
        """The role picker lists the roles of the covenant type its ``depends_on`` names."""
        covenant_type = known.get(field["depends_on"])
        self.case.assertTrue(covenant_type, f"the page cannot tell the type for {field}")
        listed = self.client.get("/api/covenants/roles/", {"covenant_type": covenant_type})
        self.case.assertEqual(listed.status_code, 200, listed.content)
        self.case.assertIn(role_id, [row["id"] for row in listed.json()])

    def _answered(
        self,
        fields: list[dict[str, Any]],
        answers: dict[str, Any],
        known: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """The answers as the dialog sends them: plain values, and typed references.

        ``known`` is what the page can tell from outside these fields.
        """
        left = dict(answers)
        plain: dict[str, Any] = {}
        references: list[dict[str, Any]] = []
        sent: dict[str, Any] = {}
        for field in fields:
            self.case.assertIn(field["type"], DRAWN_TYPES, field)
            self.case.assertTrue(field.get("label"), field)
            shown_if = field.get("show_if") or {}
            if any(sent.get(key) != value for key, value in shown_if.items()):
                continue
            value = left.pop(field["name"], None)
            if value is None:
                self.case.assertFalse(field.get("required"), f"nothing answers {field}")
                continue
            if field["type"] == "select":
                offered = {choice["label"]: choice["value"] for choice in field["choices"]}
                value = offered[value]
            if field["type"] == "covenant_role_picker":
                self._offered_role(field, {**(known or {}), **sent}, value)
            sent[field["name"]] = value
            if field.get("emits_reference"):
                kind = field["emits_reference"]
                references.append({"kind": kind, REFERENCE_KEYS[kind]: value})
            else:
                plain[field["name"]] = value
        self.case.assertEqual(left, {}, "the form asks for none of these")
        return plain, references

    def begin(
        self,
        name: str,
        *invited: Any,
        answers: dict[str, Any] | None = None,
        mine: dict[str, Any] | None = None,
        covenant: Covenant | None = None,
    ) -> int:
        """Open the invitation dialog, fill it in and send it; returns the session's number.

        ``answers`` are the ritual's own fields and ``mine`` are the choices every participant
        makes. ``covenant`` is given when the dialog was opened from that covenant's page.
        """
        ritual = self.ritual(name)
        self.case.assertNotEqual(ritual["participation_rule"], ParticipationRule.SINGLE_ACTOR)
        form = ritual["input_schema"] or {"fields": []}
        given = []
        fields = form["fields"]
        if covenant is not None:
            given = [{"kind": "COVENANT", "ref_covenant_id": covenant.pk}]
            fields = [f for f in fields if f.get("emits_reference") != "COVENANT"]
        plain, references = self._answered(fields, answers or {})
        own_fields = [
            field
            for field in form.get("participant_fields", [])
            if field.get("applies_to") != "candidate_only"
        ]
        own, own_references = self._answered(own_fields, mine or {}, plain)
        response = self.client.post(
            SESSIONS_URL,
            {
                "ritual_id": ritual["id"],
                "invitee_persona_ids": [each.sheet_data.primary_persona.pk for each in invited],
                "session_kwargs": plain,
                "session_references": given + references,
                "initiator_participant_kwargs": own,
                "initiator_references": own_references,
            },
            format="json",
        )
        self.case.assertEqual(response.status_code, 201, response.content)
        session_id = response.json()["id"]
        self.case.begun[session_id] = name
        return session_id

    def accept(self, session_id: int, mine: dict[str, Any] | None = None) -> None:
        session = self.client.get(f"{SESSIONS_URL}{session_id}/").json()
        known = dict(session["session_kwargs"])
        for reference in session["session_references"]:
            if reference["kind"] == "COVENANT":
                known["session.target_covenant.covenant_type"] = reference.get("covenant_type")
        own, references = self._answered(session["participant_fields"], mine or {}, known)
        response = self.client.post(
            f"{SESSIONS_URL}{session_id}/accept/",
            {"participant_kwargs": own, "references": references},
            format="json",
        )
        self.case.assertEqual(response.status_code, 200, response.content)

    def fire(self, session_id: int) -> Any:
        return self.client.post(f"{SESSIONS_URL}{session_id}/fire/", {}, format="json")

    def finish(self, session_id: int) -> None:
        response = self.fire(session_id)
        self.case.assertEqual(response.status_code, 200, response.content)
        self.case.assertFalse(RitualSession.objects.filter(pk=session_id).exists())
        self.case.finished.add(self.case.begun[session_id])

    def offered(self, name: str) -> list[str]:
        """What the form of a ritual for one person lists in its one pick."""
        (field,) = self.ritual(name)["input_schema"]["fields"]
        self.case.assertEqual(field["type"], "select", field)
        return [choice["label"] for choice in field["choices"]]

    def perform(self, name: str, answers: dict[str, Any] | None = None) -> Any:
        """Open the dialog for one person, fill it in and send it."""
        ritual = self.ritual(name)
        self.case.assertEqual(ritual["participation_rule"], ParticipationRule.SINGLE_ACTOR)
        form = ritual["input_schema"] or {"fields": []}
        plain, references = self._answered(form["fields"], answers or {})
        self.case.assertEqual(references, [])
        response = self.send_perform(ritual["id"], plain)
        if response.status_code == HTTPStatus.OK:
            self.case.finished.add(name)
        return response

    def send_perform(self, ritual_id: int, kwargs: dict[str, Any] | None = None) -> Any:
        return self.client.post(
            f"{PERFORM_URL}?character_sheet={self.sheet.pk}",
            {"ritual_id": ritual_id, "kwargs": kwargs or {}},
            format="json",
        )


@override_settings(SEED_SAMPLE_CONTENT=True)
class _SeededRituals(_PageCase):
    """Ysmay, Corvin and Wren stand in one room, in a game with every ritual seeded."""

    def setUp(self) -> None:
        super().setUp()
        wire_soul_tether_content()
        wire_covenant_lifecycle_rituals()
        wire_fall_redemption_content()
        wire_ghost_tutor_content()
        ensure_attunement_ritual()
        ensure_durance_registration_ritual()
        ensure_sanctification_covenant_ritual()
        RitualOfTheDuranceFactory()
        self.room = self.make_room("The Lantern")
        self.ysmay, self.corvin, self.wren = (
            self.make_player(name, room=self.room) for name in ("Ysmay", "Corvin", "Wren")
        )
        for character in (self.ysmay, self.corvin, self.wren):
            # A character with no aura is shown the hedge rites only.
            set_aura_split(
                CharacterAuraFactory(character=character.sheet_data),
                celestial="10",
                primal="80",
                abyssal="10",
            )
        self.ysmay_page, self.corvin_page = ThePage(self, self.ysmay), ThePage(self, self.corvin)
        self.class_ = CharacterClassFactory()

    def _level(self, character: Any, level: int) -> None:
        CharacterClassLevelFactory(
            character=character.sheet_data,
            character_class=self.class_,
            level=level,
            is_primary=True,
        )


@tag("regression")
class AGroupRitualIsNotPerformedAlone(_SeededRituals):
    """Regression for #5765."""

    def test_it_is_refused_in_words_on_the_web_and_at_the_command_line(self) -> None:
        group = Ritual.objects.exclude(participation_rule=ParticipationRule.SINGLE_ACTOR)
        self.assertGreaterEqual(group.count(), 10)
        self.assertEqual(
            set(group.values_list("participation_rule", flat=True)),
            set(ParticipationRule.values) - {ParticipationRule.SINGLE_ACTOR},
        )
        for ritual in group:
            with self.subTest(ritual=ritual.name):
                response = self.ysmay_page.send_perform(ritual.pk)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json(), {"detail": NOT_ALONE})
                told = strip_ansi(self.telnet(self.ysmay, f"ritual {ritual.name}"))
                self.assertEqual(told, NOT_ALONE)

    def test_a_ritual_for_one_person_without_its_choice_is_refused_in_words(self) -> None:
        for name in (
            "Ritual of Falling",
            "Summon Ghostly Tutor",
            ATTUNEMENT_RITUAL_NAME,
            "soul_tether_rescue",
        ):
            with self.subTest(ritual=name):
                ritual = Ritual.objects.get(name=name)
                response = self.ysmay_page.send_perform(ritual.pk)
                self.assertEqual(response.status_code, 400, response.content)
                told = strip_ansi(self.telnet(self.ysmay, f"ritual {name}"))
                self.assertEqual(told, NO_CHOICE)


@tag("regression")
class EverySeededFormCanBeDrawn(_SeededRituals):
    """Regression for #5765."""

    def test_every_field_has_a_type_a_label_and_its_choices(self) -> None:
        shown = Ritual.objects.filter(client_hosted=False).exclude(
            execution_kind=RitualExecutionKind.SCENE_ACTION
        )
        self.assertGreaterEqual(shown.count(), 12)
        for name in shown.values_list("name", flat=True):
            form = self.ysmay_page.ritual(name)["input_schema"] or {"fields": []}
            for field in [*form["fields"], *form.get("participant_fields", [])]:
                with self.subTest(ritual=name, field=field["name"]):
                    self.assertIn(field["type"], DRAWN_TYPES)
                    self.assertTrue(field["label"])
                    if field["type"] == "select":
                        self.assertIsInstance(field["choices"], list)

    def test_only_the_rites_with_a_button_on_the_covenants_page_point_there(self) -> None:
        pointed = {
            row["name"]
            for row in self.ysmay_page.client.get(RITUALS_URL, {"page_size": 100}).json()["results"]
            if row.get("begun_on_covenant_page")
        }
        self.assertEqual(pointed, {"Covenant Induction", "Call the Banners", "Renew the Oath"})


@tag("regression")
class SwearingACovenant(_SeededRituals):
    """Regression for #5765."""

    def setUp(self) -> None:
        super().setUp()
        self.shield, self.blade = (
            CovenantRoleFactory(name=name, covenant_type=CovenantType.DURANCE)
            for name in ("Shield", "Blade")
        )
        self._level(self.ysmay, 4)
        self._level(self.corvin, 4)
        self._level(self.wren, 1)

    def _roles(self, covenant: Covenant) -> dict[int, str]:
        rows = CharacterCovenantRole.objects.filter(covenant=covenant, left_at__isnull=True)
        return {row.character_sheet_id: row.covenant_role.name for row in rows}

    def _covenant(self, **fields: Any) -> Covenant:
        """A covenant Ysmay leads and Corvin belongs to."""
        covenant = CovenantFactory(level=4, **fields)
        role = CovenantRoleFactory(covenant_type=covenant.covenant_type)
        leader = CovenantRankFactory(covenant=covenant, tier=1, can_invite=True)
        member = CovenantRankFactory(covenant=covenant, tier=2)
        for character, rank in ((self.ysmay, leader), (self.corvin, member)):
            CharacterCovenantRoleFactory(
                character_sheet=character.sheet_data,
                covenant=covenant,
                covenant_role=role,
                rank=rank,
            )
        return covenant

    @finishes("Covenant Formation")
    def test_a_covenant_is_founded_with_the_roles_both_founders_chose(self) -> None:
        session = self.ysmay_page.begin(
            "Covenant Formation",
            self.corvin,
            answers={
                "name": "The Lantern Oath",
                "covenant_type": CovenantType.DURANCE.label,
                "sworn_objective": "Keep the light.",
            },
            mine={"chosen_covenant_role": self.shield.pk},
        )
        self.corvin_page.accept(session, {"chosen_covenant_role": self.blade.pk})
        self.ysmay_page.finish(session)

        covenant = Covenant.objects.get(name="The Lantern Oath")
        self.assertEqual(covenant.covenant_type, CovenantType.DURANCE)
        self.assertEqual(
            self._roles(covenant),
            {self.ysmay.sheet_data.pk: "Shield", self.corvin.sheet_data.pk: "Blade"},
        )

    @tag("regression")
    def test_a_covenant_is_founded_at_the_command_line(self) -> None:
        """Regression for #6284. No words gave the name, the type, the oath or the vows."""
        draft = "ritual draft Covenant Formation invite=Corvin"
        self.assertIn("name=, type=, oath=", self.telnet(self.ysmay, draft))
        # A court needs a leader, which no founding rite names, so it could never fire.
        court = f"{draft} name=The Iron Court type=court oath=Kneel."
        self.assertIn("type= must be one of: durance, battle.", self.telnet(self.ysmay, court))
        battle = f"{draft} name=The Iron Muster type=battle oath=Hold the pass."
        self.assertIn(
            "binding= must be one of: standing, campaign.", self.telnet(self.ysmay, battle)
        )
        draft += " name=The Lantern Oath type=durance oath=Keep the light."
        self.assertIn("Vows: Blade,", self.telnet(self.ysmay, draft))
        self.telnet(self.ysmay, f"{draft} role=Shield")
        session = RitualSession.objects.get().pk
        self.telnet(self.corvin, f"ritual join {session} role=Blade")
        self.telnet(self.ysmay, f"ritual fire {session}")
        self.assertEqual(
            self._roles(Covenant.objects.get(name="The Lantern Oath")),
            {self.ysmay.sheet_data.pk: "Shield", self.corvin.sheet_data.pk: "Blade"},
        )

    @tag("regression")
    def test_a_member_who_vouches_is_asked_for_no_vow(self) -> None:
        """Regression for #6284. A full member was asked for a vow they already have."""
        covenant = self._covenant(covenant_type=CovenantType.DURANCE)
        self._level(odalys := self.make_player("Odalys", room=self.room), 4)
        session = self.ysmay_page.begin(
            "Covenant Induction", odalys, self.corvin, covenant=covenant
        )

        def asked(character: Any) -> list[str]:
            page = self.api_as(character).get(f"{SESSIONS_URL}{session}/")
            self.assertEqual(page.status_code, 200, page.content)
            return [field["name"] for field in page.json()["participant_fields"]]

        self.assertEqual(asked(self.corvin), [])
        self.assertEqual(asked(odalys), ["chosen_covenant_role"])
        self.telnet(self.corvin, f"ritual join {session}")
        self.telnet(odalys, f"ritual join {session} role=Blade")
        self.telnet(self.ysmay, f"ritual fire {session}")
        self.assertEqual(self._roles(covenant)[odalys.sheet_data.pk], "Blade")

    def test_a_battle_covenant_is_founded_with_its_binding(self) -> None:
        banner = CovenantRoleFactory(name="Banner", covenant_type=CovenantType.BATTLE)
        form = self.ysmay_page.ritual("Covenant Formation")["input_schema"]
        binding = next(f for f in form["fields"] if f["name"] == "battle_binding")
        self.assertTrue(binding["required"])
        session = self.ysmay_page.begin(
            "Covenant Formation",
            self.corvin,
            answers={
                "name": "The Iron Muster",
                "covenant_type": CovenantType.BATTLE.label,
                "battle_binding": BattleBinding.STANDING.label,
                "sworn_objective": "Hold the pass.",
            },
            mine={"chosen_covenant_role": banner.pk},
        )
        self.corvin_page.accept(session, {"chosen_covenant_role": banner.pk})
        self.ysmay_page.finish(session)
        covenant = Covenant.objects.get(name="The Iron Muster")
        self.assertEqual(covenant.battle_binding, BattleBinding.STANDING)

    @finishes("Covenant Induction")
    def test_a_member_is_inducted_from_the_covenants_page(self) -> None:
        """Three players: two found the covenant, and the third is inducted into it."""
        founding = self.ysmay_page.begin(
            "Covenant Formation",
            self.corvin,
            answers={
                "name": "The Lantern Oath",
                "covenant_type": CovenantType.DURANCE.label,
                "sworn_objective": "Keep the light.",
            },
            mine={"chosen_covenant_role": self.shield.pk},
        )
        self.corvin_page.accept(founding, {"chosen_covenant_role": self.blade.pk})
        self.ysmay_page.finish(founding)
        covenant = Covenant.objects.get(name="The Lantern Oath")
        odalys = self.make_player("Odalys", room=self.room)
        # A new covenant is level 1, and only a character near its level may join it.
        self._level(odalys, 1)
        lantern = CovenantRoleFactory(name="Lantern", covenant_type=CovenantType.DURANCE)

        session = self.ysmay_page.begin("Covenant Induction", odalys, covenant=covenant)
        ThePage(self, odalys).accept(session, {"chosen_covenant_role": lantern.pk})
        self.ysmay_page.finish(session)

        # Exactly these three: ``_roles`` reads every active member of the covenant.
        self.assertEqual(
            self._roles(covenant),
            {
                self.ysmay.sheet_data.pk: "Shield",
                self.corvin.sheet_data.pk: "Blade",
                odalys.sheet_data.pk: "Lantern",
            },
        )
        members = self.corvin_page.client.get(
            "/api/covenants/character-roles/", {"covenant": covenant.pk}
        )
        self.assertEqual(members.status_code, 200, members.content)
        self.assertEqual(members.json()["count"], 3)

    @finishes("Call the Banners")
    def test_the_banners_are_called_from_the_covenants_page(self) -> None:
        covenant = self._covenant(
            covenant_type=CovenantType.BATTLE,
            battle_binding=BattleBinding.STANDING,
            is_dormant=True,
        )
        session = self.ysmay_page.begin(
            "Call the Banners",
            self.corvin,
            answers={"declaration": "To war."},
            covenant=covenant,
        )
        self.corvin_page.accept(session)
        self.ysmay_page.finish(session)
        covenant.refresh_from_db()
        self.assertFalse(covenant.is_dormant)

    @finishes("Renew the Oath")
    def test_the_oath_is_renewed_in_a_fight_from_the_covenants_page(self) -> None:
        covenant = self._covenant(covenant_type=CovenantType.DURANCE)
        session = self.ysmay_page.begin("Renew the Oath", self.corvin, covenant=covenant)
        self.corvin_page.accept(session)
        # Outside a fight the rite answers in words, on the web and at the command line.
        refused = self.ysmay_page.fire(session)
        self.assertEqual(refused.status_code, 400, refused.content)
        told = strip_ansi(self.telnet(self.ysmay, f"ritual fire {session}"))
        self.assertEqual(told, refused.json()["detail"])

        scene = SceneFactory(room=self.room, is_active=True)
        CombatEncounterFactory(room=self.room, scene=scene, status=RoundStatus.DECLARING)
        self.ysmay_page.finish(session)
        self.assertEqual(CovenantRiteInstance.objects.get().covenant, covenant)

    @finishes("Mentor's Vow")
    def test_a_mentors_vow_makes_the_higher_level_the_mentor_whoever_begins_it(self) -> None:
        covenant = self._covenant(covenant_type=CovenantType.DURANCE)
        wren_page = ThePage(self, self.wren)
        for page, other, other_page in (
            (self.ysmay_page, self.wren, wren_page),
            (wren_page, self.ysmay, self.ysmay_page),
        ):
            with self.subTest(began=page.sheet.pk):
                MentorBond.objects.all().delete()
                session = page.begin(
                    "Mentor's Vow", other, answers={"target_covenant": covenant.pk}
                )
                other_page.accept(session)
                page.finish(session)
                bond = MentorBond.objects.get()
                self.assertEqual(
                    (bond.covenant, bond.mentor_sheet, bond.sidekick_sheet),
                    (covenant, self.ysmay.sheet_data, self.wren.sheet_data),
                )

    def test_a_player_of_two_characters_begins_as_the_one_the_tab_plays(self) -> None:
        odalys = self.make_player("Odalys", room=self.room)
        CharacterAuraFactory(character=odalys.sheet_data)
        self._level(odalys, 4)
        tenure = RosterTenure.objects.get(roster_entry__character_sheet=odalys.sheet_data)
        tenure.player_data = RosterTenure.objects.get(
            roster_entry__character_sheet=self.ysmay.sheet_data
        ).player_data
        tenure.save()
        page = ThePage(self, odalys)
        page.client = self.api(self.account_of(self.ysmay))
        page.client.credentials(HTTP_X_CHARACTER_ID=str(odalys.sheet_data.pk))
        session = page.begin(
            "Covenant Formation",
            self.corvin,
            answers={
                "name": "The Second Oath",
                "covenant_type": CovenantType.DURANCE.label,
                "sworn_objective": "Keep the light.",
            },
            mine={"chosen_covenant_role": self.shield.pk},
        )
        self.corvin_page.accept(session, {"chosen_covenant_role": self.blade.pk})
        page.finish(session)
        self.assertEqual(
            self._roles(Covenant.objects.get(name="The Second Oath")),
            {odalys.sheet_data.pk: "Shield", self.corvin.sheet_data.pk: "Blade"},
        )

    def _refused(self, session: int, words: str) -> None:
        response = self.ysmay_page.fire(session)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["detail"], words)
        self.assertTrue(RitualSession.objects.filter(pk=session).exists())

    def test_a_name_that_is_too_long_is_refused_in_words(self) -> None:
        session = self.ysmay_page.begin(
            "Covenant Formation",
            self.corvin,
            answers={
                "name": "L" * 121,
                "covenant_type": CovenantType.DURANCE.label,
                "sworn_objective": "Keep the light.",
            },
            mine={"chosen_covenant_role": self.shield.pk},
        )
        self.corvin_page.accept(session, {"chosen_covenant_role": self.blade.pk})
        self._refused(
            session, "A covenant's name can have up to 120 characters. Choose a shorter one."
        )

    def test_a_member_cannot_be_inducted_again(self) -> None:
        covenant = self._covenant(covenant_type=CovenantType.DURANCE)
        session = self.ysmay_page.begin("Covenant Induction", self.corvin, covenant=covenant)
        self.corvin_page.accept(session)
        self._refused(
            session,
            "Only someone who is not yet a full member can be inducted. "
            "Invite someone else, or wait until they accept.",
        )

    def test_a_member_who_vouches_does_not_stand_in_the_way(self) -> None:
        covenant = self._covenant(covenant_type=CovenantType.DURANCE)
        odalys = self.make_player("Odalys", room=self.room)
        self._level(odalys, 4)
        session = self.ysmay_page.begin(
            "Covenant Induction", self.corvin, odalys, covenant=covenant
        )
        self.corvin_page.accept(session)
        ThePage(self, odalys).accept(session, {"chosen_covenant_role": self.shield.pk})
        self.ysmay_page.finish(session)
        roles = self._roles(covenant)
        self.assertEqual(roles[odalys.sheet_data.pk], "Shield")
        self.assertEqual(len(roles), 3)

    def test_an_induction_does_not_take_two_new_people(self) -> None:
        covenant = self._covenant(covenant_type=CovenantType.DURANCE)
        odalys = self.make_player("Odalys", room=self.room)
        # A member under a mask is a new face too, so the answer does not tell who wears it.
        stag = create_mask(self.corvin.sheet_data, name="the Stag")
        for other in (odalys.sheet_data.primary_persona, stag):
            with self.subTest(other=other.name):
                response = self.ysmay_page.client.post(
                    SESSIONS_URL,
                    {
                        "ritual_id": Ritual.objects.get(name="Covenant Induction").pk,
                        "invitee_persona_ids": [self.wren.sheet_data.primary_persona.pk, other.pk],
                        "session_references": [
                            {"kind": "COVENANT", "ref_covenant_id": covenant.pk}
                        ],
                    },
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json()["detail"], ONE_NEW_MEMBER)
        self.assertFalse(RitualSession.objects.exists())

    def test_two_commanders_cannot_answer_the_banners_together(self) -> None:
        covenant = self._covenant(
            covenant_type=CovenantType.BATTLE,
            battle_binding=BattleBinding.STANDING,
            is_dormant=True,
        )
        supreme = CovenantRoleFactory(
            covenant_type=CovenantType.BATTLE, command_tier=CommandTier.SUPREME
        )
        for member in CharacterCovenantRole.objects.filter(covenant=covenant):
            member.covenant_role = supreme
            member.save()
        CharacterCovenantRoleFactory(
            character_sheet=self.wren.sheet_data,
            covenant=covenant,
            covenant_role=CovenantRoleFactory(covenant_type=CovenantType.BATTLE),
            rank=covenant.ranks.get(tier=2),
        )
        session = self.ysmay_page.begin(
            "Call the Banners",
            self.corvin,
            answers={"declaration": "To war."},
            covenant=covenant,
        )
        self.corvin_page.accept(session)
        # The same answer twice: a refusal that left the covenant risen in memory would answer
        # the second time that it is risen already.
        for _attempt in range(2):
            self._refused(
                session,
                "Only one Supreme Commander and one Champion can answer the banners. "
                "Cancel this ritual and begin again without the second one.",
            )
        self.assertTrue(covenant.is_dormant)

        # She does what the refusal says.
        cancelled = self.ysmay_page.client.delete(f"{SESSIONS_URL}{session}/")
        self.assertEqual(cancelled.status_code, 204, cancelled.content)
        again = self.ysmay_page.begin(
            "Call the Banners",
            self.wren,
            answers={"declaration": "To war."},
            covenant=covenant,
        )
        ThePage(self, self.wren).accept(again)
        self.ysmay_page.finish(again)
        covenant.refresh_from_db()
        self.assertFalse(covenant.is_dormant)

    def test_a_ritual_for_two_does_not_take_three(self) -> None:
        covenant = self._covenant(covenant_type=CovenantType.DURANCE)
        ritual = Ritual.objects.get(name="Mentor's Vow")
        response = self.ysmay_page.client.post(
            SESSIONS_URL,
            {
                "ritual_id": ritual.pk,
                "invitee_persona_ids": [
                    each.sheet_data.primary_persona.pk for each in (self.corvin, self.wren)
                ],
                "session_references": [{"kind": "COVENANT", "ref_covenant_id": covenant.pk}],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(
            response.json()["detail"],
            "This ritual needs a different number of participants.",
        )
        self.assertFalse(RitualSession.objects.exists())


@tag("regression")
class JoiningAndRising(_SeededRituals):
    """Regression for #5765."""

    @finishes("Organization Induction")
    def test_a_guild_inducts_a_member(self) -> None:
        guild = OrganizationFactory(name="The Lamplighters")
        ladder = ensure_default_rank_ladder(guild)
        join_organization(guild, self.ysmay.sheet_data.primary_persona, rank=ladder[0])
        # One she belongs to and may not lead is not offered.
        other = OrganizationFactory(name="The Ferrymen")
        join_organization(
            other,
            self.ysmay.sheet_data.primary_persona,
            rank=ensure_default_rank_ladder(other)[-1],
        )
        form = self.ysmay_page.ritual("Organization Induction")["input_schema"]
        self.assertEqual(
            [choice["label"] for choice in form["fields"][0]["choices"]], ["The Lamplighters"]
        )
        session = self.ysmay_page.begin(
            "Organization Induction", self.corvin, answers={"organization": "The Lamplighters"}
        )
        self.corvin_page.accept(session)
        self.ysmay_page.finish(session)
        self.assertIsNotNone(
            active_membership_for_persona(guild, self.corvin.sheet_data.primary_persona)
        )

    def test_a_guild_member_without_the_rank_is_refused_in_words(self) -> None:
        guild = OrganizationFactory(name="The Lamplighters")
        ensure_default_rank_ladder(guild)
        join_organization(guild, self.corvin.sheet_data.primary_persona)
        ritual = Ritual.objects.get(name="Organization Induction")
        response = self.corvin_page.client.post(
            SESSIONS_URL,
            {
                "ritual_id": ritual.pk,
                "invitee_persona_ids": [self.wren.sheet_data.primary_persona.pk],
                "session_references": [{"kind": "ORGANIZATION", "ref_organization_id": guild.pk}],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.content)
        told = strip_ansi(
            self.telnet(
                self.corvin,
                "ritual draft Organization Induction invite=Wren organization=The Lamplighters",
            )
        )
        self.assertEqual(told, response.json()["detail"])

    @finishes("Ritual of the Durance")
    def test_the_durance_raises_the_one_who_was_invited(self) -> None:
        path = PathFactory(stage=PathStage.PROSPECT)
        for character, level in ((self.ysmay, 10), (self.corvin, 1)):
            self._level(character, level)
            CharacterPathHistory.objects.create(character=character.sheet_data, path=path)
        session = self.ysmay_page.begin("Ritual of the Durance", self.corvin)
        self.corvin_page.accept(session)
        SceneFactory(room=self.room, is_active=True)
        refused = self.ysmay_page.fire(session)
        self.assertEqual(refused.status_code, 400, refused.content)
        ClassLevelUnlock.objects.create(character_class=self.class_, target_level=2)
        CharacterUnlock.objects.create(
            character=self.corvin.sheet_data, character_class=self.class_, target_level=2
        )
        with patch(
            "world.progression.services.spends.check_requirements_for_unlock",
            return_value=(True, []),
        ):
            self.ysmay_page.finish(session)
        self.assertEqual(
            ClassLevelAdvancement.objects.get().character_sheet, self.corvin.sheet_data
        )

    @finishes("Ritual of the Durance: Registration")
    def test_the_registration_enters_the_one_who_was_invited(self) -> None:
        OrganizationFactory(name="Shroudwatch Academy")
        SceneFactory(room=self.room, is_active=True)
        session = self.ysmay_page.begin("Ritual of the Durance: Registration", self.corvin)
        self.corvin_page.accept(session)
        self.ysmay_page.finish(session)
        sheet = self.corvin.sheet_data
        sheet.refresh_from_db()
        self.assertIsNotNone(sheet.durance_entered_at)


@tag("regression")
class BindingASoulTether(_SeededRituals):
    """Regression for #5765. Ysmay is Abyssal and holds two resonances."""

    def setUp(self) -> None:
        super().setUp()
        _celestial, primal, abyssal = ensure_conversion_pairs()
        self.ruin = ResonanceFactory(name="Ruin", affinity=abyssal)
        self.dusk = ResonanceFactory(name="Dusk", affinity=abyssal)
        self.moss = ResonanceFactory(name="Moss", affinity=primal)
        set_aura_split(self.ysmay.sheet_data.aura, celestial="10", primal="10", abyssal="80")
        for resonance in (self.ruin, self.dusk):
            row = CharacterResonanceFactory(
                character_sheet=self.ysmay.sheet_data, resonance=resonance
            )
            if row.pk == resonance.pk:
                # Two numbers that agree by chance would hide a page that sends the wrong one.
                row.delete()
                CharacterResonanceFactory(
                    character_sheet=self.ysmay.sheet_data, resonance=resonance
                )
        CharacterThreadWeavingUnlockFactory(
            character=self.ysmay.sheet_data,
            unlock=ThreadWeavingUnlockFactory(
                target_kind=TargetKind.RELATIONSHIP_TRACK,
                unlock_type=RelationshipTypeFactory(),
                unlock_trait=None,
            ),
        )

    def _bind(self) -> None:
        # The picker lists her resonances and sends the number of the one she picks.
        rows = self.ysmay_page.client.get(
            "/api/magic/character-resonances/", {"character_sheet": self.ysmay.sheet_data.pk}
        ).json()
        picked = next(row for row in rows if row["resonance_name"] == "Dusk")
        self.assertNotEqual(picked["id"], picked["resonance"])
        session = self.ysmay_page.begin(
            "accept_soul_tether",
            self.corvin,
            answers={"resonance_id": picked["resonance"]},
            mine={"soul_tether_role": SoulTetherRole.SINNER},
        )
        self.corvin_page.accept(session, {"soul_tether_role": SoulTetherRole.SINEATER})
        self.ysmay_page.finish(session)

    @finishes("accept_soul_tether")
    def test_the_tether_holds_the_resonance_that_was_picked(self) -> None:
        self._bind()
        bond = CharacterRelationship.objects.get(
            source=self.ysmay.sheet_data, target=self.corvin.sheet_data
        )
        self.assertTrue(bond.is_soul_tether)
        self.assertEqual(bond.soul_tether_role, SoulTetherRole.SINNER)
        thread = Thread.objects.get(
            owner=self.ysmay.sheet_data, target_kind=TargetKind.RELATIONSHIP_CAPSTONE
        )
        self.assertEqual(thread.resonance, self.dusk)

    def _sineater_begins(self) -> int:
        """Corvin, who has Moss in his aura, begins as the Sineater and picks it."""
        CharacterResonanceFactory(character_sheet=self.corvin.sheet_data, resonance=self.moss)
        return self.corvin_page.begin(
            "accept_soul_tether",
            self.ysmay,
            answers={"resonance_id": self.moss.pk},
            mine={"soul_tether_role": SoulTetherRole.SINEATER},
        )

    def _halves(self) -> dict[int, str]:
        threads = Thread.objects.filter(target_kind=TargetKind.RELATIONSHIP_CAPSTONE)
        return {thread.owner_id: thread.resonance.name for thread in threads}

    def test_each_half_holds_what_its_own_player_picked_when_the_sineater_begins(self) -> None:
        session = self._sineater_begins()
        self.ysmay_page.accept(
            session,
            {"soul_tether_role": SoulTetherRole.SINNER, "sinner_resonance_id": self.dusk.pk},
        )
        self.corvin_page.finish(session)
        self.assertEqual(
            self._halves(),
            {self.ysmay.sheet_data.pk: "Dusk", self.corvin.sheet_data.pk: "Moss"},
        )

    def test_the_sinner_answers_the_sineater_at_the_command_line(self) -> None:
        session = self._sineater_begins()
        self.telnet(self.ysmay, f"ritual join {session} role=sinner resonance=Dusk")
        self.corvin_page.finish(session)
        self.assertEqual(
            self._halves(),
            {self.ysmay.sheet_data.pk: "Dusk", self.corvin.sheet_data.pk: "Moss"},
        )

    def test_a_resonance_the_sinner_does_not_have_is_refused(self) -> None:
        """Moss is in the Sineater's aura alone; Ysmay names it, or names nothing."""
        for picked, words in ((self.moss.pk, NOT_IN_HER_AURA), (None, NO_CHOICE)):
            with self.subTest(picked=picked):
                CharacterResonance.objects.filter(character_sheet=self.corvin.sheet_data).delete()
                session = self._sineater_begins()
                answer = {"soul_tether_role": SoulTetherRole.SINNER}
                if picked is not None:
                    answer["sinner_resonance_id"] = picked
                accepted = self.ysmay_page.client.post(
                    f"{SESSIONS_URL}{session}/accept/",
                    {"participant_kwargs": answer},
                    format="json",
                )
                self.assertEqual(accepted.status_code, 200, accepted.content)
                refused = self.corvin_page.fire(session)
                self.assertEqual(refused.status_code, 400, refused.content)
                self.assertEqual(refused.json()["detail"], words)
                self.assertEqual(self._halves(), {})

    def _ask_the_rescue_route(self, sinner: Any, scene: Any) -> Any:
        """Corvin sends a Sinner's number to the route of its own that the rescue also has."""
        return self.corvin_page.client.post(
            "/api/magic/soul-tether/rescue/",
            {
                "sinner_sheet_id": sinner.sheet_data.pk,
                "resonance_id": self.dusk.pk,
                "scene_id": scene.pk,
            },
            format="json",
        )

    @finishes("soul_tether_rescue")
    def test_the_sineater_pulls_the_sinner_back(self) -> None:
        """Regression for #5765."""
        self._bind()
        CharacterResonanceFactory(
            character_sheet=self.corvin.sheet_data, resonance=self.dusk, balance=1000
        )
        place_in_active_scene(self.ysmay.sheet_data, self.corvin.sheet_data)
        ritual = Ritual.objects.get(name="soul_tether_rescue")
        pick = {"sinner_sheet_id": self.ysmay.sheet_data.pk}
        # Below stage 3 there is nobody to rescue.
        self.assertEqual(self.corvin_page.offered("soul_tether_rescue"), [])
        refused = self.corvin_page.send_perform(ritual.pk, pick)
        self.assertEqual(refused.status_code, 400, refused.content)
        with_corruption_at_stage(self.ysmay.sheet_data, self.dusk, stage=3)
        self.assertEqual(self.corvin_page.offered("soul_tether_rescue"), ["Ysmay"])
        # The tether binds the people, so it holds whatever she wears (ADR-5403-D).
        create_mask(self.ysmay.sheet_data, name="Stag mask")
        [shown] = self.corvin_page.offered("soul_tether_rescue")
        self.assertIn("Stag mask", shown)
        self.assertEqual(BOUND_SINNER.offered(self.corvin, {}), [self.ysmay.sheet_data])
        with self.assertNumQueries(2):
            self.assertEqual(rescuable_sinners(self.corvin.sheet_data), [self.ysmay.sheet_data])
        # Nobody else under a mask is his to rescue.
        create_mask(self.wren.sheet_data, name="Hound mask")
        told = strip_ansi(self.telnet(self.corvin, "sineater rescue Hound mask"))
        self.assertEqual(told, "'Hound mask' not found.")
        with force_check_outcome(CheckOutcomeFactory(name="Success", success_level=1)):
            response = self.corvin_page.perform("soul_tether_rescue", {"sinner_sheet_id": shown})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(SoulTetherRescue.objects.get().sinner_sheet, self.ysmay.sheet_data)
        self.assertIn("Stag mask", response.json()["message"])

    def test_a_refused_rescue_says_nothing_of_a_strangers_corruption(self) -> None:
        """Regression for #5765. No tether binds Wren to him, whatever her corruption is."""
        scene = place_in_active_scene(self.wren.sheet_data, self.corvin.sheet_data)
        told = []
        for stage in (0, 3):
            if stage:
                with_corruption_at_stage(self.wren.sheet_data, self.dusk, stage=stage)
            refused = self._ask_the_rescue_route(self.wren, scene)
            self.assertEqual(refused.status_code, 400, refused.content)
            told.append(refused.json())
        self.assertEqual(told, [["These two characters have no Soul Tether."]] * 2)


@tag("regression")
class RitualsForOnePerson(_SeededRituals):
    """Regression for #5765."""

    @finishes("Ritual of Falling")
    def test_she_falls_to_the_affinity_she_picks(self) -> None:
        """Regression for #5765."""
        celestial, primal, _abyssal = ensure_conversion_pairs()
        bright = ResonanceFactory(name="Bright", affinity=celestial)
        moss = ResonanceFactory(name="Moss", affinity=primal)
        ResonanceConversion.objects.create(
            source_resonance=bright, target_affinity=primal, target_resonance=moss
        )
        set_aura_split(self.ysmay.sheet_data.aura, celestial="56", primal="44", abyssal="0")
        grant_resonance(self.ysmay.sheet_data, bright, 100, source=GainSource.STAFF_GRANT)
        grant_resonance(self.ysmay.sheet_data, moss, 80, source=GainSource.STAFF_GRANT)
        # Celestial is what she is already and she holds no Abyss, so Primal is the one path.
        self.assertEqual(self.ysmay_page.offered("Ritual of Falling"), [primal.name])
        response = self.ysmay_page.perform("Ritual of Falling", {"target_affinity": primal.name})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(FallRedemptionRecord.objects.get().to_affinity, primal)

    @finishes("Summon Ghostly Tutor")
    def test_she_summons_the_tutor_of_her_own_tradition(self) -> None:
        """Regression for #5765."""
        tradition = TraditionFactory(name="The Ashen Court")
        TraditionFactory(name="The Dawn Vigil")
        CharacterTraditionFactory(character=self.ysmay.sheet_data, tradition=tradition)
        # While staff have the tradition switched off, neither the page nor telnet offers it.
        tradition.is_active = False
        tradition.save()
        form = self.ysmay_page.ritual("Summon Ghostly Tutor")["input_schema"]
        self.assertEqual(form["fields"][0]["choices"], [])
        tradition.is_active = True
        tradition.save()
        form = self.ysmay_page.ritual("Summon Ghostly Tutor")["input_schema"]
        self.assertEqual(
            [choice["label"] for choice in form["fields"][0]["choices"]], ["The Ashen Court"]
        )
        response = self.ysmay_page.perform(
            "Summon Ghostly Tutor", {"tradition_id": "The Ashen Court"}
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(GhostTutelage.objects.get().tradition, tradition)
        # A tutor who answers already is not summoned again.
        self.assertEqual(self.ysmay_page.offered("Summon Ghostly Tutor"), [])

    @finishes(ATTUNEMENT_RITUAL_NAME)
    def test_she_attunes_an_item_she_holds(self) -> None:
        """Regression for #5765."""
        moss = ResonanceFactory(name="Moss")
        CharacterResonanceFactory(character_sheet=self.ysmay.sheet_data, resonance=moss)
        template = ItemTemplateFactory(
            name="A river stone", tied_resonance=moss, resonance_tier=ResonanceTierFactory()
        )
        hers = ItemInstanceFactory(template=template, holder_character_sheet=self.ysmay.sheet_data)
        his = ItemInstanceFactory(template=template, holder_character_sheet=self.corvin.sheet_data)
        # An item of a resonance she has not claimed, and one attuned already, are refused.
        strange = ItemTemplateFactory(
            name="A black feather",
            tied_resonance=ResonanceFactory(name="Dusk"),
            resonance_tier=ResonanceTierFactory(),
        )
        ItemInstanceFactory(template=strange, holder_character_sheet=self.ysmay.sheet_data)
        ItemInstanceFactory(
            template=template,
            holder_character_sheet=self.ysmay.sheet_data,
            attuned_to_character_sheet=self.ysmay.sheet_data,
            custom_name="Her old stone",
        )
        self.assertEqual(self.ysmay_page.offered(ATTUNEMENT_RITUAL_NAME), ["A river stone"])
        ritual = Ritual.objects.get(name=ATTUNEMENT_RITUAL_NAME)
        for sent in ({"item_instance_id": his.pk}, {"item_instance": his.pk}):
            refused = self.ysmay_page.send_perform(ritual.pk, sent)
            self.assertEqual(refused.status_code, 400, refused.content)
            self.assertEqual(refused.json()["detail"], NO_CHOICE)
        response = self.ysmay_page.perform(
            ATTUNEMENT_RITUAL_NAME, {"item_instance_id": hers.display_name}
        )
        self.assertEqual(response.status_code, 200, response.content)
        hers.refresh_from_db()
        self.assertEqual(hers.attuned_to_character_sheet, self.ysmay.sheet_data)


@tag("regression")
class EveryRitualOnThePageIsFinishedByAJourney(_PageCase):
    """Regression for #5765. No ritual that the Rituals page lists is without its journey."""

    @stub_content_root()
    def test_each_listed_ritual_has_a_journey_that_finishes_it(self) -> None:
        """Every row the game's own seeders make, read the way the page reads it."""
        seed_dev_database_with_sample_topup()
        create_missing_default_rows({spec.group for spec in default_specs()})
        ensure_attunement_ritual()
        ysmay = self.make_player("Ysmay", room=self.make_room("The Lantern"))
        CharacterAuraFactory(character=ysmay.sheet_data)

        # The page leaves out a ritual with a screen of its own (RitualsListPage.tsx).
        rows = [row for row in ThePage(self, ysmay).rituals() if not row["client_hosted"]]
        # ``FINISHED_BY`` is keyed by the row's name, which is not always the name shown.
        listed = set(
            Ritual.objects.filter(pk__in=[row["id"] for row in rows]).values_list("name", flat=True)
        )
        self.assertGreaterEqual(len(listed), 13)
        for name in sorted(listed):
            with self.subTest(ritual=name):
                self.assertIn(name, FINISHED_BY)
        self.assertEqual(set(FINISHED_BY) - listed, set(), "marked, and not on the page")
