"""Idempotent CG-world content seeder (#1333).

Promotes the character-creation "world" content currently living ad-hoc in
``FinalizationTestMixin._setup_finalization_base`` into shared, production-callable
seed rows — the content a fresh DB needs to actually run ``finalize_character``.
Create-if-missing; never overwrites; never deletes (the #651 invariant).

Child of #651 / epic #1220 (Phase A). Registered in ``CLUSTER_SEEDERS`` after
``magic`` because ``finalize_character`` picks catalog ``Gift``/``Technique`` +
``Resonance``/``TechniqueStyle`` rows at finalize time (#2426), and
``seed_beginning_traditions`` (below) links every seeded ``Beginnings`` to the
Unbound ``Tradition`` — NOT because ``Beginnings`` FKs into magic (it FKs
``starting_area`` -> ``Realm`` and an M2M ``allowed_species`` -> ``Species``).
Since #2474 those catalog rows are lore-repo content loaded by
``load_world_content`` before any cluster seeder runs (ADR-0142), not
magic-cluster-seeded.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import logging
from typing import TYPE_CHECKING

from django.conf import settings

from world.character_creation.constants import (
    ALTER_EGO_HEADING,
    ALTER_EGO_INTRO,
    APPLICATION_FRAME,
    APPLICATION_QUESTIONS,
    APPLICATION_TITLE,
    CG_MODIFIER_CATEGORY,
    FALLBACK_STARTING_ROOM_FIXTURE_KEY,
    FALLBACK_STARTING_ROOM_KEY,
    FALLBACK_STARTING_ROOM_TYPECLASS,
    FINAL_TOUCHES_ASPECT_HELP,
    FINAL_TOUCHES_ASPECT_PROMPT,
    FINAL_TOUCHES_ASPECT_UNKNOWN,
    FINAL_TOUCHES_CARDS_HEADING,
    FINAL_TOUCHES_CARDS_INTRO,
    FINAL_TOUCHES_CRIME_BLANK,
    FINAL_TOUCHES_CRIME_HELP,
    FINAL_TOUCHES_CRIME_LINE_LABEL,
    FINAL_TOUCHES_CRIME_PROMPT,
    FINAL_TOUCHES_ORGANIZATION_HELP,
    FINAL_TOUCHES_ORGANIZATION_NONE,
    FINAL_TOUCHES_ORGANIZATION_PROMPT,
    FINAL_TOUCHES_PRESTIGE_HELP,
    FINAL_TOUCHES_PRESTIGE_PROMPT,
    FINAL_TOUCHES_TIE_HELP,
    FINAL_TOUCHES_TIE_MEMBERSHIP,
    FINAL_TOUCHES_TIE_NONE,
    FINAL_TOUCHES_TIE_PROMPT,
    FINAL_TOUCHES_TIE_RENOWN,
    FIRST_JOURNAL_FRAME,
    FIRST_JOURNAL_INSTITUTION,
    FIRST_JOURNAL_QUESTIONS,
    INTRODUCTIONS_INTRO,
    MAGIC_TRAINING_POINTS_TARGET,
    OFFICIALLY_DEAD_HEADING,
    OFFICIALLY_DEAD_INTRO,
    STARTING_TECHNIQUE_PICKS_TARGET,
    UNBOUND_TRADITION_NAME,
    WHISPERS_FRAME,
    WHISPERS_TITLE,
)
from world.character_creation.models import Beginnings, StartingArea
from world.character_sheets.models import Gender, Heritage, Pronouns
from world.classes.models import Path, PathStage
from world.forms.models import (
    Build,
    FormTrait,
    FormTraitOption,
    HeightBand,
    SpeciesFormTrait,
    TraitType as FormTraitType,
)
from world.forms.swatches import default_swatch
from world.magic.constants import ParticipationRule, RitualExecutionKind
from world.magic.models import Ritual
from world.missions.constants import (
    ArcScope,
    ConflictMode,
    MissionVisibility,
    OptionKind,
    OptionSource,
    RewardGroupRule,
)
from world.missions.models import (
    MissionCategory,
    MissionNode,
    MissionOption,
    MissionOptionRoute,
    MissionTemplate,
)
from world.realms.models import Realm
from world.roster.constants import COMMONER_KIND_NAME
from world.roster.models.families import Family
from world.roster.seeds import ensure_family_kinds, ensure_rosters
from world.species.models import Species
from world.tarot.constants import ArcanaType
from world.tarot.models import TarotCard
from world.traits.models import Trait, TraitType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.distinctions.models import Distinction
    from world.societies.models import Organization

logger = logging.getLogger(__name__)

# Reserved slug for the AUTHORED Area that houses the canonical fallback
# starting room (#2448) — a room with no area is silently unexportable
# (export_grid_bundles only visits rooms via AUTHORED areas), so the fallback
# room must live somewhere AUTHORED too. Never assigned a realm here — this
# helper must stay callable independent of cluster order.
RESERVED_FALLBACK_AREA_SLUG = "arx"

# Shared description for magic-tied distinction seeds.
_MAGIC_DISTINCTION_DESCRIPTION = (
    "Distinctions tied to a character's magical tradition, practice, or gifts."
)

# The canonical 12 stat names. Mirrors the set FinalizationTestMixin uses; kept
# here as the single seed-time source (factories-as-seed-data). The test mixin's
# DEFAULT_STATS dict carries per-stat starting *values* for a different purpose
# and is left where it is.
DEFAULT_STAT_NAMES: tuple[str, ...] = (
    "strength",
    "agility",
    "stamina",
    "charm",
    "presence",
    "composure",
    "intellect",
    "wits",
    "stability",
    "luck",
    "perception",
    "willpower",
)

# Explanatory copy for every character-creation stage's heading/intro (#2162), keyed
# to match the frontend's `copy?.<key>` lookups in
# frontend/src/character-creation/components/*Stage.tsx. Staff can edit any row
# in the admin afterward without a migration; this dict only supplies the
# fresh-deploy default so a new DB never ships blank stages.
#
# `character_creation.cgexplanation` rows are content-repo-owned (#2698): this
# dict is the dev sample only, looked up via `authored_or_sample` and skipped
# once a staff/content-repo row with the same key exists. A copy fix made here
# (e.g. the em-dash rewrite below, #3540) reaches production only when Apostate
# edits the corresponding row in the admin or the content repo.
CG_EXPLANATION_COPY: dict[str, str] = {
    "origin_heading": "Where does the story begin?",
    # The Folio Origin chapter (#3540 Decision 8) deliberately renders only
    # origin_heading; this row is kept authored content for other surfaces
    # (e.g. telnet, an admin preview) that still want an intro paragraph.
    "origin_intro": (
        "Where does your story begin? Your starting realm shapes who your character "
        "already knows, what they take for granted, and which conflicts will find "
        "them first."
    ),
    "heritage_heading": "Your Heritage",
    "heritage_intro": (
        "Beginnings, species, and gender decide what your character is, and what "
        "the world assumes about them before they say a word."
    ),
    "heritage_beginnings_heading": "Your Beginnings",
    "heritage_beginnings_desc": (
        "Your beginnings set the household and circumstances your character was "
        "raised in, and which species and families are open to you."
    ),
    "heritage_species_heading": "Choose Your Species",
    "heritage_species_desc": (
        "Species carries its own stat leanings and how other characters read your "
        "character on sight; pick the one whose instincts suit your concept."
    ),
    "heritage_gender_heading": "Gender",
    # No longer rendered by the Lineage step (#3617): the orphan-or-noble menu these
    # two describe is gone, and the step reads upbringing_heading/_intro below. Kept
    # as authored content for other surfaces, and because retargeting a key would
    # leave production showing its old staff-edited row against the new step.
    "lineage_heading": "Family & Lineage",
    "lineage_intro": (
        "Claim a family within your starting area, go an orphan, or step forward as "
        "someone whose origins are still unknown. Family ties bring kin, "
        "obligations, and a name people already have opinions about."
    ),
    "upbringing_heading": "Your Upbringing",
    "upbringing_intro": (
        "Choose how you were raised within your beginning, answer what it asks of you, "
        "and settle your family: name your own, claim one, or carry none."
    ),
    # Lineage questions by kind (#3660): hints shown under a group/person prompt.
    "origin_group_hint": "The group is real and staff wrote it. What you were to it is yours.",
    "origin_person_hint": "Someone of your own, below the group's leaders.",
    "origin_same_group_hint": "About the group you chose above.",
    "origin_derived_group_missing": "No group was found for your family yet. Tell staff.",
    # Lineage's own offered distinctions (#3675 Task 14): a chosen answer's
    # bundled/priced offers, and the route's closed-distinctions note.
    "lineage_bundles_word": "bundles",
    "lineage_offers_word": "offers",
    "lineage_offers_heading": "What it left you with",
    "lineage_offers_chip": "offered by your answer",
    "family_path_heading": "Your Family",
    "family_template_heading": "Your Household",
    "vacancy_heading": "Your Place in the Family",
    "service_heading": "Service",
    "served_house_heading": "Whom Your Family Served",
    "distinctions_heading": "Your Distinctions",
    "distinctions_intro": (
        "Distinctions are the advantages and disadvantages that make your character "
        "specific: a sharp mind, a bad leg, a secret debt. Spend your points "
        "deliberately; disadvantages give points back but shape play."
    ),
    "attributes_heading": "Attribute Scores",
    "attributes_intro": (
        "Allocate your twelve core statistics across the physical, social, mental, "
        "and meta categories. These numbers back every roll your character makes, "
        "so weight them toward how you want to play."
    ),
    "path_heading": "Choose Your Path",
    "path_intro": (
        "Your path is the road your character walks toward greatness, a "
        "narrative class shaping the skills, techniques, and story beats "
        "available as they grow."
    ),
    "path_skills_heading": "Starting Skills",
    "path_skills_desc": (
        "Spend your skill points across the specializations your path opens up; "
        "these are the trained competencies your character can already call on."
    ),
    "magic_heading": "Magic & Gifts",
    "anima_check_heading": "Anima Check",
    "anima_check_intro": (
        "Every cast rolls a check built from a stat and a skill you choose now. "
        "This is purely mechanical: how your magic looks and feels in a scene is "
        "always yours to describe."
    ),
    "identity_heading": "Name & Identity",
    "identity_intro": (
        "Give your character a name, a guiding concept, and the words and history "
        "that make them feel real before anyone else meets them."
    ),
    "appearance_heading": "Appearance & Build",
    "appearance_intro": (
        "Set your character's age, build, and physical traits, then write the "
        "description other players will see when they look at your character."
    ),
    "finaltouches_heading": "Actor's Sheet",
    "finaltouches_intro": "Questions for the character, to flesh out their motivations.",
    "review_heading": "Review and Submit",
    "review_intro": (
        "Read through everything you have chosen and written. You can go back "
        "to any stage and change it. When you are ready, submit the character "
        "for staff review."
    ),
    # No longer rendered by the Review page (#3540 OOC sweep, ruling 2026-09-04):
    # kept as authored content for other surfaces (e.g. telnet, an admin preview).
    "review_epigraph": ("One stands before us in Durance, speak thy name and testament."),
    # No longer rendered anywhere (#3540 OOC sweep); kept as authored content.
    "review_testament_heading": "The Testament",
    "review_glimpse_label": "What your character would speak of themselves",
    "review_record_heading": "Summary",
    # The Review stage's own distinction ledger (#3675 fix round 3): every
    # entry the draft carries into the character, off the same offers system
    # every other chapter reads.
    "review_distinctions_heading": "What you carry",
    # The record ledger's own arrival word per entry (#3675 final fix F5):
    # a CHOICE pick wins the label over a bundled/carried one on an entry
    # with more than one contributing offer (`arrivalWord`, ReviewStage.tsx).
    "review_arrival_choice": "choice",
    "review_arrival_bundled": "bundled",
    "review_arrival_carried": "carried",
    "review_banner_submitted": "Your character has been submitted for review.",
    "review_approved_enter_world": "Enter the World",
    "origin_lore_intro": (
        "You are one of the Gifted, those who carry magic in their blood "
        "and stand bound to the Durance, the arc of trials that shapes every "
        "Gifted life. The world you enter is one of the Shroud's making: a "
        "thinning veil between what is and what should not be. The words you "
        "choose for your character now are the beginning of their testament: "
        "the oration they will one day speak at their Durance."
    ),
    "heritage_lore_intro": (
        "What your character is born as shapes how the world reads them. "
        "The Gifted are not one people; they are human, Sleeper, Misbegotten, "
        "and more, each heritage carrying its own relationship to the Shroud "
        "and the magic that runs through them."
    ),
    "path_lore_durance": (
        "Your path is the road your character walks through their Durance: "
        "the life-arc that defines who they become among the Gifted. Each "
        "path shapes the skills, techniques, and story beats available as "
        "they grow through their trials."
    ),
    "gift_lore_intro": (
        "The Gift is the magic your character carries, a power drawn from "
        "the Shroud and shaped by the tradition that taught them. Your "
        "tradition is the school or lineage that trained them; your gift is "
        "the specific power they wield. Choose the resonance that sings "
        "truest to who they are."
    ),
    "roster_lore_intro": (
        "Every character on this roster is one of the Gifted, a person who "
        "carries magic and stands bound to the Durance. Taking one on means "
        "stepping into their life, their trials, and their place in the "
        "world's thinning veil."
    ),
    # Folio chapter copy (#3540). Ruling 2026-09-04 (OOC sweep): interface
    # chrome is plain OOC site language; in-character text is confined to
    # realm/codex prose and the player's own words. arrival_eyebrow is
    # retired: the arrival plate no longer renders an eyebrow.
    "arrival_title": "Creating a Character and Starting their Story",
    "arrival_intro": (
        "You will be creating one of the Gifted, those who carry magic in "
        "their blood and have caught their first Glimpse of who one day "
        "they might become."
    ),
    "arrival_door": "Begin",
    "arrival_quiet": "Return to the Hall",
    # Folio stage-internal copy (#3630 Plan B): section headings and one
    # explanatory note for stages moved onto the folio primitives.
    "gift_tradition_heading": "Tradition",
    # Read by TraditionPicker.tsx (predates #3675, fix round 3): the component
    # substitutes the literal `{tradition}` token for the chosen tradition's
    # name, so an authored override can name the tradition without a static
    # seed value trying to reproduce it itself.
    "gift_schooling_label": "How you came to {tradition}",
    # The Gift stage's "where your strength comes from" step (#5231): one Primal feeling,
    # and at most one Celestial or Abyssal resonance for what the character does to
    # others. `{points}` in the skipped line is the creation points, filled by the stage.
    "gift_strength_heading": "Where your strength comes from",
    "gift_strength_intro": "Resonance is what powers your magic.",
    "gift_strength_feeling_question": "Which feeling gives you strength",
    "gift_strength_others_question": "Does what you do to other people give you strength",
    "gift_strength_outward_question": "Which of these gives you strength",
    "gift_strength_balance_question": "Which gives you more strength",
    "gift_strength_answer_helping": "Helping them",
    "gift_strength_answer_hurting": "Hurting them",
    "gift_strength_answer_neither": "Neither",
    "gift_strength_slider_feeling": "What you feel",
    "gift_strength_slider_others": "What you do to others",
    "gift_strength_skipped": (
        "With no second pick there is nothing to balance. All {points} points go to the feeling."
    ),
    "gift_strength_aura_all_feeling": "All your strength comes from what you feel.",
    "gift_strength_aura_mostly_feeling": "Most of your strength comes from what you feel.",
    "gift_strength_aura_mostly_others": "Most of your strength comes from what you do to others.",
    # The CG-only axis layout's own copy. Only an axis that takes several answers
    # is marked (#5191); none does since #5292, so the key waits for the day one
    # does again. "choose one" is not printed and its key is retired, and so is
    # `glimpse_offers_heading`: an answer's card is printed on the answer.
    "glimpse_choose_any": "choose any",
    # The Glimpse's own paragraph under the chapter heading (#5292): the owner's
    # words of 2026-11-23, without their last sentence, which promised CG points
    # for skipping the Glimpse and is the owner's to rewrite. Mirrors
    # GLIMPSE_INTRO_FALLBACK in GlimpseSection.tsx.
    "glimpse_intro": (
        "The Glimpse is the often traumatic event that begins a character's magical "
        "awakening, catching a glimpse of who they might one day become if they survive "
        "to fully grow into their power. Usually happening during moments of great "
        "emotional turmoil or life-threatening danger, the character instinctively uses "
        "magic and gains access to their Gift. Since this can be character defining, a "
        "player has the option of skipping this in CG and defining it later. Or, in the "
        "case of characters like Sleepers, may have no memory of this."
    ),
    # The three ways into the Glimpse, the owner's labels of 2026-11-24 (#5292).
    "glimpse_way_now": "Create Glimpse in CG",
    "glimpse_way_none": "Amnesiac, No Memory of Glimpse",
    "glimpse_way_later": "Create Glimpse Post-CG",
    "glimpse_no_memory_line": (
        "Nothing of the Glimpse is asked. The character holds the Glimpse Mystery card, "
        "and the four bonuses arrive when a story returns the memory."
    ),  # PLACEHOLDER: Apostate rewrite
    "glimpse_later_line": (
        "The Glimpse is written from the character sheet after character creation, and "
        "each part gives its bonus then."
    ),  # PLACEHOLDER: Apostate rewrite
    # The blackout between Trigger and The Reflection (#5292): the owner's words
    # of 2026-11-22. Mirrors BLACKOUT_TEXT_FALLBACK in GlimpseAxes.tsx.
    "glimpse_blackout_label": "Blacked out",
    "glimpse_blackout_text": (
        "When your Glimpse triggered, you have no memory of it at all. It came to you, "
        "and you woke up dealing with the consequences. Your Glimpse is a mystery, and "
        "it is more than a little unnerving you cannot remember it, and can be unraveled "
        "by GMing. You gain the Glimpse Mystery distinction."
    ),
    # The Glimpse's rows in the side panel (#5292). A part's explanation
    # (`glimpse_axis_<axis>_explanation`) is deliberately not seeded: while it has no
    # row the part shows its lead-in, and the explanations are the owner's to write.
    "glimpse_rail_not_asked": "not asked",
    "glimpse_rail_no_card": "no card",
    "glimpse_rail_held": "held",
    "offers_optional_chip": "optional",
    # Printed under ChapterOffers/SchoolingStances (#3675 final fix F2) when
    # the sync mutation that writes a pick fails, so a rejected save is never
    # silent.
    "offers_sync_error": "That pick did not save. Try again.",
    # The price-grammar words every offer/bundled row is built from (#3675
    # final fix F5): ChapterOffers.tsx's PriceLine/BundledPriceLine and the
    # bundled row's own "bundled" tag; offers_word_free is SchoolingStances.tsx's
    # rank-0 stance. Values are the literals that printed before this fix.
    "offers_word_bundled": "bundled",
    "offers_word_free": "Free",
    "offers_word_per_rank": "per rank",
    "offers_word_spent": "spent",
    # "Awards N", never "Refunds" (#3709, the reviewer's grammar ruling): a negative
    # cost is what the world owes the character for carrying the trait.
    "offers_word_awards": "Awards",
    # The fold (#3709): the first look shows at rest, the rest under this line; {count}
    # is the number folded. "held": the distinction is already the draft's from
    # another line. The chip every offers block carries after its heading.
    "offers_word_see_more": "See {count} more",
    "offers_word_held": "held",
    "offers_chip_distinctions": "Distinctions",
    "glimpse_story_label": "Your story",
    "glimpse_story_hint": (
        "The detail behind any of the picks above goes here; the picks stay short."
    ),
    # Per-axis name on GlimpseAxes.tsx, the heading of each axis (#5191; it was
    # a chip beside the question before, and the keys keep that name so a row
    # staff edited still applies). Values mirror `GlimpseTagAxis`'s own choice
    # labels (`world.magic.constants`) - the component's own literal fallback
    # must not drift from these.
    "glimpse_axis_trigger_chip": "Trigger",
    "glimpse_axis_choosing_chip": "The Choosing",
    "glimpse_axis_reflection_chip": "The Reflection",
    "glimpse_axis_tone_chip": "Tone",
    "glimpse_axis_consequence_chip": "Consequence",
    "glimpse_axis_witness_chip": "Witness & Secrecy",
    # Per-axis lead-in on GlimpseAxes.tsx (#5191): the muted italic line under each
    # axis name, read via `glimpse_axis_<axis>_lead_in`. Values mirror the
    # component's own AXIS_LEAD_IN_FALLBACK literal - must not drift from it.
    # These replace the `glimpse_axis_<axis>_prompt` keys, which are no longer
    # read: a database that holds rows under the old keys keeps the old
    # question headings in them, so the new lines needed keys of their own.
    "glimpse_axis_trigger_lead_in": "The Circumstances Around Your Glimpse:",
    "glimpse_axis_choosing_lead_in": "How It Claimed You:",
    "glimpse_axis_reflection_lead_in": "What You Saw in Yourself:",
    "glimpse_axis_tone_lead_in": "How It Felt:",
    "glimpse_axis_consequence_lead_in": "What It Left Behind:",
    "glimpse_axis_witness_lead_in": "Who Saw:",
    "appearance_age_heading": "Age",
    "appearance_birthday_heading": "Birthday",
    "appearance_height_heading": "Height",
    "appearance_build_heading": "Build",
    "appearance_features_heading": "Physical features",
    "appearance_description_heading": "Physical description",
    "appearance_markings_heading": "Markings",
    # The Appearance chapter's own offered distinctions (#3675 Task 15): what
    # shows offers here, in place of the retired Distinctions stage.
    "appearance_offers_heading": "What people notice first",
    "appearance_offers_note": "offered here",
    "identity_name_heading": "Name",
    "identity_concept_heading": "Concept",
    "identity_quote_heading": "Quote",
    # The cards picked on Identity (#5255): the block's heading, between quote and worship.
    "identity_personality_heading": "Personality",
    "identity_worship_heading": "Worship",
    # The Actor's Sheet (#3621): the three questions and their example lines, the
    # reviewer's own wording. The set is fixed in code (ACTOR_SHEET_QUESTIONS); the
    # words are content.
    # The Actor's Sheet's own offered distinctions (#3675 Task 15, #3709): one block
    # under each question, headed by the plural noun for what it holds.
    "finaltouches_rules_heading": "Rules",
    "finaltouches_devotions_heading": "Devotions",
    "finaltouches_fears_heading": "Fears",
    "finaltouches_never_do_prompt": "What would you never do?",
    "finaltouches_never_do_example": "Ex. Betray a secret. Break a vow. Make a pun.",
    "finaltouches_protect_prompt": "What would you protect at all costs?",
    "finaltouches_protect_example": (
        "Ex. Family. Party members. My fortune. My stunning good looks."
    ),
    "finaltouches_fear_prompt": "What are you deathly afraid of?",
    "finaltouches_fear_example": (
        "Ex. Being trapped in an unending boring conversation. Drowning. Social ruin. Turtles."
    ),
    "finaltouches_goals_heading": "Goals",
    "finaltouches_short_term_heading": "Short term goals",
    "finaltouches_long_term_heading": "Long term goals",
    # Continues the margin note's lead "Goals", so it starts mid-sentence.
    "finaltouches_how_note": (
        "take points from a pool of thirty. During play a goal can be invoked to add its "
        "point value as a bonus to a roll, up to twice your total goal points per day. "
        "A goal with no points is a note to yourself. Goals are numbered as you add them, "
        "so a goal can be named in play. Add more, and change these, from your sheet as "
        "the character goes on."
    ),  # PLACEHOLDER: Apostate rewrite
    # The enemy section is headed by the card that asks for it (#5255), so it has no
    # heading key of its own; "finaltouches_enemy_heading" is retired and not read.
    "finaltouches_enemy_intro": (
        "A person or a group. Offered from your Lineage and your Beginning, or write your "
        "own. The price is what the world owes you for carrying them, and the worst of "
        "them mark you."
    ),  # PLACEHOLDER: Apostate rewrite
    # The enemy's why (#3709): the authored reason list first, then the own words.
    "finaltouches_enemy_reason_prompt": "Why they want it",
    "finaltouches_enemy_reason_chip": "pick one, or none",
    "finaltouches_enemy_reason_offers_heading": "What it left you with",
    "finaltouches_enemy_reason_offers_chip": "offered by your reason",
    "finaltouches_enemy_why_prompt": "In your own words",
    "finaltouches_enemy_degree_prompt": "How badly",
    "finaltouches_enemy_mark_hint": (
        "Reach is fixed by the group picked; only how badly is the player's choice. The two "
        "worst degrees mark you with a Distinction, the way a Lineage answer can. A "
        "free-written enemy awards one point until staff place them."
    ),  # PLACEHOLDER: Apostate rewrite
    "finaltouches_enemy_scales_heading": "The two scales",
    "finaltouches_enemy_public_line_prompt": "As the sheet will say it",
    "finaltouches_enemy_public_line_hint": (
        "The public line. The name, the reach and the price are yours, your GM's and staff's."
    ),  # PLACEHOLDER: Apostate rewrite
    # The Introductions (#3621): world-level copy, the reviewer's own wording. The
    # question keys (first_journal_q1.. / application_q1..) are also read at finalize.
    "introductions_heading": "The Introductions",
    "introductions_intro": INTRODUCTIONS_INTRO,
    # Officially dead (#4396): the option's heading and frame.
    "officially_dead_heading": OFFICIALLY_DEAD_HEADING,
    "officially_dead_intro": OFFICIALLY_DEAD_INTRO,  # PLACEHOLDER: Apostate rewrite
    # The Final Touches chapter (#4846): the card-unlocked section and the crime prompt.
    "finaltouches_cards_heading": FINAL_TOUCHES_CARDS_HEADING,
    "finaltouches_cards_intro": FINAL_TOUCHES_CARDS_INTRO,  # PLACEHOLDER: Apostate rewrite
    "finaltouches_crime_prompt": FINAL_TOUCHES_CRIME_PROMPT,  # PLACEHOLDER: Apostate rewrite
    "finaltouches_crime_line_label": FINAL_TOUCHES_CRIME_LINE_LABEL,  # PLACEHOLDER
    "finaltouches_crime_help": FINAL_TOUCHES_CRIME_HELP,  # PLACEHOLDER: Apostate rewrite
    "finaltouches_crime_blank": FINAL_TOUCHES_CRIME_BLANK,  # PLACEHOLDER: Apostate rewrite
    # The grants' asks (#4852): the prestige story, the organization pick, the mentor line.
    "finaltouches_prestige_prompt": FINAL_TOUCHES_PRESTIGE_PROMPT,  # PLACEHOLDER
    "finaltouches_prestige_help": FINAL_TOUCHES_PRESTIGE_HELP,  # PLACEHOLDER: Apostate rewrite
    "finaltouches_organization_prompt": FINAL_TOUCHES_ORGANIZATION_PROMPT,  # PLACEHOLDER
    "finaltouches_organization_help": FINAL_TOUCHES_ORGANIZATION_HELP,  # PLACEHOLDER
    "finaltouches_organization_none": FINAL_TOUCHES_ORGANIZATION_NONE,  # PLACEHOLDER
    "finaltouches_aspect_prompt": FINAL_TOUCHES_ASPECT_PROMPT,  # PLACEHOLDER: Apostate rewrite
    "finaltouches_aspect_help": FINAL_TOUCHES_ASPECT_HELP,  # PLACEHOLDER: Apostate rewrite
    "finaltouches_aspect_unknown": FINAL_TOUCHES_ASPECT_UNKNOWN,  # PLACEHOLDER
    # The second face and the tie (#4856).
    "alter_ego_heading": ALTER_EGO_HEADING,  # PLACEHOLDER: Apostate rewrite
    "alter_ego_intro": ALTER_EGO_INTRO,  # PLACEHOLDER: Apostate rewrite
    "finaltouches_tie_prompt": FINAL_TOUCHES_TIE_PROMPT,  # PLACEHOLDER: Apostate rewrite
    "finaltouches_tie_help": FINAL_TOUCHES_TIE_HELP,  # PLACEHOLDER: Apostate rewrite
    "finaltouches_tie_none": FINAL_TOUCHES_TIE_NONE,  # PLACEHOLDER: Apostate rewrite
    "finaltouches_tie_membership": FINAL_TOUCHES_TIE_MEMBERSHIP,  # PLACEHOLDER
    "finaltouches_tie_renown": FINAL_TOUCHES_TIE_RENOWN,  # PLACEHOLDER: Apostate rewrite
    "first_journal_institution": FIRST_JOURNAL_INSTITUTION,
    "first_journal_frame": FIRST_JOURNAL_FRAME,
    "first_journal_q1": FIRST_JOURNAL_QUESTIONS[0],
    "first_journal_q2": FIRST_JOURNAL_QUESTIONS[1],
    "first_journal_q3": FIRST_JOURNAL_QUESTIONS[2],
    "application_title": APPLICATION_TITLE,
    "application_frame": APPLICATION_FRAME,
    "application_q1": APPLICATION_QUESTIONS[0],
    "application_q2": APPLICATION_QUESTIONS[1],
    "application_q3": APPLICATION_QUESTIONS[2],
    "whispers_title": WHISPERS_TITLE,
    "whispers_frame": WHISPERS_FRAME,
}


def ensure_canonical_fallback_room() -> ObjectDB:
    """Get-or-create the canonical fallback starting Room (#2121).

    Lazy-created via ``evennia_create.create_object`` the same way the magic
    cluster's cascade rooms are (``world/seeds/game_content/magic.py``) —
    ``ObjectDB.db_key`` is not unique in Evennia, so lookup uses
    ``filter().first()`` for idempotency. Callable independently of cluster
    order: any seeder needing "the" canonical starting room (character_creation,
    missions, progression) calls this and gets the same row back.

    Also marks the room's ``RoomProfile`` identity idempotently (#2448): AUTHORED
    origin + the reserved ``FALLBACK_STARTING_ROOM_FIXTURE_KEY``, so this row is
    stable-identity and included in the grid export. Never clobbers a staff-edited
    ``fixture_key`` on re-run.

    Also houses the room in a reserved AUTHORED Area (``RESERVED_FALLBACK_AREA_SLUG``,
    #2448): an AUTHORED room whose area is NULL or non-AUTHORED is silently
    unexportable (``export_grid_bundles`` only visits rooms via AUTHORED areas), so
    a room marked AUTHORED with no home area would export a StartingArea fixture
    referencing a room no bundle ever contains. Never overwrites an already-set
    ``area`` (staff edit wins), and never reassigns the reserved area if it already
    exists with a non-AUTHORED origin (staff edit wins there too — just warns).
    """
    from evennia.utils import create as evennia_create  # noqa: PLC0415

    from world.character_creation.services import resolve_fallback_starting_room  # noqa: PLC0415

    # By fixture identity first (#3818): the reviewer renamed this room "City
    # Center" in the Atlas, and a by-name lookup would mint a second one here.
    existing = resolve_fallback_starting_room()
    if existing is not None:
        room = existing
    else:
        room = evennia_create.create_object(
            typeclass=FALLBACK_STARTING_ROOM_TYPECLASS,
            key=FALLBACK_STARTING_ROOM_KEY,
            nohome=True,
        )

    from evennia_extensions.models import RoomProfile  # noqa: PLC0415
    from world.areas.constants import AreaLevel, GridOrigin  # noqa: PLC0415
    from world.areas.models import Area  # noqa: PLC0415

    reserved_area, area_created = Area.objects.get_or_create(
        slug=RESERVED_FALLBACK_AREA_SLUG,
        defaults={"name": "Arx", "level": AreaLevel.BARONY, "origin": GridOrigin.AUTHORED},
    )
    if not area_created and reserved_area.origin != GridOrigin.AUTHORED:
        logger.warning(
            "Reserved fallback area (slug=%r) exists with origin=%r, not AUTHORED — "
            "leaving it alone. The canonical fallback room will not be assigned to it, "
            "which means it stays unexportable until a staff member fixes the area's "
            "origin.",
            RESERVED_FALLBACK_AREA_SLUG,
            reserved_area.origin,
        )
        reserved_area = None

    profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
    update_fields = []
    if profile.fixture_key is None:
        profile.fixture_key = FALLBACK_STARTING_ROOM_FIXTURE_KEY
        profile.origin = GridOrigin.AUTHORED
        update_fields.extend(["fixture_key", "origin"])
    if profile.area_id is None and reserved_area is not None:
        profile.area = reserved_area
        update_fields.append("area")
    if update_fields:
        profile.save(update_fields=update_fields)
    return room


def wire_starting_technique_picks_target():
    """Look up the 'starting_technique_picks' ModifierTarget (#2426).

    A character-creation-scoped flat bonus: distinctions granting extra CG
    magic-stage technique picks (e.g. Tradition Training) target this row.
    ``CharacterDraft.starting_technique_picks`` sums it via
    ``_get_distinction_bonus(STARTING_TECHNIQUE_PICKS_TARGET, CG_MODIFIER_CATEGORY)``.

    ``mechanics.ModifierCategory``/``ModifierTarget`` are content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on (mirrors ``wire_elevation_advantage_modifier_target``,
    world/combat/factories.py). Returns ``None`` when the ModifierCategory
    isn't authored; ``ensure_tradition_training_distinction`` skips wiring its
    DistinctionEffect to a missing target.
    """
    from world.mechanics.models import ModifierCategory, ModifierTarget  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    category = authored_or_sample(ModifierCategory, {}, name=CG_MODIFIER_CATEGORY)
    if category is None:
        return None
    return authored_or_sample(
        ModifierTarget,
        {"description": "Extra CG magic-stage technique picks, beyond the base of 1."},
        name=STARTING_TECHNIQUE_PICKS_TARGET,
        category=category,
    )


def wire_magic_training_points_target():
    """Look up the 'magic_training_points' ModifierTarget (slice 2 of #4659).

    Distinctions granting Magic-skill training points at character creation (the
    schooling stances) target this row; ``CharacterDraft.magic_training_pool`` sums
    it. Same ``authored_or_sample`` shape as ``wire_starting_technique_picks_target``.
    """
    from world.mechanics.models import ModifierCategory, ModifierTarget  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    category = authored_or_sample(ModifierCategory, {}, name=CG_MODIFIER_CATEGORY)
    if category is None:
        return None
    return authored_or_sample(
        ModifierTarget,
        {"description": "Points a draft spends on Magic skills at character creation."},
        name=MAGIC_TRAINING_POINTS_TARGET,
        category=category,
    )


def ensure_tradition_training_distinction() -> None:
    """Seed the 'Tradition Training' distinction (#2426).

    Grants +1 CG magic-stage technique pick per rank (max_rank=2) via a
    DistinctionEffect targeting ``starting_technique_picks``. ``cost_per_rank=1``
    mirrors the existing seeded-distinction convention (the "Attractive"
    distinction, ``world/seeds/social_relationships.py``); "Arcane" is the
    magic-flavored category named in ``DistinctionCategory``'s own docstring
    ("the initial set: Physical, Mental, Personality, Social, Background, Arcane").

    ``distinctions.distinctioncategory``/``distinction``/``distinctioneffect`` are
    content-repo-owned (#2698) — each is looked up via ``authored_or_sample`` and
    invented only under ``SEED_SAMPLE_CONTENT``. Skips wiring the category,
    distinction, or effect once any of its own dependencies (category, then
    distinction, then the ``ModifierTarget``) isn't authored.

    Also seeds the LIVING_MASTERS slate line and its three schooling stances
    (#3675), see ``_ensure_living_masters_schooling``.
    """
    from world.distinctions.models import (  # noqa: PLC0415
        Distinction,
        DistinctionCategory,
        DistinctionEffect,
    )
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    target = wire_starting_technique_picks_target()
    wire_magic_training_points_target()

    category = authored_or_sample(
        DistinctionCategory,
        {"name": "Arcane", "description": _MAGIC_DISTINCTION_DESCRIPTION},
        slug="arcane",
    )
    if category is None:
        return
    distinction = authored_or_sample(
        Distinction,
        {
            "name": "Tradition Training",
            "category": category,
            "description": (
                "PLACEHOLDER: Years spent under a tradition's tutelage broaden which "
                "techniques you can call your own at the outset."
            ),
            "cost_per_rank": 1,
            "max_rank": 2,
        },
        slug="tradition-training",
    )
    # distinction/target (distinctions.Distinction / mechanics.ModifierTarget) are
    # content-repo-owned (#2698) — skip wiring the effect when either is missing.
    if distinction is not None and target is not None:
        authored_or_sample(
            DistinctionEffect,
            {
                "value_per_rank": 1,
                "description": "+1 CG magic-stage technique pick per rank.",
            },
            distinction=distinction,
            target=target,
        )
    if distinction is not None:
        _ensure_living_masters_schooling(distinction)


def _ensure_living_masters_schooling(training: Distinction) -> None:
    """Seed the LIVING_MASTERS slate line and its three schooling stances (#3675).

    Rank 0 grants nothing (a fresh member); ranks 1 and 2 grant ``training`` at
    that rank, each opening a Tradition Training ``DistinctionOffer`` in the
    Tradition Step chapter. Staff author the same rows by hand on the
    Distinction Builder and the tradition slate page; this seed only covers the
    E2E/clone-bootstrap default. Never mentions ghosts, tutors, or any
    play-time discovery, this is CG-facing, not a play reveal.
    """
    from world.character_creation.constants import (  # noqa: PLC0415
        OfferArrival,
        OfferChapter,
        TraditionState,
    )
    from world.character_creation.models import (  # noqa: PLC0415
        DistinctionOffer,
        SchoolingLine,
        TraditionStateLine,
    )

    TraditionStateLine.objects.get_or_create(
        state=TraditionState.LIVING_MASTERS,
        defaults={"entry_line": "Living masters"},
    )

    stances = [
        (0, "Newly taken in", "Taken in after the Glimpse.", None),
        (1, "Trained for years", "Trained since youth.", training),
        (2, "Raised within it", "Born to it.", training),
    ]
    for rank, name, player_line, grants in stances:
        line, _ = SchoolingLine.objects.get_or_create(
            rank=rank,
            defaults={"name": name, "player_line": player_line, "grants": grants},
        )
        if grants is not None:
            DistinctionOffer.objects.get_or_create(
                distinction=training,
                chapter=OfferChapter.TRADITION_STEP,
                schooling_line=line,
                defaults={"arrives_as": OfferArrival.CHOICE},
            )


#: Canonical name: ``world.character_creation.constants.UNBOUND_TRADITION_NAME``
#: (#2428 Task 3). The row itself is real lore-repo content, loaded via
#: ``core_management.content_fixtures.load_world_content()`` ahead of every
#: cluster seeder (formerly created here-adjacent by the now-retired
#: ``world.seeds.game_content.magic.seed_starter_gift_catalog``, #2474) —
#: this module only looks it up by name.
_UNBOUND_TRADITION_NAME = UNBOUND_TRADITION_NAME

#: Slug for the "Orphaned Tradition" drawback distinction (#2428 Task 5). Local
#: to this module — unlike ``UNBOUND_TRADITION_NAME``/``SHROUDWATCH_ACADEMY_NAME``
#: (``character_creation/constants.py``), nothing outside seed content and its
#: tests resolves this by name; the CG-finalize hook never reads it.
_ORPHANED_TRADITION_DISTINCTION_SLUG = "orphaned-tradition"

#: Slug of the "Unbound" drawback Distinction (#2442). Local to this module as
#: of #3675: ``world.character_creation.constants.UNBOUND_DRAWBACK_DISTINCTION_SLUG``
#: is retired; ``world.magic.services.tradition_membership`` now resolves the
#: drawback via ``world.character_creation.offers.self_taught_drawback()``
#: (the SELF_TAUGHT ``TraditionStateLine.carries`` FK), never this slug.
_UNBOUND_DRAWBACK_DISTINCTION_SLUG = "unbound"

#: DistinctionTag slug for the shed-on-joining-a-living-tradition set (#2752). The
#: sibling "default"/"marker" tags this once also created are retired (#3675);
#: SELF_TAUGHT/TEACHERS_GONE identification is state-driven now; nothing reads them.
_TRADITIONLESS_DRAWBACK_TAG = "traditionless-drawback"

#: Name for the one example orphaned Arx tradition seeded alongside the
#: drawback (#2428 Task 5). Richer lore ("ancient Traditions for the Metallic
#: Order and the Fractals of the Abyss" per the #2428 vision) is a lore-repo
#: authoring pass; this row is a PLACEHOLDER, content-overridable.
_METALLIC_ORDER_TRADITION_NAME = "Metallic Order"
_DISADVANTAGE_CATEGORY_DESCRIPTION = "PLACEHOLDER: disadvantages that reimburse CG points."


def wire_magic_learning_ap_cost_target():
    """Look up the 'magic_learning_ap_cost' ModifierTarget (#2442).

    A live-play percent AP surcharge on magic-learning activities: the "Unbound"
    drawback distinction (``ensure_unbound_drawback_distinction`` below) authors a
    +50 ``DistinctionEffect`` targeting this row. Read at the technique-acquisition
    seam (``world.magic.services.gift_acquisition.charge_and_learn``) via
    ``world.mechanics.services.get_modifier_total`` — the live post-CG
    ``CharacterModifier`` resolution path every other distinction-authored modifier
    uses, NOT the CG-draft ``CharacterDraft._get_distinction_bonus`` helper (that
    reads a draft's in-progress ``draft_data``, never a committed
    ``CharacterDistinction``).

    ``mechanics.ModifierCategory``/``ModifierTarget`` are content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on (mirrors ``wire_starting_technique_picks_target`` above). Returns
    ``None`` when the ModifierCategory isn't authored;
    ``ensure_unbound_drawback_distinction`` skips wiring its DistinctionEffect
    to a missing target.
    """
    from world.magic.constants import (  # noqa: PLC0415
        MAGIC_LEARNING_AP_COST_TARGET_NAME,
        MAGIC_MODIFIER_CATEGORY_NAME,
    )
    from world.mechanics.models import ModifierCategory, ModifierTarget  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    category = authored_or_sample(ModifierCategory, {}, name=MAGIC_MODIFIER_CATEGORY_NAME)
    if category is None:
        return None
    return authored_or_sample(
        ModifierTarget,
        {
            "description": (
                "Percent AP surcharge on magic-learning activities (technique "
                "acquisition — teaching-offer accepts and #2440 TRAIN offers)."
            ),
        },
        name=MAGIC_LEARNING_AP_COST_TARGET_NAME,
        category=category,
    )


def ensure_unbound_drawback_distinction():
    """Seed the 'Unbound' drawback distinction (#2442).

    Marks a character as self-taught/traditionless-in-play: a +50%-AP-cost
    surcharge on magic-learning activities (the "uphill battle" the Unbound codex
    lore describes — TIME, not power; resonance earning/spending is untouched, per
    the 2026-07-17 spec correction). Also seeds the SELF_TAUGHT
    ``TraditionStateLine`` carrying this drawback (#3675); picking a SELF_TAUGHT
    tradition at CG carries it into the draft automatically via
    ``world.character_creation.offers.reconcile_offer_picks``, never a manual
    attach.

    ``cost_per_rank=-2`` mirrors ``ensure_orphaned_tradition_distinction``'s
    convention (a modest CG point refund; the drawback's teeth are the AP
    surcharge, not the refund). Shed automatically on joining a living tradition
    and re-applied on leaving one (``world.magic.services.tradition_membership``,
    #2441 Task 8/9) — this seed only authors the row; the shed/reapply lifecycle
    lives there.

    "Arcane" reuses the magic-flavored ``DistinctionCategory`` first seeded by
    ``ensure_tradition_training_distinction`` (the lookup is a no-op on a second
    creation regardless of call order).

    ``distinctions.distinctioncategory``/``distinction``/``distinctioneffect`` are
    content-repo-owned (#2698) — each is looked up via ``authored_or_sample`` and
    invented only under ``SEED_SAMPLE_CONTENT``; this can return ``None`` when the
    row isn't authored and sampling is off, so callers (``seed_beginning_
    traditions``, and any test asserting on the real row) must handle that.
    """
    from world.distinctions.models import (  # noqa: PLC0415
        Distinction,
        DistinctionCategory,
        DistinctionEffect,
    )
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    target = wire_magic_learning_ap_cost_target()

    category = authored_or_sample(
        DistinctionCategory,
        {"name": "Arcane", "description": _MAGIC_DISTINCTION_DESCRIPTION},
        slug="arcane",
    )
    if category is None:
        return None
    distinction = authored_or_sample(
        Distinction,
        {
            "name": "Unbound",
            "category": category,
            "description": (
                "PLACEHOLDER: self-taught, with no living tradition to formally guide "
                "your practice — your magic develops just as strong as anyone "
                "else's, only slower. Shed automatically the moment you join a "
                "tradition. Content-overridable — real lore lives in the private "
                "lore repo."
            ),
            "cost_per_rank": -2,
            "max_rank": 1,
        },
        slug=_UNBOUND_DRAWBACK_DISTINCTION_SLUG,
    )
    # distinction/target (distinctions.Distinction / mechanics.ModifierTarget) are
    # content-repo-owned (#2698) — skip wiring the effect when either is missing.
    if distinction is not None and target is not None:
        authored_or_sample(
            DistinctionEffect,
            {
                "value_per_rank": 50,
                "description": "+50% AP cost on magic-learning activities.",
            },
            distinction=distinction,
            target=target,
        )
    # Attach the shed-on-join tag so tradition_membership can identify this
    # distinction by tag instead of hardcoded slug (#2752). The SELF_TAUGHT
    # identification itself is state-driven (#3675, below); no "default" tag
    # is created any more; nothing reads it.
    if distinction is not None:
        from world.distinctions.models import DistinctionTag  # noqa: PLC0415

        drawback_tag, _ = DistinctionTag.objects.get_or_create(
            slug=_TRADITIONLESS_DRAWBACK_TAG,
            defaults={"name": "Traditionless Drawback"},
        )
        distinction.tags.add(drawback_tag)

        # The SELF_TAUGHT slate line carries this drawback into the draft (#3675),
        # read by world.character_creation.offers.self_taught_drawback(),
        # never by name or slug.
        from world.character_creation.constants import TraditionState  # noqa: PLC0415
        from world.character_creation.models import TraditionStateLine  # noqa: PLC0415

        TraditionStateLine.objects.get_or_create(
            state=TraditionState.SELF_TAUGHT,
            defaults={"entry_line": "Self-taught, slower to learn", "carries": distinction},
        )
    return distinction


def seed_beginning_traditions() -> None:
    """Seed a BeginningTradition (Unbound, gated on the "Unbound" drawback) for
    every seeded Beginnings row.

    Without this, the CG Tradition step is empty for every Beginning on a fresh
    Big-Button-only DB: ``TraditionViewSet.get_queryset()`` returns nothing when
    ``beginning.cached_beginning_traditions`` is empty, and ``select_tradition``
    independently 400s without a matching ``BeginningTradition`` row — CG is
    uncompletable, even the tradition-agnostic Unbound path (#2426 whole-branch
    review finding).

    The Unbound ``Tradition`` row itself is real lore-repo content, loaded via
    ``core_management.content_fixtures.load_world_content()`` — which
    ``world.seeds.database.seed_dev_database()`` runs BEFORE any cluster
    seeder (formerly seeded here-adjacent by the now-retired "magic" cluster
    helper ``seed_starter_gift_catalog``, #2474), precisely so both sides of
    this join exist by the time this function runs.
    ``state=TraditionState.SELF_TAUGHT`` (#3675, was a ``required_distinction`` FK
    pre-#3675); the SELF_TAUGHT slate line's own ``TraditionStateLine.carries``
    is what carries the "Unbound" drawback into the draft now (see
    ``ensure_unbound_drawback_distinction``'s docstring), never a per-row FK.
    Idempotent via get_or_create; never overwrites a staff-adjusted row.

    Skips silently (logged) if the Unbound tradition hasn't been seeded yet —
    cluster ordering guarantees this can't happen via the Big Button; defensive
    only, mirrors the per-row skip in ``seed_durance_officiants``
    (``world.progression.seeds``).
    """
    from world.character_creation.constants import TraditionState  # noqa: PLC0415
    from world.character_creation.models import BeginningTradition  # noqa: PLC0415
    from world.magic.models import Tradition  # noqa: PLC0415

    unbound = Tradition.objects.filter(name=_UNBOUND_TRADITION_NAME).first()
    if unbound is None:
        logger.warning(
            "Skipping BeginningTradition seeding: %r tradition is not seeded.",
            _UNBOUND_TRADITION_NAME,
        )
        return

    ensure_unbound_drawback_distinction()

    for beginning in Beginnings.objects.all():
        BeginningTradition.objects.get_or_create(
            beginning=beginning,
            tradition=unbound,
            defaults={"state": TraditionState.SELF_TAUGHT, "sort_order": 0},
        )


def ensure_shroudwatch_academy() -> Organization:
    """Seed the Shroudwatch Academy org — every Prospect's CG entrance point (#2428).

    ``tradition=None`` is deliberate (ruling on #2426): the Academy is a
    multi-tradition teaching structure that trains through its trainer NPCs
    rather than being a single Tradition's own dedicated org. Resolved by
    name (``SHROUDWATCH_ACADEMY_NAME``) at CG-finalize time
    (``world.character_creation.services._finalize_academy_entrance_obligation``)
    to create the Unbound entrance obligation / sponsor-settled row.

    ``description``/rank titles are PLACEHOLDER and content-overridable — the
    real Academy prose (rooms, trainer Functionaries, The Vanishing lore) is a
    lore-repo authoring pass (#2428's spec, "Content" section), not this seed.
    Idempotent via get_or_create; never overwrites a staff-adjusted row.
    """
    from world.character_creation.constants import SHROUDWATCH_ACADEMY_NAME  # noqa: PLC0415
    from world.societies.models import Organization, OrganizationType  # noqa: PLC0415

    org_type, _ = OrganizationType.objects.get_or_create(
        name="guild",
        defaults={
            "rank_1_title": "Headmaster",
            "rank_2_title": "Senior Trainer",
            "rank_3_title": "Trainer",
            "rank_4_title": "Journeyman",
            "rank_5_title": "Prospect",
        },
    )
    academy, _ = Organization.objects.get_or_create(
        name=SHROUDWATCH_ACADEMY_NAME,
        defaults={
            "description": (
                "PLACEHOLDER: the academy every Prospect passes through on the way "
                "to becoming a Potential. Content-overridable — real lore (rooms, "
                "trainer Functionaries, The Vanishing) is a lore-repo authoring pass."
            ),
            "org_type": org_type,
            "tradition": None,  # deliberate NULL — #2426 ruling
        },
    )
    return academy


def ensure_durance_registration_ritual():
    """Get or create the intake Ritual of the Durance row (#2479).

    Liturgy text lives in the lore repo / content pipeline. This machinery row
    only exists so the registration service path can be dispatched.
    """
    path = "world.progression.services.durance_registration.register_durance_via_session"
    ritual, _ = Ritual.objects.get_or_create(
        service_function_path=path,
        defaults={
            "name": "Ritual of the Durance: Registration",
            "description": "The intake rite that enters a new Gifted into the Durance arc.",
            "narrative_prose": "",
            "execution_kind": RitualExecutionKind.SERVICE,
            "participation_rule": ParticipationRule.INDUCTION,
            "min_participants": 2,
        },
    )
    return ritual


def ensure_orientation_mission():
    """Get or create the orientation mission that funnels to the registration rite (#2479).

    Full authored prose is lore-repo content; this is a structural get-or-create.
    A minimal entry node graph is created so ``staff_assign_mission`` can enter the
    run immediately; future authoring will replace this with the real narrative graph.
    """
    category, _ = MissionCategory.objects.get_or_create(
        name="Orientation",
        defaults={"description": "New player experience orientation missions."},
    )
    template, created = MissionTemplate.objects.get_or_create(
        name="Orientation at Shroudwatch Academy",
        defaults={
            "summary": "Learn what the Durance is and speak your name before the Academy.",
            "epilogue": "",
            "level_band_min": 1,
            "level_band_max": 1,
            "risk_tier": 1,
            "base_weight": 0,
            "arc_scope": ArcScope.GLOBAL,
            "percent_replace": 0,
            "cooldown": timedelta(0),
            "reward_group_rule": RewardGroupRule.ALL_EQUAL,
            "is_active": True,
            "visibility": MissionVisibility.RESTRICTED,
        },
    )
    template.categories.add(category)

    if created or not template.nodes.exists():
        entry, _ = MissionNode.objects.get_or_create(
            template=template,
            key="entry",
            defaults={
                "is_entry": True,
                "conflict_mode": ConflictMode.GROUP_VOTE,
                "flavor_text": "You stand at the threshold of the Academy.",
            },
        )
        option, _ = MissionOption.objects.get_or_create(
            node=entry,
            key="begin",
            defaults={
                "order": 1,
                "option_kind": OptionKind.BRANCH,
                "source_kind": OptionSource.AUTHORED,
                "authored_ic_framing": "Begin the orientation.",
            },
        )
        MissionOptionRoute.objects.get_or_create(
            option=option,
            outcome_tier=None,
            defaults={"target_node": None, "outcome_text": "Orientation begun."},
        )

    return template


def ensure_orphaned_tradition_distinction():
    """Seed the 'Orphaned Tradition' drawback distinction (#2428 Task 5).

    Marks a tradition as currently teacherless (post-Vanishing Arx traditions
    especially, see #2428's addendum). Also seeds the TEACHERS_GONE
    ``TraditionStateLine`` carrying this drawback (#3675); selecting a
    TEACHERS_GONE tradition at CG carries it into the draft automatically via
    ``world.character_creation.offers.reconcile_offer_picks``, never a manual
    attach. ``cost_per_rank`` is negative, the house drawback convention
    (``Distinction.cost_per_rank`` docstring: "Positive costs points, negative
    reimburses"; e.g. the ``-2``/``-5``/``-10`` fixtures across
    ``world/distinctions/tests``) — refunding CG points the way any other
    disadvantage does. ``-2`` is a modest refund: per the #2428 spec, this
    drawback's teeth are trainerlessness (#2440's members-only/no-trainer rules),
    not a stat penalty, so deliberately NO ``DistinctionEffect`` is attached here
    (contrast ``ensure_tradition_training_distinction``, which does attach one).

    "Arcane" reuses the magic-flavored ``DistinctionCategory`` first seeded by
    ``ensure_tradition_training_distinction`` (the lookup is a no-op on a second
    creation regardless of call order).

    ``distinctions.distinctioncategory``/``distinction`` are content-repo-owned
    (#2698) — each is looked up via ``authored_or_sample`` and invented only
    under ``SEED_SAMPLE_CONTENT``; this can return ``None`` when the row isn't
    authored and sampling is off — callers (``seed_metallic_order_tradition``)
    must handle that.
    """
    from world.distinctions.models import Distinction, DistinctionCategory  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    category = authored_or_sample(
        DistinctionCategory,
        {"name": "Arcane", "description": _MAGIC_DISTINCTION_DESCRIPTION},
        slug="arcane",
    )
    if category is None:
        return None
    distinction = authored_or_sample(
        Distinction,
        {
            "name": "Orphaned Tradition",
            "category": category,
            "description": (
                "PLACEHOLDER: your tradition's teachers are gone — lost to The "
                "Vanishing, scattered, or simply dead — and no one at Shroudwatch "
                "Academy can train you in its ways until they're found or replaced. "
                "Content-overridable — real lore lives in the private lore repo."
            ),
            "cost_per_rank": -2,
            "max_rank": 1,
        },
        slug=_ORPHANED_TRADITION_DISTINCTION_SLUG,
    )
    # Attach the shed-on-join tag so tradition_membership can identify this
    # distinction by tag instead of hardcoded slug (#2752). No "marker" tag is
    # created any more (#3675); TEACHERS_GONE identification is state-driven,
    # below; a legacy database's already-tagged rows are carried across by
    # migration 0107's one-time backfill, not by this seed re-tagging anything.
    if distinction is not None:
        from world.distinctions.models import DistinctionTag  # noqa: PLC0415

        drawback_tag, _ = DistinctionTag.objects.get_or_create(
            slug=_TRADITIONLESS_DRAWBACK_TAG,
            defaults={"name": "Traditionless Drawback"},
        )
        distinction.tags.add(drawback_tag)

        # The TEACHERS_GONE slate line carries this drawback into the draft
        # (#3675), read by world.magic.services.tradition_membership
        # ._tradition_is_orphaned() via BeginningTradition.state, never a tag.
        from world.character_creation.constants import TraditionState  # noqa: PLC0415
        from world.character_creation.models import TraditionStateLine  # noqa: PLC0415

        TraditionStateLine.objects.get_or_create(
            state=TraditionState.TEACHERS_GONE,
            defaults={"entry_line": "Teachers gone, no living tutor", "carries": distinction},
        )
    return distinction


def seed_metallic_order_tradition():
    """Seed the 'Metallic Order' example orphaned Arx tradition (#2428 Task 5).

    Demonstrates the orphaned-tradition shape end to end:

    - The "Orphaned Tradition" drawback (``ensure_orphaned_tradition_distinction``).
    - A ``Tradition`` row (get_or_create by name; PLACEHOLDER description,
      content-overridable — real Metallic Order lore is a lore-repo authoring
      pass per the #2428 vision).
    - No ``TraditionGiftGrant`` rows: any Tradition may teach any Major Gift
      (#4659), and a grant row now marks a Gift the Tradition favors, which is
      staff's call for real Metallic Order lore.
    - ``BeginningTradition`` rows for every Arx-realm ``Beginnings`` (``starting_
      area__realm__name="Arx"`` — the #2428 vision names Arx as the realm with
      "many orphans" and ancient traditions like this one), each carrying
      ``state=TraditionState.TEACHERS_GONE`` (#3675, was a ``required_distinction``
      FK pre-#3675). Per the #2428 spec ruling, this is authored data staff can
      mutate as story unfolds (a recovery quest restoring teachers => staff sets
      ``state=TraditionState.LIVING_MASTERS`` on these rows), and CG reflects the
      change automatically, no code change needed.

    Idempotent throughout via get_or_create; never overwrites a staff-adjusted row.
    """
    from world.character_creation.constants import TraditionState  # noqa: PLC0415
    from world.character_creation.models import BeginningTradition  # noqa: PLC0415
    from world.magic.models import Tradition  # noqa: PLC0415

    ensure_orphaned_tradition_distinction()

    tradition, _ = Tradition.objects.get_or_create(
        name=_METALLIC_ORDER_TRADITION_NAME,
        defaults={
            "description": (
                "PLACEHOLDER: an ancient Arx tradition whose teachers vanished long "
                "before living memory — its rites are still practiced by those who "
                "carry its name, but no living trainer walks Shroudwatch Academy's "
                "halls. Content-overridable — real lore lives in the private lore repo."
            ),
            "is_active": True,
            "sort_order": 1,
        },
    )

    for beginning in Beginnings.objects.filter(starting_area__realm__name="Arx"):
        BeginningTradition.objects.get_or_create(
            beginning=beginning,
            tradition=tradition,
            defaults={"state": TraditionState.TEACHERS_GONE, "sort_order": 1},
        )

    return tradition


def _seed_sample_cg_world(species: Species, species_khati: Species) -> None:
    """Sample realms/areas/beginnings for a clone with no content repo (#2698).

    Gated behind ``settings.SEED_SAMPLE_CONTENT`` (default OFF). These are
    open-ended world content, not config: maintainers author realms, starting
    areas and beginnings in the content repo, and seeding invented ones here is
    what put "Commoner", "Noble", "Arx City" and "Luxen Port" into that repo via
    ``export_to_content_repo``.

    Kept rather than deleted because a fresh clone without a content repo still
    needs *a* playable starting point, and because the Khati/Human split below
    is what exercises the CG species-filtering UI.
    """
    realm, _ = Realm.objects.get_or_create(
        name="Arx",
        defaults={"description": "The default realm.", "crest_asset": "", "theme": ""},
    )
    realm_luxen, _ = Realm.objects.get_or_create(
        name="Luxen",
        defaults={
            "description": "A sunlit coastal realm of trade and intrigue.",
            "crest_asset": "",
            "theme": "",
        },
    )
    area, _ = StartingArea.objects.get_or_create(
        name="Arx City",
        defaults={
            "description": "The default starting area.",
            "realm": realm,
            "is_active": True,
            "sort_order": 0,
            "access_level": StartingArea.AccessLevel.ALL,
        },
    )
    area_luxen, _ = StartingArea.objects.get_or_create(
        name="Luxen Port",
        defaults={
            "description": "A bustling port city in the Luxen realm.",
            "realm": realm_luxen,
            "is_active": True,
            "sort_order": 1,
            "access_level": StartingArea.AccessLevel.ALL,
        },
    )
    # #2121 — every seeded StartingArea must resolve to a real room (never a
    # silent None spawn). Never overwrite an already-wired room (staff edit).
    if area.default_starting_room_id is None:
        area.default_starting_room = ensure_canonical_fallback_room().room_profile
        area.save(update_fields=["default_starting_room"])
    if area_luxen.default_starting_room_id is None:
        area_luxen.default_starting_room = ensure_canonical_fallback_room().room_profile
        area_luxen.save(update_fields=["default_starting_room"])
    beginnings, _ = Beginnings.objects.get_or_create(
        name="Commoner",
        defaults={
            "description": "A common beginning.",
            "starting_area": area,
            "is_active": True,
            "sort_order": 0,
        },
    )
    beginnings_noble, _ = Beginnings.objects.get_or_create(
        name="Noble",
        defaults={
            "description": "A noble upbringing with known family and standing.",
            "starting_area": area,
            "is_active": True,
            "sort_order": 1,
        },
    )
    beginnings_luxen, _ = Beginnings.objects.get_or_create(
        name="Luxen Commoner",
        defaults={
            "description": "A common beginning in the sunlit port of Luxen.",
            "starting_area": area_luxen,
            "is_active": True,
            "sort_order": 2,
        },
    )
    # Arx beginnings: Human only. Luxen beginnings: Human + Khati.
    # This tests the species-filtering UI — Khati only appears when Luxen
    # is selected as the starting area.
    beginnings.allowed_species.add(species)
    beginnings_noble.allowed_species.add(species)
    beginnings_luxen.allowed_species.add(species)
    beginnings_luxen.allowed_species.add(species_khati)
    _seed_commoner_families(realm)


def seed_character_creation_dev() -> None:
    """Seed the CG config a fresh DB needs to run character creation.

    Idempotent: every write is ``get_or_create`` (or idempotent M2M ``add``);
    safe to re-run; never overwrites an edited row.

    Config only. Open-ended world content — realms, starting areas, beginnings,
    the onboarding codex, the Academy, the orientation mission — lives behind
    ``settings.SEED_SAMPLE_CONTENT`` (default OFF), because maintainers author
    those in the content repo and seeded copies leak into it on export (#2698).
    """
    # species.Species, character_sheets.Gender, and forms.HeightBand/Build are
    # all content-repo-owned (#2698) — looked up via authored_or_sample rather
    # than invented unless SEED_SAMPLE_CONTENT is on. Realms/areas/beginnings
    # are also open-ended world content and stay behind the sample-content flag.
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    species = authored_or_sample(
        Species,
        {"description": "The default species.", "sort_order": 0, "decline_start_age": 60},
        name="Human",
    )
    species_khati = authored_or_sample(
        Species,
        {
            "description": "A feline species known for agility and perception.",
            "sort_order": 1,
        },
        name="Khati",
    )
    if settings.SEED_SAMPLE_CONTENT:
        _seed_sample_cg_world(species, species_khati)
    # The three CG genders (#4022). No "Unspecified": null on the sheet is the
    # unknown gender, and an NPC-only row is authored with is_cg_selectable off.
    authored_or_sample(Gender, {"display_name": "Male"}, key="male")
    authored_or_sample(Gender, {"display_name": "Female"}, key="female")
    authored_or_sample(Gender, {"display_name": "Non-Binary"}, key="non_binary")
    authored_or_sample(
        HeightBand,
        {
            "display_name": "Average",
            "min_inches": 60,
            "max_inches": 74,
            "weight_min": 120,
            "weight_max": 220,
            "is_cg_selectable": True,
        },
        name="average_band",
    )
    authored_or_sample(
        Build,
        {
            "display_name": "Average",
            "weight_factor": Decimal("1.0"),
            "is_cg_selectable": True,
        },
        name="average_build",
    )
    _seed_form_traits(species)
    _seed_form_traits(species_khati)
    _seed_feature_traits()
    if settings.SEED_SAMPLE_CONTENT:
        _seed_sample_infernal()
    _seed_heritages()
    _seed_pronouns()
    # traits.trait is content-repo-owned (#2698) — looked up rather than
    # invented unless SEED_SAMPLE_CONTENT is on. These are the base stat
    # Traits every other check-composing seeder in this repo looks up by
    # name; a real content repo authors them (the ADR-0168 audit found
    # checks.checktype alone at 42 seeded vs. 72 authored rows).
    for stat_name in DEFAULT_STAT_NAMES:
        authored_or_sample(
            Trait,
            {"trait_type": TraitType.STAT, "description": stat_name},
            name=stat_name,
        )
    # Rosters are keyed by roster_type, never by name (#2728) — and creating them
    # by name alone would now violate the NOT NULL + vocabulary CheckConstraint on
    # roster_type. ensure_rosters() creates all seven canonical shelves idempotently.
    ensure_rosters()
    _seed_cg_explanations()
    ensure_tradition_training_distinction()
    ensure_somehow_always_broke_distinction()
    _seed_sun_sensitive_species()
    _seed_appetite_content()
    _seed_moon_content()
    if not settings.SEED_SAMPLE_CONTENT:
        return
    # Named world content — authored in the content repo by maintainers, so
    # only invented here for a clone that has none (#2698).
    TarotCard.objects.get_or_create(
        name="The Fool",
        defaults={
            "arcana_type": ArcanaType.MAJOR,
            "rank": 0,
            "latin_name": "Fatui",
        },
    )
    Path.objects.get_or_create(
        name="The Wanderer",
        defaults={
            "description": "A default path.",
            "stage": PathStage.PROSPECT,
            "minimum_level": 1,
            "is_active": True,
        },
    )
    seed_onboarding_codex()
    seed_beginning_traditions()
    ensure_shroudwatch_academy()
    ensure_durance_registration_ritual()
    ensure_orientation_mission()
    seed_metallic_order_tradition()


def ensure_somehow_always_broke_distinction():
    """Seed the 'Somehow Always Broke' economic distinction + its drain (#2613).

    A large negative (``cost_per_rank=-50``) that a player takes so their
    perpetually-broke concept cannot be undone by another player's generosity —
    a consent mechanic (like the antagonism register #2170), not a balance knob.
    ``max_rank=1``. Personality category per Apostate's ruling (the flaw reads as
    a trait — compulsion, recklessness, the addictions the description names).

    The mechanic lives in the ``DistinctionPurseDrain`` sidecar
    (``100% / floor 0``): the two weekly cron tasks empty every holder's purse
    down to just that week's income.

    ``distinctions.distinctioncategory``/``distinction`` are content-repo-owned
    (#2698) — each is looked up via ``authored_or_sample`` and invented only
    under ``SEED_SAMPLE_CONTENT``; this can return ``None`` when the row isn't
    authored and sampling is off, in which case the drain sidecar (config, not
    content — ``currency.DistinctionPurseDrain`` isn't in ``CONTENT_MODELS``) is
    skipped too, since it has nothing to key off. The drain row's own
    ``get_or_create`` never overwrites a staff-adjusted ``drain_percent``.
    """
    from world.currency.models import DistinctionPurseDrain  # noqa: PLC0415
    from world.distinctions.models import Distinction, DistinctionCategory  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    category = authored_or_sample(
        DistinctionCategory,
        {
            "name": "Personality",
            "description": (
                "Distinctions rooted in a character's temperament, habits, and compulsions."
            ),
        },
        slug="personality",
    )
    if category is None:
        return None
    distinction = authored_or_sample(
        Distinction,
        {
            "name": "Somehow Always Broke",
            "category": category,
            "description": (
                "To the exasperation of all that know them, they somehow find a way to "
                "spend, waste or lose all money that finds a way into their possession, "
                "without fail. It could be for any number of reasons, from unfettered "
                "addictions to preposterous luck, but they will go broke again."
            ),
            "cost_per_rank": -50,
            "max_rank": 1,
        },
        slug="somehow-always-broke",
    )
    if distinction is None:
        return None
    DistinctionPurseDrain.objects.get_or_create(
        distinction=distinction,
        defaults={"drain_percent": 100, "floor_coppers": 0},
    )
    return distinction


def _seed_sun_sensitive_species() -> None:
    """#2846: sun-sensitive species with distinction-anchored bane/allergy wiring.

    EVERY row here — the Bane/Allergy: Sunlight distinctions (+ category and
    tags), the species rows, their Minor Gifts, and the SpeciesGiftGrant
    wiring — is content-repo-owned (#2698): looked up via
    ``authored_or_sample``, invented (with PLACEHOLDER prose) only under
    ``SEED_SAMPLE_CONTENT``. Mirrors ``ensure_tradition_training_distinction``
    above; tests/E2E use ``world.species.factories.ensure_sunlight_distinctions``
    (a fixture ensure, deliberately NOT called from any seeder).

    All four are deliberately LEAF species (no parent links) — playability is
    derived leaf-ness, so parenting Dhampir under Vampire would silently retire
    Vampire from chargen. Beginnings gating (Ariwn origins; Nox'alfar also via
    Arx Sleeper/Misbegotten) is a content pass tracked on the spec issue.
    """
    from world.distinctions.models import (  # noqa: PLC0415
        Distinction,
        DistinctionCategory,
        DistinctionTag,
    )
    from world.magic.constants import GiftKind  # noqa: PLC0415
    from world.magic.models.gifts import Gift  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415
    from world.species.models import SpeciesGiftGrant  # noqa: PLC0415
    from world.species.sun_constants import (  # noqa: PLC0415
        SUN_ALLERGY_CG_COST,
        SUN_ALLERGY_SLUG,
        SUN_ALLERGY_TAG,
        SUN_BANE_CG_COST,
        SUN_BANE_SLUG,
        SUN_BANE_TAG,
    )

    category = authored_or_sample(
        DistinctionCategory,
        {
            "name": "Drawbacks",
            "description": _DISADVANTAGE_CATEGORY_DESCRIPTION,
        },
        slug="drawbacks",
    )

    def _sun_distinction(slug: str, *, tag: tuple[str, str], name: str, cost: int, desc: str):
        if category is None:
            return None
        tag_slug, tag_name = tag
        tag_row = authored_or_sample(DistinctionTag, {"name": tag_name}, slug=tag_slug)
        distinction = authored_or_sample(
            Distinction,
            {
                "name": name,
                "description": desc,
                "category": category,
                "cost_per_rank": cost,
                "max_rank": 1,
            },
            slug=slug,
        )
        if distinction is not None and tag_row is not None:
            distinction.tags.add(tag_row)
        return distinction

    bane = _sun_distinction(
        SUN_BANE_SLUG,
        tag=(SUN_BANE_TAG, "Sun Bane"),
        name="Bane: Sunlight",
        cost=SUN_BANE_CG_COST,
        desc="PLACEHOLDER: direct sunlight is anathema — without heavy precautions it "
        "burns, and even covered you are diminished under the open sky.",
    )
    allergy = _sun_distinction(
        SUN_ALLERGY_SLUG,
        tag=(SUN_ALLERGY_TAG, "Sun Allergy"),
        name="Allergy: Sunlight",
        cost=SUN_ALLERGY_CG_COST,
        desc="PLACEHOLDER: direct sunlight sickens you — cover up or keep to the "
        "shade, or it will do far worse than sicken.",
    )
    if bane is not None and allergy is not None:
        bane.mutually_exclusive_with.add(allergy)

    rows = (
        (
            "Vampire",
            bane,
            20,
            "PLACEHOLDER: the night's aristocracy of Ariwn — direct sunlight is their bane.",
        ),
        (
            "Dhampir",
            allergy,
            21,
            "PLACEHOLDER: mortal-blooded scions of vampire lines — the sun "
            "sickens rather than slays.",
        ),
        (
            "Nox'alfar",
            allergy,
            22,
            "PLACEHOLDER: the night elves — reachable in Arx as Sleepers and "
            "Misbegotten; daylight is an allergy, not a bane.",
        ),
        (
            "Lycan",
            None,
            23,
            "PLACEHOLDER: shapeshifters of Ariwn — the sun holds no terror; "
            "the moon is another spec (#2845).",
        ),
    )
    for name, sun_distinction, sort_order, description in rows:
        species = authored_or_sample(
            Species,
            {"description": description, "sort_order": sort_order},
            name=name,
        )
        if species is None or sun_distinction is None:
            continue
        gift = authored_or_sample(
            Gift,
            {
                "kind": GiftKind.MINOR,
                "description": f"PLACEHOLDER: the minor gift of the {name} blood.",
            },
            name=f"{name} Blood",
        )
        if gift is None:
            continue
        authored_or_sample(
            SpeciesGiftGrant,
            {"drawback_distinction": sun_distinction, "cg_point_cost": 0},
            species=species,
            gift=gift,
        )


def _seed_shade_content(appetite_factory) -> None:
    """The Shade anchor distinction + its daily drain (#2853 "Shade content time").

    Deferred at #2853 with the note that the Shade's upkeep "rides its own
    distinction wiring at Shade content time"; #2862's review found nothing
    ever created either row, so the undead half of the economy was unreachable.
    """
    from world.magic.models.appetites import AppetitePeriod, AppetiteUpkeep  # noqa: PLC0415
    from world.species.appetites import SHADE_SLUG, SHADE_TAG  # noqa: PLC0415

    shade = appetite_factory(
        SHADE_SLUG,
        tag=(SHADE_TAG, "Shade Undeath"),
        name="Undeath: Shade",
        desc="PLACEHOLDER: the cold that replaced your life — it leaks, daily, "
        "and only stolen warmth answers it.",
    )
    if shade is None:
        return
    AppetiteUpkeep.objects.get_or_create(
        distinction=shade,
        defaults={
            "period": AppetitePeriod.DAILY,
            "amount": 1,
            "floor_percent": 0,
        },
    )


def _seed_appetite_content() -> None:
    """#2853: appetite distinctions, upkeep config, Vesperi, and species grants.

    Content-model rows (distinctions, tags, species, gifts, grants) route
    through ``authored_or_sample`` (#2698 — invented only under
    ``SEED_SAMPLE_CONTENT``); the ``AppetiteUpkeep`` config sidecar is
    mechanics (not in CONTENT_MODELS, mirrors ``DistinctionPurseDrain``) and is
    get_or_create'd whenever its distinction resolves. The Shade condition is a
    runtime ensure (``world.species.factories.ensure_shade_condition``), never
    seeded here. Vulpi already ships in the khati fixture; Vesperi is the new
    eighth subspecies (ruled 2026-07-30), skipped when Khati isn't authored.
    """
    from world.distinctions.models import (  # noqa: PLC0415
        Distinction,
        DistinctionCategory,
        DistinctionTag,
    )
    from world.magic.constants import GiftKind  # noqa: PLC0415
    from world.magic.models.appetites import AppetitePeriod, AppetiteUpkeep  # noqa: PLC0415
    from world.magic.models.gifts import Gift  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415
    from world.species.appetites import (  # noqa: PLC0415
        APPETITE_BLOOD_SLUG,
        APPETITE_BLOOD_TAG,
        APPETITE_ESSENCE_SLUG,
        APPETITE_ESSENCE_TAG,
    )
    from world.species.models import SpeciesGiftGrant  # noqa: PLC0415

    category = authored_or_sample(
        DistinctionCategory,
        {
            "name": "Drawbacks",
            "description": _DISADVANTAGE_CATEGORY_DESCRIPTION,
        },
        slug="drawbacks",
    )

    def _appetite(slug: str, *, tag: tuple[str, str], name: str, desc: str):
        if category is None:
            return None
        tag_slug, tag_name = tag
        tag_row = authored_or_sample(DistinctionTag, {"name": tag_name}, slug=tag_slug)
        distinction = authored_or_sample(
            Distinction,
            {
                "name": name,
                "description": desc,
                "category": category,
                "cost_per_rank": 0,
                "max_rank": 1,
            },
            slug=slug,
        )
        if distinction is not None and tag_row is not None:
            distinction.tags.add(tag_row)
        return distinction

    blood = _appetite(
        APPETITE_BLOOD_SLUG,
        tag=(APPETITE_BLOOD_TAG, "Blood Appetite"),
        name="Appetite: Blood",
        desc="PLACEHOLDER: living blood sustains you — anima comes from the bite, never from rest.",
    )
    essence = _appetite(
        APPETITE_ESSENCE_SLUG,
        tag=(APPETITE_ESSENCE_TAG, "Essence Appetite"),
        name="Appetite: Essence",
        desc="PLACEHOLDER: the living warmth of others sustains you — anima "
        "comes through touch and glamour, never from rest.",
    )
    if blood is not None:
        AppetiteUpkeep.objects.get_or_create(
            distinction=blood,
            defaults={
                "period": AppetitePeriod.WEEKLY,
                "amount": 1,
                "floor_percent": 10,
            },
        )

    # #2862 gap close: the Shade's own anchor + daily-drain config (see
    # _seed_shade_content) — the undead branch previously had no production
    # rows at all, only test factories, so a Shade could never drain.
    _seed_shade_content(_appetite)

    khati = Species.objects.filter(name="Khati").first()
    if khati is not None:
        authored_or_sample(
            Species,
            {
                "description": (
                    "PLACEHOLDER: khati of the vesper line — heirs of the "
                    "Vespers, rare and possibly extinct magical animals."
                ),
                "sort_order": 18,
                "parent": khati,
            },
            name="Vesperi",
        )

    grant_rows = (
        ("Vampire", blood, "Vampire Hunger"),
        ("Dhampir", blood, "Dhampir Hunger"),
        ("Vulpi", essence, "Vulpi Glamour"),
        ("Vesperi", essence, "Vesper Glamour"),
    )
    for species_name, distinction, gift_name in grant_rows:
        if distinction is None:
            continue
        species = Species.objects.filter(name=species_name).first()
        if species is None:
            continue
        gift = authored_or_sample(
            Gift,
            {
                "kind": GiftKind.MINOR,
                "description": f"PLACEHOLDER: the hunger-gift of the {species_name}.",
            },
            name=gift_name,
        )
        if gift is None:
            continue
        authored_or_sample(
            SpeciesGiftGrant,
            {"drawback_distinction": distinction, "cg_point_cost": 0},
            species=species,
            gift=gift,
        )


def _seed_moon_content() -> None:
    """Moon-bound distinction + The Wolf's Fury Lycan gift grant (#2845).

    Mirrors the appetite seeder: tag-anchored drawback distinction (ADR-0179),
    MINOR gift, and a SpeciesGiftGrant stamping both on Lycans at CG. The gift
    name was ruled by ApostateCD (TehomCD may rename in his species-gift pass).
    """
    from world.distinctions.models import (  # noqa: PLC0415
        Distinction,
        DistinctionCategory,
        DistinctionTag,
    )
    from world.magic.constants import GiftKind  # noqa: PLC0415
    from world.magic.models.gifts import Gift  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415
    from world.species.models import SpeciesGiftGrant  # noqa: PLC0415
    from world.species.moon_provisioning import (  # noqa: PLC0415
        SEED_LYCAN_GIFT_NAME,
        SEED_MOON_BOUND_SLUG,
        SEED_MOON_BOUND_TAG,
        ensure_lycan_blood_condition,
        ensure_moon_control_loss_trigger,
    )

    category = authored_or_sample(
        DistinctionCategory,
        {
            "name": "Drawbacks",
            "description": _DISADVANTAGE_CATEGORY_DESCRIPTION,
        },
        slug="drawbacks",
    )
    if category is None:
        return
    tag_row = authored_or_sample(DistinctionTag, {"name": "Moon-Bound"}, slug=SEED_MOON_BOUND_TAG)
    distinction = authored_or_sample(
        Distinction,
        {
            "name": "Moon-Bound",
            "description": (
                "PLACEHOLDER: the moon pulls at the beast in you — under a bright "
                "open night sky, control is a thing you must hold, not a thing you have."
            ),
            "category": category,
            "cost_per_rank": 0,
            "max_rank": 1,
        },
        slug=SEED_MOON_BOUND_SLUG,
    )
    if distinction is not None and tag_row is not None:
        distinction.tags.add(tag_row)
    lycan = Species.objects.filter(name="Lycan").first()
    if lycan is None or distinction is None:
        return
    gift = authored_or_sample(
        Gift,
        {
            "kind": GiftKind.MINOR,
            "description": (
                "PLACEHOLDER: the shapeshifter's gift — the battle form, and "
                "mastery over the moon's pull as it is threaded up."
            ),
        },
        name=SEED_LYCAN_GIFT_NAME,
    )
    if gift is None:
        return
    grant = authored_or_sample(
        SpeciesGiftGrant,
        {"drawback_distinction": distinction, "cg_point_cost": 0},
        species=lycan,
        gift=gift,
    )
    if grant is None:
        return
    # Lycan blood (#4802): the vulnerability the moon trigger hangs on. It is made only
    # for a grant with no drawback; the trigger hangs on whatever the grant carries.
    if grant.drawback_condition_id is None:
        grant.drawback_condition = ensure_lycan_blood_condition()
        grant.save(update_fields=["drawback_condition"])
    ensure_moon_control_loss_trigger()


def _seed_cg_explanations() -> None:
    """Look up every ``CGExplanation`` row named in ``CG_EXPLANATION_COPY`` (#2162, #2698).

    ``character_creation.cgexplanation`` is content-repo-owned (#2698) — each
    key is looked up via ``authored_or_sample`` and invented only under
    ``SEED_SAMPLE_CONTENT``. Most keys here already have an authored
    counterpart in the content repo; the five ``*_lore_intro``/
    ``path_lore_durance`` keys currently do not, and are skipped (logged) —
    same as any other missing content row — until the content repo authors
    them. Unlike the retired ``update_or_create`` shape, a staff edit to an
    already-seeded row now survives a re-run (the #2698 second guard forbids
    resyncing a content-model row on every press).
    """
    from world.character_creation.models import CGExplanation  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    for key, text in CG_EXPLANATION_COPY.items():
        authored_or_sample(CGExplanation, {"text": text}, key=key)


def seed_onboarding_codex() -> None:
    """Seed placeholder codex entries for lore onboarding (#2430).

    Creates a "The World" category with subjects and 3 featured public
    entries so the front-page FeaturedLore component and CG CodexTerm links
    have data in dev. Real authored prose ships from arx2-lore via
    CONTENT_MODELS; these are content-overridable placeholders.
    """
    from world.codex.models import (  # noqa: PLC0415
        CodexCategory,
        CodexEntry,
        CodexSubject,
    )

    category, _ = CodexCategory.objects.get_or_create(
        name="The World",
        defaults={
            "description": "Core lore about the Gifted, the Durance, and the Shroud.",
        },
    )

    subject, _ = CodexSubject.objects.get_or_create(
        category=category,
        parent=None,
        name="The Gifted",
        defaults={"description": "Who the Gifted are and what their world means."},
    )

    entries_data = [
        {
            "name": "The Gifted",
            "summary": "Those who carry magic in their blood and stand bound to the Durance.",
            "lore_content": (
                "The Gifted are the magic-bearing souls of this world. "
                "They are not a people or a nation but a condition — born "
                "with the power to touch the Shroud and shape what lies "
                "beyond it. Every Gifted life is measured by the Durance, "
                "the arc of trials that tests and shapes them."
            ),
            "featured_order": 1,
        },
        {
            "name": "The Durance",
            "summary": "The life-arc of trials that defines every Gifted.",
            "lore_content": (
                "The Durance is the arc of a Gifted life — the trials, "
                "rituals, and ordeals that shape who they become. It "
                "begins with the testament, the words spoken at the rite "
                "of entry: 'One stands before us in Durance. Speak thy "
                "name and testament.'"
            ),
            "featured_order": 2,
        },
        {
            "name": "The Shroud",
            "summary": "The thinning veil between what is and what should not be.",
            "lore_content": (
                "The Shroud is the veil between the world as it is and "
                "the world as it should not be. It thins where the Gifted "
                "gather, and through its tears come the powers and perils "
                "that define their lives."
            ),
            "featured_order": 3,
        },
    ]

    for data in entries_data:
        CodexEntry.objects.update_or_create(
            subject=subject,
            name=data["name"],
            defaults={
                "summary": data["summary"],
                "lore_content": data["lore_content"],
                "is_public": True,
                "is_featured": True,
                "featured_order": data["featured_order"],
            },
        )


# ---------------------------------------------------------------------------
# Appearance traits (FormTrait / FormTraitOption / SpeciesFormTrait)
# ---------------------------------------------------------------------------

# Each entry is (trait_name, display_name, trait_type, is_cosmetic, [options]).
# Options are (name, display_name) tuples. These are the minimum viable
# appearance choices a player needs to complete the Appearance stage of CG.
_APPEARANCE_TRAITS: tuple[tuple[str, str, str, bool, tuple[tuple[str, str], ...]], ...] = (
    (
        "hair_color",
        "Hair Color",
        FormTraitType.COLOR,
        True,
        (
            ("black", "Black"),
            ("brown", "Brown"),
            ("blonde", "Blonde"),
            ("red", "Red"),
            ("auburn", "Auburn"),
            ("white", "White"),
            ("gray", "Gray"),
            # #2632 — basic chromatic dye colors (a magical world dyes freely;
            # each has a matching "<Color> Dye" bottle in world.seeds.styling).
            ("blue", "Blue"),
            ("green", "Green"),
            ("yellow", "Yellow"),
            ("violet", "Violet"),
            ("orange", "Orange"),
            # #2632 umbrella value: honest one-word form for multi-colored hair
            # (streaks, ornate dye work) — the descriptor carries the specifics;
            # under descriptor concealment a viewer still sees the true,
            # memorable fact ("multihued") without the detail.
            ("multihued", "Multihued"),
            # #3739 umbrella value: a colour no species carries, taken only on a
            # trait that holds a striking feature (#5283). Kept out of every CG
            # palette by ``forms.services.get_cg_form_options`` and reached through
            # the widened list instead, so the normalized layer stays honest under
            # concealment the way Multihued does.
            ("unnatural", "Unnatural"),
            # #2632 — magical shimmer, distinct from mundane multihued combos;
            # set by Prism's Dye ("blended with magical light").
            ("prismatic", "Prismatic"),
        ),
    ),
    (
        "hair_style",
        "Hair Style",
        FormTraitType.STYLE,
        True,
        (
            # PLACEHOLDER style list (#2632) — staff/content can extend freely.
            ("loose", "Loose"),
            ("braided", "Braided"),
            ("cropped", "Cropped"),
            ("swept_up", "Swept Up"),
            ("shaved", "Shaved"),
        ),
    ),
    (
        "eye_color",
        "Eye Color",
        FormTraitType.COLOR,
        # Cosmetic as of #2632 (ApostateCD ruling via the approved spec): eye
        # color has no mundane restyle path — the enchanted-lens ItemTemplate
        # is the gate, because the item IS the gate.
        True,
        (
            ("brown", "Brown"),
            ("blue", "Blue"),
            ("green", "Green"),
            ("gray", "Gray"),
            ("hazel", "Hazel"),
            # #2632 umbrella value: heterochromia — the descriptor names the
            # pair ("one blue, one amber"); the one-word form stays honest.
            ("mismatched", "Mismatched"),
            # #3739 — see hair_color's note: off-species colour, on a striking feature.
            ("unnatural", "Unnatural"),
        ),
    ),
    (
        "skin_tone",
        "Skin Tone",
        FormTraitType.COLOR,
        False,
        (
            ("fair", "Fair"),
            ("light", "Light"),
            ("medium", "Medium"),
            ("tan", "Tan"),
            ("dark", "Dark"),
            # #3739 — see hair_color's note: off-species colour, on a striking feature.
            ("unnatural", "Unnatural"),
        ),
    ),
)


# Structural species-identity traits (#2815). Seeded as traits + options only —
# NO default species links, because required markers (horns, wings, fangs) are
# per-species facts: content authors them via SpeciesFormTrait(is_required=True)
# with the species' allowed variants. Trait/option NAMES mirror the canonical
# content-repo vocabulary (ear_type/horn_type/tail_type/wing_type/fangs/claws/
# facial_markings) — the sample tier is a strict subset, never a rename.
_FEATURE_TRAITS: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = (
    (
        "ear_type",
        "Ear Type",
        (
            ("normal", "Normal"),
            ("pointed", "Pointed"),
            ("feline", "Feline"),
            ("fox", "Fox"),
        ),
    ),
    (
        "fangs",
        "Fangs",
        (("no", "No"), ("yes", "Yes")),
    ),
    (
        "claws",
        "Claws",
        (("no", "No"), ("yes", "Yes")),
    ),
    (
        "tail_type",
        "Tail Type",
        (
            ("none", "None"),
            ("short", "Short"),
            ("long", "Long"),
            ("feline", "Feline"),
        ),
    ),
    (
        "wing_type",
        "Wing Type",
        (
            ("none", "None"),
            ("bat_large", "Large Bat-like"),
            ("feather_white", "White Feathered"),
        ),
    ),
    (
        "horn_type",
        "Horn Type",
        (
            ("none", "None"),
            ("small_curved", "Small Curved"),
            ("spiral", "Spiral"),
        ),
    ),
    (
        "facial_markings",
        "Facial Markings",
        (("none", "None"), ("runic_pattern", "Runic Pattern")),
    ),
)


def _seed_feature_traits() -> None:
    """Seed structural FEATURE traits + options, unlinked to any species (#2815).

    Content-repo-owned like the color traits — ``authored_or_sample`` rows,
    invented only under ``SEED_SAMPLE_CONTENT``. Species links (with
    ``is_required``/palette gating) are authored per species; the sample tier
    demonstrates the pattern via ``_seed_sample_infernal``.
    """
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    base_sort = len(_APPEARANCE_TRAITS)
    for sort_idx, (name, display_name, options) in enumerate(_FEATURE_TRAITS):
        trait = authored_or_sample(
            FormTrait,
            {
                "display_name": display_name,
                "trait_type": FormTraitType.FEATURE,
                "is_cosmetic": False,
                "sort_order": base_sort + sort_idx,
            },
            name=name,
        )
        if trait is None:
            continue
        for opt_sort_idx, (opt_name, opt_display) in enumerate(options):
            authored_or_sample(
                FormTraitOption,
                {"display_name": opt_display, "sort_order": opt_sort_idx},
                trait=trait,
                name=opt_name,
            )


def _seed_sample_infernal() -> None:
    """Sample Infernal demonstrating heredity gating (#2815). SAMPLE tier only.

    Required horns + tail (species identity markers) and a restricted color
    palette, so excluded colors are legible on a fresh clone: an
    Infernal-listed child of a human parent taking "blonde" hair or "hazel"
    eyes is visibly carrying human blood. Real rosters/palettes are
    content-repo authored.
    """
    infernal, _ = Species.objects.get_or_create(
        name="Infernal",
        defaults={
            "description": "PLACEHOLDER — a species marked by horns and tail.",
            "sort_order": 2,
        },
    )

    def _link(
        trait_name: str, *, required: bool = False, allowed: tuple[str, ...] | None = None
    ) -> None:
        trait = FormTrait.objects.filter(name=trait_name).first()
        if trait is None:
            return
        link, _ = SpeciesFormTrait.objects.get_or_create(
            species=infernal,
            trait=trait,
            defaults={"is_available_in_cg": True, "is_required": required},
        )
        if allowed and not link.allowed_options.exists():
            options = FormTraitOption.objects.filter(trait=trait, name__in=allowed)
            link.allowed_options.set(options)

    _link("horn_type", required=True, allowed=("small_curved", "spiral"))
    _link("tail_type", required=True, allowed=("short", "long"))
    _link("hair_color", allowed=("black", "red", "white", "violet"))
    _link("eye_color", allowed=("green", "gray", "mismatched"))
    _link("skin_tone", allowed=("medium", "tan", "dark"))
    _link("hair_style")


def _seed_form_traits(species: Species | None) -> None:
    """Seed FormTrait, FormTraitOption, and SpeciesFormTrait for the given species.

    Creates the minimum viable appearance options for character creation.
    Each trait is linked to the species via SpeciesFormTrait with
    ``is_available_in_cg=True`` and no ``allowed_options`` restriction
    (all options are available).

    ``forms.formtrait``/``formtraitoption``/``speciesformtrait`` are
    content-repo-owned (#2698) — each row is looked up via
    ``authored_or_sample`` and invented only under ``SEED_SAMPLE_CONTENT``.
    When a trait isn't authored, its options and species link are skipped
    entirely — nothing to hang them off. When ``species`` is ``None``
    (``species.Species`` itself isn't authored and sampling is off), the
    species link is skipped but trait/option content still seeds normally.
    """
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    for sort_idx, (name, display_name, trait_type, is_cosmetic, options) in enumerate(
        _APPEARANCE_TRAITS
    ):
        trait = authored_or_sample(
            FormTrait,
            {
                "display_name": display_name,
                "trait_type": trait_type,
                "is_cosmetic": is_cosmetic,
                "sort_order": sort_idx,
            },
            name=name,
        )
        if trait is None:
            continue
        for opt_sort_idx, (opt_name, opt_display) in enumerate(options):
            authored_or_sample(
                FormTraitOption,
                {
                    "display_name": opt_display,
                    "sort_order": opt_sort_idx,
                    # A first-pass colour for a colour option (#5241); blank otherwise.
                    "color_hex": default_swatch(name, opt_name),
                },
                trait=trait,
                name=opt_name,
            )
        if species is not None:
            authored_or_sample(
                SpeciesFormTrait,
                {"is_available_in_cg": True},
                species=species,
                trait=trait,
            )
    _wire_composite_options()
    _wire_unnatural_options()


#: Trait → the umbrella option blends resolve to (#2632). Wired after options
#: exist so composite_option can point at the seeded row.
_COMPOSITE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("hair_color", "multihued"),
    ("eye_color", "mismatched"),
)

#: Trait → its off-species umbrella option (#3739). Same shape as
#: ``_COMPOSITE_OPTIONS`` and wired the same way, but the two mean different
#: things: a composite option is a legal species value that names a blend, while
#: the unnatural option is outside every palette and reachable only on a trait
#: the draft holds a striking feature on (#5283).
_UNNATURAL_OPTIONS: tuple[tuple[str, str], ...] = (
    ("hair_color", "unnatural"),
    ("eye_color", "unnatural"),
    ("skin_tone", "unnatural"),
)


def _wire_composite_options() -> None:
    """Point each blendable trait at its umbrella option (idempotent)."""
    for trait_name, option_name in _COMPOSITE_OPTIONS:
        trait = FormTrait.objects.filter(name=trait_name).first()
        if trait is None or trait.composite_option_id is not None:
            continue
        option = FormTraitOption.objects.filter(trait=trait, name=option_name).first()
        if option is not None:
            trait.composite_option = option
            trait.save(update_fields=["composite_option"])


def _wire_unnatural_options() -> None:
    """Point each colour trait at its off-species umbrella option (idempotent, #3739).

    Fill-if-empty, like ``_wire_composite_options``: a content repo that authored a
    different umbrella row keeps it, and a re-seed never overwrites the pointer.
    """
    for trait_name, option_name in _UNNATURAL_OPTIONS:
        trait = FormTrait.objects.filter(name=trait_name).first()
        if trait is None or trait.unnatural_option_id is not None:
            continue
        option = FormTraitOption.objects.filter(trait=trait, name=option_name).first()
        if option is not None:
            trait.unnatural_option = option
            trait.save(update_fields=["unnatural_option"])


# ---------------------------------------------------------------------------
# Heritage
# ---------------------------------------------------------------------------

_HERITAGES: tuple[tuple[str, str, bool, bool, str, date | None], ...] = (
    # (name, description, is_special, family_known, family_display, first_appeared_ic)
    (
        "Normal",
        "A standard upbringing with known family and origins.",
        False,
        True,
        "",
        None,
    ),
    (
        "Sleeper",
        "Awakened from magical slumber with unknown origins.",
        True,
        False,
        "Unknown",
        None,
    ),
    (
        "Misbegotten",
        "Born from the Tree of Souls with no parents.",
        True,
        False,
        "Discoverable in play",
        # The first Misbegotten were born in 980 AS (Dan, 2026-09-06, #3663); CG
        # caps their age at the whole IC years elapsed since.
        date(980, 1, 1),
    ),
)


def _seed_heritages() -> None:
    """Seed canonical Heritage rows for the Lineage stage of CG."""
    for name, description, is_special, family_known, family_display, first_appeared in _HERITAGES:
        Heritage.objects.get_or_create(
            name=name,
            defaults={
                "description": description,
                "is_special": is_special,
                "family_known": family_known,
                "family_display": family_display,
                "first_appeared_ic": first_appeared,
            },
        )


# ---------------------------------------------------------------------------
# Pronouns
# ---------------------------------------------------------------------------

_PRONOUNS: tuple[tuple[str, str, str, str, str, bool], ...] = (
    # (key, display_name, subject, object, possessive, is_default)
    ("he_him", "He/Him", "he", "him", "his", False),
    ("she_her", "She/Her", "she", "her", "hers", False),
    ("they_them", "They/Them", "they", "them", "theirs", False),
)


def _seed_pronouns() -> None:
    """Seed canonical Pronouns rows for the Identity stage of CG."""
    for key, display_name, subject, obj, possessive, is_default in _PRONOUNS:
        Pronouns.objects.get_or_create(
            key=key,
            defaults={
                "display_name": display_name,
                "subject": subject,
                "object": obj,
                "possessive": possessive,
                "is_default": is_default,
            },
        )


# ---------------------------------------------------------------------------
# Commoner families
# ---------------------------------------------------------------------------

_COMMONER_FAMILIES: tuple[str, ...] = (
    "The Vintners",
    "The Ironwrights",
    "The Millers",
)


def _seed_commoner_families(realm: Realm) -> None:
    """Seed at least one commoner family per realm for the Lineage stage.

    Players with the "Normal" heritage need a family to claim during CG.
    These are placeholder commoner families — staff can rename or add
    noble houses via the admin.
    """
    commoner_kind = ensure_family_kinds()[COMMONER_KIND_NAME]
    for name in _COMMONER_FAMILIES:
        Family.objects.get_or_create(
            name=name,
            defaults={
                "kind": commoner_kind,
                "description": f"A commoner family of {realm.name}.",
                "is_playable": True,
                "origin_realm": realm,
            },
        )
