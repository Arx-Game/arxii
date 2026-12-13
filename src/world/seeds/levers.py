"""Author the lever categories and their targets on a dev or E2E database (#4394, #4396).

``ModifierCategory``/``ModifierTarget`` are content-repo owned (#2698): on production staff
author these rows (the admin, or the content repo's export), so this looks them up and only
creates them when ``SEED_SAMPLE_CONTENT`` is on, the same shape as ``ensure_menace_target``.
A missing row makes its lever read as 0, nothing else.
"""

from __future__ import annotations

from world.mechanics.constants import LEVER_TARGETS
from world.secrets.constants import (
    GOAL_ENTRY_NAMES,
    LIKE_ENTRY_NAMES,
    STRUGGLE_ENTRY_NAMES,
    all_of_entries,
    one_of_entries,
)


def category_descriptions() -> dict[str, str]:
    """What each lever category does, as staff read it on the category's own row.

    A description that names a like, a struggle or a goal takes the name from that kind's
    row in ``world.secrets.constants``.
    """
    like, struggle, goal = LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES, GOAL_ENTRY_NAMES
    return {
        "income": "Percent change to what a character personally collects (allowance, assets).",
        "reputation_gain": "Percent change to reputation gained with societies and organizations.",
        "relationship_gain": "Percent change to affection a character's regard gains.",
        "comfort": (
            "Flat shift, in comfort levels, to the comfort a residence yields the character."
        ),
        "fatigue_cost": (
            "Percent change to the fatigue an action charges the character: the general target "
            "for every pool, and one target for each pool beside it."
        ),
        "disguise_sight": (
            "Sight through a mask: a kind's target total eases the identification check against "
            "a disguise of that kind."
        ),
        "study": (
            "Studying someone: discreet_study makes the target's roll to notice the holder's "
            "invasive study harder; sense_being_studied makes the holder's roll to notice "
            "being studied easier. Points on that roll."
        ),
        "self_teaching": (
            "Teaching herself magic: a positive total lets the character allocate weekly "
            "training on a Magic skill with no mentor. Yes or no; a larger value adds nothing."
        ),
        "goal_points": (
            "Flat changes to goals: the total of goal points, the most one goal may hold, an "
            "amount added to the goal named on a check, and the draws of a goal's bonus a day."
        ),
        "reverie": (
            "Flat changes to reveries: the most a character holds, and how many "
            f"{all_of_entries(like, struggle, goal)} each pay in a game week."
        ),
        "tagged_check_tier": (
            f"Difficulty tiers added to a check its player says is about {like.with_article} "
            f"or about {struggle.with_article}. A negative total makes the check easier."
        ),
        "crashout": (
            "Percent change to the fatigue a crashout adds: a failed roll its player said is "
            f"about {one_of_entries(goal, like, struggle)}."
        ),
        "fatigue_capacity": "Flat change, in points, to the capacity of one fatigue pool.",
        "fatigue_regain": (
            "Percent change to the fatigue one pool gets back: at the regain every 8 "
            "in-character hours and at a wipe by Sleep or Rest. A condition can carry it too."
        ),
        "gear_percent": (
            "Percent change to what worn crafted pieces give one quality (allure, majesty), "
            "on their summed total and rounded down. Cards and other bonuses are not scaled."
        ),
        "social_defense": (
            "Difficulty tiers added to a social check made against the character: on every "
            "such check, only on a subtle one, or only from someone the character has a "
            "relationship thread with. A negative total makes the check easier."
        ),
        "thread_cost": (
            "What a thread anchored on a relationship costs its owner: a percent on the points "
            "each level costs to grow, and resonance added to what pulling it costs."
        ),
        "reputation_loss": (
            "Percent change to reputation lost with societies and organizations. A loss "
            "never becomes a gain."
        ),
        "fame_gain": "Percent change to fame a character gains. Fame lost is never scaled.",
        "check_rank": (
            "Ranks added to the roller's rank on a check whose category is social, before the "
            "rank is compared with the difficulty."
        ),
        "tagged_development": (
            f"Development points a successful check about {struggle.with_article}, or about "
            f"{like.with_article}, pays the "
            "skill it checked: once for the roll and once more for each player who nominated "
            "its interaction. Paid in the weekly run, up to a weekly cap by level."
        ),
        "tagged_resonance": (
            "Resonance added, once, to what marking an act pays when the act's roll was about "
            f"{one_of_entries(like, struggle)}, or about {goal.with_article}."
        ),
    }


def ensure_aspect_targets() -> None:
    """One aspect-category target per ``Aspect`` row (#4827), through ``ensure_aspect_target``.

    ``ModifierTarget`` rows are content (#2698), so this invents them only when sample
    content is on, the same rule as ``ensure_lever_targets``. On production the Aspect
    admin's save makes an Aspect's target (``AspectAdmin.save_model``).
    """
    from world.classes.models import Aspect  # noqa: PLC0415
    from world.mechanics.services import ensure_aspect_target  # noqa: PLC0415
    from world.seeds.sample_content import sample_content_enabled  # noqa: PLC0415

    if not sample_content_enabled():
        return
    for aspect in Aspect.objects.all():
        ensure_aspect_target(aspect)


def ensure_lever_targets() -> None:
    """Look up (or, with sample content on, create) every lever category and target."""
    from world.mechanics.models import ModifierCategory, ModifierTarget  # noqa: PLC0415
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    descriptions = category_descriptions()
    for category_name, target_name in LEVER_TARGETS:
        category = authored_or_sample(
            ModifierCategory,
            {"description": descriptions[category_name]},
            name=category_name,
        )
        if category is None:
            continue
        authored_or_sample(
            ModifierTarget,
            {"description": descriptions[category_name]},
            category=category,
            name=target_name,
        )
