"""Tests for the lore onboarding seed (#2430)."""

from django.test import TestCase, override_settings

from world.character_creation.models import CGExplanation
from world.codex.models import CodexEntry
from world.seeds.character_creation import (
    CG_EXPLANATION_COPY,
    _seed_cg_explanations,
    seed_onboarding_codex,
)


class TestLoreOnboardingSeed(TestCase):
    """Lore keys and placeholder codex entries are seeded."""

    def test_lore_keys_in_copy_dict(self):
        """The 5 new lore keys are in CG_EXPLANATION_COPY."""
        expected_keys = [
            "origin_lore_intro",
            "heritage_lore_intro",
            "path_lore_durance",
            "gift_lore_intro",
            "roster_lore_intro",
        ]
        for key in expected_keys:
            assert key in CG_EXPLANATION_COPY, f"{key} missing from CG_EXPLANATION_COPY"

    def test_seed_onboarding_codex_creates_featured_entries(self):
        """seed_onboarding_codex creates featured public entries."""
        seed_onboarding_codex()
        featured = CodexEntry.objects.filter(is_featured=True, is_public=True)
        assert featured.count() >= 3
        # All featured entries should have a featured_order
        for entry in featured:
            assert entry.featured_order is not None

    def test_seed_onboarding_codex_is_idempotent(self):
        """Re-running seed_onboarding_codex doesn't duplicate entries."""
        seed_onboarding_codex()
        count_first = CodexEntry.objects.filter(is_featured=True).count()
        seed_onboarding_codex()
        count_second = CodexEntry.objects.filter(is_featured=True).count()
        assert count_first == count_second

    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_lore_keys_seeded_by_seed_cg_explanations(self):
        """character_creation.cgexplanation is content-repo-owned (#2698); the
        "_lore_intro" keys have no authored counterpart today, so
        _seed_cg_explanations only creates them under SEED_SAMPLE_CONTENT."""
        _seed_cg_explanations()
        assert CGExplanation.objects.filter(key="origin_lore_intro").exists()
        assert CGExplanation.objects.filter(key="roster_lore_intro").exists()

    def test_folio_keys_in_copy_dict(self):
        """The Folio chapter keys (#3540) ship with the sample copy, em-dash free."""
        for key in ("arrival_title", "arrival_intro", "arrival_door", "arrival_quiet"):
            assert key in CG_EXPLANATION_COPY, f"{key} missing from CG_EXPLANATION_COPY"
        for key, text in CG_EXPLANATION_COPY.items():
            assert "—" not in text, f"{key} carries an em-dash"
            assert "–" not in text, f"{key} carries an en-dash"

    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_folio_stage_internal_keys_seed_cg_explanations(self):
        """Folio stage-internal copy keys (#3630 Plan B) each seed a non-empty
        CGExplanation row. None of these have a content-repo counterpart yet,
        so sample seeding is forced on for this check (mirrors the
        `*_lore_intro` keys above)."""
        _seed_cg_explanations()
        stage_internal_keys = (
            "gift_tradition_heading",
            "appearance_age_heading",
            "appearance_birthday_heading",
            "appearance_height_heading",
            "appearance_build_heading",
            "appearance_features_heading",
            "appearance_description_heading",
            "appearance_markings_heading",
            "identity_name_heading",
            "identity_concept_heading",
            "identity_quote_heading",
            "identity_worship_heading",
            "finaltouches_personality_heading",
            # #5381: the grid's three groups, its legend, and the two quirk headings.
            "finaltouches_personality_advantages",
            "finaltouches_personality_neutral",
            "finaltouches_personality_disadvantages",
            "finaltouches_personality_legend_advantage",
            "finaltouches_personality_legend_disadvantage",
            "finaltouches_likes_heading",
            "finaltouches_struggles_heading",
            "finaltouches_how_note",
            "finaltouches_enemy_intro",
            "introductions_heading",
            "introductions_intro",
            "officially_dead_heading",
            "officially_dead_intro",
            "first_journal_q1",
            "application_q3",
            "whispers_frame",
        )
        for key in stage_internal_keys:
            explanation = CGExplanation.objects.get(key=key)
            assert explanation.text, f"{key} seeded an empty CGExplanation"

    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_offers_chapter_keys_seed_cg_explanations(self):
        """The CG chapters' own offered-distinctions copy (#3675 Tasks 13-15):
        the Glimpse, Lineage, Appearance and Actor's Sheet headings/chips/closed
        leads, plus gift_schooling_label (TraditionPicker.tsx, predates #3675 but
        was undeclared until the same grep that found these keys caught it),
        none of which have a content-repo counterpart yet. The Gift stage's fifteen
        ``gift_strength_*`` keys (#5231) ride the same list. Fix round 3 adds the
        per-axis Glimpse chip keys and the Review stage's own distinctions
        ledger heading. #5191 replaces the per-axis Glimpse prompt keys with
        lead-in keys and retires "choose one"."""
        _seed_cg_explanations()
        offers_chapter_keys = (
            "glimpse_choose_any",
            # #5292: the Glimpse's paragraph, its three ways, the blackout and its
            # rows in the side panel. `glimpse_offers_heading` is retired with the
            # priced list it headed.
            "glimpse_intro",
            "glimpse_way_now",
            "glimpse_way_none",
            "glimpse_way_later",
            "glimpse_no_memory_line",
            "glimpse_later_line",
            "glimpse_blackout_label",
            "glimpse_blackout_text",
            "glimpse_rail_not_asked",
            "glimpse_rail_no_card",
            "glimpse_rail_held",
            "offers_optional_chip",
            "glimpse_story_label",
            "glimpse_story_hint",
            "glimpse_axis_trigger_chip",
            "glimpse_axis_choosing_chip",
            "glimpse_axis_reflection_chip",
            "glimpse_axis_tone_chip",
            "glimpse_axis_consequence_chip",
            "glimpse_axis_witness_chip",
            "glimpse_axis_trigger_lead_in",
            "glimpse_axis_choosing_lead_in",
            "glimpse_axis_reflection_lead_in",
            "glimpse_axis_tone_lead_in",
            "glimpse_axis_consequence_lead_in",
            "glimpse_axis_witness_lead_in",
            "lineage_bundles_word",
            "lineage_offers_word",
            "lineage_offers_heading",
            "lineage_offers_chip",
            "appearance_offers_heading",
            "appearance_offers_note",
            "finaltouches_enemy_reason_prompt",
            "finaltouches_enemy_reason_chip",
            "finaltouches_enemy_reason_offers_heading",
            "finaltouches_enemy_reason_offers_chip",
            "gift_schooling_label",
            "gift_strength_heading",
            "gift_strength_intro",
            "gift_strength_feeling_question",
            "gift_strength_others_question",
            "gift_strength_outward_question",
            "gift_strength_balance_question",
            "gift_strength_answer_helping",
            "gift_strength_answer_hurting",
            "gift_strength_answer_neither",
            "gift_strength_slider_feeling",
            "gift_strength_slider_others",
            "gift_strength_skipped",
            "gift_strength_aura_all_feeling",
            "gift_strength_aura_mostly_feeling",
            "gift_strength_aura_mostly_others",
            "review_distinctions_heading",
            "offers_sync_error",
            "offers_word_bundled",
            "offers_word_free",
            "offers_word_per_rank",
            "offers_word_spent",
            "offers_word_awards",
            "offers_word_see_more",
            "offers_word_held",
            "offers_chip_distinctions",
            "review_arrival_choice",
            "review_arrival_bundled",
            "review_arrival_carried",
        )
        for key in offers_chapter_keys:
            assert key in CG_EXPLANATION_COPY, f"{key} missing from CG_EXPLANATION_COPY"
            explanation = CGExplanation.objects.get(key=key)
            assert explanation.text, f"{key} seeded an empty CGExplanation"
