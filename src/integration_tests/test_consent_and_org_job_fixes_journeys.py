"""Journeys for five fixes to consent settings and to the jobs an organization issues (#5709).

Ysmay leads the Ledger and runs its agent Wren. She issues jobs from the task board over the
API, reads the reports there, and sets her own consent terms on the Privacy page and by
``consent``. Hobb plays the other side: he leads House Hobb and has opened nothing.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.test import override_settings, tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory, CharacterFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.assets.constants import AssetRoleContext
from world.assets.factories import NPCAssetFactory
from world.assets.models import NPCAsset
from world.buildings.factories import BuildingFactory, PropertyGrantProfileFactory
from world.buildings.models import BuildingSizeTier
from world.buildings.property_grant_services import grant_property_house
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import force_every_check_outcome
from world.conditions.charm_content import ensure_charm_content
from world.conditions.constants import CHARM_CONDITION_NAME
from world.conditions.models import ConditionTemplate
from world.conditions.services import apply_condition
from world.consent.constants import ConsentMode
from world.consent.models import SocialConsentCategory, SocialConsentCategoryRule
from world.currency.services import get_or_create_treasury, withdraw_from_treasury
from world.justice.nullification import nullify_accusation
from world.locations.constants import HolderType, LocationParentType
from world.locations.models import LocationOwnership, LocationTenancy
from world.locations.services import assign_room_tenant
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.predators.constants import MenaceStage
from world.predators.factories import PredatorBandFactory
from world.predators.models import MenaceEvent
from world.scenes.factories import PersonaFactory
from world.secrets.constants import SecretProvenance
from world.secrets.factories import SecretFactory
from world.seeds.consent import seed_social_consent_categories
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.constants import CrisisAudience, CrisisOrigin, CrisisValence
from world.societies.houses.crisis_services import open_crisis
from world.societies.houses.models import DomainCrisisType
from world.societies.houses.services import create_domain
from world.societies.models import Organization
from world.tasking.constants import TaskStatus, TaskTargetKind
from world.tasking.factories import (
    OrgTaskFactory,
    TaskFulfillmentFactory,
    TaskOutcomeRouteFactory,
    TaskTemplateFactory,
)
from world.tasking.models import OrgTask, TaskFulfillment
from world.tasking.services import resolve_due_tasks, resolve_task_for_mission
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome

BOARD = "/api/tasking/tasks/"
ROUTES = "/api/tasking/routes/"
RULES = "/api/consent/category-rules/"
CLOSED = "They are not open to that kind of play."
NOT_AN_ASKING_GROUP = "Ask me is only offered for things done to your character."
# What ``str(persona)`` adds after a name.
TYPE_LABELS = ("(Primary)", "(Established)")


class LeadingTheLedger(JourneyCase):
    """The Ledger, its leader and its agent, in a town where Hobb leads a house of his own."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_social_consent_categories()
        office = cls.make_room("The Counting House")
        ysmay, hobb = (cls.make_player(name, room=office) for name in ("Ysmay", "Hobb"))
        ledger, house = (OrganizationFactory(name=name) for name in ("The Ledger", "House Hobb"))
        for org, leader in ((ledger, ysmay), (house, hobb)):
            OrganizationMembershipFactory(
                organization=org, persona=leader.sheet_data.primary_persona, rank=1
            )
        wren = NPCAssetFactory(
            promoter_persona=ysmay.sheet_data.primary_persona,
            asset_persona=PersonaFactory(name="Wren"),
        )
        cls.office_pk, cls.ysmay_pk, cls.hobb_pk = office.pk, ysmay.pk, hobb.pk
        cls.ledger_pk, cls.house_pk, cls.wren_pk = ledger.pk, house.pk, wren.pk
        cls.win_pk = CheckOutcomeFactory(name="<win>", success_level=2).pk
        flush_cache()

    @property
    def office(self) -> Any:
        return ObjectDB.objects.get(pk=self.office_pk)

    @property
    def ysmay(self) -> Any:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @property
    def hobb(self) -> Any:
        return ObjectDB.objects.get(pk=self.hobb_pk)

    @property
    def persona(self) -> Any:
        return self.ysmay.sheet_data.primary_persona

    @property
    def ledger(self) -> Organization:
        return Organization.objects.get(pk=self.ledger_pk)

    @property
    def house(self) -> Organization:
        return Organization.objects.get(pk=self.house_pk)

    @property
    def wren(self) -> NPCAsset:
        return NPCAsset.objects.get(pk=self.wren_pk)

    @property
    def win(self) -> CheckOutcome:
        return CheckOutcome.objects.get(pk=self.win_pk)

    def page(self) -> Any:
        """Ysmay's own browser."""
        return self.api(self.account_of(self.ysmay))

    def assertNamesOnly(self, text: str, *names: str) -> None:  # noqa: N802 - unittest style
        for name in names:
            self.assertIn(name, text)
        for label in TYPE_LABELS:
            self.assertNotIn(label, text)

    # -- a job, from issue to report ------------------------------------------------------

    def template(self, kind: str = TaskTargetKind.NONE, **route: Any) -> Any:
        """A kind of job whose winning route does what ``route`` says."""
        does = " ".join(f"{field}={value}" for field, value in route.items())
        template = TaskTemplateFactory(
            name=f"<{kind} job {does}>", duration=timedelta(days=1), target_kind=kind
        )
        if route:
            TaskOutcomeRouteFactory(template=template, outcome_tier=self.win, **route)
        return template

    def issue(self, template: Any, **target: Any) -> Any:
        """Ysmay issues the job from the board; ``target`` is the field and the row."""
        body = {"template": template.pk, "org": self.ledger_pk}
        body |= {field: row.pk for field, row in target.items()}
        with force_every_check_outcome(self.win):
            return self.page().post(BOARD, body, format="json")

    def run_job(self, template: Any, **target: Any) -> str:
        """Issue the job, send Wren, let the deadline pass, and read the report on the board."""
        issued = self.issue(template, **target)
        self.assertEqual(issued.status_code, 201, issued.data)
        task_pk = issued.data["id"]
        with force_every_check_outcome(self.win):
            sent = self.page().post(
                f"{BOARD}{task_pk}/assign/", {"npc_asset": self.wren_pk}, format="json"
            )
            self.assertEqual(sent.status_code, 200, sent.data)
            task = OrgTask.objects.get(pk=task_pk)
            task.deadline = timezone.now() - timedelta(minutes=1)
            task.save(update_fields=["deadline"])
            self.assertEqual(resolve_due_tasks(), 1)
        return self.page().get(f"{BOARD}{task_pk}/").data["fulfillment"]["report"]

    def domain(self, name: str, owner: Organization) -> Any:
        return create_domain(area=AreaFactory(), name=name, owner_org=owner)

    def owned(self, area: Any, **holder: Any) -> None:
        LocationOwnership.objects.create(parent_type=LocationParentType.AREA, area=area, **holder)

    def mark(self, name: str) -> Any:
        """An NPC in the counting house, by its own face."""
        character = CharacterFactory(db_key=name, location=self.office)
        return CharacterSheetFactory(character=character).primary_persona


class AskMeOnlyWhereTheGameAsks(LeadingTheLedger):
    def rule(self, key: str) -> SocialConsentCategoryRule | None:
        return SocialConsentCategoryRule.objects.filter(category__key=key).first()

    def make_rule(self, key: str, mode: str) -> Any:
        tenure = self.ysmay.sheet_data.roster_entry.tenures.get()
        page = self.page()
        preference = page.post("/api/consent/preferences/", {"tenure": tenure.pk}, format="json")
        category = SocialConsentCategory.objects.get(key=key)
        body = {"preference": preference.data["id"], "category": category.pk, "mode": mode}
        return page.post(RULES, body, format="json")

    def test_a_new_rule_refuses_ask_me_on_a_group_that_never_asks(self) -> None:
        answer = self.make_rule("hostile", ConsentMode.ASK)
        self.assertEqual(answer.status_code, 400, answer.data)
        self.assertEqual(answer.data, {"mode": [NOT_AN_ASKING_GROUP]})
        self.assertIsNone(self.rule("hostile"))

    @tag("regression")
    def test_editing_a_rule_refuses_ask_me_on_a_group_that_never_asks(self) -> None:
        """Regression for #5709. The edit is refused as a new rule is, and changes nothing."""
        made = self.make_rule("hostile", ConsentMode.ALLOWLIST)
        self.assertEqual(made.status_code, 201, made.data)
        rule = f"{RULES}{made.data['id']}/"
        makeover = SocialConsentCategory.objects.get(key="makeover")
        for body in (
            {"mode": ConsentMode.ASK},
            # Naming a group that does ask does not move the rule, so it is refused too.
            {"mode": ConsentMode.ASK, "category": makeover.pk},
        ):
            answer = self.page().patch(rule, body, format="json")
            self.assertEqual(answer.status_code, 400, answer.data)
            self.assertEqual(answer.data, {"mode": [NOT_AN_ASKING_GROUP]})
            self.assertEqual(self.rule("hostile").mode, ConsentMode.ALLOWLIST)
        # Another mode still goes through.
        answer = self.page().patch(rule, {"mode": ConsentMode.RIVALS}, format="json")
        self.assertEqual(answer.status_code, 200, answer.data)

    @tag("regression")
    def test_typing_ask_is_refused_on_a_group_that_never_asks(self) -> None:
        """Regression for #5709. ``consent category <group>=ask`` is refused, and still works
        on a group that asks."""
        told = self.telnet(self.ysmay, "consent category hostile=ask")
        self.assertIn(NOT_AN_ASKING_GROUP, told)
        self.assertIsNone(self.rule("hostile"))

        self.assertIn("set to ask", self.telnet(self.ysmay, "consent category makeover=ask"))
        self.assertEqual(self.rule("makeover").mode, ConsentMode.ASK)


class NamesWithoutTheirType(LeadingTheLedger):
    @tag("regression")
    def test_a_report_and_the_board_name_the_agent_and_the_target(self) -> None:
        """Regression for #5709. A report and the board give a name, never the persona's type."""
        galen = self.mark("Galen")
        plain = self.template()
        self.assertNamesOnly(self.run_job(plain), "Wren reports back on")

        authored = self.template(
            TaskTargetKind.PERSONA, report_template="{agent} followed {target}."
        )
        self.assertIn("Wren followed Galen.", self.run_job(authored, target_persona=galen))
        rows = self.page().get(BOARD).data["results"]
        self.assertIn("Galen", [row["target_label"] for row in rows])

    @tag("regression")
    def test_the_board_names_a_room_and_an_organization(self) -> None:
        """Regression for #5709. The board shows a room and an organization by name alone."""
        cellar = RoomProfileFactory(objectdb__db_key="The Cellar", area=AreaFactory())
        for kind, target, name in (
            (TaskTargetKind.ROOM, {"target_room": cellar}, "The Cellar"),
            (TaskTargetKind.ORG, {"target_org": self.house}, "House Hobb"),
        ):
            issued = self.issue(self.template(kind), **target)
            self.assertEqual(issued.status_code, 201, issued.data)
            rows = {row["id"]: row for row in self.page().get(BOARD).data["results"]}
            self.assertEqual(rows[issued.data["id"]]["target_label"], name)

    @tag("regression")
    def test_a_job_she_ran_herself_names_her(self) -> None:
        """Regression for #5709. The report of a job a member ran as a mission names them."""
        errand = MissionTemplateFactory()
        MissionNodeFactory(template=errand, is_entry=True)
        template = self.template()
        template.mission_template = errand
        template.save(update_fields=["mission_template"])
        task_pk = self.issue(template).data["id"]
        self.telnet(self.ysmay, f"network accept {task_pk}")
        run = TaskFulfillment.objects.get(task_id=task_pk).mission_instance
        resolve_task_for_mission(run)  # what a finished mission calls
        report = self.page().get(f"{BOARD}{task_pk}/").data["fulfillment"]["report"]
        self.assertEqual(report, f"Ysmay saw to {template.name} personally.")

    @tag("regression")
    def test_an_agent_is_named_when_pulled_out_or_given_away(self) -> None:
        """Regression for #5709. The answers to extracting and donating an agent name them."""
        wren = f"/api/assets/{self.wren_pk}/"
        pulled = self.page().post(f"{wren}extract/", {}, format="json")
        self.assertEqual(pulled.data["detail"], "Wren held no public post to leave.")
        given = self.page().post(f"{wren}donate/", {"org_id": self.ledger_pk}, format="json")
        self.assertEqual(given.data["detail"], "Wren now serves The Ledger.")

    @tag("regression")
    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_a_charmed_npc_is_named(self) -> None:
        """Regression for #5709. Taking a charmed NPC into service names them."""
        ensure_charm_content()
        galen = self.mark("Galen")
        apply_condition(
            galen.character_sheet.character,
            ConditionTemplate.get_by_name(CHARM_CONDITION_NAME),
            source_character=self.ysmay,
        )
        result = self.web(
            self.ysmay,
            "charm_asset",
            target_persona_id=galen.pk,
            role_context=AssetRoleContext.INFORMANT,
        )
        self.assertEqual(result.detail.message, "You now hold Galen as a charmed informant.")

    @tag("regression")
    def test_the_house_canvas_names_a_tenant(self) -> None:
        """Regression for #5709. The house page lists a tenant by name, and a granted house
        is named for its owner."""
        BuildingSizeTier.objects.get_or_create(tier=1, defaults={"name": "Hut", "space_budget": 50})
        building = grant_property_house(
            self.persona, PropertyGrantProfileFactory(name="Old Manor", activation_target_tier=None)
        )
        self.owned(building.area, holder_type=HolderType.PERSONA, holder_persona=self.persona)
        assign_room_tenant(
            persona=self.persona,
            room=building.entry_room.objectdb,
            tenant_persona=self.hobb.sheet_data.primary_persona,
        )
        LocationTenancy.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=building.entry_room,
            tenant_type=HolderType.ORGANIZATION,
            tenant_organization=self.ledger,
        )
        shown = self.page().get(f"/api/buildings/manager/{building.pk}/").data
        self.assertEqual(shown["building"]["name"], "Old Manor grant for Ysmay")
        tenants = [each["tenant_name"] for room in shown["rooms"] for each in room["tenancies"]]
        self.assertCountEqual(tenants, ["Hobb", "The Ledger"])

    @tag("regression")
    def test_the_books_name_who_drew_coin(self) -> None:
        """Regression for #5709. The organization's books name the member who drew coin."""
        treasury = get_or_create_treasury(self.ledger)
        treasury.balance = 500
        treasury.save(update_fields=["balance"])
        withdraw_from_treasury(organization=self.ledger, persona=self.persona, amount=100)
        books = self.page().get(f"/api/currency/org-books/{self.ledger_pk}/").data
        self.assertEqual(
            [row["reason"] for row in books["ledger"]], ["treasury withdrawal by Ysmay"]
        )

    @tag("regression")
    def test_the_secret_a_false_charge_leaves_names_its_author(self) -> None:
        """Regression for #5709. The secret about who made a false charge names them."""
        charge = SecretFactory(
            subject_sheet=self.persona.character_sheet,
            provenance=SecretProvenance.ACCUSATION,
            author_persona=self.hobb.sheet_data.primary_persona,
        )
        self.assertNamesOnly(nullify_accusation(charge).authorship_secret.content, "by Hobb.")


class JobsAgainstAPredatorBand(LeadingTheLedger):
    @tag("regression")
    def test_a_band_is_scouted_and_struck(self) -> None:
        """Regression for #5709. The board takes the band a job is aimed at."""
        band = PredatorBandFactory(name="The Ashen Hand", strength=80, stage=MenaceStage.RAIDS)
        scout = self.template(TaskTargetKind.PREDATOR, scout_predator=True)
        self.assertIn("strength 80", self.run_job(scout, target_band=band))
        strike = self.template(TaskTargetKind.PREDATOR, sabotage_predator=True)
        self.assertIn("The Ashen Hand reels", self.run_job(strike, target_band=band))
        # The board names the band and leaves its stage to the scout's report.
        rows = self.page().get(BOARD).data["results"]
        self.assertEqual({row["target_label"] for row in rows}, {"The Ashen Hand"})

    @tag("regression")
    def test_staff_write_what_a_band_job_does_over_the_api(self) -> None:
        """Regression for #5709. The staff page keeps the payouts it used to drop, and a job
        written there scouts a band."""
        template = self.template(TaskTargetKind.PREDATOR)
        pays = {
            "scout_predator": True,
            "sabotage_predator": True,
            "whisper_stature_delta": 7,
            "collection_success_level": 1,
        }
        staff = self.api(AccountFactory(is_staff=True))
        body = {"template": template.pk, "outcome_tier": self.win_pk}
        made = staff.post(ROUTES, body | pays, format="json")
        self.assertEqual(made.status_code, 201, made.data)
        route = f"{ROUTES}{made.data['id']}/"
        kept = staff.get(route).data
        self.assertEqual({field: kept.get(field) for field in pays}, pays)
        only_scouts = {**pays, "sabotage_predator": False, "collection_success_level": None}
        self.assertEqual(staff.patch(route, only_scouts, format="json").status_code, 200)
        band = PredatorBandFactory(name="The Ashen Hand", strength=80)
        self.assertIn("strength 80", self.run_job(template, target_band=band))

    @tag("regression")
    def test_a_band_already_broken_is_not_broken_twice(self) -> None:
        """Regression for #5709. A second strike finds the band gone and makes no news."""
        band = PredatorBandFactory(name="The Ashen Hand", strength=1)
        strike = self.template(TaskTargetKind.PREDATOR, sabotage_predator=True)
        self.assertIn("broken and scattered", self.run_job(strike, target_band=band))
        news = MenaceEvent.objects.filter(band=band).count()
        self.assertIn("already scattered", self.run_job(strike, target_band=band))
        self.assertEqual(MenaceEvent.objects.filter(band=band).count(), news)

    def test_a_band_job_with_no_band_is_refused(self) -> None:
        scout = self.template(TaskTargetKind.PREDATOR, scout_predator=True)
        self.assertEqual(self.issue(scout).status_code, 400)
        self.assertFalse(OrgTask.objects.exists())


class SweepingHerOwnHouse(LeadingTheLedger):
    @tag("regression")
    def test_a_leader_sweeps_her_own_house_and_its_land(self) -> None:
        """Regression for #5709. A sweep of the organization that issues it asks nobody."""
        hostile = OrgTaskFactory(
            template=TaskTemplateFactory(name="Case Our Books", target_kind=TaskTargetKind.ORG),
            org=self.house,
            target_kind=TaskTargetKind.ORG,
            target_org=self.ledger,
        )
        TaskOutcomeRouteFactory(
            template=hostile.template, outcome_tier=self.win, organization_report=True
        )
        TaskFulfillmentFactory(task=hostile, is_active=True)
        march = self.domain("The March", self.ledger)
        kind = DomainCrisisType.objects.create(
            name="<trouble>", valence=CrisisValence.THREAT, audience=CrisisAudience.DOMAIN
        )
        fanned = OrgTaskFactory(
            template=TaskTemplateFactory(name="Fan It", target_kind=TaskTargetKind.CRISIS),
            org=self.house,
            target_kind=TaskTargetKind.CRISIS,
            target_crisis=open_crisis(march, origin=CrisisOrigin.AMBIENT, crisis_type=kind),
        )
        TaskOutcomeRouteFactory(
            template=fanned.template, outcome_tier=self.win, crisis_severity_delta=1
        )
        TaskFulfillmentFactory(task=fanned, is_active=True)
        sweep = self.template(TaskTargetKind.ORG, reveal_schemes=True)
        report = self.run_job(sweep, target_org=self.ledger)
        self.assertIn("Case Our Books", report)
        self.assertIn("Fan It", report)
        self.assertIn("House Hobb", report)
        on_land = self.template(TaskTargetKind.DOMAIN, reveal_schemes=True)
        self.run_job(on_land, target_domain=march)
        on_trouble = self.template(TaskTargetKind.CRISIS, crisis_severity_delta=1)
        self.assertEqual(
            self.issue(on_trouble, target_crisis=fanned.target_crisis).status_code, 201
        )
        # Hobb's house has opened nothing, so sweeping it is still refused.
        refused = self.issue(sweep, target_org=self.house)
        self.assertEqual((refused.status_code, refused.data["detail"]), (400, CLOSED))

    @tag("regression")
    def test_a_sweep_does_not_accuse_a_house_that_helps(self) -> None:
        """Regression for #5709. The sweep names jobs that work against her house, and leaves
        out one that calms the trouble on its land."""
        march = self.domain("The March", self.ledger)
        kind = DomainCrisisType.objects.create(
            name="<trouble>", valence=CrisisValence.THREAT, audience=CrisisAudience.DOMAIN
        )
        calmed = OrgTaskFactory(
            template=TaskTemplateFactory(name="Calm It", target_kind=TaskTargetKind.CRISIS),
            org=self.house,
            target_kind=TaskTargetKind.CRISIS,
            target_crisis=open_crisis(march, origin=CrisisOrigin.AMBIENT, crisis_type=kind),
        )
        TaskOutcomeRouteFactory(
            template=calmed.template, outcome_tier=self.win, crisis_severity_delta=-1
        )
        TaskFulfillmentFactory(task=calmed, is_active=True)
        sweep = self.template(TaskTargetKind.ORG, reveal_schemes=True)
        self.assertNotIn("Calm It", self.run_job(sweep, target_org=self.ledger))


class WorkingAgainstAPlayer(LeadingTheLedger):
    def building_of(self, **holder: Any) -> Any:
        """A room in a building held by ``holder``."""
        area = AreaFactory(level=AreaLevel.BUILDING)
        BuildingFactory(area=area, condition_tier=3)
        self.owned(area, **holder)
        return RoomProfileFactory(area=area)

    @tag("regression")
    def test_every_job_that_works_against_a_player_needs_their_leave(self) -> None:
        """Regression for #5709. Each of these is refused until Hobb opens espionage."""
        his = {
            "holder_type": HolderType.PERSONA,
            "holder_persona": self.hobb.sheet_data.primary_persona,
        }
        theirs = {"holder_type": HolderType.ORGANIZATION, "holder_organization": self.house}
        whisper = self.template(TaskTargetKind.ORG, whisper_stature_delta=5)
        wreck = self.template(TaskTargetKind.ROOM, building_condition_delta=-1)
        granted = BuildingFactory(
            area=AreaFactory(level=AreaLevel.BUILDING),
            owner_persona=self.hobb.sheet_data.primary_persona,
        )
        # Ysmay's own room, inside a building House Hobb holds.
        let_room = self.building_of(**theirs)
        LocationOwnership.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=let_room,
            holder_type=HolderType.PERSONA,
            holder_persona=self.persona,
        )
        offensive = (
            (wreck, {"target_room": let_room}),
            (whisper, {"target_org": self.house}),
            (wreck, {"target_room": RoomProfileFactory(area=granted.area)}),
            (wreck, {"target_room": self.building_of(**his)}),
            (wreck, {"target_room": self.building_of(**theirs)}),
        )
        for template, target in offensive:
            with self.subTest(template=template.name):
                answer = self.issue(template, **target)
                self.assertEqual(answer.status_code, 400, answer.data)
                self.assertEqual(answer.data["detail"], CLOSED)
        self.assertFalse(OrgTask.objects.exists())

        # Nobody plays these targets, or the job helps them.
        mend = self.template(TaskTargetKind.ROOM, building_condition_delta=1)
        npc = {"holder_type": HolderType.PERSONA, "holder_persona": self.mark("Galen")}
        hers = {"holder_type": HolderType.PERSONA, "holder_persona": self.persona}
        own = {"holder_type": HolderType.ORGANIZATION, "holder_organization": self.ledger}
        for template, target in (
            (whisper, {"target_org": OrganizationFactory()}),
            (wreck, {"target_room": self.building_of(**npc)}),
            (wreck, {"target_room": self.building_of(**own)}),
            (wreck, {"target_room": self.building_of(**hers)}),
            (wreck, {"target_room": RoomProfileFactory()}),
            (mend, offensive[2][1]),
        ):
            self.assertEqual(self.issue(template, **target).status_code, 201)

        self.telnet(self.hobb, "consent category espionage=everyone")
        for template, target in offensive:
            self.assertEqual(self.issue(template, **target).status_code, 201)
        self.assertFalse(OrgTask.objects.exclude(status=TaskStatus.OPEN).exists())

    @tag("regression")
    def test_a_job_on_land_nobody_holds_asks_nobody(self) -> None:
        """Regression for #5709. Land without an owner, and trouble on it, has nobody to ask."""
        waste = self.domain("The Waste", self.house)
        waste.owner_org = None
        waste.save(update_fields=["owner_org"])
        kind = DomainCrisisType.objects.create(
            name="<trouble>", valence=CrisisValence.THREAT, audience=CrisisAudience.DOMAIN
        )
        trouble = open_crisis(waste, origin=CrisisOrigin.AMBIENT, crisis_type=kind)
        stir = self.template(TaskTargetKind.DOMAIN, domain_unrest_delta=5)
        fan = self.template(TaskTargetKind.CRISIS, crisis_severity_delta=1)
        for template, target in (
            (stir, {"target_domain": waste}),
            (fan, {"target_crisis": trouble}),
        ):
            with self.subTest(template=template.name):
                self.assertEqual(self.issue(template, **target).status_code, 201)

    @tag("regression")
    def test_a_house_is_its_builders_until_somebody_owns_it(self) -> None:
        """Regression for #5709. A finished house records who built it and no owner, so its
        builder is asked. The house that holds the ward is asked only where nobody is nearer."""
        wreck = self.template(TaskTargetKind.ROOM, building_condition_delta=-1)
        hobb = self.hobb.sheet_data.primary_persona
        ward = AreaFactory(level=AreaLevel.WARD)

        def room_in(place: Any, **building: Any) -> Any:
            area = AreaFactory(level=AreaLevel.BUILDING, parent=place)
            BuildingFactory(area=area, condition_tier=3, **building)
            return RoomProfileFactory(area=area)

        built = room_in(None, constructed_by_persona=hobb)
        answer = self.issue(wreck, target_room=built)
        self.assertEqual((answer.status_code, answer.data.get("detail")), (400, CLOSED))
        # Once it is somebody else's, the builder is no longer asked.
        self.owned(built.area, holder_type=HolderType.PERSONA, holder_persona=self.mark("Galen"))
        self.assertEqual(self.issue(wreck, target_room=built).status_code, 201)

        self.owned(ward, holder_type=HolderType.ORGANIZATION, holder_organization=self.house)
        npcs = room_in(ward, owner_persona=self.mark("Marrow"))
        self.assertEqual(self.issue(wreck, target_room=npcs).status_code, 201)
        nobodys = room_in(ward, constructed_by_persona=None)
        self.assertEqual(self.issue(wreck, target_room=nobodys).status_code, 400)
