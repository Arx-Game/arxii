"""Tests for the base Action class and types."""

from dataclasses import dataclass

from django.test import TestCase, tag

from actions.base import Action
from actions.prerequisites import Prerequisite
from actions.registry import ACTIONS_BY_KEY, get_action, get_actions_for_target_type
from actions.types import ActionContext, ActionResult, TargetType
from evennia_extensions.factories import ObjectDBFactory
from world.checks.exceptions import ModifierConfigError


@dataclass
class AlwaysFailsPrerequisite(Prerequisite):
    reason: str = "Not available"

    def is_met(
        self,
        actor: object,
        target: object = None,
        context: object = None,
    ) -> tuple[bool, str]:
        return False, self.reason


@dataclass
class AlwaysPassesPrerequisite(Prerequisite):
    def is_met(
        self,
        actor: object,
        target: object = None,
        context: object = None,
    ) -> tuple[bool, str]:
        return True, ""


@dataclass
class SimpleTestAction(Action):
    key: str = "test"
    name: str = "Test"
    icon: str = "test"
    category: str = "test"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: object,
        context: ActionContext | None = None,
        **kwargs: object,
    ) -> ActionResult:
        return ActionResult(success=True, message="done")


@dataclass
class GatedTestAction(Action):
    key: str = "gated"
    name: str = "Gated"
    icon: str = "lock"
    category: str = "test"
    target_type: TargetType = TargetType.SINGLE

    def get_prerequisites(self) -> list[Prerequisite]:
        return [AlwaysFailsPrerequisite(reason="You need the key")]

    def execute(
        self,
        actor: object,
        context: ActionContext | None = None,
        **kwargs: object,
    ) -> ActionResult:
        return ActionResult(success=True, message="unlocked")


@dataclass
class MissingRowTestAction(Action):
    key: str = "missing_row"
    name: str = "Missing row"
    icon: str = "test"
    category: str = "test"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: object,
        context: ActionContext | None = None,
        **kwargs: object,
    ) -> ActionResult:
        msg = "The check lane has no level baseline rows."
        raise ModifierConfigError(msg)


class ActionBaseTests(TestCase):
    @tag("regression")
    def test_a_missing_authored_row_is_logged_and_refused_in_the_shared_line(self):
        """Regression for #5350. A level with no row raised out of ``execute()`` as a traceback
        to the player. It is a logged configuration error, and the player reads the shared
        line."""
        actor = ObjectDBFactory(db_key="Alice")

        with self.assertLogs("world.checks.exceptions", level="ERROR"):
            result = MissingRowTestAction().run(actor)

        assert result.success is False
        assert result.message == "That cannot be done now. Staff have not finished setting this up."

    def test_action_run_calls_execute(self):
        action = SimpleTestAction()
        actor = ObjectDBFactory(db_key="Alice")
        result = action.run(actor)
        assert result.success is True
        assert result.message == "done"

    def test_check_availability_passes_when_no_prerequisites(self):
        action = SimpleTestAction()
        actor = ObjectDBFactory(db_key="Alice")
        avail = action.check_availability(actor)
        assert avail.available is True
        assert avail.reasons == []

    def test_check_availability_fails_with_reason(self):
        action = GatedTestAction()
        actor = ObjectDBFactory(db_key="Alice")
        target = ObjectDBFactory(db_key="Door")
        avail = action.check_availability(actor, target=target)
        assert avail.available is False
        assert "You need the key" in avail.reasons

    def test_check_availability_with_multiple_prerequisites(self):
        @dataclass
        class MultiGatedAction(Action):
            key: str = "multi"
            name: str = "Multi"
            icon: str = "lock"
            category: str = "test"
            target_type: TargetType = TargetType.SELF

            def get_prerequisites(self) -> list[Prerequisite]:
                return [
                    AlwaysFailsPrerequisite(reason="Missing A"),
                    AlwaysPassesPrerequisite(),
                    AlwaysFailsPrerequisite(reason="Missing B"),
                ]

            def execute(
                self,
                actor: object,
                context: ActionContext | None = None,
                **kwargs: object,
            ) -> ActionResult:
                return ActionResult(success=True)

        action = MultiGatedAction()
        actor = ObjectDBFactory(db_key="Alice")
        avail = action.check_availability(actor)
        assert avail.available is False
        assert len(avail.reasons) == 2
        assert "Missing A" in avail.reasons
        assert "Missing B" in avail.reasons


class ActionRegistryTests(TestCase):
    def test_get_action_by_key(self):
        action = get_action("look")
        assert action is not None
        assert action.key == "look"

    def test_get_action_returns_none_for_unknown(self):
        assert get_action("nonexistent") is None

    def test_every_registered_action_is_an_instance(self):
        """A class in the list resolves by key (dataclass defaults read as class
        attributes) and then fails at dispatch with an unbound ``run`` (#3779)."""
        from actions.base import Action
        from actions.registry import ACTIONS_BY_KEY

        not_instances = [
            key for key, action in ACTIONS_BY_KEY.items() if not isinstance(action, Action)
        ]
        self.assertEqual(not_instances, [])

    def test_all_expected_actions_registered(self):
        expected_keys = {
            "look",
            "glance",
            "look_at_item",
            "inventory",
            "search",
            "study",
            "study_item",
            "say",
            "ooc",
            "pose",
            "emit",
            "whisper",
            "pemit",
            "mutter",
            "get",
            "drop",
            "give",
            "equip",
            "unequip",
            "edit_room",
            "purchase_building",
            "dig_room",
            "resize_room",
            "remove_room",
            "link_rooms",
            "unlink_rooms",
            "rename_exit",
            "place_room",
            "set_building_style",
            "place_room_fixture",
            "remove_room_fixture",
            "assign_room_tenant",
            "end_room_tenancy",
            "set_primary_home",
            "tag_room_resonance",
            "untag_room_resonance",
            "commission_decoration",
            "start_building_extension",
            "start_building_renovation",
            "start_building_activation",
            "settle_building_arrears",
            "refurbish_building",
            "prepare_building",
            "toggle_ultra_upkeep",
            "project_donate",
            "project_check",
            "project_story",
            "launch_propaganda_campaign",
            "put_in",
            "take_out",
            "steal",
            "set_container_policy",
            "withdraw_coins",
            "deposit_coins",
            "give_coins",
            "propose_trade",
            "accept_trade",
            "stage_trade_item",
            "unstage_trade_item",
            "set_trade_coin",
            "confirm_trade",
            "cancel_trade",
            "apply_outfit",
            "undress",
            "list_outfits",
            "save_outfit",
            "rename_outfit",
            "delete_outfit",
            "add_outfit_slot",
            "remove_outfit_slot",
            "present_outfit",
            "judge_presentation",
            "showcase",
            "reveal",
            "cover",
            "traverse_exit",
            "travel_to",
            "stop_travel",
            "travel_to_person",
            "home",
            "activate_permit",
            "use_item",
            "grant_item",
            "gm_award_distinction",
            "submit_sheet_update",
            "review_sheet_update",
            # #2183 — dramatic-moment suggestion confirm/dismiss (account-authorized GM inbox).
            "confirm_dramatic_moment_suggestion",
            "dismiss_dramatic_moment_suggestion",
            "dismiss_gm_prompt",
            "craft_attach_facet",
            "craft_detach_facet",
            "craft_attach_style",
            "craft_create_item",
            "craft_quote",
            "cut_gem",
            "move_to_position",
            "pass_held_ground",
            "perform_stunt",
            "gm_attach_feature",
            "gm_detach_feature",
            "step_to_square",
            "take_position",
            "take_flight",
            "land",
            "gm_place_in_position",
            "set_the_stage",
            "list_positions",
            "list_staged_positions",
            "list_blueprints",
            "set_situation",
            "place_challenge",
            "start_round",
            "join_round",
            "leave_round",
            "end_round",
            "disarm_trap",
            "list_room_traps",
            "arm_trap",
            "gm_disarm_trap",
            "pass_round",
            "force_resolve_round",
            "set_round_mode",
            "scene_succor",
            "scene_interpose",
            "intimidate",
            "taunt",
            "persuade",
            "deceive",
            "flirt",
            "seduce",
            "blackmail",
            "boon",
            "boon_con",
            "boon_charm",
            "boon_menace",
            "vault_deposit",
            "vault_withdraw",
            "treasury_withdraw",
            "deliver_collection",
            "coerce",
            "mint_accusation",
            "accuse_of_crime",
            "list_refutable_accusations",
            "list_denounceable_frames",
            "list_frame_evidence",
            "list_gossip",
            "seek_gossip",
            "plant_gossip",
            "suppress_gossip",
            "reveal_secret",
            "perform",
            "entrance",
            "challenge",
            "accept",
            "decline",
            "withdraw",
            "yield",
            "acknowledge_risk",
            "duel_status",
            "list_idle_tables",
            "list_canon_reviews",
            "clear_canon_review",
            "request_canon_changes",
            "list_dramatic_moment_suggestions",
            "list_dramatic_moment_types",
            "tag_dramatic_moment",
            "invocation_options",
            "pledge_own",
            "pledge_offers",
            "propose_lethal_duel",
            "restore_sense",
            "settle",
            "resolve_entry_flourish",
            "intimidate_request",
            "taunt_request",
            "persuade_request",
            "deceive_request",
            "flirt_request",
            "seduce_request",
            "perform_request",
            "entrance_request",
            "restore_sense_request",
            "settle_request",
            "feed_request",
            "drain_request",
            "perform_ritual",
            "perform_settling_rite",
            "show_aura",
            "gm_list_kindling",
            "stage_kindle",
            "tavern_game_open",
            "tavern_game_join",
            "tavern_game_roll",
            "tavern_game_leave",
            "imbue_thread",
            "weave_thread",
            "buy_thread_perk",
            "refund_thread_perk",
            "rename_thread_perk",
            "show_thread_perk",
            "endorse_pose",
            "answer_pose_proposal",
            "decline_pose_proposal",
            "list_endorseable_poses",
            "withdraw_pose_endorsement",
            "endorse_scene_entry",
            "endorse_style_presentation",
            "cast_technique",
            "cast_list",
            "combat_status",
            "combat_combos",
            "demand_ransom",
            "comfort",
            "list_acts",
            "combat_flee",
            "combat_cover",
            "combat_interpose",
            "combat_succor",
            "combat_charge",
            "combat_strike",
            "combat_strike_thing",
            "combat_await_opening",
            "combat_joust",
            "combat_use",
            "combat_engage",
            "combat_disengage",
            "combat_dig_deep",
            "combat_demoralize",
            "combat_parley",
            "combat_mark",
            "combat_dodge",
            "dodge_settings",
            "combat_pull",
            "standoff_read",
            "standoff_press",
            "standoff_terms",
            "standoff_fight",
            "standoff_share_angle",
            "standoff_profile",
            "gm_standoff_confirm",
            "gm_standoff_hold",
            "gm_standoff_override",
            "gm_standoff_morale",
            "gm_standoff_shake",
            "gm_standoff_steady",
            "gm_dashboard",
            "gm_find_checks",
            "list_gm_prompts",
            "send_gm_prompt_defaults",
            "gm_open_standoff",
            "combat_ready",
            "combat_combo",
            "combat_revert",
            "combat_join",
            "combat_leave",
            "start_scene",
            "finish_scene",
            "grant_scene_gm",
            "mark_decisive_check",
            "truncate_precapture",
            "add_encounter_participant",
            "add_opponent",
            "spawn_creature",
            "remove_opponent",
            "begin_encounter_round",
            "create_encounter",
            "end_encounter",
            "pause_encounter",
            "update_encounter_settings",
            "set_encounter_stakes",
            "set_encounter_risk",
            "set_encounter_pace",
            "set_encounter_timer",
            "set_encounter_curve",
            "preview_opponent_defaults",
            "gm_trigger_dramatic_beat",
            "stage_prop",
            "stage_property",
            "stage_substance",
            "stage_substance_absent",
            "gm_list_substances",
            "conjure_substance",
            "list_conjure_offers",
            "remove_encounter_participant",
            "resolve_encounter_round",
            "set_active_persona",
            "edit_details_box",
            "sneak",
            "unsneak",
            "reveal_to",
            "join_place",
            "leave_place",
            "shift_form",
            "revert_form",
            "list_alternate_selves",
            "set_social_consent_preference",
            "set_social_consent_category_rule",
            "add_social_consent_whitelist",
            "remove_social_consent_whitelist",
            "add_social_consent_blacklist",
            "remove_social_consent_blacklist",
            "allow_social_actions",
            "block_social_actions",
            "show_social_consent",
            "show_consent_modes",
            "resolve_alteration",
            "list_pending_alterations",
            "set_scar_look",
            "rest",
            "spread_tale",
            "save_deed_story",
            "complete_story",
            "resolve_episode",
            "promote_episode",
            "mark_beat",
            "declare_stakes",
            "manage_training",
            "answer_mentoring",
            "purchase_unlock",
            "toggle_interaction_favorite",
            "toggle_interaction_reaction",
            "react_to_window",
            "npc_start",
            "npc_resolve",
            "npc_end",
            "org_invite",
            "org_apply",
            "org_join",
            "org_leave",
            "org_promote",
            "org_demote",
            "org_expel",
            "issue_proclamation",
            "declare_standing",
            "org_appeal_lodge",
            "org_appeal_signon",
            "org_appeal_resolve",
            "org_appeal_withdraw",
            "treat_condition",
            "break_free",
            "take_breath",
            "rally",
            "declare_label",
            "shift_label",
            "end_label",
            "advance_label_awareness",
            "set_tie_allocation",
            "advance_relationship_tier",
            "set_tie_summary",
            "relationship_bump",
            "create_journal_entry",
            "respond_to_journal",
            "edit_journal_entry",
            "set_journal_disposition",
            "set_retort_consent",
            "set_character_goals",
            "log_goal_progress",
            "complete_goal",
            "create_quirk",
            "update_quirk",
            "delete_quirk",
            "annotate_tagged_check",
            "claim_kudos",
            "nominate",
            "withdraw_nomination",
            "claim_random_scene",
            "reroll_random_scene",
            "set_path_intent",
            "clear_path_intent",
            "select_path",
            "kudos_balance",
            "list_nominations",
            "list_random_scene_targets",
            "durance_status",
            "convene_durance",
            "author_technique",
            "train_technique",
            "set_language",
            "train_language",
            "set_mood",
            "engage_covenant_membership",
            "disengage_covenant_membership",
            "leave_covenant",
            "list_covenant_memberships",
            "kick_covenant_member",
            "assign_covenant_rank",
            "transfer_covenant_top_rank",
            "stand_down_battle_covenant",
            "deposit_covenant_funds",
            "withdraw_covenant_funds",
            "event_create",
            "event_schedule",
            "event_start",
            "event_complete",
            "event_cancel",
            "event_invite",
            "respond_invitation",
            "event_cater",
            "event_invest_grandeur",
            "list_events",
            "show_event",
            "sanctum_install",
            "sanctum_homecoming",
            "sanctum_purging",
            "sanctum_weave",
            "sanctum_dissolve",
            "sanctum_absorb",
            "sanctum_sever",
            "begin_battle_round",
            "resolve_battle_round",
            "conclude_battle",
            "declare_battle_action",
            "challenge_champion_duel",
            "open_place_encounter",
            "join_place_encounter",
            "bind_motif_style",
            "unbind_motif_style",
            "list_motif_styles",
            "bind_motif_facet",
            "unbind_motif_facet",
            "start_room_feature_project",
            "repair_lab_station",
            "start_defense_installation",
            "fund_room_ward",
            "start_lab_station_project",
            "upgrade_lab_station_project",
            "upgrade_defense_installation",
            "show_lab_station",
            "show_defenses",
            "start_structure_repair",
            "market_buy_stock",
            "market_sell_fence",
            "sell_materials",
            "start_gang_turf",
            "call_crown_vote",
            "cast_crown_vote",
            "show_crown",
            "consider",
            "gm_apply_shade",
            "market_buy_ware",
            "market_list_ware",
            "market_finish_ware",
            "market_set_service_offer",
            "market_service_craft",
            "commission_ship",
            "upgrade_ship",
            "repair_ship",
            "ship_status",
            "bind_companion",
            "companion_fight",
            "deploy_companion",
            "release_companion",
            "order_companion",
            "order_companion_attack",
            "order_companion_hold",
            "order_companion_defend",
            "list_companions",
            "mount_companion",
            "dismount_companion",
            "promote_summon",
            "companion_emote",
            "charm_asset",
            "send_away",
            "lock_exit",
            "unlock_exit",
            "pick_lock",
            "break_exit",
            "open_window",
            "close_window",
            # #2116 — gift/technique/thread-weaving acquisition surface.
            "purchase_gift_unlock",
            "learning_hub",
            "list_functionaries",
            "place_functionary",
            "remove_functionary",
            "gemit",
            "gemit_societies",
            "gemit_organizations",
            "list_gm_tables",
            "create_gm_table",
            "list_gm_table_members",
            "invite_to_gm_table",
            "remove_from_gm_table",
            "archive_gm_table",
            "transfer_gm_table",
            "gm_trust_show",
            "gm_trust_evidence",
            "gm_trust_promote",
            "list_goals",
            "add_goal",
            "change_goal",
            "drop_goal",
            "make_goal_private",
            "make_goal_rumor",
            "make_goal_well_known",
            "list_goal_record",
            "accept_technique_offer",
            "accept_thread_weaving_offer",
            # #2119 — player-GM recruitment loop: GroupStoryRequest lifecycle.
            "request_gm_for_covenant",
            "claim_group_story_request",
            "withdraw_group_story_request",
            # #3425 — session prep on story beats: opponent/staging lines + Run Beat.
            "run_beat",
            "gm_list_runnable_beats",
            # #3567 - scene clocks: the GM advance-clock gesture.
            "advance_clock",
            # #2118 — GM adjudication toolkit: catalog check invocation, awards, conditions.
            "gm_invoke_check",
            "gm_award_progression",
            "gm_apply_condition",
            # #3431 — GM web parity: condition removal + the read seam that feeds its picker.
            "gm_remove_condition",
            "gm_list_conditions",
            # #3071 — consent-prompted GM summon: invite + target-side accept/decline.
            "summon_player",
            "accept_gm_summon",
            "decline_gm_summon",
            # #2127 — GM scenario catalog: situation find/browse + suggestion inbox.
            "gm_find_situation",
            "gm_submit_catalog_suggestion",
            # #3426 — GM story-NPC on-ramp: mint a Story NPC tenure-bound to the GM's account.
            "mint_story_npc",
            # #4418: lending a major NPC to a Guide; asking to borrow one.
            "offer_npc",
            "answer_npc_loan",
            "take_back_npc",
            "request_npc_borrow",
            "voice_crowd",
            "describe_crowd",
            "place_npc_in_scene",
            # #3295 — scene check invocation: player self-checks, GM calls, proposals.
            "scene_self_check",
            "call_for_check",
            "answer_check_call",
            "decline_check_call",
            "propose_check_type",
            # #2010 — GM battle staging: JUNIOR-gated catalog-pick-to-live-Battle actions.
            "create_battle",
            "stage_battle_map",
            "spawn_battle_units",
            "enlist_battle_participant",
            "browse_battle_catalog",
            "collect_food",
            # #2846 — hazard-prompt responses (sunlight AFK guard).
            "hazard_endure",
            "hazard_retreat",
            # #2853 — appetite feeding.
            "feed",
            "drain",
            # #2239 — in-play domain management + office delegation.
            "add_domain_holding",
            "start_domain_improvement",
            "appoint_domain_office",
            "vacate_domain_office",
            "list_domains",
            "show_domain_offices",
            "show_domain_stature",
            # #696 gap 5 - garrison assignment.
            "assign_garrison",
            "relieve_garrison",
            # #696 gap 6 - steward material grants + the house-set asking price.
            "grant_materials",
            "set_asking_price",
            # #696 gap 3 - earned area elevation.
            "declare_elevation",
            # #2222 — portal anchor install/dissolve.
            "portal_anchor_install",
            "portal_anchor_dissolve",
            # #2179 — vault access-list management.
            "vault_access_add",
            "vault_access_remove",
            "vault_access_list",
            # #2178 — NPC guard assignment.
            "assign_guard",
            "unassign_guard",
            "list_guard_assignments",
            # #2989 — servant/doorman assignment + pampering ambience + expulsion.
            "assign_servant",
            "unassign_servant",
            "list_servant_assignments",
            "assign_doorman",
            "unassign_doorman",
            "list_doorman_assignments",
            "servant_prepare_meal",
            "servant_prepare_bath",
            "expel_character",
            "lift_expulsion_bar",
            # #2820 — org tasking + spy networks.
            "list_org_tasks",
            "issue_org_task",
            "assign_task_agent",
            "accept_org_task",
            "post_listener",
            "collect_harvest",
            "suppress_listener",
            "flip_listener",
            "plant_red_herring",
            "detect_listeners",
            "clear_room_listeners",
            # #2287 — death & unconsciousness core slice.
            "wake",
            "carry_body",
            "set_down_body",
            "retire",
            "death_kudos",
            # #2289 — ceremonies.
            "worship_rite",
            "shrine_found",
            "shrine_dissolve",
            "temple_dedicate",
            "temple_revoke",
            "pray",
            "vision_send",
            # #4333 slice 2 — pledges and sacrifices.
            "pledge_take",
            "pledge_close",
            "sacrifice",
            # #4341 — renouncing a pact with a being.
            "pact_renounce",
            "manifest_set",
            # #4333 slice 4 — a stewarded being's table GM answers a closed pledge.
            "gm_being_answer",
            # #4530 — keeping an item as a keepsake, and letting go.
            "keepsake_declare",
            "keepsake_release",
            "ceremony_open",
            "ceremony_offering",
            "ceremony_speech",
            "ceremony_finish",
            "ceremony_abandon",
            "ceremony_show",
            "ceremony_funeral",
            "ceremony_blessing",
            "ceremony_sermon",
            "ceremony_wedding",
            "ceremony_coronation",
            "ceremony_conversion",
            "ceremony_rite",
            "seance_offer_respond",
            # #2361 — post-CG worship conversion.
            "conversion_offer_respond",
            # #2358 — wedding consent + divorce.
            "wedding_consent_respond",
            "initiate_divorce",
            # #1985 — estates.
            "will_reading",
            # #1855 — overworld travel / voyages.
            "start_voyage",
            "advance_voyage_leg",
            "complete_voyage",
            "abandon_voyage",
            # #2352 — voyage party formation.
            "invite_to_voyage",
            "respond_voyage_invite",
            "depart_voyage",
            # #2295 — voluntary asset sharing: introduce an owned asset to an ally.
            "introduce_asset",
            # #1825 — accusation counter-play: evidence moves, the one-move smear,
            # and the consentless defense.
            "gather_evidence",
            "dispose_evidence",
            "smear_accusation",
            "refute_accusation",
            "denounce_framer",
            "start_investigation",
            "start_frame_job",
            "produce_case_evidence",
            "examine_evidence",
            "list_evidence",
            "list_case_evidence",
            "block",
            "lift_block",
            "share_block",
            "mute",
            "lift_mute",
            "list_blocks",
            "add_friend",
            "remove_friend",
            "list_friends",
            "tether_burden",
            "tether_bear",
            "tether_dissolve",
            "sineater_pleas",
            "brace_stage_advance",
            "rescue_sinner",
            # #2219 — inter-domain food transfer.
            "transfer_food",
            # #2290 — dream realm.
            "sleep",
            "descend",
            "ascend",
            "dreamwalk",
            # #2356 — speaker queue: room-scoped turn-order utility.
            "open_speaker_queue",
            "close_speaker_queue",
            "join_speaker_queue",
            "leave_speaker_queue",
            "advance_speaker_queue",
            "skip_speaker",
            "show_speaker_queue",
            "list_pending_selections",
            "select_option",
            "tidings",
            "local_tidings",
            "list_grievances",
            "register_grievance",
            # #2449 — staff world-builder canvas.
            "create_area",
            "edit_area",
            "staff_dig_room",
            "staff_edit_room",
            "staff_link_rooms",
            "staff_unlink_rooms",
            "staff_rename_exit",
            "staff_add_ambient_condition",
            "staff_add_ambient_emit",
            "staff_add_ambient_line",
            "staff_add_place",
            "staff_assign_functionary",
            "staff_batch_dig",
            "staff_duplicate_room",
            "staff_edit_place",
            "staff_install_room_feature",
            "staff_move_room",
            "staff_place_room",
            "staff_publish_room",
            "staff_remove_ambient_condition",
            "staff_remove_ambient_emit",
            "staff_remove_ambient_line",
            "staff_remove_area",
            "staff_remove_functionary",
            "staff_remove_place",
            "staff_remove_room",
            "staff_remove_room_desc_variant",
            "staff_remove_room_feature",
            "staff_set_exit_detail",
            "staff_set_room_blueprint",
            "staff_set_room_desc_variant",
            "staff_set_room_stat",
            "staff_set_starting_room",
            "staff_set_travel_hub",
            "promote_room",
            "promote_area",
            # #2451 — staff clue placement.
            # #3432 — SENIOR-GM/staff clue authoring (mints the Clue row itself).
            "author_clue",
            "staff_place_clue",
            "staff_remove_clue",
            "staff_place_clue_trigger",
            "staff_remove_clue_trigger",
            "staff_place_portal_anchor",
            "staff_remove_portal_anchor",
            # #3983 — Almanach de Catenys: staff house builder.
            "atlas_create_region_map",
            "atlas_carve_footprint",
            "atlas_clear_footprint",
            "atlas_restore_footprint",
            "atlas_move_seat",
            "atlas_paint_terrain",
            "atlas_paint_river",
            "atlas_reset_rivers",
            "almanach_plant_rung",
            "almanach_batch_unclaimed",
            "almanach_name_rung",
            "almanach_assign_holder",
            "almanach_site_holding",
            "almanach_rename_holding",
            "almanach_set_capacity",
            "almanach_open_regional_event",
            "almanach_close_regional_event",
            "almanach_remove_holding",
            "almanach_delete_rung",
            "almanach_move_rung",
            "almanach_vacate_holder",
            "almanach_charter_fief",
            "almanach_uncharter_fief",
            "almanach_record_claim",
            "almanach_withdraw_claim",
            "almanach_lay_out",
            "almanach_set_station",
            "almanach_set_pledged_liege",
            "almanach_edit_house",
            "almanach_swear",
            "almanach_describe_demesne",
            "almanach_add_holding",
            "almanach_plan_estate",
            "almanach_edit_kin",
            "almanach_publish",
            # #4239 — every family, every person.
            "almanach_create_family",
            "almanach_found_organization",
            "almanach_create_kin",
            "almanach_link_kin",
            "almanach_correct_kin",
            "almanach_set_status",
            "almanach_promote_kin",
            "almanach_set_appable",
            "almanach_attach_sheet",
            "almanach_set_holder",
            "almanach_claim_ward",
            "almanach_add_gang",
            "almanach_open_crew_slot",
            "almanach_edit_person",
            # #2450 — GM story builder.
            "create_story_area",
            "edit_story_area",
            "remove_story_area",
            "story_dig_room",
            "story_edit_room",
            "story_link_rooms",
            "story_unlink_rooms",
            "story_place_room",
            "story_remove_room",
            "grant_story_room",
            "revoke_story_room",
            "join_story_room",
            "leave_story_room",
            "spin_up_scene_room",
            "close_scene_room",
            # #3286 — player-postable bulletin boards.
            "post_to_board",
            "edit_board_post",
            "remove_board_post",
            "list_board",
            "battle_status",
            "list_place_encounters",
            "read_board_post",
            # #3289 — IC missives.
            "send_missive",
            "reply_missive",
            "read_missive",
            "accept_missive",
            "refuse_missive",
            # #3299 - player channels.
            "post_to_channel",
            "join_channel",
            "leave_channel",
            "set_channel_mute",
            "set_channel_identity",
            "delete_channel_message",
            "ban_channel_author",
            # #5177 - Sineating pleas and rituals.
            "entreat_sineating",
            "perform_sineating",
            "decline_sineating",
            # #5125 - harvesting Primum from a lair or a slain creature.
            "harvest_primum",
            # #5280 - a partner's answer to an anima ritual that reached for them.
            "endorse_anima_ritual",
            # #5280 - paying to change the picks of an anima ritual.
            "attune_anima_ritual",
            # #5347 - the bearer accepting or declining a vow nudge held for consent.
            "answer_condition_consent",
            "accept_nudge",
            "decline_nudge",
            "list_nudges",
            "offer_treatment",
            "show_wounds",
            # kindled resonances listing
            "show_kindled_resonances",
            # research leads listing
            "list_research_leads",
            # manifest choices listing
            "list_manifest_choices",
            "list_places",
            # keepsakes listing
            "keepsake_list",
            "toggle_afk",
            "toggle_appear_offline",
            "appear_online",
            "list_primum_offers",
            # hire status and summons
            "npc_status",
            "npc_summons_accept",
            "npc_summons_decline",
            "list_personas",
            "create_persona",
            "create_mask",
            "persona_profile",
            # journals
            "set_journal_entry_disposition",
            "list_journal_entries",
            # journal reflection
            "reflect_in_journal",
            "org_appeal_list",
            "favor_member",
            "disfavor_member",
            # market browse
            "market_browse",
            "list_pacts",
            # resonance listings
            # the verbs of quirk, like and struggle
            "list_quirk",
            "add_quirk",
            "set_quirk",
            "drop_quirk",
            "active_quirk",
            "inactive_quirk",
            "hide_quirk",
            "private_quirk",
            "rumor_quirk",
            "wellknown_quirk",
            "record_quirk",
            "list_like",
            "add_like",
            "set_like",
            "drop_like",
            "active_like",
            "inactive_like",
            "hide_like",
            "private_like",
            "rumor_like",
            "wellknown_like",
            "record_like",
            "list_struggle",
            "add_struggle",
            "set_struggle",
            "drop_struggle",
            "active_struggle",
            "inactive_struggle",
            "hide_struggle",
            "private_struggle",
            "rumor_struggle",
            "wellknown_struggle",
            "record_struggle",
            # the verbs of relationship
            "declare_tie",
            "shift_tie",
            "end_tie",
            "reveal_tie",
            "set_tie_ap",
            "advance_tie",
            "set_tie_note",
            "bump_tie_plus",
            "bump_tie_minus",
            "list_ties",
            "show_tie",
            # the verbs of sanctum
            "list_sanctums",
            "sanctum_install_here",
            "sanctum_homecoming_here",
            "sanctum_purging_here",
            "sanctum_weave_here",
            "sanctum_dissolve_here",
            "sanctum_absorb_here",
            "sanctum_sever_here",
            # the verbs of scene
            "succor_ally",
            "interpose_for_ally",
            "set_scene_round",
            "grant_scene_gm_named",
            "list_precaptured",
            "drop_precaptured",
            "mark_decisive_beat",
            "cancel_decisive",
            "decisive_status",
            "scene_status",
            # the verbs of check
            "list_catalog_checks",
            "roll_catalog_check",
            "propose_catalog_check",
            "answer_call",
            "decline_call",
            "call_catalog_check",
            # the verbs of ritual
            "ask_anima_partner",
            "attune_ritual_picks",
            "endorse_waiting_ritual",
            "withhold_waiting_ritual",
            "perform_named_ritual",
            "list_ritual_sessions",
            "draft_ritual_session",
            "join_ritual_session",
            "decline_ritual_session",
            "fire_ritual_session",
            "cancel_ritual_session",
            # react verbs
            "favorite_pose",
            "emoji_pose",
            "react_entrance",
            "react_kudos",
            "react_spread_assist",
            "react_witness",
            "list_reaction_windows",
            # project status and campaign scales
            "project_status",
            "list_campaign_scales",
            # training, mentoring and unlock verbs
            "add_skill_training",
            "add_specialization_training",
            "update_training",
            "remove_training",
            "list_training",
            "list_mentoring_requests",
            "accept_mentoring",
            "decline_mentoring",
            "stop_mentoring",
            "list_unlocks",
            "purchase_class_unlock",
            "purchase_thread_unlock",
            "purchase_skill_breakthrough",
            "purchase_language_breakthrough",
            "list_resonances",
            "list_reflectables",
            "resonance_history",
            "propose_org_pact",
            "ratify_org_pact",
            "dissolve_org_pact",
            "propose_betrothal",
            "break_betrothal",
            # room verbs
            "set_room_listing",
            "drop_room",
            "assign_room_key",
            "assign_room_trustee",
            "evict_from_room",
            "room_map",
            # room verbs
            "rename_room",
            "describe_room",
            "list_missives",
            # the Sphinx's verdict
            "sphinx_verdict",
            # technique meter listing
            "list_technique_meters",
            # tavern game listing
            "tavern_game_show",
            # turf listing
            "list_turf",
            # story room listing
            "list_story_room_grants",
            # thread perks
            "list_threads",
            "thread_perk_listing",
            # standoff
            "standoff_summary",
            "standoff_profile_show",
            "standoff_opt_in",
            "standoff_opt_out",
            "standoff_cause",
            "standoff_drive",
            "standoff_drop_drive",
            # who, where, time and the weather echo
            "who",
            "where",
            "time",
            "squelch_weather",
            "unsquelch_weather",
            # vault status, the voyage words and listing
            "vault_status",
            "accept_voyage_invite",
            "decline_voyage_invite",
            "set_voyage_method",
            "voyage_status",
        }
        assert set(ACTIONS_BY_KEY.keys()) == expected_keys

    def test_get_actions_for_target_type(self):
        self_actions = get_actions_for_target_type(TargetType.SELF)
        self_keys = {a.key for a in self_actions}
        assert "inventory" in self_keys
        assert "home" in self_keys

    def test_single_target_actions(self):
        single_actions = get_actions_for_target_type(TargetType.SINGLE)
        single_keys = {a.key for a in single_actions}
        assert "look" in single_keys
        assert "get" in single_keys
        assert "whisper" in single_keys
