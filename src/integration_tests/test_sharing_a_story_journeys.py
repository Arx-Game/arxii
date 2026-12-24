"""Journeys for the stories tranche (#3657, tranche 4, step 2): a GM protecting what
her story depends on and another GM asking leave to harm it, two GMs crossing their
stories at one event, a GM pacing a running beat by its clock, and a player signing
off on a stake against something she treasures. Each types what a player types or
sends what the web client sends, and asserts what each of them was told."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from integration_tests.harness import JourneyCase
from world.boundaries.constants import TreasuredSubjectKind
from world.boundaries.factories import TreasuredSubjectFactory
from world.events.factories import EventFactory, EventHostFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, GMTableFactory, GMTableMembershipFactory
from world.items.factories import ItemInstanceFactory
from world.narrative.models import NarrativeMessageDelivery
from world.roster.models import RosterTenure
from world.scenes.clock_services import open_clock_for_beat
from world.scenes.factories import SceneFactory, SceneGMParticipationFactory
from world.scenes.models import Interaction, Scene
from world.societies.constants import RenownRisk, StakeSeverity
from world.societies.factories import OrganizationFactory, SocietyFactory
from world.stories.constants import (
    BeatKind,
    BeatOutcome,
    CrossoverInviteStatus,
    CustodyClearanceStatus,
    StakeSubjectKind,
    StoryOwner,
)
from world.stories.factories import (
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    EpisodeSceneFactory,
    StakeFactory,
    StoryFactory,
    StoryProgressFactory,
)
from world.stories.models import (
    CrossoverInvite,
    CustodyClearance,
    EpisodeScene,
    StakeContractActivation,
    StoryProtectedSubject,
    TreasuredSignoff,
)


class _TwoTables(JourneyCase):
    """Ravenna leads "The Lantern Debt" for Ysmay from her table; Hobb leads "The Dock
    Ledger" from his own. Both are Junior GMs. Marrow is staff."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.ravenna = self.make_player("Ravenna", room=self.lantern)
        self.marrow = self.make_player("Marrow", room=self.lantern)
        staff_account = self.marrow.db_account
        staff_account.is_staff = True
        staff_account.save()
        self.watch(self.ysmay, self.hobb, self.ravenna, self.marrow)

        self.ravenna_gm = GMProfileFactory(account=self.ravenna.db_account, level=GMLevel.JUNIOR)
        self.ravenna_table = GMTableFactory(gm=self.ravenna_gm, name="Ravenna's Table")
        # Ysmay sits at Ravenna's table, which is what makes Ravenna the GM of a scene
        # she starts with Ysmay present.
        GMTableMembershipFactory(
            table=self.ravenna_table, persona=self.ysmay.sheet_data.primary_persona
        )
        self.story = StoryFactory(
            title="The Lantern Debt",
            owner=StoryOwner.CHARACTER,
            character_sheet=self.ysmay.sheet_data,
            primary_table=self.ravenna_table,
        )
        chapter = ChapterFactory(story=self.story, title="Debts", order=1, is_active=True)
        self.episode = EpisodeFactory(
            chapter=chapter, title="The First Knock", order=1, is_active=True
        )
        self.beat = BeatFactory(
            episode=self.episode,
            kind=BeatKind.SITUATION,
            player_hint="Find out who knocked",
            clock_size=2,
            risk=RenownRisk.LOW,
        )
        StoryProgressFactory(
            story=self.story, character_sheet=self.ysmay.sheet_data, current_episode=self.episode
        )

        self.hobb_gm = GMProfileFactory(account=self.hobb.db_account, level=GMLevel.JUNIOR)
        self.hobb_table = GMTableFactory(gm=self.hobb_gm, name="Hobb's Table")
        self.ledger = StoryFactory(
            title="The Dock Ledger",
            primary_table=self.hobb_table,
            owners=[self.hobb.db_account],
        )
        self.ledger_episode = EpisodeFactory(
            chapter__story=self.ledger, title="Counting the Crates", order=1, is_active=True
        )

    def queued_for(self, character, body: str) -> bool:
        """Whether ``character`` has a queued copy of the notification ``body`` (the
        live push goes to connected sessions, which a harness character has none of)."""
        return NarrativeMessageDelivery.objects.filter(
            recipient_character_sheet=character.sheet_data, message__body=body
        ).exists()


class ProtectingWhatTheStoryNeeds(_TwoTables):
    def test_help_prints_the_generated_usage(self) -> None:
        session = MagicMock(protocol_key="telnet")
        session.protocol_flags = {"SCREENWIDTH": {0: 78}, "SCREENHEIGHT": {0: 100}}
        with patch.object(self.ravenna.sessions, "get", return_value=[session]):
            told = self.telnet(self.ravenna, "help story")
        self.assertIn("story clearance resolve <clearance> grant", told)
        self.assertIn("story[/withdraw] signoff <beat>=<subject>", told)

    def test_another_gm_asks_leave_to_harm_her_and_is_refused_then_cleared_by_staff(  # noqa: PLR0915 - one clearance lifecycle, read top to bottom
        self,
    ) -> None:
        hobb_name = self.hobb.db_account.username
        ravenna_name = self.ravenna.db_account.username
        self.assertIn(
            "You do not own or lead this story.",
            self.telnet(self.hobb, f"story protect {self.story.pk} list"),
        )
        self.assertIn(
            "You do not own or lead this story.",
            self.telnet(
                self.hobb, f"story protect {self.story.pk} add kind=personal_jeopardy subject=Ysmay"
            ),
        )
        # Staff, and a plain owner of the story, stand where the Lead GM stands.
        empty = f"No protected subjects for story #{self.story.pk}."
        self.assertIn(empty, self.telnet(self.marrow, f"story protect {self.story.pk} list"))
        self.story.owners.add(self.ysmay.db_account)
        self.assertIn(empty, self.telnet(self.ysmay, f"story protect {self.story.pk} list"))
        self.story.owners.remove(self.ysmay.db_account)

        told = self.telnet(
            self.ravenna,
            f"story protect {self.story.pk} add kind=personal_jeopardy subject=Ysmay "
            "notes=Hers to lose",
        )
        protected = StoryProtectedSubject.objects.get(story=self.story)
        self.assertIn(f"Protected #{protected.pk}: Ysmay (Personal jeopardy).", told)
        self.assertEqual(protected.subject_sheet_id, self.ysmay.sheet_data.pk)
        self.assertEqual(protected.notes, "Hers to lose")
        told = self.telnet(self.ravenna, f"story protect {self.story.pk} list")
        self.assertIn(f"Protected subjects for The Lantern Debt (#{self.story.pk}):", told)
        self.assertIn(f"  [{protected.pk}] Personal jeopardy: Ysmay (active)", told)

        self.assertIn(
            "You must have a GM profile to do that.",
            self.telnet(
                self.ysmay,
                "story clearance request kind=personal_jeopardy subject=Ysmay scope=harm",
            ),
        )
        told = self.telnet(
            self.hobb,
            "story clearance request kind=personal_jeopardy subject=Ysmay scope=harm "
            f"story={self.ledger.pk} message=The ledger names her",
        )
        clearance = CustodyClearance.objects.get(protected_subject=protected)
        self.assertIn(f"Requested harm clearance (1 new):\n  [{clearance.pk}] Ysmay", told)
        self.assertEqual(clearance.requesting_story_id, self.ledger.pk)
        self.assertEqual(clearance.message, "The ledger names her")
        self.assertTrue(
            self.queued_for(self.ravenna, f"{hobb_name} has requested harm clearance for Ysmay.")
        )
        self.assertIn(
            "You already have a live clearance request for every matching subject at this scope.",
            self.telnet(
                self.hobb, "story clearance request kind=personal_jeopardy subject=Ysmay scope=harm"
            ),
        )

        row = f"  [{clearance.pk}] harm — Ysmay — pending (requested by {hobb_name})"
        self.assertIn(row, self.telnet(self.ravenna, "story clearance list pending"))
        self.assertIn(row, self.telnet(self.hobb, "story clearance list"))
        self.assertIn(
            "No custody clearances to show.", self.telnet(self.ysmay, "story clearance list")
        )

        self.assertIn(
            "Only the protecting story's Lead GM may decide this clearance.",
            self.telnet(self.hobb, f"story clearance grant {clearance.pk}"),
        )
        # Fresh and pending: not yet stale enough to go over the custodian's head.
        self.assertIn(
            "This clearance is not in a state that allows that action.",
            self.telnet(self.hobb, f"story clearance escalate {clearance.pk}"),
        )
        told = self.telnet(
            self.ravenna, f"story clearance deny {clearance.pk} note=Not in this chapter"
        )
        self.assertIn(f"Denied clearance #{clearance.pk} (harm).", told)
        clearance.refresh_from_db()
        self.assertEqual(clearance.response_note, "Not in this chapter")
        self.assertTrue(
            self.queued_for(
                self.hobb, f"{ravenna_name} denied your harm clearance request for Ysmay."
            )
        )
        # Denied, it leaves the pending list; staff see every row regardless.
        self.assertIn(
            "No custody clearances to show.", self.telnet(self.hobb, "story clearance list pending")
        )
        self.assertIn(
            f"  [{clearance.pk}] harm — Ysmay — denied",
            self.telnet(self.hobb, "story clearance list"),
        )
        self.assertIn(
            f"  [{clearance.pk}] harm — Ysmay — denied",
            self.telnet(self.marrow, "story clearance list"),
        )
        self.assertIn(
            "You must have a GM profile to do that.",
            self.telnet(self.marrow, f"story clearance grant {clearance.pk}"),
        )
        self.assertIn(
            "Only the requesting GM may escalate this clearance.",
            self.telnet(self.ravenna, f"story clearance escalate {clearance.pk}"),
        )
        self.assertIn(
            f"Escalated clearance #{clearance.pk} to staff review.",
            self.telnet(self.hobb, f"story clearance escalate {clearance.pk}"),
        )
        self.assertTrue(
            self.queued_for(
                self.ravenna,
                f"{hobb_name} escalated their harm clearance request for Ysmay to staff review.",
            )
        )
        self.assertIn(
            "Only staff may resolve an escalated custody clearance.",
            self.telnet(self.ravenna, f"story clearance resolve {clearance.pk} grant"),
        )
        self.assertIn(
            "story clearance resolve <clearance> grant [note=<note>]",
            self.telnet(self.marrow, f"story clearance resolve {clearance.pk}"),
        )
        self.assertIn(
            f"Granted (staff) clearance #{clearance.pk} (harm).",
            self.telnet(self.marrow, f"story clearance resolve {clearance.pk} grant note=Ruled"),
        )
        clearance.refresh_from_db()
        self.assertEqual(clearance.status, CustodyClearanceStatus.GRANTED)
        self.assertEqual(clearance.staff_resolver_id, self.marrow.db_account.pk)
        self.assertTrue(
            self.queued_for(
                self.hobb,
                f"Staff ({self.marrow.db_account.username}) granted your escalated harm "
                "clearance request for Ysmay.",
            )
        )
        # The web reads the same row.
        response = self.api(self.hobb.db_account).get("/api/custody-clearances/")
        self.assertEqual(response.status_code, 200)
        rows = {row["id"]: row for row in response.data["results"]}
        self.assertEqual(rows[clearance.pk]["status"], CustodyClearanceStatus.GRANTED)
        self.assertEqual(rows[clearance.pk]["response_note"], "Ruled")

        self.assertIn(
            "Only the protecting story's Lead GM or staff may revoke this clearance.",
            self.telnet(self.hobb, f"story clearance revoke {clearance.pk}"),
        )
        self.assertIn(
            f"Revoked clearance #{clearance.pk}.",
            self.telnet(self.ravenna, f"story clearance revoke {clearance.pk}"),
        )
        self.assertTrue(
            self.queued_for(self.hobb, f"{ravenna_name} revoked your harm clearance for Ysmay.")
        )
        self.assertIn(
            "This clearance is not in a state that allows that action.",
            self.telnet(self.ravenna, f"story clearance revoke {clearance.pk}"),
        )

        told = self.telnet(self.ravenna, f"story protect {self.story.pk} remove {protected.pk}")
        self.assertIn(f"Deactivated protection #{protected.pk} (Ysmay).", told)
        self.assertIn(
            f"  [{protected.pk}] Personal jeopardy: Ysmay (inactive)",
            self.telnet(self.ravenna, f"story protect {self.story.pk} list"),
        )
        self.assertIn(
            "No active protected subject matches that identity.",
            self.telnet(
                self.hobb,
                "story clearance request kind=personal_jeopardy subject=Ysmay scope=appear",
            ),
        )

    def test_the_refusals_name_what_was_wrong(self) -> None:
        self.assertIn(
            "story protect <story> list",
            self.telnet(self.ravenna, f"story protect {self.story.pk}"),
        )
        self.assertIn(
            "No character found named 'Nobody'.",
            self.telnet(
                self.ravenna, f"story protect {self.story.pk} add kind=npc_fate subject=Nobody"
            ),
        )
        self.assertIn(
            "story protect <story> add subject=<subject>",
            self.telnet(self.ravenna, f"story protect {self.story.pk} add notes=Nothing named"),
        )
        self.assertIn(
            "No protected subject with that ID exists for this story.",
            self.telnet(self.ravenna, f"story protect {self.story.pk} remove 999999"),
        )
        self.telnet(
            self.ravenna,
            f"story protect {self.story.pk} add kind=custom subject=The Lantern's lamp",
        )
        protected = StoryProtectedSubject.objects.get(story=self.story)
        self.assertEqual(protected.subject_kind, StakeSubjectKind.CUSTOM)

        self.assertIn(
            "'scope' must be one of: appear, harm, remove.",
            self.telnet(self.hobb, f"story clearance request protected={protected.pk} scope=fly"),
        )
        self.assertIn(
            "story clearance request subject=<subject>",
            self.telnet(self.hobb, "story clearance request scope=appear"),
        )
        self.assertIn(
            "story clearance request protected=<protected> [story=<story>]",
            self.telnet(
                self.hobb,
                f"story clearance request protected={protected.pk} kind=custom "
                "subject=The Lantern's lamp scope=appear",
            ),
        )
        told = self.telnet(
            self.hobb, f"story clearance request protected={protected.pk} scope=appear"
        )
        clearance = CustodyClearance.objects.get(protected_subject=protected)
        self.assertIn(
            f"Requested appear clearance (1 new):\n  [{clearance.pk}] The Lantern's lamp", told
        )
        self.assertIn(
            "You already have a live clearance request for this subject at this scope.",
            self.telnet(
                self.hobb, f"story clearance request protected={protected.pk} scope=appear"
            ),
        )
        self.assertIn(
            "'clearance' must be a whole number of 1 or more.",
            self.telnet(self.ravenna, "story clearance grant soon"),
        )
        self.assertIn(
            "No custody clearance with that ID exists.",
            self.telnet(self.ravenna, "story clearance grant 999999"),
        )
        self.assertIn(
            f"Granted clearance #{clearance.pk} (appear).",
            self.telnet(self.ravenna, f"story clearance grant {clearance.pk}"),
        )
        self.assertIn(
            "This clearance is not in a state that allows that action.",
            self.telnet(self.ravenna, f"story clearance deny {clearance.pk}"),
        )
        # Staff may take a granted clearance back in the custodian's place.
        self.assertIn(
            f"Revoked clearance #{clearance.pk}.",
            self.telnet(self.marrow, f"story clearance revoke {clearance.pk}"),
        )
        clearance.refresh_from_db()
        self.assertIsNotNone(clearance.revoked_at)

    def test_every_kind_of_subject_and_a_request_that_fans_out(self) -> None:
        lamp = ItemInstanceFactory()
        OrganizationFactory(name="The Silver Rose")
        SocietyFactory(name="The Undersea Court")
        OrganizationFactory(name="The Ashfall Concord")
        SocietyFactory(name="The Ashfall Concord")
        other_beat = BeatFactory(episode=self.ledger_episode)

        def add(args: str) -> str:
            return self.telnet(self.ravenna, f"story protect {self.story.pk} add {args}")

        self.assertIn("Protected #", add(f"kind=item subject={lamp.pk}"))
        self.assertIn("No item instance with that ID exists.", add("kind=item subject=999999"))
        self.assertIn("An item subject must be an item instance ID.", add("kind=item subject=lamp"))
        self.assertIn(
            "The Silver Rose (Faction relationship).", add("kind=faction subject=The Silver Rose")
        )
        self.assertIn(
            "The Undersea Court (Faction relationship).",
            add("kind=faction subject=The Undersea Court"),
        )
        self.assertIn(
            "No organization or society named 'The Nobodies'.",
            add("kind=faction subject=The Nobodies"),
        )
        self.assertIn(
            "'The Ashfall Concord' matches both an organization and a society — specify "
            "kind=org or kind=society.",
            add("kind=faction subject=The Ashfall Concord"),
        )
        self.assertIn("Protected #", add("kind=org subject=The Ashfall Concord"))
        self.assertIn("Protected #", add("kind=society subject=The Ashfall Concord"))
        self.assertIn(
            "No society named 'The Silver Rose'.", add("kind=society subject=The Silver Rose")
        )
        self.assertIn("The Old Well (Location).", add("kind=location subject=The Old Well"))
        self.assertIn(
            "That beat does not belong to this story.",
            add(f"kind=custom subject=A Ring beat={other_beat.pk}"),
        )
        self.assertIn("No beat with that ID exists.", add("kind=custom subject=A Ring beat=999999"))
        told = add(
            f"kind=custom subject=A Ring beat={self.beat.pk} notes=Load-bearing for the finale"
        )
        ring = StoryProtectedSubject.objects.get(story=self.story, subject_label="A Ring")
        self.assertIn(f"Protected #{ring.pk}: A Ring (Custom (trust-gated)).", told)
        self.assertEqual(ring.beat_id, self.beat.pk)
        self.assertEqual(ring.notes, "Load-bearing for the finale")
        self.assertIn(
            f"  [{ring.pk}] Custom (trust-gated): A Ring beat=#{self.beat.pk} (active)",
            self.telnet(self.ravenna, f"story protect {self.story.pk} list"),
        )
        kinds = set(
            StoryProtectedSubject.objects.filter(story=self.story).values_list(
                "subject_kind", flat=True
            )
        )
        self.assertEqual(
            kinds,
            {
                StakeSubjectKind.ITEM,
                StakeSubjectKind.FACTION,
                StakeSubjectKind.LOCATION,
                StakeSubjectKind.CUSTOM,
            },
        )

        # Two stories protect the same person; one request by identity reaches both
        # custodians, and a second request skips the one already asked.
        self.telnet(
            self.ravenna, f"story protect {self.story.pk} add kind=personal_jeopardy subject=Ysmay"
        )
        asker = GMProfileFactory(account=self.marrow.db_account, level=GMLevel.JUNIOR)
        told = self.telnet(
            self.marrow, "story clearance request kind=personal_jeopardy subject=Ysmay scope=appear"
        )
        self.assertIn("Requested appear clearance (1 new):", told)
        self.telnet(
            self.hobb, f"story protect {self.ledger.pk} add kind=personal_jeopardy subject=Ysmay"
        )
        told = self.telnet(
            self.marrow, "story clearance request kind=personal_jeopardy subject=Ysmay scope=appear"
        )
        self.assertIn("Requested appear clearance (1 new):", told)
        self.assertIn("(1 already had a live request, skipped)", told)
        self.assertEqual(CustodyClearance.objects.filter(requested_by=asker).count(), 2)
        hobbs = CustodyClearance.objects.get(
            requested_by=asker, protected_subject__story=self.ledger
        )
        # Denied by its custodian, escalated, and refused by staff this time.
        self.telnet(self.hobb, f"story clearance deny {hobbs.pk} note=Not in my ledger")
        self.assertIn(
            f"Escalated clearance #{hobbs.pk} to staff review.",
            self.telnet(self.marrow, f"story clearance escalate {hobbs.pk}"),
        )
        # Marrow asked for it, so Marrow is also a requester here; staff still rule.
        self.assertIn(
            f"Denied (staff) clearance #{hobbs.pk} (appear).",
            self.telnet(self.marrow, f"story clearance resolve {hobbs.pk} deny note=Ruled against"),
        )
        hobbs.refresh_from_db()
        self.assertEqual(hobbs.status, CustodyClearanceStatus.DENIED)
        self.assertEqual(hobbs.response_note, "Ruled against")


class CrossingStoriesAtAnEvent(_TwoTables):
    def test_she_invites_his_story_to_her_event_and_he_declines_then_accepts(self) -> None:
        event = EventFactory(name="The Harvest Fair")
        EventHostFactory(event=event, persona=self.ravenna.sheet_data.primary_persona)
        scene = SceneFactory(event=event, room=self.lantern, is_active=True)
        self.assertIn(
            "You must have a GM profile to do that.",
            self.telnet(self.ysmay, f"story crossover invite {event.pk} story={self.ledger.pk}"),
        )
        self.assertIn(
            "No event with that ID exists.",
            self.telnet(self.ravenna, f"story crossover invite 999999 story={self.ledger.pk}"),
        )
        # Another GM does not run her event, so his own story stays out of it (#5034).
        self.assertIn(
            "Only the event's host, a GM of its scene, or staff may invite a story to it.",
            self.telnet(self.hobb, f"story crossover invite {event.pk} story={self.ledger.pk}"),
        )
        # An episode of her own story is not his to bring.
        self.assertIn(
            "This crossover invite is not in a state that allows that action.",
            self.telnet(
                self.ravenna,
                f"story crossover invite {event.pk} story={self.ledger.pk} "
                f"episode={self.episode.pk}",
            ),
        )

        told = self.telnet(
            self.ravenna,
            f"story crossover invite {event.pk} story={self.ledger.pk} "
            f"episode={self.ledger_episode.pk} message=Bring your crates",
        )
        invite = CrossoverInvite.objects.get(event=event)
        self.assertIn(
            f"Crossover invite #{invite.pk} sent: The Dock Ledger invited to event "
            '"The Harvest Fair" (status: pending).',
            told,
        )
        self.assertEqual(invite.message, "Bring your crates")
        self.assertIn(
            "This crossover invite is not in a state that allows that action.",
            self.telnet(self.ravenna, f"story crossover invite {event.pk} story={self.ledger.pk}"),
        )
        self.assertIn(
            f'  [{invite.pk}] sent — The Dock Ledger / event "The Harvest Fair" (pending)',
            self.telnet(self.ravenna, "story crossover list"),
        )
        self.assertIn(
            f'  [{invite.pk}] received — The Dock Ledger / event "The Harvest Fair" (pending)',
            self.telnet(self.hobb, "story crossover list pending"),
        )
        self.assertIn(
            "You have no crossover invites.", self.telnet(self.ysmay, "story crossover list")
        )

        self.assertIn(
            "You are not authorized to act on this crossover invite.",
            self.telnet(self.ravenna, f"story crossover accept {invite.pk}"),
        )
        self.assertIn(
            "You are not authorized to act on this crossover invite.",
            self.telnet(self.hobb, f"story crossover withdraw {invite.pk}"),
        )
        self.assertIn(
            f"Crossover invite #{invite.pk} declined.",
            self.telnet(self.hobb, f"story crossover decline {invite.pk} note=Not this week"),
        )
        invite.refresh_from_db()
        self.assertEqual(invite.status, CrossoverInviteStatus.DECLINED)
        self.assertEqual(invite.response_note, "Not this week")

        self.telnet(self.ravenna, f"story crossover invite {event.pk} story={self.ledger.pk}")
        second = CrossoverInvite.objects.get(event=event, status=CrossoverInviteStatus.PENDING)
        # No episode was proposed, so he has to name one.
        self.assertIn(
            "This crossover invite is not in a state that allows that action.",
            self.telnet(self.hobb, f"story crossover accept {second.pk}"),
        )
        told = self.telnet(
            self.hobb,
            f"story crossover accept {second.pk} episode={self.ledger_episode.pk} "
            "note=Crates it is",
        )
        self.assertIn(
            f"Crossover invite #{second.pk} accepted: The Dock Ledger linked to the shared event.",
            told,
        )
        # The event's scene is already running, so his episode is linked into it now.
        self.assertTrue(
            EpisodeScene.objects.filter(episode=self.ledger_episode, scene=scene).exists()
        )
        self.assertIn(
            "This crossover invite is not in a state that allows that action.",
            self.telnet(self.ravenna, f"story crossover withdraw {second.pk}"),
        )
        response = self.api(self.hobb.db_account).get("/api/crossover-invites/")
        self.assertEqual(response.status_code, 200)
        statuses = {row["id"]: row["status"] for row in response.data["results"]}
        self.assertEqual(statuses[invite.pk], CrossoverInviteStatus.DECLINED)
        self.assertEqual(statuses[second.pk], CrossoverInviteStatus.ACCEPTED)

    def test_a_gm_of_the_scene_and_staff_invite_too(self) -> None:
        """Ravenna hosts the fair. Hobb runs its scene with her, and Marrow is staff (#5034)."""
        event = EventFactory(name="The Harvest Fair")
        EventHostFactory(event=event, persona=self.ravenna.sheet_data.primary_persona)
        scene = SceneFactory(event=event, room=self.lantern, is_active=True)
        line = f"story crossover invite {event.pk} story={self.story.pk}"
        self.telnet(self.hobb, line)
        self.assertFalse(CrossoverInvite.objects.filter(event=event).exists())

        SceneGMParticipationFactory(scene=scene, account=self.hobb.db_account)
        self.telnet(self.hobb, line)
        by_hobb = CrossoverInvite.objects.get(event=event)
        self.assertEqual((by_hobb.from_gm, by_hobb.to_story), (self.hobb_gm, self.story))

        marrow_gm = GMProfileFactory(account=self.marrow.db_account)
        invited = self.api(self.marrow.db_account).post(
            "/api/crossover-invites/",
            {"event": event.pk, "to_story": self.ledger.pk},
            format="json",
        )
        self.assertEqual(invited.status_code, 201, invited.content)
        self.assertEqual(invited.json()["from_gm"], marrow_gm.pk)

    def test_she_takes_an_invitation_back(self) -> None:
        event = EventFactory(name="The Harvest Fair")
        EventHostFactory(event=event, persona=self.ravenna.sheet_data.primary_persona)
        self.telnet(self.ravenna, f"story crossover invite {event.pk} story={self.ledger.pk}")
        invite = CrossoverInvite.objects.get(event=event)
        self.assertIn(
            f"Crossover invite #{invite.pk} withdrawn.",
            self.telnet(self.ravenna, f"story crossover withdraw {invite.pk}"),
        )
        self.assertIn(
            f'  [{invite.pk}] received — The Dock Ledger / event "The Harvest Fair" (withdrawn)',
            self.telnet(self.hobb, "story crossover list"),
        )
        self.assertNotIn(f"[{invite.pk}]", self.telnet(self.hobb, "story crossover list pending"))
        self.assertIn(
            "This crossover invite is not in a state that allows that action.",
            self.telnet(self.hobb, f"story crossover accept {invite.pk}"),
        )
        self.assertIn(
            "No crossover invite with that ID exists.",
            self.telnet(self.hobb, "story crossover accept 999999"),
        )


class PacingABeatByItsClock(_TwoTables):
    def test_the_gm_spends_the_clock_and_the_beat_expires_when_it_fills(self) -> None:
        self.assertIn(
            "Only the scene's GM or staff can do that.", self.telnet(self.ravenna, "story clock")
        )
        # A line spoken before the scene begins is the case that broke this: the room
        # had cached "no scene", and the new scene went unseen by every lookup after.
        self.telnet(self.ysmay, "say Quiet in here.")
        self.telnet(self.ravenna, "scene start The Knock")
        scene = Scene.objects.get(name="The Knock")
        self.telnet(self.ysmay, "say Someone's at the door.")
        self.assertTrue(
            Interaction.objects.filter(scene=scene, content="Someone's at the door.").exists()
        )
        self.assertIn(
            "This scene has no clock to advance.", self.telnet(self.ravenna, "story clock")
        )
        run = self.web(self.ravenna, "run_beat", beat_id=self.beat.pk).detail
        self.assertTrue(run.success, run.message)
        self.assertEqual(run.data["clock"], {"size": 2, "filled": 0})

        self.assertIn(
            "Only the scene's GM or staff can do that.", self.telnet(self.ysmay, "story clock")
        )
        # Hobb owns a table too, but none of his players is here, so the scene is
        # not his to pace.
        self.assertIn(
            "Only the scene's GM or staff can do that.", self.telnet(self.hobb, "story clock")
        )
        self.assertIn(
            "'by' must be a whole number of 1 or more.",
            self.telnet(self.ravenna, "story clock x"),
        )
        self.assertIn("The clock advances: 1/2.", self.telnet(self.ravenna, "story clock"))
        with self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.ravenna, "story clock")
        self.assertIn("The clock fills: 2/2. Time is up.", told)
        self.beat.refresh_from_db()
        self.assertEqual(self.beat.outcome, BeatOutcome.EXPIRED)
        self.assertIn(
            f"[{self.beat.pk}] Find out who knocked (expired)",
            self.telnet(self.ysmay, f"story beats {self.episode.pk}"),
        )
        self.assertIn(
            "This scene has no clock to advance.", self.telnet(self.ravenna, "story clock")
        )

    def test_a_clock_is_the_beat_s_own_and_one_scene_runs_it_at_a_time(self) -> None:
        self.telnet(self.ravenna, "scene start The Knock")
        scene = Scene.objects.get(name="The Knock")
        # The runnable list carries each beat's clock size, so the GM can plan the beat.
        listed = self.web(self.ravenna, "gm_list_runnable_beats").detail
        self.assertTrue(listed.success, listed.message)
        sizes = {row["id"]: row["clock_size"] for row in listed.data["beats"]}
        self.assertEqual(sizes[self.beat.pk], 2)

        # A beat authored without a clock opens none, and a scene runs one beat at a time.
        unclocked = BeatFactory(episode=self.episode, kind=BeatKind.SITUATION, clock_size=0)
        run = self.web(self.ravenna, "run_beat", beat_id=unclocked.pk).detail
        self.assertTrue(run.success, run.message)
        self.assertNotIn("clock", run.data)
        self.assertIsNone(open_clock_for_beat(unclocked))
        run = self.web(self.ravenna, "run_beat", beat_id=self.beat.pk).detail
        self.assertFalse(run.success)
        self.assertEqual(run.message, "This scene is already running a different beat.")
        self.telnet(self.ravenna, "scene finish")
        self.telnet(self.ravenna, "scene start The Second Knock")
        scene = Scene.objects.get(name="The Second Knock")

        # Another live scene already running a beat keeps it; a finished one does not.
        elsewhere = BeatFactory(episode=self.episode, kind=BeatKind.SITUATION, clock_size=3)
        other = SceneFactory(running_beat=elsewhere, is_active=True)
        run = self.web(self.ravenna, "run_beat", beat_id=elsewhere.pk).detail
        self.assertFalse(run.success)
        self.assertEqual(run.message, "Another active scene is already running this beat.")
        other.is_active = False
        other.save(update_fields=["is_active"])
        first = self.web(self.ravenna, "run_beat", beat_id=elsewhere.pk).detail
        self.assertTrue(first.success, first.message)
        self.assertEqual(first.data["clock"], {"size": 3, "filled": 0})
        self.assertEqual(scene.pk, Scene.objects.get(running_beat=elsewhere, is_active=True).pk)

        # Running the same beat again in the same scene reuses its open clock.
        clock = open_clock_for_beat(elsewhere)
        again = self.web(self.ravenna, "run_beat", beat_id=elsewhere.pk).detail
        self.assertTrue(again.data["already_running"])
        self.assertEqual(open_clock_for_beat(elsewhere).pk, clock.pk)

        # Three ticks at once fill the clock and expire the beat.
        with self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.ravenna, "story clock 3")
        self.assertIn("The clock fills: 3/3. Time is up.", told)
        elsewhere.refresh_from_db()
        self.assertEqual(elsewhere.outcome, BeatOutcome.EXPIRED)


class DeclaringTheStakes(_TwoTables):
    """Ravenna puts the beat's wager to the room before the scene plays it out; the web
    client dispatches the declaration."""

    def declare(self, character, beat):
        return self.web(character, "declare_stakes", beat_id=beat.pk).detail

    def test_the_stakes_are_declared_by_whoever_may_run_the_beat(self) -> None:
        StakeFactory(
            beat=self.beat, severity=StakeSeverity.DIRE, player_summary="The healer may die."
        )
        result = self.declare(self.ravenna, self.beat)
        self.assertFalse(result.success)
        self.assertEqual(result.message, "There is no active scene here.")

        self.telnet(self.ravenna, "scene start The Knock")
        scene = Scene.objects.get(name="The Knock")
        self.telnet(self.ysmay, "say I am listening.")
        result = self.declare(self.ravenna, self.beat)
        self.assertFalse(result.success)
        self.assertEqual(result.message, "That beat's episode is not linked to this scene.")
        EpisodeSceneFactory(episode=self.episode, scene=scene)

        result = self.declare(self.ysmay, self.beat)
        self.assertFalse(result.success)
        self.assertEqual(
            result.message,
            "Only the story's Lead GM, staff, an approved Assistant GM, "
            "or this scene's GM may declare stakes.",
        )
        self.assertFalse(StakeContractActivation.objects.filter(beat=self.beat).exists())

        result = self.declare(self.ravenna, self.beat)
        self.assertTrue(result.success, result.message)
        for piece in ("The healer may die.", "Dire", "effective risk"):
            self.assertIn(piece, result.message)
        self.assertTrue(
            StakeContractActivation.objects.filter(
                beat=self.beat, resolved_at__isnull=True
            ).exists()
        )
        self.assertTold(self.ysmay, "The healer may die.")

        # A beat with nothing wagered, and a beat already resolved, have no stakes to put.
        bare = BeatFactory(episode=self.episode, kind=BeatKind.SITUATION, risk=RenownRisk.NONE)
        result = self.declare(self.ravenna, bare)
        self.assertFalse(result.success)
        self.assertEqual(
            result.message, "That beat has no stakes to declare (risk NONE or no stakes authored)."
        )
        self.telnet(self.ravenna, f"story mark {self.beat.pk}=success")
        result = self.declare(self.ravenna, self.beat)
        self.assertFalse(result.success)
        self.assertEqual(
            result.message, "That beat is already resolved; its stakes can no longer be declared."
        )

        # The scene's own GM may declare a beat of this scene's episode even without a
        # role on the story.
        later = BeatFactory(episode=self.episode, kind=BeatKind.SITUATION, risk=RenownRisk.LOW)
        StakeFactory(beat=later, severity=StakeSeverity.DIRE, player_summary="The door may fall.")
        result = self.declare(self.hobb, later)
        self.assertFalse(result.success)
        self.telnet(self.ravenna, "scene gm Hobb")
        result = self.declare(self.hobb, later)
        self.assertTrue(result.success, result.message)
        self.assertTrue(StakeContractActivation.objects.filter(beat=later).exists())


class SigningOffOnATreasure(_TwoTables):
    def test_she_signs_off_on_a_stake_against_the_lantern_before_the_beat_runs(self) -> None:
        tenure = RosterTenure.objects.get(
            roster_entry__character_sheet=self.ysmay.sheet_data, end_date=None
        )
        treasure = TreasuredSubjectFactory(
            owner=tenure, subject_kind=TreasuredSubjectKind.CUSTOM, subject_label="The Lantern"
        )
        StakeFactory(
            beat=self.beat,
            subject_kind=StakeSubjectKind.CUSTOM,
            subject_label="The Lantern",
            player_summary="The Lantern may burn.",
        )
        needed = (
            f"  [{self.beat.pk}] Find out who knocked (unsatisfied)\n"
            "      SIGN-OFF NEEDED: The Lantern"
        )
        self.assertIn(needed, self.telnet(self.ysmay, f"story beats {self.episode.pk}"))

        self.assertIn(
            "story[/withdraw] signoff <beat>=<subject>",
            self.telnet(self.ysmay, f"story signoff {self.beat.pk}"),
        )
        self.assertIn(
            "No beat with that ID exists.",
            self.telnet(self.ysmay, "story signoff 999999=The Lantern"),
        )
        # Not his treasure, so nothing of his is pending on the beat.
        self.assertIn(
            f"No pending sign-off for 'The Lantern' on beat {self.beat.pk}.",
            self.telnet(self.hobb, f"story signoff {self.beat.pk}=The Lantern"),
        )
        self.assertIn(
            f"Signed off: The Lantern on beat {self.beat.pk}.",
            self.telnet(self.ysmay, f"story signoff {self.beat.pk}=the lantern"),
        )
        signoff = TreasuredSignoff.objects.get(beat=self.beat)
        self.assertTrue(signoff.active)
        self.assertNotIn(
            "SIGN-OFF NEEDED", self.telnet(self.ysmay, f"story beats {self.episode.pk}")
        )
        # Nobody else can take her sign-off back, not even by its exact name.
        self.assertIn(
            f"No active sign-off for 'The Lantern' on beat {self.beat.pk}.",
            self.telnet(self.hobb, f"story/withdraw signoff {self.beat.pk}=The Lantern"),
        )
        signoff.refresh_from_db()
        self.assertTrue(signoff.active)

        self.assertIn(
            f"Withdrawn: The Lantern on beat {self.beat.pk}.",
            self.telnet(self.ysmay, f"story/withdraw signoff {self.beat.pk}=The Lantern"),
        )
        self.assertIn(needed, self.telnet(self.ysmay, f"story beats {self.episode.pk}"))
        self.assertIn(
            f"No active sign-off for 'The Lantern' on beat {self.beat.pk}.",
            self.telnet(self.ysmay, f"story/withdraw signoff {self.beat.pk}=The Lantern"),
        )

        # With her sign-off in place (this time by its id), running the beat locks
        # the stakes in for her.
        self.telnet(self.ravenna, "scene start The Knock")
        self.telnet(self.ysmay, "say I am here for it.")
        self.assertIn(
            f"Signed off: The Lantern on beat {self.beat.pk}.",
            self.telnet(self.ysmay, f"story signoff {self.beat.pk}={treasure.pk}"),
        )
        run = self.web(self.ravenna, "run_beat", beat_id=self.beat.pk).detail
        self.assertTrue(run.success, run.message)
        activation = run.data["stakes_activation"]
        # Everyone present who is not the GM commits to the run; she is among them.
        self.assertIn(self.ysmay.sheet_data.pk, activation["participant_sheet_ids"])
        self.assertNotIn(self.ravenna.sheet_data.pk, activation["participant_sheet_ids"])
