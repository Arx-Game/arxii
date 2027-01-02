"""Phase D D4.2: copy actions (whole template / node / subtree)."""

from django.test import TestCase, tag
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.combat.constants import CauseKind, RiskLevel
from world.combat.factories import CreatureTemplateFactory
from world.magic.factories import ResonanceFactory
from world.mechanics.factories import PropertyFactory
from world.missions.constants import (
    DeedRewardSink,
    ExternalAct,
    MissionVisibility,
    NodeLocationMode,
    OptionKind,
    OptionSource,
    RewardGroupRule,
)
from world.missions.factories import (
    MissionNodeFactory,
    MissionNodeSupportOptionFactory,
    MissionOptionFactory,
    MissionOptionOpponentLineFactory,
    MissionOptionRouteCandidateFactory,
    MissionOptionRouteFactory,
    MissionOptionRouteRewardFactory,
    MissionTemplateFactory,
    MissionThemeFactory,
)
from world.missions.models import (
    MissionNode,
    MissionOption,
    MissionOptionRoute,
    MissionRenownAward,
    MissionTemplate,
)
from world.missions.services.copy import copy_template
from world.npc_services.factories import NPCRoleFactory
from world.societies.constants import RenownMagnitude
from world.societies.factories import OrganizationFactory, PhilosophicalArchetypeFactory
from world.standoffs.constants import DriveStrength
from world.standoffs.models import OpponentLineDrive
from world.traits.factories import CheckOutcomeFactory


def _staff() -> object:
    return AccountFactory(username="staff-copy-act", is_staff=True)


class CopyTemplateActionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-copy-tmpl", is_staff=True)
        cls.source = MissionTemplateFactory(name="Source", visibility=MissionVisibility.OPEN)
        cls.entry = MissionNodeFactory(template=cls.source, key="entry", is_entry=True)
        cls.target = MissionNodeFactory(template=cls.source, key="target")
        cls.check_type = CheckTypeFactory()
        cls.option = MissionOptionFactory(
            node=cls.entry,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.AUTHORED,
            authored_check_type=cls.check_type,
        )
        cls.outcome = CheckOutcomeFactory()
        MissionOptionRouteFactory(
            option=cls.option, outcome_tier=cls.outcome, target_node=cls.target
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(self.staff)

    def _url(self) -> str:
        return f"/api/missions/templates/{self.source.pk}/copy/"

    def test_copy_returns_201_with_new_template(self) -> None:
        response = self.client.post(
            self._url(),
            {"new_name": "Source (Copy)"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["name"], "Source (Copy)")
        # Copy always lands staff-only (#870): RESTRICTED + emptied rule,
        # regardless of the source's visibility/rule.
        self.assertEqual(response.data["visibility"], MissionVisibility.RESTRICTED)
        self.assertEqual(response.data["availability_rule"], {})

    @tag("regression")
    def test_copy_resets_an_unbuilt_reward_rule(self) -> None:
        """Regression for #6239. Copying an old mission does not make another that cannot end."""
        self.source.reward_group_rule = RewardGroupRule.BY_ROLE
        self.assertEqual(copy_template(self.source).reward_group_rule, RewardGroupRule.ALL_EQUAL)

    def test_copy_duplicates_all_nodes(self) -> None:
        res = self.client.post(
            self._url(),
            {"new_name": "Source Copy 2"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        new_template_pk = res.data["id"]
        new_template_nodes = MissionNode.objects.filter(template_id=new_template_pk)
        self.assertEqual(new_template_nodes.count(), 2)
        # Entry flag preserved on the copied entry node.
        self.assertEqual(new_template_nodes.filter(is_entry=True).count(), 1)

    def test_copy_repoints_internal_route_targets(self) -> None:
        res = self.client.post(
            self._url(),
            {"new_name": "Source Copy 3"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        new_template_pk = res.data["id"]
        # The copied route should target the COPIED 'target' node, not
        # the original 'target' node (re-pointing within the new template).
        copied_route = MissionOptionRoute.objects.filter(
            option__node__template_id=new_template_pk,
        ).get()
        self.assertEqual(copied_route.target_node.template_id, new_template_pk)

    def test_copy_flags_flavor_needs_rewrite(self) -> None:
        res = self.client.post(
            self._url(),
            {"new_name": "Source Copy 4"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        new_template_pk = res.data["id"]
        copied_node = MissionNode.objects.get(template_id=new_template_pk, key="entry")
        self.assertTrue(copied_node.flavor_text_needs_rewrite)
        copied_option = MissionOption.objects.get(node=copied_node)
        self.assertTrue(copied_option.authored_ic_framing_needs_rewrite)

    def test_copy_rejects_blank_new_name(self) -> None:
        res = self.client.post(
            f"/api/missions/templates/{self.source.pk}/copy/",
            {"new_name": "   "},  # whitespace-only
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("new_name", res.json())

    def test_copy_carries_source_categories(self) -> None:
        from world.missions.factories import (
            MissionCategoryFactory,
            MissionTemplateFactory,
        )

        # Use a local template (not self.source) so the M2M add doesn't
        # pollute the shared setUpTestData fixture for sibling tests.
        local_source = MissionTemplateFactory(name="cat-copy-source")
        cat_a = MissionCategoryFactory(name="copy-cat-a")
        cat_b = MissionCategoryFactory(name="copy-cat-b")
        local_source.categories.add(cat_a, cat_b)

        res = self.client.post(
            f"/api/missions/templates/{local_source.pk}/copy/", {}, format="json"
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(sorted(res.json()["categories"]), sorted([cat_a.pk, cat_b.pk]))

    def test_copy_auto_suffixes_when_source_already_copied(self) -> None:
        src = MissionTemplateFactory(name="Original")
        url = f"/api/missions/templates/{src.pk}/copy/"
        # First copy gets the default name.
        res1 = self.client.post(url, {}, format="json")
        self.assertEqual(res1.status_code, 201)
        self.assertEqual(res1.json()["name"], "Original (copy)")
        # Second copy must suffix.
        res2 = self.client.post(url, {}, format="json")
        self.assertEqual(res2.status_code, 201)
        self.assertEqual(res2.json()["name"], "Original (copy) 2")


class CopyNodeActionTests(TestCase):
    """Single-node copy: routes keep original targets."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-copy-node", is_staff=True)
        cls.template = MissionTemplateFactory(name="cn-tmpl")
        cls.source = MissionNodeFactory(template=cls.template, key="cn-source")
        cls.target = MissionNodeFactory(template=cls.template, key="cn-target")
        cls.check_type = CheckTypeFactory()
        cls.option = MissionOptionFactory(
            node=cls.source,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.AUTHORED,
            authored_check_type=cls.check_type,
        )
        MissionOptionRouteFactory(
            option=cls.option,
            outcome_tier=CheckOutcomeFactory(),
            target_node=cls.target,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(self.staff)

    def test_copy_node_returns_new_node_with_new_key(self) -> None:
        response = self.client.post(
            f"/api/missions/nodes/{self.source.pk}/copy/",
            {"new_key": "cn-source-copy"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["key"], "cn-source-copy")
        self.assertFalse(response.data["is_entry"])  # copies never inherit entry flag

    def test_copy_node_onto_a_key_in_use_is_refused_plainly(self) -> None:
        response = self.client.post(
            f"/api/missions/nodes/{self.source.pk}/copy/",
            {"new_key": "cn-target"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.data["detail"], "Another node in this mission already uses that key."
        )
        self.assertEqual(MissionNode.objects.filter(template=self.template).count(), 2)

    def test_copy_node_route_target_unchanged(self) -> None:
        self.client.post(
            f"/api/missions/nodes/{self.source.pk}/copy/",
            {"new_key": "cn-keeps-target"},
            format="json",
        )
        copy = MissionNode.objects.get(template=self.template, key="cn-keeps-target")
        copy_route = MissionOptionRoute.objects.get(option__node=copy)
        # Single-node copy doesn't re-point — keeps original target.
        self.assertEqual(copy_route.target_node_id, self.target.pk)


class CopySubtreeActionTests(TestCase):
    """Subtree copy: full-closure reachability; all internal routes re-pointed."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-copy-sub", is_staff=True)
        cls.template = MissionTemplateFactory(name="cs-tmpl")
        # Reachable closure from A: A -> B -> C. D is an orphan (no
        # route from the A-reachable set points at it), so D stays out
        # of the copy.
        cls.a = MissionNodeFactory(template=cls.template, key="cs-a")
        cls.b = MissionNodeFactory(template=cls.template, key="cs-b")
        cls.c = MissionNodeFactory(template=cls.template, key="cs-c")
        cls.d = MissionNodeFactory(template=cls.template, key="cs-d-orphan")
        cls.check_type = CheckTypeFactory()

        def _link(src: MissionNode, dst: MissionNode) -> None:
            opt = MissionOptionFactory(
                node=src,
                option_kind=OptionKind.CHECK,
                source_kind=OptionSource.AUTHORED,
                authored_check_type=cls.check_type,
            )
            MissionOptionRouteFactory(
                option=opt,
                outcome_tier=CheckOutcomeFactory(),
                target_node=dst,
            )

        _link(cls.a, cls.b)
        _link(cls.b, cls.c)

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(self.staff)

    def test_copy_subtree_clones_reachable_closure(self) -> None:
        self.client.post(
            f"/api/missions/nodes/{self.a.pk}/copy-subtree/",
            {"new_key_prefix": "x"},
            format="json",
        )
        # New keys: x-cs-a, x-cs-b, x-cs-c. Orphan D stays out.
        copied_keys = set(
            MissionNode.objects.filter(template=self.template, key__startswith="x-cs-").values_list(
                "key", flat=True
            )
        )
        self.assertEqual(copied_keys, {"x-cs-a", "x-cs-b", "x-cs-c"})

    def test_copy_subtree_onto_keys_in_use_is_refused_and_copies_nothing(self) -> None:
        MissionNodeFactory(template=self.template, key="z-cs-b")
        before = MissionNode.objects.filter(template=self.template).count()

        response = self.client.post(
            f"/api/missions/nodes/{self.a.pk}/copy-subtree/",
            {"new_key_prefix": "z"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Choose another prefix", response.data["detail"])
        self.assertEqual(MissionNode.objects.filter(template=self.template).count(), before)

    def test_copy_subtree_repoints_internal_routes(self) -> None:
        self.client.post(
            f"/api/missions/nodes/{self.a.pk}/copy-subtree/",
            {"new_key_prefix": "y"},
            format="json",
        )
        copy_a = MissionNode.objects.get(template=self.template, key="y-cs-a")
        copy_b = MissionNode.objects.get(template=self.template, key="y-cs-b")
        # A-copy's route should target B-copy (not original B).
        a_route = MissionOptionRoute.objects.get(option__node=copy_a)
        self.assertEqual(a_route.target_node_id, copy_b.pk)


@tag("regression")
class CopyOptionKindFieldsTests(TestCase):
    """Regression for #5405.

    A copy carries what an ENCOUNTER, CONTEST or EXTERNAL_ACT option needs: the
    module promises "its full graph: every node + option".
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-copy-kinds", is_staff=True)
        cls.source = MissionTemplateFactory(name="Kinds")
        entry = MissionNodeFactory(template=cls.source, key="entry", is_entry=True)
        cls.sheet = CharacterSheetFactory()
        cls.opposition_check = CheckTypeFactory()
        cls.organization = OrganizationFactory()
        cls.drive_property = PropertyFactory()
        cls.creature = CreatureTemplateFactory()
        encounter = MissionOptionFactory(
            node=entry,
            key="fight",
            option_kind=OptionKind.ENCOUNTER,
            encounter_risk_level=RiskLevel.HIGH,
            opens_as_standoff=True,
        )
        line = MissionOptionOpponentLineFactory(
            option=encounter,
            creature_template=cls.creature,
            count=3,
            position_name="<position>",
            order=2,
            cause_override=CauseKind.values[0],
            cause_margin_override=5,
            organization=cls.organization,
        )
        OpponentLineDrive.objects.create(
            mission_line=line, property=cls.drive_property, strength=DriveStrength.values[0]
        )
        MissionOptionFactory(
            node=entry,
            key="contest",
            option_kind=OptionKind.CONTEST,
            authored_check_type=CheckTypeFactory(),
            opposition_sheet=cls.sheet,
            opposition_check_type=cls.opposition_check,
        )
        MissionOptionFactory(
            node=entry,
            key="act",
            option_kind=OptionKind.EXTERNAL_ACT,
            required_act=ExternalAct.THREAD_WOVEN,
        )

    def test_template_copy_keeps_what_each_option_kind_needs(self) -> None:
        client = APIClient()
        client.force_authenticate(self.staff)

        response = client.post(f"/api/missions/templates/{self.source.pk}/copy/", format="json")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        options = {
            option.key: option
            for option in MissionOption.objects.filter(node__template_id=response.data["id"])
        }
        self.assertEqual(options["fight"].encounter_risk_level, RiskLevel.HIGH)
        self.assertTrue(options["fight"].opens_as_standoff)
        self.assertEqual(options["contest"].opposition_sheet, self.sheet)
        self.assertEqual(options["contest"].opposition_check_type, self.opposition_check)
        self.assertEqual(options["act"].required_act, ExternalAct.THREAD_WOVEN)
        line = options["fight"].opponent_lines.get()
        self.assertEqual(
            (line.creature_template, line.count, line.position_name, line.order),
            (self.creature, 3, "<position>", 2),
        )
        self.assertEqual(
            (line.cause_override, line.cause_margin_override, line.organization),
            (CauseKind.values[0], 5, self.organization),
        )
        self.assertEqual(
            [(row.property, row.strength) for row in line.drive_edits.all()],
            [(self.drive_property, DriveStrength.values[0])],
        )


@tag("regression")
class CopyKeepsAuthoredFieldsTests(TestCase):
    """Regression for #5405.

    A copy carries every authored part of the graph, and a copied template points at its own
    nodes, never at the source's.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-copy-fields", is_staff=True)
        cls.role = NPCRoleFactory()
        cls.theme = MissionThemeFactory()
        cls.source = MissionTemplateFactory(name="Fields", report_to_role=cls.role)
        cls.source.themes.add(cls.theme)
        cls.room = RoomProfileFactory()
        cls.area = AreaFactory()
        cls.entry = MissionNodeFactory(
            template=cls.source,
            key="entry",
            is_entry=True,
            location_mode=NodeLocationMode.ROOMS,
            max_support=4,
        )
        cls.entry.locations.add(cls.room)
        cls.far = MissionNodeFactory(
            template=cls.source,
            key="far",
            location_mode=NodeLocationMode.AREA,
            target_area=cls.area,
        )
        cls.won = MissionNodeFactory(template=cls.source, key="won")
        cls.track = MissionNodeFactory(
            template=cls.source,
            key="track",
            track_successes=2,
            track_failures=3,
            track_success_target=cls.won,
            track_success_beat_outcome=cls.outcomes()[0],
            track_failure_beat_outcome=cls.outcomes()[1],
        )
        cls.gem = MissionNodeSupportOptionFactory(
            node=cls.entry, difficulty_level=3, easing=5, suppress_patterns=True
        )
        door = MissionOptionFactory(
            node=cls.entry,
            key="door",
            branch_target=cls.far,
            spawns_instance=True,
            instance_name="<room>",
            instance_description="<room text>",
            instance_area=cls.area,
        )
        door.locations.add(cls.room)
        door.themes.add(cls.theme)

    @staticmethod
    def outcomes() -> list[str]:
        field = MissionOptionRoute._meta.get_field("beat_outcome")
        return [value for value, _label in field.choices]

    def _copy_template(self) -> MissionTemplate:
        client = APIClient()
        client.force_authenticate(self.staff)
        response = client.post(f"/api/missions/templates/{self.source.pk}/copy/", format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        return MissionTemplate.objects.get(pk=response.data["id"])

    def test_template_copy_keeps_the_report_role_and_themes(self) -> None:
        copy = self._copy_template()

        self.assertEqual(copy.report_to_role, self.role)
        self.assertEqual(list(copy.themes.all()), [self.theme])

    def test_template_copy_keeps_each_nodes_place_support_and_track(self) -> None:
        nodes = {node.key: node for node in self._copy_template().nodes.all()}

        self.assertEqual(
            (nodes["entry"].location_mode, nodes["entry"].max_support),
            (NodeLocationMode.ROOMS, 4),
        )
        self.assertEqual(list(nodes["entry"].locations.all()), [self.room])
        self.assertEqual(
            (nodes["far"].location_mode, nodes["far"].target_area),
            (NodeLocationMode.AREA, self.area),
        )
        track = nodes["track"]
        self.assertEqual((track.track_successes, track.track_failures), (2, 3))
        self.assertEqual(track.track_success_target, nodes["won"])
        self.assertIsNone(track.track_failure_target)
        self.assertEqual(
            (track.track_success_beat_outcome, track.track_failure_beat_outcome),
            (self.outcomes()[0], self.outcomes()[1]),
        )
        gem = nodes["entry"].support_options.get()
        self.assertEqual(
            (gem.capability, gem.support_check_type, gem.difficulty_level, gem.easing),
            (self.gem.capability, self.gem.support_check_type, 3, 5),
        )
        self.assertTrue(gem.suppress_patterns)

    def test_template_copy_keeps_each_options_place_themes_and_spawned_room(self) -> None:
        copy = self._copy_template()

        door = MissionOption.objects.get(node__template=copy, key="door")
        self.assertEqual(list(door.locations.all()), [self.room])
        self.assertEqual(list(door.themes.all()), [self.theme])
        self.assertTrue(door.spawns_instance)
        self.assertEqual(
            (door.instance_name, door.instance_description, door.instance_area),
            ("<room>", "<room text>", self.area),
        )
        self.assertEqual(door.branch_target, copy.nodes.get(key="far"))

    def test_node_copy_keeps_its_place_and_support(self) -> None:
        client = APIClient()
        client.force_authenticate(self.staff)

        response = client.post(
            f"/api/missions/nodes/{self.entry.pk}/copy/", {"new_key": "again"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        node = MissionNode.objects.get(template=self.source, key="again")
        self.assertEqual((node.location_mode, node.max_support), (NodeLocationMode.ROOMS, 4))
        self.assertEqual(list(node.locations.all()), [self.room])
        self.assertEqual(node.support_options.count(), 1)
        # A single-node copy keeps pointing at the original destination.
        self.assertEqual(node.options.get(key="door").branch_target, self.far)


@tag("regression")
class CopyKeepsRoutePayoutsTests(TestCase):
    """Regression for #5405.

    A copied route records the same beat outcome and pays what the source route pays.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-copy-payouts", is_staff=True)
        cls.source = MissionTemplateFactory(name="Payouts")
        entry = MissionNodeFactory(template=cls.source, key="entry", is_entry=True)
        won = MissionNodeFactory(template=cls.source, key="won")
        cls.failure = MissionOptionRoute._meta.get_field("beat_outcome").choices[1][0]
        cls.end = MissionOptionRouteFactory(
            option=MissionOptionFactory(node=entry, key="end"), beat_outcome=cls.failure
        )
        drawn = MissionOptionRouteFactory(
            option=MissionOptionFactory(node=entry, key="draw"), is_random_set=True
        )
        cls.candidate = MissionOptionRouteCandidateFactory(route=drawn, target_node=won)

    def _copied_route(self, option_key: str) -> MissionOptionRoute:
        client = APIClient()
        client.force_authenticate(self.staff)
        response = client.post(f"/api/missions/templates/{self.source.pk}/copy/", format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        return MissionOptionRoute.objects.get(
            option__node__template_id=response.data["id"], option__key=option_key
        )

    def test_the_beat_outcome_is_kept(self) -> None:
        self.assertEqual(self._copied_route("end").beat_outcome, self.failure)

    def test_a_resonance_reward_is_kept(self) -> None:
        resonance = ResonanceFactory()
        MissionOptionRouteRewardFactory(
            route=self.end,
            sink=DeedRewardSink.RESONANCE,
            resonance=resonance,
            ref="<ref>",
            contract_holder_only=True,
        )

        reward = self._copied_route("end").reward_templates.get()

        self.assertEqual(
            (reward.sink, reward.resonance, reward.ref, reward.contract_holder_only),
            (DeedRewardSink.RESONANCE, resonance, "<ref>", True),
        )

    def test_a_candidates_own_reward_is_kept(self) -> None:
        MissionOptionRouteRewardFactory(route=None, candidate=self.candidate, amount=7)

        candidate = self._copied_route("draw").candidates.get()

        self.assertEqual([reward.amount for reward in candidate.reward_templates.all()], [7])

    def test_a_renown_award_is_kept(self) -> None:
        archetype = PhilosophicalArchetypeFactory()
        award = MissionRenownAward.objects.create(
            route=self.end, magnitude=RenownMagnitude.values[0], contract_holder_only=False
        )
        award.archetypes.add(archetype)

        copied = self._copied_route("end").renown_awards.get()

        self.assertEqual(
            (copied.magnitude, copied.contract_holder_only), (RenownMagnitude.values[0], False)
        )
        self.assertEqual(list(copied.archetypes.all()), [archetype])


@tag("regression")
class CopySubtreeFollowsBranchAndTrackTargetsTests(TestCase):
    """Regression for #5405.

    A node reached only through a branch target or a track target is part of the subtree.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-copy-reach", is_staff=True)
        cls.template = MissionTemplateFactory(name="reach-tmpl")
        won = MissionNodeFactory(template=cls.template, key="won")
        lost = MissionNodeFactory(template=cls.template, key="lost")
        track = MissionNodeFactory(
            template=cls.template,
            key="track",
            track_successes=1,
            track_failures=1,
            track_success_target=won,
            track_failure_target=lost,
        )
        cls.start = MissionNodeFactory(template=cls.template, key="start")
        MissionOptionFactory(node=cls.start, key="door", branch_target=track)

    def test_the_subtree_copies_them_and_points_at_the_copies(self) -> None:
        client = APIClient()
        client.force_authenticate(self.staff)

        response = client.post(
            f"/api/missions/nodes/{self.start.pk}/copy-subtree/",
            {"new_key_prefix": "w"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        copies = {
            node.key: node
            for node in MissionNode.objects.filter(template=self.template, key__startswith="w-")
        }
        self.assertEqual(set(copies), {"w-start", "w-track", "w-won", "w-lost"})
        self.assertEqual(copies["w-start"].options.get().branch_target, copies["w-track"])
        self.assertEqual(copies["w-track"].track_success_target, copies["w-won"])
        self.assertEqual(copies["w-track"].track_failure_target, copies["w-lost"])


@tag("regression")
class CopyEntryStepWithDurableActTests(TestCase):
    """Regression for #5405.

    Only an entry step may hold a "wove a thread" or "swore to a covenant" choice. A
    copy of a step is never an entry step, so copying the entry step used to fail with a
    server error. The copy now leaves that choice out and keeps the rest.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-copy-durable", is_staff=True)
        cls.template = MissionTemplateFactory(name="Durable")
        cls.entry = MissionNodeFactory(template=cls.template, key="entry", is_entry=True)
        MissionOptionFactory(
            node=cls.entry,
            key="act",
            option_kind=OptionKind.EXTERNAL_ACT,
            required_act=ExternalAct.THREAD_WOVEN,
        )
        MissionOptionFactory(
            node=cls.entry,
            key="check",
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.AUTHORED,
            authored_check_type=CheckTypeFactory(),
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(self.staff)

    def test_a_copied_step_keeps_its_other_choices(self) -> None:
        response = self.client.post(
            f"/api/missions/nodes/{self.entry.pk}/copy/",
            {"new_key": "entry-copy"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        copy = MissionNode.objects.get(template=self.template, key="entry-copy")
        self.assertEqual([option.key for option in copy.options.all()], ["check"])

    def test_a_copied_subtree_keeps_its_other_choices(self) -> None:
        response = self.client.post(
            f"/api/missions/nodes/{self.entry.pk}/copy-subtree/",
            {"new_key_prefix": "s"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        copy = MissionNode.objects.get(template=self.template, key="s-entry")
        self.assertEqual([option.key for option in copy.options.all()], ["check"])
