"""Wire shapes of the persona details editor, opened also for a worn kit disguise (#5403)."""

from __future__ import annotations

from rest_framework import serializers


class DetailsChoiceSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class DetailsTraitRowSerializer(serializers.Serializer):
    trait_id = serializers.IntegerField()
    label = serializers.CharField()
    option_id = serializers.IntegerField(allow_null=True)
    text = serializers.CharField(allow_blank=True)
    options = DetailsChoiceSerializer(many=True)


class DetailsFeatureRowSerializer(serializers.Serializer):
    trait_id = serializers.IntegerField()
    label = serializers.CharField()
    how = serializers.CharField(allow_blank=True)
    species_ids = serializers.ListField(child=serializers.IntegerField())


class DetailsScarRowSerializer(serializers.Serializer):
    marking_id = serializers.IntegerField(allow_null=True)
    scar_template_id = serializers.IntegerField(allow_null=True)
    corruption_condition_id = serializers.IntegerField(allow_null=True)
    label = serializers.CharField()
    how = serializers.CharField(allow_blank=True)


class DetailsEditorSerializer(serializers.Serializer):
    """What one persona's editor holds and offers."""

    persona_id = serializers.IntegerField()
    persona_name = serializers.CharField()
    kit_instance_id = serializers.IntegerField(allow_null=True)
    species_id = serializers.IntegerField(allow_null=True)
    gender_id = serializers.IntegerField(allow_null=True)
    pronouns_id = serializers.IntegerField(allow_null=True)
    age = serializers.IntegerField(allow_null=True)
    height_band_id = serializers.IntegerField(allow_null=True)
    species = DetailsChoiceSerializer(many=True)
    genders = DetailsChoiceSerializer(many=True)
    pronouns = DetailsChoiceSerializer(many=True)
    height_bands = DetailsChoiceSerializer(many=True)
    traits = DetailsTraitRowSerializer(many=True)
    features = DetailsFeatureRowSerializer(many=True)
    scars = DetailsScarRowSerializer(many=True)


class KitWornSerializer(serializers.Serializer):
    """The persona the acting character's worn kit disguise is worn as, if any.

    ``persona_id`` is null when no kit is worn, or a kit lies over the primary face.
    """

    persona_id = serializers.IntegerField(allow_null=True)
    persona_name = serializers.CharField(allow_blank=True)


class DetailsTraitEditSerializer(serializers.Serializer):
    trait_id = serializers.IntegerField()
    option_id = serializers.IntegerField(allow_null=True, required=False)
    text = serializers.CharField(allow_blank=True, allow_null=True, required=False)


class DetailsHiddenEditSerializer(serializers.Serializer):
    trait_id = serializers.IntegerField(allow_null=True, required=False)
    marking_id = serializers.IntegerField(allow_null=True, required=False)
    scar_template_id = serializers.IntegerField(allow_null=True, required=False)
    corruption_condition_id = serializers.IntegerField(allow_null=True, required=False)
    how = serializers.CharField(allow_blank=True, allow_null=True, required=False)


class DetailsEditSerializer(serializers.Serializer):
    """A save. A claim, an option, a description or a "how hidden" left out is kept; null
    or blank clears it.

    Ownership, targets and lengths are checked by the write service, which the action calls.
    """

    species_id = serializers.IntegerField(allow_null=True, required=False)
    gender_id = serializers.IntegerField(allow_null=True, required=False)
    pronouns_id = serializers.IntegerField(allow_null=True, required=False)
    age = serializers.IntegerField(allow_null=True, required=False)
    height_band_id = serializers.IntegerField(allow_null=True, required=False)
    traits = DetailsTraitEditSerializer(many=True, required=False)
    hidden = DetailsHiddenEditSerializer(many=True, required=False)
