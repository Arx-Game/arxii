"""Factory classes for the relationships app (#3957)."""

import factory
from factory.django import DjangoModelFactory

from world.relationships.constants import BumpValence, LabelAwareness, TypeFamily, TypeValence
from world.relationships.models import (
    CharacterRelationship,
    GrievanceOption,
    RelationshipBump,
    RelationshipCapstone,
    RelationshipCondition,
    RelationshipLabel,
    RelationshipTier,
    RelationshipType,
)
from world.scenes.models import Persona

_CHARACTER_SHEET_FACTORY = "world.character_sheets.factories.CharacterSheetFactory"


class RelationshipConditionFactory(DjangoModelFactory):
    class Meta:
        model = RelationshipCondition
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Condition{n}")
    description = factory.Faker("sentence")
    display_order = factory.Sequence(lambda n: n)


class RelationshipTypeFactory(DjangoModelFactory):
    class Meta:
        model = RelationshipType
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Type{n}")
    slug = factory.LazyAttribute(lambda o: o.name.lower().replace(" ", "-"))
    description = factory.Faker("sentence")
    family = TypeFamily.COMPANY
    valence = TypeValence.NEUTRAL
    display_order = factory.Sequence(lambda n: n)


class RelationshipTierFactory(DjangoModelFactory):
    class Meta:
        model = RelationshipTier
        django_get_or_create = ("tier_number",)

    tier_number = factory.Sequence(lambda n: n + 1)
    name = factory.Sequence(lambda n: f"Tier{n + 1}")
    depth_threshold = factory.LazyAttribute(lambda o: o.tier_number * 100)
    combat_bonus = factory.LazyAttribute(lambda o: o.tier_number)


class GrievanceOptionFactory(DjangoModelFactory):
    class Meta:
        model = GrievanceOption
        django_get_or_create = ("label",)

    label = factory.Sequence(lambda n: f"Grievance {n}")
    conflict_points = 50
    display_order = factory.Sequence(lambda n: n)
    is_active = True


def _own_face(sheet):
    """The sheet's primary persona, or None for no sheet or a sheet built without one."""
    if sheet is None:
        return None
    try:
        return sheet.primary_persona
    except Persona.DoesNotExist:
        return None


class CharacterRelationshipFactory(DjangoModelFactory):
    class Meta:
        model = CharacterRelationship

    source = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    target = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    # A tie is between faces (#5403): both default to the character's own face.
    source_persona = factory.LazyAttribute(lambda o: _own_face(o.source))
    target_persona = factory.LazyAttribute(lambda o: _own_face(o.target))
    source_face_name = factory.LazyAttribute(
        lambda o: o.source_persona.name if o.source_persona else ""
    )
    target_face_name = factory.LazyAttribute(
        lambda o: o.target_persona.name if o.target_persona else ""
    )


class RelationshipLabelFactory(DjangoModelFactory):
    class Meta:
        model = RelationshipLabel

    relationship = factory.SubFactory(CharacterRelationshipFactory)
    type = factory.SubFactory(RelationshipTypeFactory)
    awareness = LabelAwareness.PRIVATE


class RelationshipCapstoneFactory(DjangoModelFactory):
    """A ritual capstone by default (no journal entry needed); pass ``journal_entry`` otherwise."""

    class Meta:
        model = RelationshipCapstone

    relationship = factory.SubFactory(CharacterRelationshipFactory)
    tier_claimed = 1
    xp_spent = 10
    is_ritual_capstone = True


class RelationshipBumpFactory(DjangoModelFactory):
    class Meta:
        model = RelationshipBump

    relationship = factory.SubFactory(CharacterRelationshipFactory)
    interaction = factory.SubFactory("world.scenes.factories.InteractionFactory")
    timestamp = factory.LazyAttribute(lambda o: o.interaction.timestamp)
    valence = BumpValence.POSITIVE


def deepen_side_to_tier(side: CharacterRelationship, tier: int) -> CharacterRelationship:
    """Give ``side`` the depth that reaches relationship ``tier``, and claim that tier (#5354).

    Every kind of help reads a bond by its depth (``world.relationships.services
    .bond_depths``); the kindling read turns that depth into the tier it reaches. The tier
    rows up to ``tier`` exist at the factory's thresholds (100 per tier), and the side is
    given exactly the depth ``tier`` needs.
    """
    for number in range(1, tier + 1):
        RelationshipTierFactory(tier_number=number)
    threshold = RelationshipTier.objects.get(tier_number=tier).depth_threshold if tier else 0
    side.invested_depth = max(threshold - side.scene_depth, 0)
    side.tier = tier
    side.save()
    return side
