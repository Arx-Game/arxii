"""Idempotent seed for the shared standalone technique-cast scaffolding (#1306).

``_ensure_fallback_check_type``/``ensure_technique_cast_content`` are
deliberately NOT gated by ``authored_or_sample()`` despite creating
``checks.CheckCategory``/``CheckType``/``CheckTypeTrait`` and
``classes.Aspect``/``traits.Trait`` rows (#2698 investigated this site and
found gating it wrong, not merely unconverted): ``ensure_technique_cast_content()``
is the "config prerequisite" ``world.seeds.database.load_content_first()`` calls
BEFORE ``load_world_content()`` runs, specifically so lore-repo ``Technique``
fixtures can FK the "Technique Cast" ``ActionTemplate`` by natural key on a
database with NO content loaded yet. At that call site nothing is authored —
gating on "does an authored row already exist" would always answer no and
permanently break the content load's natural-key resolution (an IntegrityError
on the required, non-nullable ``CheckType.category``/``CheckTypeAspect.aspect``
FKs, since ``authored_or_sample`` returns ``None`` with nothing to hand back),
in every environment, not just a bare test DB. It also sits entirely outside
``world.seeds.tests.test_no_content_slop``'s measurement window (the ratchet
snapshots row counts *between* the content load and the cluster loop; this
runs before both), so gating it would not shrink the ratchet either. For that
reason this module deliberately does NOT import the (correctly) gated
``ensure_magic_check_category``/``_ensure_arcana_aspect`` from
``world.magic.seeds_checks`` — it keeps its own small unconditional "Magic"
category / "Arcana" aspect helpers, so a later, properly-gated call from the
cluster loop finds the same by-name rows and never re-invents them. Everything
downstream that reads authored magic content — ``ensure_magic_check_content()``
and friends in ``world.magic.seeds_checks`` — stays gated as normal.

The fallback check weights willpower only. It names, creates and weights no
skill (#4547, ADR-4450): a cast adds its technique skill at roll time, a
bespoke Magic skill staff set on the Path, Gift or technique, so a skill
weighted here as well would count twice. It used to create an "occult" Trait
and weight it; existing databases keep that row until staff repoint it, and the
Required content dashboard lists every check type that weights a Magic skill.
"""

from __future__ import annotations

from decimal import Decimal

TECHNIQUE_CAST_TEMPLATE_NAME = "Technique Cast"
TECHNIQUE_CAST_CHECK_TYPE_NAME = "Technique Cast"
TECHNIQUE_CAST_POOL_NAME = "Magic: Technique Cast"
# The one check type every character with a Path rolls for a magic check (#5394). It holds no
# trait row and no aspect row: the Path's stats and the technique's skill join the roll as
# call-time terms (``world.magic.services.magic_skills.resolve_cast_check``).
MAGIC_CHECK_TYPE_NAME = "Magic Check"

# (outcome_tier_name, label, weight)
_CAST_CONSEQUENCES = [
    ("Failure", "The cast falters.", 1),
    ("Partial Success", "The cast lands, imperfectly.", 1),
    ("Success", "The cast lands cleanly.", 1),
]
# fallback check stat composition (tuning placeholder; staff-tunable). Stats only:
# the cast adds its technique skill at roll time (#4547).
_FALLBACK_TRAITS = [("willpower", "1.00")]

# Curated catalog: children of the base "Magic: Technique Cast" pool (#1320).
# Each flavor's "extra_consequences" adds NEW Consequence rows (exercising the
# additive merge path in ConsequencePool.cached_consequences); "weight_overrides"
# re-lists an EXISTING base-pool consequence at a different weight (the override
# merge path). Structural placeholders — not final game copy.
_CATALOG_POOLS = [
    {
        "name": "Wild Surge",
        "description": (
            "A swingier flavor: cast failures occasionally erupt into a dramatic "
            "backlash; successes land a little more often to compensate."
        ),
        "extra_consequences": [
            ("Failure", "The cast overloads — a dramatic backlash flares.", 1),
        ],
        "weight_overrides": {"Success": 2},
    },
    {
        "name": "Precise Working",
        "description": (
            "A narrower, safer flavor: partial successes and successes are more "
            "common, at the cost of dramatic flair."
        ),
        "extra_consequences": [],
        "weight_overrides": {"Partial Success": 2, "Success": 2},
    },
]


def _ensure_prerequisite_magic_category():
    """Unconditionally get-or-create the "Magic" CheckCategory (see module docstring).

    Deliberately NOT ``world.magic.seeds_checks.ensure_magic_check_category`` —
    that helper is content-gated (#2698) and this runs before any content
    exists. Same name, so the gated helper finds this row later and never
    re-invents it.
    """
    from world.checks.models import CheckCategory  # noqa: PLC0415
    from world.magic.seeds_checks import MAGIC_CHECK_CATEGORY_NAME  # noqa: PLC0415

    category, _ = CheckCategory.objects.get_or_create(
        name=MAGIC_CHECK_CATEGORY_NAME,
        defaults={"description": "Checks of magical practice, lore, and endurance."},
    )
    return category


def _ensure_prerequisite_arcana_aspect():
    """Unconditionally get-or-create the "Arcana" Aspect (see module docstring)."""
    from world.classes.models import Aspect  # noqa: PLC0415
    from world.magic.seeds_checks import ARCANA_ASPECT_NAME  # noqa: PLC0415

    aspect, _ = Aspect.objects.get_or_create(
        name=ARCANA_ASPECT_NAME,
        defaults={"description": "The magical aspect for path-based checks."},
    )
    return aspect


def _ensure_fallback_check_type():
    """Seed (unconditionally — see module docstring) the standalone-cast CheckType."""
    from world.checks.models import CheckType, CheckTypeAspect, CheckTypeTrait  # noqa: PLC0415
    from world.traits.models import Trait, TraitType  # noqa: PLC0415

    category = _ensure_prerequisite_magic_category()
    arcana = _ensure_prerequisite_arcana_aspect()
    check_type, _ = CheckType.objects.get_or_create(
        name=TECHNIQUE_CAST_CHECK_TYPE_NAME,
        category=category,
        defaults={
            "description": "Fallback check for casting a technique standalone.",
            "is_active": True,
        },
    )
    for trait_name, weight in _FALLBACK_TRAITS:
        trait = Trait.objects.filter(name=trait_name).first()
        if trait is None:
            trait, _ = Trait.objects.get_or_create(
                name=trait_name, defaults={"trait_type": TraitType.STAT, "is_public": True}
            )
        CheckTypeTrait.objects.get_or_create(
            check_type=check_type, trait=trait, defaults={"weight": Decimal(weight)}
        )
    CheckTypeAspect.objects.get_or_create(
        check_type=check_type, aspect=arcana, defaults={"weight": Decimal("1.00")}
    )
    return check_type


def _ensure_cast_pool():
    from actions.catalog_seeding import ensure_base_pool  # noqa: PLC0415

    return ensure_base_pool(
        name=TECHNIQUE_CAST_POOL_NAME,
        description="Graded outcomes for a standalone technique cast.",
        consequences=_CAST_CONSEQUENCES,
    )


def ensure_technique_cast_content():
    """Idempotent: seed the fallback CheckType, graded ConsequencePool, and ActionTemplate.

    Returns the ActionTemplate row (created or pre-existing). FK re-wiring ensures the
    template is correctly linked even when called on a pre-existing row.
    """
    from actions.constants import ActionTargetType, Pipeline  # noqa: PLC0415
    from actions.models import ActionTemplate  # noqa: PLC0415

    check_type = _ensure_fallback_check_type()
    pool = _ensure_cast_pool()
    template, _ = ActionTemplate.objects.get_or_create(
        name=TECHNIQUE_CAST_TEMPLATE_NAME,
        defaults={
            "check_type": check_type,
            "consequence_pool": pool,
            "category": "magic",
            "pipeline": Pipeline.SINGLE,
            "target_type": ActionTargetType.SELF,
            "description": "Standalone resolution spec for casting a technique.",
        },
    )
    # get_or_create won't update FKs on a pre-existing row — ensure wiring.
    changed = []
    if template.check_type_id != check_type.pk:
        template.check_type = check_type
        changed.append("check_type")
    if template.consequence_pool_id != pool.pk:
        template.consequence_pool = pool
        changed.append("consequence_pool")
    if changed:
        template.save(update_fields=changed)
    return template


def get_standalone_cast_template():
    """Return the shared Technique Cast ActionTemplate, seeding it if absent."""
    from actions.models import ActionTemplate  # noqa: PLC0415

    template = ActionTemplate.objects.filter(name=TECHNIQUE_CAST_TEMPLATE_NAME).first()
    return template or ensure_technique_cast_content()


def ensure_magic_check_type():
    """Get or create the shared "Magic Check" CheckType, with no trait and no aspect (#5394).

    Unconditional, like the fallback check above (see the module docstring): a character
    with a Path cannot roll a magic check without it, so it is never gated on authored
    content. It weights nothing itself: the stats come from the roller's Path and the skill
    from the technique, both at roll time.
    """
    from world.checks.models import CheckType  # noqa: PLC0415

    check_type, _ = CheckType.objects.get_or_create(
        name=MAGIC_CHECK_TYPE_NAME,
        category=_ensure_prerequisite_magic_category(),
        defaults={
            "description": (
                "The magic check of a character with a Path. The Path's stats and the "
                "technique's skill are added when it is rolled."
            ),
            "is_active": True,
        },
    )
    return check_type


def get_magic_check_type():
    """Return the shared "Magic Check" CheckType, creating it on first use (#5394).

    Read through the natural-key index, so a repeat read in one process runs no query.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.checks.models import CheckType  # noqa: PLC0415
    from world.magic.seeds_checks import MAGIC_CHECK_CATEGORY_NAME  # noqa: PLC0415

    try:
        return CheckType.objects.get_by_natural_key(
            MAGIC_CHECK_TYPE_NAME, MAGIC_CHECK_CATEGORY_NAME
        )
    except ObjectDoesNotExist:
        return ensure_magic_check_type()


def get_standalone_cast_pool():
    """Return the shared 'Magic: Technique Cast' base ConsequencePool, seeding it if absent."""
    return get_standalone_cast_template().consequence_pool


def ensure_technique_catalog_content():
    """Idempotent: seed the curated catalog of technique-cast consequence-pool
    flavors as single-depth children of the base pool, each with a matching
    ActionTemplate (same check_type/pipeline/target_type as the base template;
    only consequence_pool differs). Machinery lives in
    ``actions.catalog_seeding`` (shared with the combat offense catalog, #1995).

    Returns the list of catalog ActionTemplate rows (created or pre-existing),
    in `_CATALOG_POOLS` order.
    """
    from actions.catalog_seeding import ensure_catalog_content  # noqa: PLC0415

    return ensure_catalog_content(
        base_template=ensure_technique_cast_content(),
        base_consequences=_CAST_CONSEQUENCES,
        catalog=_CATALOG_POOLS,
        category="magic",
        description_template=(
            "Standalone resolution spec for casting a technique ({flavor_name} flavor)."
        ),
    )
