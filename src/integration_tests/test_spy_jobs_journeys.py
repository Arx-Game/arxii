"""Journeys for a job an organization sends an agent on, and what the agent brings back (#5697).

Ysmay leads the Ledger. She issues a job from the task board over the API, dispatches Wren, and
reads Wren's report on the board once the deadline has passed and the game clock has settled the
job. A job's outcome route says what it does; ``world.tasking.spy_payouts`` says how:

- a job against a player's character, or an organization or domain a player leads, is refused
  when it is issued unless they have opened espionage; a job against an NPC, and one that only
  soothes or quashes, is not;
- residue is "never reported to the handler": it leaves a secret about them that names the
  target as its victim, and "the organization that issued the job is never its own victim";
- "a spy estimates, never audits": a report gives a band of coin, never a sum.

One situation serves every test: the Ledger, its leader, its agent, and a winning roll.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.factories import AreaFactory
from world.assets.constants import AssetStatus
from world.assets.factories import CluePoolEntryFactory, CluePoolFactory, NPCAssetFactory
from world.assets.models import NPCAsset
from world.buildings.factories import BuildingFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.test_helpers import force_every_check_outcome
from world.clues.constants import ClueResolution
from world.clues.factories import ClueFactory
from world.clues.models import CharacterClue
from world.codex.constants import CodexKnowledgeStatus
from world.codex.factories import CodexEntryFactory
from world.codex.models import CharacterCodexKnowledge
from world.currency.services import get_or_create_purse, get_or_create_treasury
from world.military.factories import MilitaryUnitFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.scenes.models import PersonaDiscovery
from world.secrets.constants import SecretProvenance
from world.secrets.models import Secret, SecretGossip
from world.secrets.services import author_secret
from world.seeds.consent import seed_social_consent_categories
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.constants import (
    CrisisAudience,
    CrisisOrigin,
    CrisisResolution,
    CrisisValence,
    DomainCrisisSeverity,
)
from world.societies.houses.crisis_services import open_crisis
from world.societies.houses.models import CrisisIntel, DomainCrisisType, HouseStature
from world.societies.houses.services import create_domain
from world.societies.models import Organization
from world.tasking.constants import TaskStatus, TaskTargetKind
from world.tasking.factories import (
    OrgTaskFactory,
    TaskFulfillmentFactory,
    TaskOutcomeRouteFactory,
    TaskTemplateFactory,
)
from world.tasking.models import OrgTask
from world.tasking.services import resolve_due_tasks
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome

BOARD = "/api/tasking/tasks/"
PERSON, HOUSE, LAND = TaskTargetKind.PERSONA, TaskTargetKind.ORG, TaskTargetKind.DOMAIN
CRISIS, ROOM = TaskTargetKind.CRISIS, TaskTargetKind.ROOM


class RunningAJob(JourneyCase):
    """The Ledger's leader, its agent Wren, and the board."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_social_consent_categories()
        office = cls.make_room("The Counting House")
        ysmay = cls.make_player("Ysmay", room=office)
        ledger = OrganizationFactory(name="The Ledger")
        OrganizationMembershipFactory(
            organization=ledger, persona=ysmay.sheet_data.primary_persona, rank=1
        )
        wren = NPCAssetFactory(
            promoter_persona=ysmay.sheet_data.primary_persona,
            asset_persona=PersonaFactory(name="Wren"),
        )
        cls.office_pk, cls.ysmay_pk = office.pk, ysmay.pk
        cls.ledger_pk, cls.wren_pk = ledger.pk, wren.pk
        cls.win_pk = CheckOutcomeFactory(name="<win>", success_level=2).pk
        cls.lose_pk = CheckOutcomeFactory(name="<lose>", success_level=-1).pk
        flush_cache()

    @property
    def ysmay(self) -> Any:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @property
    def persona(self) -> Any:
        return self.ysmay.sheet_data.primary_persona

    @property
    def ledger(self) -> Organization:
        return Organization.objects.get(pk=self.ledger_pk)

    @property
    def wren(self) -> NPCAsset:
        return NPCAsset.objects.get(pk=self.wren_pk)

    @property
    def win(self) -> CheckOutcome:
        return CheckOutcome.objects.get(pk=self.win_pk)

    @property
    def lose(self) -> CheckOutcome:
        return CheckOutcome.objects.get(pk=self.lose_pk)

    def board(self) -> Any:
        return self.api(self.account_of(self.ysmay))

    # -- a job, from issue to report ---------------------------------------------------

    def template(self, kind: str = TaskTargetKind.NONE, name: str = "", **route: Any) -> Any:
        """A kind of job whose winning route does what ``route`` says."""
        named = {"name": name} if name else {}
        template = TaskTemplateFactory(duration=timedelta(days=1), target_kind=kind, **named)
        if route:
            TaskOutcomeRouteFactory(template=template, outcome_tier=self.win, **route)
        return template

    def issue(self, template: Any, **target: Any) -> Any:
        """Ysmay issues the job from the board; ``target`` is the field and the row."""
        body = {"template": template.pk, "org": self.ledger_pk}
        body |= {field: row.pk for field, row in target.items()}
        with force_every_check_outcome(self.win):
            return self.board().post(BOARD, body, format="json")

    def dispatch(self, task_pk: int, agent: NPCAsset, *, board: Any = None) -> Any:
        """Ysmay sends ``agent`` on the job, or whoever's ``board`` is given."""
        with force_every_check_outcome(self.win):
            return (board or self.board()).post(
                f"{BOARD}{task_pk}/assign/", {"npc_asset": agent.pk}, format="json"
            )

    @staticmethod
    def deadline_passes(task_pk: int) -> None:
        task = OrgTask.objects.get(pk=task_pk)
        task.deadline = timezone.now() - timedelta(minutes=1)
        task.save(update_fields=["deadline"])

    def settle(self, task_pk: int, outcome: CheckOutcome | None = None) -> str:
        """The deadline passes, the clock settles the job, and Ysmay reads the report."""
        self.deadline_passes(task_pk)
        with force_every_check_outcome(outcome or self.win):
            self.assertEqual(resolve_due_tasks(), 1)
        row = self.board().get(f"{BOARD}{task_pk}/").data
        self.assertEqual(
            row["status"],
            TaskStatus.FAILED if outcome == self.lose else TaskStatus.COMPLETED,
        )
        self.assertEqual(row["fulfillment"]["resolved_outcome_name"], (outcome or self.win).name)
        return row["fulfillment"]["report"]

    def run_job(self, template: Any, **target: Any) -> str:
        issued = self.issue(template, **target)
        self.assertEqual(issued.status_code, 201, issued.data)
        sent = self.dispatch(issued.data["id"], self.wren)
        self.assertEqual(sent.status_code, 200, sent.data)
        self.assertEqual(sent.data["fulfillment"]["agent_name"], "Wren")
        self.assertEqual(sent.data["fulfillment"]["report"], "")
        return self.settle(issued.data["id"])

    # -- the world a job is aimed at ------------------------------------------------------

    def house(self, name: str) -> Organization:
        return OrganizationFactory(name=name)

    def domain(self, name: str, *, owner: Organization | None = None, **state: Any) -> Any:
        domain = create_domain(
            area=AreaFactory(), name=name, owner_org=owner or OrganizationFactory()
        )
        for field, value in state.items():
            setattr(domain, field, value)
        domain.save()
        return domain

    def mark(self, name: str) -> Any:
        """An NPC in the counting house, by its own face."""
        character = CharacterFactory(db_key=name, location=ObjectDB.objects.get(pk=self.office_pk))
        return CharacterSheetFactory(character=character).primary_persona

    def crisis(self, domain: Any, valence: str = CrisisValence.THREAT) -> Any:
        kind = DomainCrisisType.objects.create(
            name=f"<{valence} in {domain.name}>", valence=valence, audience=CrisisAudience.DOMAIN
        )
        return open_crisis(domain, origin=CrisisOrigin.AMBIENT, crisis_type=kind)


class SendingAnAgent(RunningAJob):
    def test_the_job_is_settled_after_its_deadline_and_pays_its_route(self) -> None:
        taught, led_to = (CodexEntryFactory(learn_threshold=5) for _ in range(2))
        for entry, mode in (
            (taught, ClueResolution.AUTOMATIC),
            (led_to, ClueResolution.RESEARCH),
        ):
            with self.subTest(mode):
                pool = CluePoolFactory()
                clue = ClueFactory(target_codex_entry=entry, resolution_mode=mode)
                CluePoolEntryFactory(pool=pool, clue=clue)
                template = self.template(
                    name=f"<the {mode} job>",
                    money_reward=100,
                    clue_pool=pool,
                    report_template="Done: {task}, against {target}.",
                )
                before = get_or_create_purse(self.ysmay.sheet_data).balance
                issued = self.issue(template)
                self.assertEqual(issued.status_code, 201, issued.data)
                self.assertEqual(issued.data["status"], TaskStatus.OPEN)
                task_pk = issued.data["id"]
                sent = self.dispatch(task_pk, self.wren)
                self.assertEqual(sent.data["status"], TaskStatus.ASSIGNED)
                self.assertEqual(resolve_due_tasks(), 0)  # not yet

                self.assertEqual(self.settle(task_pk), f"Done: <the {mode} job>, against the job.")

                purse = get_or_create_purse(self.ysmay.sheet_data)
                purse.refresh_from_db()
                self.assertEqual(purse.balance - before, 100)
                hers = {"roster_entry": self.ysmay.sheet_data.roster_entry}
                self.assertTrue(CharacterClue.objects.filter(clue=clue, **hers).exists())
                self.assertIs(
                    CharacterCodexKnowledge.objects.filter(
                        entry=entry, status=CodexKnowledgeStatus.KNOWN, **hers
                    ).exists(),
                    mode == ClueResolution.AUTOMATIC,
                )
                self.assertEqual(resolve_due_tasks(), 0)  # settled once

    def test_a_job_that_fails_pays_nothing_and_may_cost_the_agent(self) -> None:
        """The risk pool touches the agent who was sent and no other."""
        pool = ConsequencePoolFactory()
        burned = ConsequenceFactory(outcome_tier=self.lose)
        ConsequenceEffectFactory(
            consequence=burned,
            effect_type="asset_status",
            asset_status_target=AssetStatus.COMPROMISED,
        )
        ConsequencePoolEntryFactory(pool=pool, consequence=burned)
        template = self.template(money_reward=100)
        template.consequence_pool = pool
        template.save(update_fields=["consequence_pool"])
        idle = NPCAssetFactory(promoter_persona=self.persona)

        self.run_job(template)
        self.assertEqual(self.wren.status, AssetStatus.ACTIVE)
        purse = get_or_create_purse(self.ysmay.sheet_data)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 100)

        task_pk = self.issue(template).data["id"]
        self.dispatch(task_pk, self.wren)
        self.assertNotEqual(self.settle(task_pk, self.lose), "")
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 100)  # and no more
        self.assertEqual(self.wren.status, AssetStatus.COMPROMISED)
        idle.refresh_from_db()
        self.assertEqual(idle.status, AssetStatus.ACTIVE)

        # Burned, she cannot be sent again.
        again = self.issue(template).data["id"]
        self.assertEqual(self.dispatch(again, self.wren).status_code, 400)
        self.assertEqual(OrgTask.objects.get(pk=again).status, TaskStatus.OPEN)

    def test_only_her_own_agent_or_the_organizations_may_be_sent(self) -> None:
        template = self.template(money_reward=1)
        for agent, allowed in (
            (NPCAssetFactory(), False),
            (NPCAssetFactory(promoter_persona=None, promoter_org=OrganizationFactory()), False),
            (NPCAssetFactory(promoter_persona=None, promoter_org=self.ledger), True),
        ):
            task_pk = self.issue(template).data["id"]
            sent = self.dispatch(task_pk, agent)
            self.assertEqual(sent.status_code, 200 if allowed else 400)
            if not allowed:  # an agent she does not hold reads like one that is not there
                self.assertEqual(sent.data["detail"], f"'{agent.pk}' not found.")
            self.assertEqual(
                OrgTask.objects.get(pk=task_pk).status,
                TaskStatus.ASSIGNED if allowed else TaskStatus.OPEN,
            )

    def test_a_job_is_not_done_by_another_of_her_organizations_agents(self) -> None:
        """She may name the agent, for she belongs to both; the job is not theirs to do."""
        guild = OrganizationFactory(name="The Other Guild")
        OrganizationMembershipFactory(organization=guild, persona=self.persona)
        task_pk = self.issue(self.template(money_reward=1)).data["id"]
        theirs = NPCAssetFactory(promoter_persona=None, promoter_org=guild)
        sent = self.dispatch(task_pk, theirs)
        self.assertEqual(sent.status_code, 400, sent.data)
        self.assertEqual(sent.data["detail"], "You can only dispatch your own agents.")
        self.assertEqual(OrgTask.objects.get(pk=task_pk).status, TaskStatus.OPEN)

    def test_a_member_who_leads_nothing_may_send_an_agent(self) -> None:
        hobb = self.make_player("Hobb", room=ObjectDB.objects.get(pk=self.office_pk))
        his = hobb.sheet_data.primary_persona
        member = OrganizationMembershipFactory(organization=self.ledger, persona=his)
        self.assertFalse(member.rank.can_manage_ranks)
        finch = NPCAssetFactory(promoter_persona=his, asset_persona=PersonaFactory(name="Finch"))
        held = NPCAssetFactory(
            promoter_persona=None,
            promoter_org=self.ledger,
            asset_persona=PersonaFactory(name="Sparrow"),
        )
        for agent, name in ((finch, "Finch"), (held, "Sparrow")):
            task_pk = self.issue(self.template(money_reward=1)).data["id"]
            sent = self.dispatch(task_pk, agent, board=self.api(self.account_of(hobb)))
            self.assertEqual(sent.status_code, 200, sent.data)
            self.assertEqual(sent.data["status"], TaskStatus.ASSIGNED)
            self.assertEqual(sent.data["fulfillment"]["agent_name"], name)
            self.assertEqual(sent.data["fulfillment"]["report"], "")


class JobsAgainstAPerson(RunningAJob):
    """The mark is an NPC: nobody plays them, so nobody is asked."""

    def test_a_true_face_is_reported_true_and_a_quiet_one_unseen(self) -> None:
        galen = self.mark("Galen")
        self.assertIn(
            f"{galen.name} appears to be exactly who they claim.",
            self.run_job(self.template(PERSON, unmask_target=True), target_persona=galen),
        )
        self.assertIn(
            f"{galen.name} has kept out of public view of late.",
            self.run_job(self.template(PERSON, movements_report=True), target_persona=galen),
        )

    def test_a_masks_wearer_is_learned(self) -> None:
        galen = self.mark("Galen")
        fox = PersonaFactory(
            character_sheet=galen.character_sheet,
            name="The Grey Fox",
            persona_type=PersonaType.ESTABLISHED,
        )
        report = self.run_job(self.template(PERSON, unmask_target=True), target_persona=fox)
        self.assertIn("The mask slips: you now know who The Grey Fox really is.", report)
        found = PersonaDiscovery.objects.get(discovered_by=self.ysmay.sheet_data)
        self.assertEqual({found.persona, found.linked_to}, {fox, galen})

    def test_whispers_are_fanned_and_quashed(self) -> None:
        galen = self.mark("Galen")
        secret = author_secret(
            subject_sheet=galen.character_sheet,
            provenance=SecretProvenance.GM_AUTHORED,
            level=2,
            content="<a real skeleton in a real closet>",
        )
        gossip = SecretGossip.objects.create(secret=secret, area=AreaFactory(), heat=20)
        for delta, heat, read in (
            (15, 35, "grow louder"),
            (-15, 20, "die down"),
            (-50, 0, "die down"),
        ):
            template = self.template(PERSON, gossip_heat_delta=delta)
            self.assertIn(read, self.run_job(template, target_persona=galen))
            gossip.refresh_from_db()
            self.assertEqual(gossip.heat, heat)

    def test_an_npc_is_turned_to_answer_to_the_organization(self) -> None:
        galen = self.mark("Galen")
        self.assertIn(
            f"{galen.name} now quietly answers to the organization.",
            self.run_job(self.template(PERSON, recruit_target=True), target_persona=galen),
        )
        self.assertTrue(
            NPCAsset.objects.filter(promoter_org=self.ledger, asset_persona=galen).exists()
        )


class WhatAJobLeavesBehind(RunningAJob):
    def residue(self) -> Secret:
        return Secret.objects.filter(subject_sheet=self.ysmay.sheet_data).latest("pk")

    def test_the_residue_names_the_target_and_the_report_does_not_mention_it(self) -> None:
        rival, landlord = self.house("House Rival"), self.house("House Landlord")
        galen = self.mark("Galen")
        march = self.domain("Marked March", owner=landlord)
        for kind, target, victim in (
            (PERSON, {"target_persona": galen}, {"persona": galen}),
            (HOUSE, {"target_org": rival}, {"organization": rival}),
            (LAND, {"target_domain": march}, {"organization": landlord}),
            (HOUSE, {"target_org": self.ledger}, None),
        ):
            with self.subTest(kind=kind, victim=victim):
                report = self.run_job(self.template(kind, incriminate_level=3), **target)
                left = self.residue()
                self.assertEqual(left.level, 3)
                self.assertEqual(left.subject_persona, self.persona)
                self.assertNotIn(left.content, report)
                self.assertNotIn("arranged", report)
                if victim is None:
                    self.assertFalse(left.victims.exists())
                else:
                    self.assertTrue(left.victims.filter(**victim).exists())
                    self.assertEqual(left.victims.count(), 1)


class JobsAgainstAHouse(RunningAJob):
    def test_a_domain_is_surveyed_stirred_and_soothed(self) -> None:
        march = self.domain("The March", population=4200, prosperity=61, unrest=33)
        report = self.run_job(self.template(LAND, domain_report=True), target_domain=march)
        for read in ("4200 souls", "prosperity 61/100", "unrest 33/100"):
            self.assertIn(read, report)
        for delta, unrest, read in (
            (60, 93, "Discontent takes root in The March."),
            (10, 100, "Discontent takes root in The March."),
            (-10, 90, "Tempers cool in The March."),
        ):
            template = self.template(LAND, domain_unrest_delta=delta)
            self.assertIn(read, self.run_job(template, target_domain=march))
            march.refresh_from_db()
            self.assertEqual(march.unrest, unrest)

    def test_a_house_is_cased_and_its_strength_counted(self) -> None:
        rival = self.house("House Rival")
        case, assay = (
            self.template(HOUSE, organization_report=True),
            self.template(HOUSE, military_report=True),
        )
        self.assertIn(
            "House Rival fields no soldiery worth the name.",
            self.run_job(assay, target_org=rival),
        )
        # Somebody leads it, but nobody plays them, so nobody is asked.
        OrganizationMembershipFactory(organization=rival, rank=1)
        MilitaryUnitFactory(owner_org=rival, name="The Grey Halberds")
        report = self.run_job(case, target_org=rival)
        self.assertIn("1 sworn member", report)
        self.assertIn("coffers run empty", report)
        report = self.run_job(assay, target_org=rival)
        self.assertIn("fields 1 unit(s)", report)
        self.assertIn("The Grey Halberds", report)

        treasury = get_or_create_treasury(rival)
        treasury.balance = 12_345
        treasury.save(update_fields=["balance"])
        self.assertNotIn("12345", self.run_job(case, target_org=rival).replace(",", ""))

    def test_a_name_is_read_true_and_blackened_only_so_far(self) -> None:
        rival = self.house("House Rival")
        stature = HouseStature.objects.create(
            organization=rival, true_total=12_000, perceived_total=8_000
        )
        report = self.run_job(self.template(HOUSE, organization_report=True), target_org=rival)
        self.assertIn("True stature 12000 against a repute of 8000", report)
        self.assertIn("stronger than the world believes", report)

        stature.true_total = stature.perceived_total = 10_000
        stature.save(update_fields=["true_total", "perceived_total"])
        self.assertIn(
            "Whispers spread: House Rival's repute erodes",
            self.run_job(self.template(HOUSE, whisper_stature_delta=50_000), target_org=rival),
        )
        stature.refresh_from_db()
        # Whispers take a name at most a quarter below its true worth.
        self.assertEqual(stature.perceived_total, 7_500)

    def test_the_works_are_wrecked(self) -> None:
        area = AreaFactory()
        room = RoomProfileFactory(area=area)
        building = BuildingFactory(area=area, condition_tier=3)
        self.assertIn(
            "wrecked",
            self.run_job(self.template(ROOM, building_condition_delta=-1), target_room=room),
        )
        building.refresh_from_db()
        self.assertEqual(building.condition_tier, 2)


class JobsAroundTrouble(RunningAJob):
    def test_a_sweep_sees_what_is_hidden_and_who_works_against_us(self) -> None:
        sweep = {"reveal_schemes": True}
        march = self.domain("The March")
        crisis = self.crisis(march)
        self.assertFalse(crisis.is_surfaced)
        self.assertIn("uncovers", self.run_job(self.template(LAND, **sweep), target_domain=march))
        self.assertTrue(CrisisIntel.objects.filter(crisis=crisis, org=self.ledger).exists())

        hostile = OrgTaskFactory(
            template=TaskTemplateFactory(name="Case Our Books", target_kind=HOUSE),
            org=self.house("The Watching Rival"),
            target_kind=HOUSE,
            target_org=self.ledger,
        )
        TaskFulfillmentFactory(task=hostile, is_active=True)
        # Sweeping her own house asks for her own consent (a bug, reported on the pull request).
        self.telnet(self.ysmay, "consent category espionage=everyone")
        report = self.run_job(self.template(HOUSE, **sweep), target_org=self.ledger)
        self.assertIn("Case Our Books", report)
        self.assertIn("The Watching Rival", report)

    def test_trouble_is_inflamed_settled_and_turned_to_profit(self) -> None:
        crisis = self.crisis(self.domain("The March"))
        self.assertEqual(crisis.severity, DomainCrisisSeverity.TROUBLE)
        for delta, severity, resolution, read in (
            (1, DomainCrisisSeverity.CRISIS, "", "deepens"),
            (-1, DomainCrisisSeverity.TROUBLE, "", "eases"),
            (-1, DomainCrisisSeverity.TROUBLE, CrisisResolution.TASK_COMPLETED, "settled quietly"),
        ):
            template = self.template(CRISIS, crisis_severity_delta=delta)
            self.assertIn(read, self.run_job(template, target_crisis=crisis))
            crisis.refresh_from_db()
            self.assertEqual((crisis.severity, crisis.resolution or ""), (severity, resolution))

        opening = self.crisis(self.domain("The Vale"), CrisisValence.OPPORTUNITY)
        before = get_or_create_treasury(self.ledger).balance
        self.assertIn(
            "is turned to our ends",
            self.run_job(self.template(CRISIS, exploit_crisis=True), target_crisis=opening),
        )
        opening.refresh_from_db()
        self.assertEqual(opening.resolution, CrisisResolution.EXPLOITED)
        treasury = get_or_create_treasury(self.ledger)
        treasury.refresh_from_db()
        self.assertGreater(treasury.balance, before)


class JobsAgainstAPlayer(RunningAJob):
    def test_a_player_or_what_they_lead_is_a_target_only_if_they_opened_it(self) -> None:
        hobb = self.make_player("Hobb", room=ObjectDB.objects.get(pk=self.office_pk))
        his = hobb.sheet_data.primary_persona
        house = self.house("House Hobb")
        OrganizationMembershipFactory(organization=house, persona=his, rank=1)
        march = self.domain("Hobb's March", owner=house)
        crisis = self.crisis(march)
        offensive = (
            (PERSON, {"movements_report": True}, {"target_persona": his}),
            (PERSON, {"recruit_target": True}, {"target_persona": his}),
            (HOUSE, {"organization_report": True}, {"target_org": house}),
            (LAND, {"domain_report": True}, {"target_domain": march}),
            (CRISIS, {"crisis_severity_delta": 1}, {"target_crisis": crisis}),
        )
        soothing = (
            (PERSON, {"gossip_heat_delta": -15}, {"target_persona": his}),
            (LAND, {"domain_unrest_delta": -10}, {"target_domain": march}),
            (CRISIS, {"crisis_severity_delta": -1}, {"target_crisis": crisis}),
        )

        def issued(jobs: tuple) -> list[Any]:
            return [
                self.issue(self.template(kind, **route), **target) for kind, route, target in jobs
            ]

        def codes(jobs: tuple) -> list[int]:
            return [answer.status_code for answer in issued(jobs)]

        for answer in issued(offensive):
            self.assertEqual(answer.status_code, 400)
            self.assertEqual(answer.data["detail"], "They are not open to that kind of play.")
        self.assertFalse(OrgTask.objects.exists())
        self.assertEqual(codes(soothing), [201] * len(soothing))
        self.telnet(hobb, "consent category espionage=everyone")
        self.assertEqual(codes(offensive), [201] * len(offensive))
